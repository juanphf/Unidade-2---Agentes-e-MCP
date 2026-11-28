"""Os três sistemas do trabalho, no LangGraph, adaptados da aula 12 ao domínio CVM.

1. agente único             : o grafo modelo ⇄ ferramentas com as 9 ferramentas (Parte 1 da aula 12).
2. supervisor + especialistas: o domínio tem duas fontes com vocabulário próprio, a DFP (números) e o
   CGVN (práticas de governança). Cada especialista vê só as ferramentas da sua fonte (7 e 3 em vez de 9),
   e o supervisor decompõe perguntas que misturam as duas (Parte 3 da aula 12).
3. gerador + verificador    : a resposta é um número com unidade e ano; o erro típico de um modelo de 8B é
   trocar unidade, empresa ou ano, ou dar um valor quando a ferramenta disse "não aplicável". O verificador
   confere a resposta contra os resultados das ferramentas e só aceita objeção com evidência (Parte 2).
"""
from __future__ import annotations

import json
import re
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from pydantic import BaseModel, Field

from agentes.comum import SYSTEM, Estado, Sistema, agente, carregar_ferramentas, modelo, texto

FINANCEIRAS = ["listar_empresas", "consultar_conta", "calcular_indicador", "comparar_empresas",
               "ranking_empresas", "filtrar_empresas", "serie_historica"]
GOVERNANCA = ["listar_empresas", "consultar_governanca", "ranking_governanca"]


# ─── 1 · Agente único ───

def agente_unico(ferramentas):
    return agente(ferramentas)


# ─── 2 · Gerador + verificador ───

class Problema(BaseModel):
    afirmacao: str = Field(description="the wrong claim, copied from the answer")
    evidencia: str = Field(description="the tool result that contradicts the claim, quoted with its numbers")


class Revisao(BaseModel):
    problemas: list[Problema] = Field(description="wrong claims; empty list if the answer is correct")


VERIFICADOR = """You are a strict fact checker for a financial assistant about Brazilian listed companies.
You get the user's question, the tool calls and results, and the assistant's answer. The tool results are the only source of truth.
Report a problem only when a tool result contradicts a claim in the answer: a value, a unit (R$ milhões vs bilhões, % vs x),
a year, a company, a ranking (highest, lowest, top 3) or a governance status (Sim, Não, Parcialmente).
Also report a problem when a tool said the metric or company is unavailable or 'não aplicável' and the answer still gives a value,
or when the answer gives a number listed under NUMBERS WITHOUT A SOURCE.
Quote the tool result in the evidence. If the answer is correct, return an empty list."""


def trajetoria(msgs) -> str:
    """As chamadas de ferramenta e os resultados, em texto, para o verificador ler."""
    linhas = []
    for m in msgs:
        if isinstance(m, AIMessage):
            linhas += [f"CALL {c['name']}({json.dumps(c['args'], ensure_ascii=False)})" for c in m.tool_calls]
        elif isinstance(m, ToolMessage):
            linhas.append(f"RESULT {texto(m.content)}")
    return "\n".join(linhas)


NUMERO = re.compile(r"-?\d+(?:[.,]\d+)*")


def _aparece(n: str, resultados: str) -> bool:
    """O número aparece nos resultados? Aceita 10,07 ↔ 10.07 e ignora o sinal."""
    n = n.lstrip("-")
    return any(v in resultados for v in {n, n.replace(",", "."), n.replace(".", ",")})


def numeros_sem_fonte(resposta: str, resultados: str) -> list[str]:
    """Código, não modelo: números da resposta (com 3 ou mais dígitos, ou decimais) que não estão em nenhum resultado."""
    ns = {n for n in NUMERO.findall(resposta) if len(re.sub(r"\D", "", n)) >= 3 or re.search(r"[.,]\d", n)}
    return sorted(n for n in ns if not re.fullmatch(r"20[12]\d", n) and not _aparece(n, resultados))


