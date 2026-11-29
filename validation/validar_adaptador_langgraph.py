"""Confere, sem LLM, que o lado dos agentes (LangGraph + langchain-mcp-adapters, mcp 1.x) conversa com o
servidor (FastMCP 4, mcp 2.x), como na aula 12: tools/list, uma chamada válida e uma inválida pelo ToolNode.

Uso (ambiente do notebook, SEM servidor_libs no PYTHONPATH):  python validation/validar_adaptador_langgraph.py
"""
import asyncio
import json
import sys
from pathlib import Path

from langchain_core.messages import AIMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from typing import Annotated, TypedDict


class Estado(TypedDict):
    messages: Annotated[list, add_messages]                # o estado da aula 12

RAIZ = Path(__file__).resolve().parents[1]

# o mesmo formato do SERVIDOR da aula 12 (o server.py já põe servidor_libs/ no sys.path sozinho)
SERVIDOR = {"cvm": {"transport": "stdio", "command": sys.executable,
                    "args": [str(RAIZ / "mcp_server" / "server.py")],
                    "env": {"FASTMCP_LOG_LEVEL": "ERROR", "FASTMCP_SHOW_SERVER_BANNER": "false",
                            "PYTHONIOENCODING": "utf-8"}}}


async def main() -> int:
    tools = await MultiServerMCPClient(SERVIDOR).get_tools()
    print(f"{len(tools)} ferramentas: {', '.join(t.name for t in tools)}")
    g = StateGraph(Estado)                                 # grafo mínimo: só o nó de ferramentas da aula 12
    g.add_node("ferramentas", ToolNode(tools, handle_tool_errors=True))
    g.add_edge(START, "ferramentas")
    g.add_edge("ferramentas", END)
    no = g.compile()
    pedido = AIMessage(content="", tool_calls=[
        {"id": "1", "name": "consultar_conta", "args": {"empresa": "Vale", "metrica": "lucro_liquido", "ano": 2024}},
        {"id": "2", "name": "consultar_conta", "args": {"empresa": "Itaú", "metrica": "receita", "ano": 2024}},
        {"id": "3", "name": "comparar_empresas", "args": {"empresas": ["Petrobras", "Vale"], "metrica": "roe", "ano": 2024}},
    ])
    out = await no.ainvoke({"messages": [pedido]})
    falhas = 0
    for m, espera_erro in zip(out["messages"][1:], [False, True, False]):
        txt = m.content if isinstance(m, str) or isinstance(m.content, str) else \
            "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in m.content)
        erro = m.status == "error" or "ERRO" in txt
        ok = erro == espera_erro
        falhas += not ok
        print(f"{'ok   ' if ok else 'FALHA'} {m.name}: status={m.status} → {txt[:160]}")
    print(json.dumps({"ferramentas": len(tools), "chamadas": 3, "falhas": falhas}))
    return 1 if falhas or len(tools) != 9 else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")              # console do Windows (cp1252) não imprime alguns caracteres
    sys.exit(asyncio.run(main()))
