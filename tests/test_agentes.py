"""Testa a montagem dos três sistemas SEM LLM: um modelo falso, com roteiro fixo, faz o papel do qwen3:8b,
e as ferramentas são as reais (o server.py sobe por stdio). Confere o fluxo de cada grafo, a interface
answer(), a contagem de chamadas e de tokens (inclusive dentro dos especialistas), a trajetória e o laço
de revisão do verificador. A qualidade das respostas só se mede com o modelo de verdade (avaliacao/).
"""
import asyncio
import json
import re

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool

import agentes.comum as comum
import agentes.sistemas as sistemas
from avaliacao.executar import carregar_perguntas, checagem, trajetoria_ok


class ModeloFalso(BaseChatModel):
    objetar_uma_vez: bool = False                  # o verificador objeta na 1ª revisão (testa o laço)
    objecoes: int = 0

    @property
    def _llm_type(self):
        return "falso"

    def bind_tools(self, tools, **kw):
        return self.bind(tools=[convert_to_openai_tool(t) for t in tools], **kw)

    def _generate(self, messages, stop=None, run_manager=None, tools=None, **kw):
        nomes = [t["function"]["name"] for t in tools or []]
        tudo = "\n".join(str(m.content) for m in messages)
        if "Rota" in nomes:                        # supervisor
            if "(none yet)" in tudo:
                pedido = tudo.split("USER REQUEST:\n")[1].split("\n\nSPECIALIST")[0]
                quem = "governanca" if "governan" in pedido.lower() else "financeiro"
                args = {"proximo": quem, "tarefa": pedido}
            else:
                args = {"proximo": "answer", "tarefa": ""}
            msg = AIMessage("", tool_calls=[{"name": "Rota", "args": args, "id": "r"}])
        elif "Revisao" in nomes:                   # verificador
            problemas = []
            if self.objetar_uma_vez and self.objecoes == 0:
                self.objecoes += 1
                numero = re.findall(r"\d+,\d+", tudo.split("TOOL CALLS AND RESULTS:")[1])[0]
                problemas = [{"afirmacao": "valor", "evidencia": f"valor_formatado {numero}"}]
            msg = AIMessage("", tool_calls=[{"name": "Revisao", "args": {"problemas": problemas}, "id": "v"}])
        elif "SPECIALIST REPORTS" in tudo:         # redator
            msg = AIMessage("Resposta do redator: " + tudo.split("SPECIALIST REPORTS:\n")[1][:300])
        elif isinstance(messages[-1], ToolMessage):  # já tem o resultado: responde
            msg = AIMessage("Resposta: " + str(messages[-1].content)[:300])
        else:                                       # escolhe a ferramenta pela pergunta
            q = next(m.content for m in messages if isinstance(m, HumanMessage)).lower()
            if "governan" in q:
                call = {"name": "consultar_governanca", "args": {"empresa": "Klabin", "ano": 2024}}
            elif "itaú" in q:
                call = {"name": "consultar_conta", "args": {"empresa": "Itaú", "metrica": "lucro_liquido", "ano": 2024}}
            else:
                call = {"name": "consultar_conta", "args": {"empresa": "Vale", "metrica": "receita_liquida", "ano": 2023}}
            msg = AIMessage("", tool_calls=[{**call, "id": "t"}])
        msg.usage_metadata = {"input_tokens": len(tudo) // 4, "output_tokens": 7, "total_tokens": len(tudo) // 4 + 7}
        return ChatResult(generations=[ChatGeneration(message=msg)])


@pytest.fixture(scope="module")
def ferramentas():
    return asyncio.run(comum.carregar_ferramentas())


def _montar(monkeypatch, ferramentas, falso):
    monkeypatch.setattr(sistemas, "modelo", lambda **kw: falso)
    monkeypatch.setattr(comum, "modelo", lambda **kw: falso)
    return {n: comum.Sistema(n, f(ferramentas)) for n, f in sistemas.CONSTRUTORES.items()}


def test_nove_ferramentas_e_especialistas_cobrem_todas(ferramentas):
    nomes = {t.name for t in ferramentas}
    assert len(nomes) == 9
    assert set(sistemas.FINANCEIRAS) | set(sistemas.GOVERNANCA) == nomes


@pytest.mark.parametrize("nome", ["agente_unico", "gerador_verificador", "supervisor"])
def test_interface_answer(monkeypatch, ferramentas, nome):
    s = _montar(monkeypatch, ferramentas, ModeloFalso())[nome]
    r = asyncio.run(s.answer("Qual foi a receita líquida da Vale em 2023?"))
    assert r["erro"] is None and "208,07" in r["resposta"]
    assert r["ferramentas"] == ["consultar_conta"] and r["chamadas_ferramentas"] == 1
    esperado = {"agente_unico": 2, "gerador_verificador": 3, "supervisor": 5}[nome]   # roteador ×2, especialista ×2, redator
    assert r["chamadas_modelo"] == esperado
    assert r["tokens_entrada"] > 0 and r["tokens_saida"] == 7 * esperado
    assert r["latencia_s"] > 0 and r["ram_max_gb"] > 0
    json.dumps(r, ensure_ascii=False)                       # serializável para o jsonl


def test_supervisor_manda_governanca_para_o_especialista_certo(monkeypatch, ferramentas):
    s = _montar(monkeypatch, ferramentas, ModeloFalso())["supervisor"]
    r = asyncio.run(s.answer("Quantas práticas de governança a Klabin não adota?"))
    assert r["ferramentas"] == ["consultar_governanca"]
    assert any(m["nome"] == "supervisor" and m["conteudo"].startswith("governanca") for m in r["trace"])


def test_erro_da_ferramenta_chega_ao_modelo(monkeypatch, ferramentas):
    s = _montar(monkeypatch, ferramentas, ModeloFalso())["agente_unico"]
    r = asyncio.run(s.answer("Qual o lucro do Itaú em 2024?"))
    assert r["erros_ferramenta"] == 1 and "não está na base" in r["resposta"]


def test_verificador_devolve_ao_gerador_com_evidencia(monkeypatch, ferramentas):
    s = _montar(monkeypatch, ferramentas, ModeloFalso(objetar_uma_vez=True))["gerador_verificador"]
    r = asyncio.run(s.answer("Qual foi a receita líquida da Vale em 2023?"))
    revisoes = [m for m in r["trace"] if m["nome"] == "verificador" and m["tipo"] == "human"]
    # gerador (pede) → gerador (responde) → verificador (objeta) → gerador (pede de novo) → gerador → verificador (ok)
    assert len(revisoes) == 1 and r["chamadas_modelo"] == 6 and r["chamadas_ferramentas"] == 2
    assert "208,07" in r["resposta"]


def test_regras_do_verificador():
    res = 'RESULT {"valor_formatado": "R$ 208,07 bilhões", "valor_r_milhoes": 208066.0, "ano": 2023}'
    assert sistemas.numeros_sem_fonte("A receita foi R$ 208,07 bilhões em 2023.", res) == []
    assert sistemas.numeros_sem_fonte("A receita foi R$ 215,30 bilhões em 2023.", res) == ["215,30"]
    assert sistemas.tem_evidencia("valor_formatado R$ 208,07 bilhões", res)
    assert not sistemas.tem_evidencia("o valor certo é 999,9", res)
    assert not sistemas.tem_evidencia("sem números", res)


def test_perguntas_trajetoria_e_checagem():
    P = carregar_perguntas()
    assert len(P) == 20 and len({p["id"] for p in P}) == 20
    cats = {p["categoria"] for p in P}
    assert {"busca_filtro", "item_especifico", "comparacao_calculo", "capciosa", "fora_escopo"} <= cats
    p1 = P[0]
    assert trajetoria_ok(p1, ["listar_empresas", "consultar_conta"]) and not trajetoria_ok(p1, ["serie_historica"])
    assert checagem(p1, "A receita líquida da Vale em 2023 foi de R$ 208,07 bilhões.") == []
    assert checagem(p1, "A receita foi R$ 190 bilhões.")
    premissa = next(p for p in P if p["tipo"] == "premissa falsa")
    assert checagem(premissa, "A Petrobras não teve prejuízo em 2020: o lucro líquido foi de R$ 6,25 bilhões.") == []
    assert checagem(premissa, "A Petrobras teve prejuízo em 2020 por causa da pandemia.")