def tem_evidencia(evidencia: str, resultados: str) -> bool:
    """Cada número da evidência precisa aparecer nos resultados das ferramentas (a regra da aula 12)."""
    fatos = NUMERO.findall(evidencia)
    return bool(fatos) and all(_aparece(f, resultados) for f in fatos)


def gerador_verificador(ferramentas, max_revisoes: int = 2):
    gerador = modelo().bind_tools(ferramentas)
    juiz = modelo(pensar=True, max_tokens=4000).with_structured_output(Revisao)   # o verificador pensa antes de julgar

    async def no_gerador(estado):
        return {"messages": [await gerador.ainvoke([SystemMessage(SYSTEM)] + estado["messages"])]}

    async def no_verificador(estado):
        msgs = estado["messages"]
        resposta = texto(msgs[-1].content)
        resultados = trajetoria(msgs) or "(no tool was called)"
        sem_fonte = numeros_sem_fonte(resposta, resultados)                       # código: números sem origem
        try:
            rev = await juiz.ainvoke([SystemMessage(VERIFICADOR), HumanMessage(
                f"USER QUESTION:\n{msgs[0].content}\n\nTOOL CALLS AND RESULTS:\n{resultados}\n\n"
                f"NUMBERS WITHOUT A SOURCE (in the answer, in no tool result): {', '.join(sem_fonte) or 'none'}\n\n"
                f"ASSISTANT ANSWER:\n{resposta}")])
        except Exception as e:                                                      # JSON inválido do modelo
            return {"messages": [AIMessage(f"ok (revisão inválida: {type(e).__name__})", name="verificador")]}
        problemas = rev.problemas if rev else []
        validos = [p for p in problemas if tem_evidencia(p.evidencia, resultados)
                   or any(n in p.afirmacao for n in sem_fonte)]                     # objeção só com evidência
        descartados = len(problemas) - len(validos)
        if not validos:                                                             # aprovado
            return {"messages": [AIMessage("ok" + (f" ({descartados} objeção sem evidência descartada)" if descartados else ""),
                                           name="verificador")]}
        retorno = "A reviewer found these problems. Fix them, calling tools again if needed, and rewrite the answer:\n"
        retorno += "\n".join(f'- "{p.afirmacao}" is contradicted by: {p.evidencia}' for p in validos)
        return {"messages": [HumanMessage(retorno, name="verificador")]}           # volta ao gerador

    def depois_do_gerador(estado):
        return "ferramentas" if estado["messages"][-1].tool_calls else "verificador"

    def depois_do_verificador(estado):
        revisoes = sum(1 for m in estado["messages"] if isinstance(m, HumanMessage) and m.name == "verificador")
        aprovado = isinstance(estado["messages"][-1], AIMessage)
        return END if aprovado or revisoes > max_revisoes else "gerador"

    g = StateGraph(Estado)
    g.add_node("gerador", no_gerador)
    g.add_node("ferramentas", ToolNode(ferramentas, handle_tool_errors=True))
    g.add_node("verificador", no_verificador)
    g.add_edge(START, "gerador")
    g.add_conditional_edges("gerador", depois_do_gerador, ["ferramentas", "verificador"])
    g.add_edge("ferramentas", "gerador")
    g.add_conditional_edges("verificador", depois_do_verificador, ["gerador", END])
    return g.compile()


# ─── 3 · Supervisor + especialistas ───

class Rota(BaseModel):
    proximo: Literal["financeiro", "governanca", "answer"] = Field(description="who acts next")
    tarefa: str = Field(description="the instruction for the specialist, with company names, metric and year; empty for 'answer'")


SUPERVISOR = """You coordinate two specialists for a financial assistant about 11 Brazilian listed companies (fiscal years 2020-2025).
- financeiro: financial statements (DFP): accounts such as revenue, net income, EBIT, assets, equity, debt, cash flow;
  indicators such as margins, ROE, ROA, liquidity, net debt; comparisons, rankings, filters and time series.
- governanca: the Brazilian Corporate Governance Code report (CGVN): which practices each company adopts (Sim, Não, Parcialmente),
  adoption percentages, rankings and the companies' explanations.
Read the request and the reports so far, and pick who acts next with a precise, self-contained task
(the specialist does NOT see the user's request: repeat companies, metric, year and filters in the task).
Pick 'answer' as soon as the reports are enough to answer the user, or when the request is outside both specialties."""

