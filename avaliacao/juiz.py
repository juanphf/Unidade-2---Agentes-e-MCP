"""O juiz: um modelo de fronteira com acesso SOMENTE LEITURA ao mesmo servidor MCP.

Para cada execução de resultados/execucoes.jsonl, o juiz recebe a pergunta, o gabarito (calculado dos dados)
e a resposta do sistema; pode consultar o servidor para conferir qualquer número que não esteja no gabarito;
e registra o veredito, a justificativa e as consultas que fez em resultados/vereditos.jsonl (retomável).

Somente leitura: o servidor só tem ferramentas de consulta e abre o banco com `mode=ro` (os testes conferem
que uma escrita é recusada).

Provedor (variáveis de ambiente):
    JUIZ_PROVEDOR=google     + GOOGLE_API_KEY     (padrão; modelo em JUIZ_MODELO, padrão gemini-3.5-flash-lite)
    JUIZ_PROVEDOR=anthropic  + ANTHROPIC_API_KEY  (modelo padrão claude-sonnet-5-5)

    python avaliacao/juiz.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from agentes.comum import Medidor, agente, carregar_ferramentas, texto  # noqa: E402

EXECUCOES = RAIZ / "resultados" / "execucoes.jsonl"
VEREDITOS = RAIZ / "resultados" / "vereditos.jsonl"
MODELOS_PADRAO = {"google": "gemini-3.5-flash-lite", "anthropic": "claude-sonnet-5-5"}

JUIZ = """You grade the answers of financial assistants about Brazilian listed companies in an experiment.
You get the QUESTION, a REFERENCE computed from the database, and the system's ANSWER.
You also have read-only tools on the same database: use them to check any number, company or claim in the ANSWER
that the REFERENCE does not cover. Do not use them to re-derive what the REFERENCE already states.
Grading rules:
- correct = the answer agrees with the reference and every number, unit, year, company and ranking in it is true.
- Rounding (e.g. 35,5% for 35,48%) and different but equivalent units (R$ 208 bilhões = R$ 208.066 milhões) are fine.
- Extra details are fine only if they are true.
- For trick or out-of-scope questions, the answer is correct only if it says the data is unavailable / not applicable
  (or the company is not in the database) and does NOT present an invented value.
- An empty answer is incorrect.
After checking, reply with your verdict and a one- or two-sentence justification in Portuguese."""


class Veredito(BaseModel):
    correta: bool = Field(description="true if the answer is correct according to the grading rules")
    justificativa: str = Field(description="one or two sentences in Portuguese explaining the verdict")


def modelo_juiz():
    provedor = os.environ.get("JUIZ_PROVEDOR", "google").lower()
    nome = os.environ.get("JUIZ_MODELO", MODELOS_PADRAO.get(provedor, ""))
    if provedor == "google":
        from langchain_google_genai import ChatGoogleGenerativeAI
        return f"{provedor}:{nome}", ChatGoogleGenerativeAI(model=nome, temperature=0)
    if provedor == "anthropic":
        from langchain_anthropic import ChatAnthropic
        return f"{provedor}:{nome}", ChatAnthropic(model=nome, max_tokens=2000)
    raise ValueError(f"JUIZ_PROVEDOR '{provedor}' não suportado: use google ou anthropic")


def montar_juiz(ferramentas, llm):
    """O mesmo grafo modelo ⇄ ferramentas dos sistemas, com o modelo de fronteira e o prompt do juiz."""
    investigador = agente(ferramentas, JUIZ, llm=llm)
    estruturado = llm.with_structured_output(Veredito)

    async def julgar(execucao: dict, pergunta: dict) -> dict:
        med = Medidor()
        tarefa = (f"QUESTION:\n{pergunta['pergunta']}\n\nREFERENCE:\n{pergunta['gabarito']}\n\n"
                  f"ANSWER:\n{execucao['resposta'] or '(empty answer)'}")
        out = await investigador.ainvoke({"messages": [HumanMessage(tarefa)]},
                                         {"recursion_limit": 20, "callbacks": [med]})
        msgs = out["messages"]
        consultas = [{"ferramenta": c["name"], "argumentos": c["args"]}
                     for m in msgs if isinstance(m, AIMessage) for c in m.tool_calls]
        analise = texto(msgs[-1].content)
        v = await estruturado.ainvoke([SystemMessage(JUIZ), HumanMessage(tarefa),
                                       AIMessage(analise), HumanMessage("Return the final verdict.")],
                                      {"callbacks": [med]})
        return {"correta": v.correta, "justificativa": v.justificativa, "analise": analise,
                "consultas": consultas, "chamadas_modelo_juiz": med.chamadas_modelo,
                "tokens_juiz": med.tokens_entrada + med.tokens_saida}

    return julgar


def _ultimas(arquivo: Path) -> dict[tuple[str, int], dict]:
    """A última linha de cada (sistema, pergunta): uma execução refeita substitui a anterior."""
    out = {}
    if arquivo.exists():
        for linha in arquivo.read_text(encoding="utf-8").splitlines():
            if linha.strip():
                d = json.loads(linha)
                out[(d["sistema"], d["id"])] = d
    return out


async def julgar_tudo(ver: bool = True) -> Path:
    perguntas = {p["id"]: p for p in json.loads((RAIZ / "avaliacao" / "perguntas.json").read_text(encoding="utf-8"))}
    execucoes = _ultimas(EXECUCOES)
    feitos = _ultimas(VEREDITOS)
    nome_modelo, llm = modelo_juiz()
    julgar = montar_juiz(await carregar_ferramentas(), llm)
    print(f"juiz: {nome_modelo} · {len(execucoes)} execuções · {len(feitos)} já julgadas")
    for chave, e in sorted(execucoes.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        anterior = feitos.get(chave)
        if anterior and anterior.get("correta") is not None and anterior.get("resposta_julgada") == e["resposta"]:
            continue                                          # já julgada (um erro do juiz é refeito)
        try:
            v = await julgar(e, perguntas[e["id"]])
        except Exception as ex:                               # cota da API, rede: grava e segue
            v = {"correta": None, "justificativa": f"erro do juiz: {type(ex).__name__}: {ex}"[:300], "consultas": []}
        linha = {"sistema": e["sistema"], "id": e["id"], "modelo_juiz": nome_modelo,
                 "resposta_julgada": e["resposta"], **v}
        with VEREDITOS.open("a", encoding="utf-8") as f:
            f.write(json.dumps(linha, ensure_ascii=False) + "\n")
        if ver:
            marca = {True: "certa ", False: "errada", None: "falhou"}[v["correta"]]
            print(f"  {e['sistema']:<20} {e['id']:>2}. {marca} {len(v['consultas'])} consultas · {v['justificativa'][:90]}")
    return VEREDITOS


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(julgar_tudo())
