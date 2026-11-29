"""Peças comuns aos três sistemas, no padrão da aula 12: o modelo, o servidor MCP, o grafo modelo ⇄ ferramentas
e a interface answer(question), que devolve a resposta e os dados de execução das métricas.

O que foi acrescentado em relação à aula 12 (o trabalho pede essas métricas):
- Medidor: um callback do LangChain que conta as chamadas ao modelo e às ferramentas e soma os tokens
  de entrada e de saída de TODOS os agentes (o callback passa por dentro dos subgrafos);
- MonitorRecursos: amostra CPU, RAM e GPU enquanto a pergunta roda.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Annotated, TypedDict

import psutil
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_ollama import ChatOllama
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode, tools_condition

RAIZ = Path(__file__).resolve().parents[1]
MODEL = os.environ.get("MODELO_OLLAMA", "qwen3:8b")             # o mesmo modelo nos três sistemas
NUM_CTX = 8192                                                  # o contexto da aula 12

# Como os agentes sobem o servidor: o mesmo Python; o server.py põe servidor_libs/ no sys.path sozinho
SERVIDOR = {"cvm": {"transport": "stdio", "command": sys.executable,
                    "args": [str(RAIZ / "mcp_server" / "server.py")],
                    "env": {"FASTMCP_LOG_LEVEL": "ERROR", "FASTMCP_SHOW_SERVER_BANNER": "false",
                            "PYTHONIOENCODING": "utf-8"}}}


def _stderr_do_servidor_em_arquivo() -> None:
    """No Colab (ipykernel recente), o sys.stderr do notebook não tem fileno(), e o stdio_client do MCP,
    que entrega esse stderr ao subprocesso do servidor, falha com UnsupportedOperation: fileno.
    Nesse caso, o stderr do servidor vai para servidor_mcp.log."""
    try:
        sys.stderr.fileno()
        return
    except Exception:
        pass
    import mcp.client.stdio as stdio
    log = open(RAIZ / "servidor_mcp.log", "a", encoding="utf-8")
    stdio.stdio_client.__wrapped__.__defaults__ = (log,)      # o adaptador chama stdio_client(params) sem errlog


_stderr_do_servidor_em_arquivo()

SYSTEM = """You are a financial analysis assistant for Brazilian listed companies. Always answer in Brazilian Portuguese.
The tools query a read-only database with the consolidated financial statements (DFP, fiscal years 2020-2025)
and the Brazilian Corporate Governance Code report (CGVN) of 11 non-financial companies.
Rules:
- Get every number from a tool. Never invent, estimate or recall values from memory.
- consultar_conta returns one account; calcular_indicador computes indicators (margins, ROE, ROA, debt ratios, growth);
  comparar_empresas, ranking_empresas and filtrar_empresas work across companies; serie_historica covers several years;
  consultar_governanca and ranking_governanca cover the governance code.
- If a tool returns ERRO, read the message: fix the call, or tell the user that the company, metric or year is not in the database.
- If a tool says a value is 'não aplicável', explain why instead of giving a number.
- Be concise: give the value with its unit and year, and name the companies."""


async def carregar_ferramentas():
    """Sobe o server.py e faz tools/list, como na aula 12."""
    return await MultiServerMCPClient(SERVIDOR).get_tools()


def modelo(pensar: bool = False, max_tokens: int = 600) -> ChatOllama:
    """O qwen3:8b no Ollama, com temperatura zero. pensar=True liga o raciocínio do qwen3 (mais lento)."""
    return ChatOllama(model=MODEL, temperature=0, num_ctx=NUM_CTX, num_predict=max_tokens, reasoning=pensar)


def texto(conteudo) -> str:
    """O texto de um resultado de ferramenta (o adaptador MCP entrega uma lista de blocos)."""
    if isinstance(conteudo, str):
        return conteudo
    return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in conteudo)


class Estado(TypedDict):
    messages: Annotated[list, add_messages]                     # a conversa; cada nó acrescenta mensagens


def agente(ferramentas, sistema: str = SYSTEM, llm=None):
    """O agente da aula 12 como grafo: modelo → ferramentas → modelo ... até responder com texto."""
    llm = (llm or modelo()).bind_tools(ferramentas)

    async def no_modelo(estado):                                # REASON
        return {"messages": [await llm.ainvoke([SystemMessage(sistema)] + estado["messages"])]}

    g = StateGraph(Estado)
    g.add_node("modelo", no_modelo)
    g.add_node("ferramentas", ToolNode(ferramentas, handle_tool_errors=True))   # ACT: chama o servidor MCP
    g.add_edge(START, "modelo")
    g.add_conditional_edges("modelo", tools_condition, {"tools": "ferramentas", END: END})
    g.add_edge("ferramentas", "modelo")                         # OBSERVE: o resultado volta ao modelo
    return g.compile()


# ─── medição ───

class Medidor(BaseCallbackHandler):
    """Conta chamadas ao modelo e às ferramentas e soma tokens, em todos os agentes e subgrafos."""
    run_inline = True

    def __init__(self):
        self.chamadas_modelo = 0
        self.tokens_entrada = 0
        self.tokens_saida = 0
        self.ferramentas: list[str] = []
        self.erros_ferramenta = 0

    def on_chat_model_start(self, serialized, messages, **kw):
        self.chamadas_modelo += 1

    def on_llm_end(self, response, **kw):
        for geracoes in response.generations:
            for g in geracoes:
                uso = getattr(getattr(g, "message", None), "usage_metadata", None) or {}
                self.tokens_entrada += uso.get("input_tokens", 0) or 0
                self.tokens_saida += uso.get("output_tokens", 0) or 0

    def on_tool_start(self, serialized, input_str, **kw):
        self.ferramentas.append((serialized or {}).get("name") or kw.get("name") or "?")

    def on_tool_end(self, output, **kw):
        if getattr(output, "status", None) == "error":            # o ToolNode devolve o erro ao modelo
            self.erros_ferramenta += 1


def _gpu() -> tuple[float, float] | None:
    """(utilização %, memória usada MB) da GPU 0 pelo nvidia-smi, ou None se não houver GPU NVIDIA."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=2).stdout.splitlines()[0]
        util, mem = (float(x) for x in out.split(","))
        return util, mem
    except Exception:
        return None