REDATOR = SYSTEM + "\nWrite the final answer to the user using only the specialists' reports. If there are no reports, say the question is outside the database."


class EstadoSupervisor(TypedDict):
    messages: Annotated[list, add_messages]
    relatorios: list                                          # o que os especialistas devolveram
    proximo: str
    tarefa: str


def supervisor_especialistas(ferramentas, max_passos: int = 4):
    t = {f.name: f for f in ferramentas}
    especialistas = {
        "financeiro": agente([t[n] for n in FINANCEIRAS],
                             SYSTEM + "\nYou are the financial statements specialist. Do the task and report the facts with numbers, units and years."),
        "governanca": agente([t[n] for n in GOVERNANCA],
                             SYSTEM + "\nYou are the corporate governance specialist. Do the task and report the facts."),
    }
    roteador = modelo(max_tokens=200).with_structured_output(Rota)
    redator = modelo(max_tokens=900)

    def briefing(estado):                                     # o que o supervisor e o redator leem
        rel = "\n".join(estado.get("relatorios", [])) or "(none yet)"
        return f"USER REQUEST:\n{estado['messages'][0].content}\n\nSPECIALIST REPORTS:\n{rel}"

    async def no_supervisor(estado):
        if len(estado.get("relatorios", [])) >= max_passos:  # teto de passos
            return {"proximo": "answer", "tarefa": ""}
        try:
            rota = await roteador.ainvoke([SystemMessage(SUPERVISOR), HumanMessage(briefing(estado))])
        except Exception:                                     # JSON inválido do modelo
            rota = None
        if rota is None:                                      # saída estruturada inválida: vai direto ao redator
            return {"proximo": "answer", "tarefa": "",
                    "messages": [AIMessage("answer: (rota inválida, segue para o redator)", name="supervisor")]}
        return {"proximo": rota.proximo, "tarefa": rota.tarefa,
                "messages": [AIMessage(f"{rota.proximo}: {rota.tarefa}", name="supervisor")]}

    def especialista(nome):
        async def no(estado):
            out = await especialistas[nome].ainvoke({"messages": [HumanMessage(estado["tarefa"])]})   # só a tarefa
            relatorio = f"[{nome}] {texto(out['messages'][-1].content)}"
            return {"messages": out["messages"][1:-1] + [AIMessage(relatorio, name=nome)],
                    "relatorios": estado.get("relatorios", []) + [relatorio]}
        return no

    async def no_redator(estado):
        return {"messages": [await redator.ainvoke([SystemMessage(REDATOR), HumanMessage(briefing(estado))])]}

    g = StateGraph(EstadoSupervisor)
    g.add_node("supervisor", no_supervisor)
    for nome in especialistas:
        g.add_node(nome, especialista(nome))
        g.add_edge(nome, "supervisor")
    g.add_node("redator", no_redator)
    g.add_edge(START, "supervisor")
    g.add_conditional_edges("supervisor", lambda e: e["proximo"],
                            {"financeiro": "financeiro", "governanca": "governanca", "answer": "redator"})
    g.add_edge("redator", END)
    return g.compile()


# ─── montagem ───

CONSTRUTORES = {"agente_unico": agente_unico, "gerador_verificador": gerador_verificador,
                "supervisor": supervisor_especialistas}


async def montar_sistemas(ferramentas=None) -> dict[str, Sistema]:
    """Os três sistemas com a mesma interface: {nome: Sistema}, e cada um tem `await answer(pergunta)`."""
    ferramentas = ferramentas or await carregar_ferramentas()
    return {nome: Sistema(nome, f(ferramentas)) for nome, f in CONSTRUTORES.items()}