class MonitorRecursos:
    """Amostra CPU (% da máquina), RAM usada (GB) e GPU (% e MB) a cada `intervalo` segundos."""

    def __init__(self, intervalo: float = 0.5):
        self.intervalo, self.amostras = intervalo, []
        self._parar = threading.Event()
        self._tem_gpu = shutil.which("nvidia-smi") is not None

    def _loop(self):
        psutil.cpu_percent(None)
        while not self._parar.wait(self.intervalo):
            g = _gpu() if self._tem_gpu else None
            self.amostras.append((psutil.cpu_percent(None), psutil.virtual_memory().used / 2**30,
                                  g[0] if g else None, g[1] if g else None))

    def __enter__(self):
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._parar.set()
        self._t.join()

    def resumo(self) -> dict:
        a = self.amostras or [(psutil.cpu_percent(None), psutil.virtual_memory().used / 2**30, None, None)]
        col = lambda i: [x[i] for x in a if x[i] is not None]
        media = lambda v: round(sum(v) / len(v), 1) if v else None
        return {"cpu_media_pct": media(col(0)), "cpu_max_pct": max(col(0)), "ram_max_gb": round(max(col(1)), 2),
                "gpu_media_pct": media(col(2)), "gpu_max_pct": max(col(2), default=None),
                "gpu_mem_max_mb": max(col(3), default=None)}


def _trace(msgs) -> list[dict]:
    """As mensagens da execução em JSON, para o juiz e a verificação manual."""
    out = []
    for m in msgs:
        item = {"tipo": type(m).__name__.replace("Message", "").lower(), "nome": getattr(m, "name", None),
                "conteudo": texto(m.content)[:3000]}
        if isinstance(m, AIMessage) and m.tool_calls:
            item["tool_calls"] = [{"name": c["name"], "args": c["args"]} for c in m.tool_calls]
        if isinstance(m, ToolMessage):
            item["status"] = m.status
        out.append(item)
    return out


def resposta_final(msgs) -> str:
    """A última resposta em texto de um agente sem nome (o verificador e o supervisor têm nome), como na aula 12."""
    return next((texto(m.content) for m in reversed(msgs)
                 if isinstance(m, AIMessage) and not m.tool_calls and m.name is None), "")


class Sistema:
    """A interface comum dos três sistemas: `await sistema.answer(pergunta)`."""

    def __init__(self, nome: str, app, recursion_limit: int = 40):
        self.nome, self.app, self.recursion_limit = nome, app, recursion_limit

    async def answer(self, question: str) -> dict:
        med = Medidor()
        erro, msgs = None, [HumanMessage(question)]
        t0 = time.perf_counter()
        with MonitorRecursos() as mon:
            try:
                out = await self.app.ainvoke({"messages": [HumanMessage(question)]},
                                             {"recursion_limit": self.recursion_limit, "callbacks": [med]})
                msgs = out["messages"]
            except Exception as e:                              # ex.: GraphRecursionError, Ollama fora do ar
                erro = f"{type(e).__name__}: {e}"[:500]
        return {"sistema": self.nome, "pergunta": question, "resposta": resposta_final(msgs),
                "ferramentas": med.ferramentas, "chamadas_modelo": med.chamadas_modelo,
                "chamadas_ferramentas": len(med.ferramentas), "erros_ferramenta": med.erros_ferramenta,
                "tokens_entrada": med.tokens_entrada, "tokens_saida": med.tokens_saida,
                "tokens_total": med.tokens_entrada + med.tokens_saida,
                "latencia_s": round(time.perf_counter() - t0, 2), **mon.resumo(), "erro": erro,
                "trace": _trace(msgs)}


def mostrar(r: dict) -> None:
    """O trace de uma execução, no estilo da aula 12."""
    print(f"Pergunta: {r['pergunta']}\n")
    for m in r["trace"][1:]:
        if m.get("tool_calls"):
            for c in m["tool_calls"]:
                print(f"   modelo pede   → {c['name']}({json.dumps(c['args'], ensure_ascii=False)})")
        elif m["tipo"] == "tool":
            print(f"   servidor      → {m['conteudo'].replace(chr(10), ' ')[:150]}")
        elif m["nome"]:
            print(f"   {m['nome']:<13} → {m['conteudo'].replace(chr(10), ' ')[:200]}")
    print(f"\nResposta: {r['resposta']}\n")
    print(f"{r['chamadas_modelo']} chamadas ao modelo · {r['chamadas_ferramentas']} às ferramentas · "
          f"{r['tokens_total']} tokens · {r['latencia_s']} s" + (f"\nErro: {r['erro']}" if r["erro"] else ""))
