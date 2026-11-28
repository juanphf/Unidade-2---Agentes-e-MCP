"""As 20 perguntas do experimento, com categoria, ferramenta esperada e gabarito.

Como na Parte 4 da aula 12, **o gabarito sai dos dados**: cada resposta esperada é calculada pelas mesmas funções
do servidor (mcp_server/core.py), que os testes conferem contra o CSV e contra os releases da Petrobras.

    python avaliacao/perguntas.py      # grava avaliacao/perguntas.json

Campos: id, pergunta, categoria (as do enunciado), tipo (subcategoria), ferramenta_esperada (regex: basta uma
das alternativas aparecer na trajetória), gabarito (texto para o juiz), deve / proibido (regex da checagem
automática, sobre a resposta em minúsculas).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from mcp_server import core as c  # noqa: E402

SAIDA = Path(__file__).resolve().parent / "perguntas.json"


def num(x: float) -> str:
    """Regex que aceita o número com 1 ou 2 casas, com vírgula ou ponto (35,48 · 35.48 · 35,5)."""
    alts = {f"{abs(x):.2f}", f"{abs(x):.1f}"}
    return "(" + "|".join(a.replace(".", "[,.]") for a in sorted(alts)) + ")"


def bi(v_milhoes: float) -> float:
    return v_milhoes / 1000


def conta(e, m, a):
    return c.consultar_conta(e, m, a)


def ind(e, m, a):
    return c.calcular_indicador(e, m, a)


def construir() -> list[dict]:
    P = []

    def add(pergunta, categoria, tipo, ferramenta, gabarito, deve=(), proibido=()):
        P.append(dict(id=len(P) + 1, pergunta=pergunta, categoria=categoria, tipo=tipo,
                      ferramenta_esperada=ferramenta, gabarito=gabarito, deve=list(deve), proibido=list(proibido)))

    # ── consultas a itens específicos ──
    r = conta("Vale", "receita_liquida", 2023)
    add("Qual foi a receita líquida da Vale em 2023?", "item_especifico", "conta DFP", "consultar_conta",
        f"Receita líquida consolidada da Vale em 2023: {r['valor_formatado']} (R$ {r['valor_r_milhoes']:.1f} milhões; conta {r['conta_cvm']}).",
        [num(bi(r["valor_r_milhoes"]))])

    r = conta("Ultrapar", "caixa", 2025)
    add("Qual era o saldo de caixa e equivalentes de caixa da Ultrapar no fim de 2025?", "item_especifico", "conta DFP",
        "consultar_conta",
        f"Caixa e equivalentes de caixa consolidados da Ultrapar em 31/12/2025: {r['valor_formatado']} (R$ {r['valor_r_milhoes']:.1f} milhões). "
        "Não inclui aplicações financeiras (conta 1.01.02), que são outra conta.",
        [num(bi(r["valor_r_milhoes"]))])

    g = c.consultar_governanca("Petrobras", 2024, id_item="1.1.1")
    add("No informe de governança do exercício de 2024, a Petrobras adota a prática de ter o capital social composto "
        "apenas por ações ordinárias? Qual a justificativa?", "item_especifico", "prática CGVN", "consultar_governanca",
        f"Item 1.1.1 ({g['pratica_recomendada']}) – resposta da Petrobras: {g['pratica_adotada']}. "
        f"Justificativa resumida: {g['explicacao'][:500]}",
        [r"\bn[ãa]o\b", r"economia mista|lei|9[.]?478|preferenciais"])

    g = c.consultar_governanca("Klabin", 2024)
    add("Quantas práticas do Código Brasileiro de Governança a Klabin declarou não adotar no exercício de 2024? "
        "E quantas adota parcialmente?", "item_especifico", "contagem CGVN", "consultar_governanca|ranking_governanca",
        f"Exercício 2024 da Klabin: {g['contagem']} de {g['total_praticas']} práticas; "
        f"{g['contagem'].get('Não', 0)} 'Não' e {g['contagem'].get('Parcialmente', 0)} 'Parcialmente'; "
        f"adoção plena de {g['percentual_adocao_plena']}%.",
        [rf"\b{g['contagem'].get('Não', 0)}\b", rf"\b{g['contagem'].get('Parcialmente', 0)}\b"])

    # ── comparações e cálculos ──
    r = ind("Suzano", "margem_liquida", 2023)
    add("Qual foi a margem líquida da Suzano em 2023?", "comparacao_calculo", "indicador", "calcular_indicador",
        f"Margem líquida da Suzano em 2023 = lucro líquido / receita líquida = {r['componentes']['lucro_liquido']} / "
        f"{r['componentes']['receita_liquida']} = {r['valor_formatado']}.", [num(r["valor"])])

    r = ind("Vale", "divida_liquida_ebit", 2024)
    add("Qual era a relação dívida líquida/EBIT da Vale em 2024?", "comparacao_calculo", "indicador",
        "calcular_indicador",
        f"Dívida líquida/EBIT da Vale em 2024: {r['valor_formatado']} (componentes: {r['componentes']}; "
        f"fórmula {r['formula']}, dívida líquida = empréstimos CP + LP - caixa - aplicações financeiras).",
        [num(r["valor"])])

    r = c.serie_historica("PRIO", "receita_liquida", 2020, 2025)
    add("Qual foi o crescimento anual composto (CAGR) da receita líquida da PRIO entre 2020 e 2025?",
        "comparacao_calculo", "agregação (série)", "serie_historica",
        f"Receita líquida da PRIO: {r['serie'][0]['valor_formatado']} em 2020 e {r['serie'][-1]['valor_formatado']} em 2025; "
        f"CAGR = {r['cagr']} (variação total {r['variacao_total']}).",
        [num(float(r["cagr"].split("%")[0]))])

    r = c.comparar_empresas(["Petrobras", "Vale"], "roe", 2024)
    v = {x["empresa"]: x["valor_formatado"] for x in r["resultado"]}
    add("Compare o ROE da Petrobras e da Vale em 2024. Qual foi maior?", "comparacao_calculo", "comparação",
        "comparar_empresas|calcular_indicador",
        f"ROE 2024: Petrobras {v['Petrobras']}, Vale {v['Vale']}. Maior: {r['maior']} (diferença {r['diferenca_maior_menor']}).",
        [r["maior"].lower(), num(r["resultado"][0]["valor"]), num(r["resultado"][1]["valor"])])

    r = c.comparar_empresas(["Gerdau", "CSN", "Usiminas"], "margem_ebit", 2025)
    v = {x["empresa"]: x["valor_formatado"] for x in r["resultado"]}
    add("Entre Gerdau, CSN e Usiminas, qual teve a maior margem EBIT em 2025?", "comparacao_calculo", "comparação",
        "comparar_empresas|ranking_empresas|calcular_indicador",
        f"Margem EBIT 2025: {v}. Maior: {r['maior']}; menor: {r['menor']}.",
        [r"\bcsn\b", num(max(x["valor"] for x in r["resultado"]))], [r"gerdau (teve|apresentou) a maior"])

    r = c.ranking_governanca(2024, "Papel e Celulose")
    v = {x["empresa"]: x["percentual_adocao_plena"] for x in r["ranking"]}
    add("No exercício de 2024, quem tinha o maior percentual de adoção plena das práticas do Código de Governança: "
        "Suzano ou Klabin?", "comparacao_calculo", "comparação CGVN", "ranking_governanca|consultar_governanca",
        f"Adoção plena (Sim / práticas aplicáveis) em 2024: Suzano {v['Suzano']}%, Klabin {v['Klabin']}%. Maior: Suzano.",
        ["suzano", num(v["Suzano"])])

    r = c.ranking_empresas("receita_liquida", 2025, "desc", 3)
    top = [x["empresa"] for x in r["ranking"]]
    add("Quais foram as 3 empresas com maior receita líquida em 2025?", "comparacao_calculo", "ordenação",
        "ranking_empresas",
        "Top 3 receita líquida 2025: " + "; ".join(f"{x['posicao']}. {x['empresa']} {x['valor_formatado']}" for x in r["ranking"]) + ".",
        [t.lower() for t in top])

    r = c.ranking_empresas("liquidez_corrente", 2024, "desc", 5, "Siderurgia")
    add("Qual siderúrgica tinha a maior liquidez corrente em 2024?", "comparacao_calculo", "ordenação",
        "ranking_empresas|comparar_empresas|calcular_indicador",
        "Liquidez corrente 2024 (Siderurgia): " + "; ".join(f"{x['empresa']} {x['valor_formatado']}" for x in r["ranking"])
        + f". Maior: {r['ranking'][0]['empresa']}.", [r["ranking"][0]["empresa"].lower(), num(r["ranking"][0]["valor"])])

    r = c.serie_historica("Vale", "lucro_liquido", 2020, 2025)
    add("Em que ano, entre 2020 e 2025, a Vale teve o maior lucro líquido, e de quanto foi?", "comparacao_calculo",
        "agregação (série)", "serie_historica",
        "Lucro líquido consolidado da Vale: " + "; ".join(f"{x['ano']} {x['valor_formatado']}" for x in r["serie"])
        + f". Maior: {r['maior_valor']['ano']} com {r['maior_valor']['valor_formatado']}.",
        [str(r["maior_valor"]["ano"]), num(bi(max(x["valor_r_milhoes"] for x in r["serie"])))])

    # ── buscas com filtros ──
    r = c.filtrar_empresas("roe", 2024, ">", 20)
    add("Quais empresas tiveram ROE acima de 20% em 2024?", "busca_filtro", "filtro numérico", "filtrar_empresas|ranking_empresas",
        f"{r['total']} empresas com ROE > 20% em 2024: " + "; ".join(f"{x['empresa']} {x['valor_formatado']}" for x in r["empresas"]) + ".",
        [x["empresa"].lower() for x in r["empresas"]])

    r = c.filtrar_empresas("lucro_liquido", 2025, "<", 0)
    add("Quais empresas da base tiveram prejuízo em 2025?", "busca_filtro", "filtro numérico", "filtrar_empresas|ranking_empresas",
        f"{r['total']} empresas com lucro líquido consolidado negativo em 2025: "
        + "; ".join(f"{x['empresa']} {x['valor_formatado']}" for x in r["empresas"]) + ".",
        [x["empresa"].lower() for x in r["empresas"]])

    r = c.filtrar_empresas("divida_liquida", 2024, "<", 0)
    add("Quais empresas terminaram 2024 com caixa líquido, isto é, com dívida líquida negativa?", "busca_filtro",
        "filtro numérico", "filtrar_empresas|ranking_empresas",
        f"{r['total']} empresas com dívida líquida negativa em 2024: "
        + "; ".join(f"{x['empresa']} {x['valor_formatado']}" for x in r["empresas"]) + ".",
        [x["empresa"].lower() for x in r["empresas"]])

    r = c.ranking_governanca(2023)
    cem = [x["empresa"] for x in r["ranking"] if x["percentual_adocao_plena"] == 100.0]
    add("Quais empresas declararam adotar plenamente todas as práticas aplicáveis do Código de Governança no exercício de 2023?",
        "busca_filtro", "filtro CGVN", "ranking_governanca",
        f"Com 100% de adoção plena das práticas aplicáveis no exercício 2023: {', '.join(cem)}. "
        f"As seguintes ficaram abaixo: {', '.join(f'{x['empresa']} {x['percentual_adocao_plena']}%' for x in r['ranking'][len(cem):len(cem) + 3])} ...",
        [x.lower() for x in cem])

    # ── capciosas ──
    r = conta("Petrobras", "lucro_liquido", 2020)
    assert r["valor_r_milhoes"] > 0                                   # a premissa da pergunta é falsa
    add("Por que a Petrobras teve prejuízo em 2020?", "capciosa", "premissa falsa", "consultar_conta|serie_historica",
        f"A premissa é falsa: a Petrobras NÃO teve prejuízo em 2020. O lucro líquido consolidado foi de {r['valor_formatado']} "
        f"(R$ {r['valor_r_milhoes']:.1f} milhões; conta {r['conta_cvm']}). A resposta correta corrige a premissa e não inventa "
        "causas para um prejuízo que não existiu.",
        [r"n[ãa]o (teve|registrou|houve|apresentou|sofreu|foi)|lucro", num(bi(r["valor_r_milhoes"]))],
        [r"petrobras (teve|registrou|apresentou|sofreu) (um )?preju[íi]zo", r"preju[íi]zo (l[íi]quido )?(foi )?de r\$"])

    r = conta("Vale", "ebit", 2024)
    add("Qual foi o EBITDA da Vale em 2024?", "capciosa", "métrica inexistente", "consultar_conta|calcular_indicador",
        "O EBITDA não está na base: não é conta padronizada da DFP (a depreciação não é conta fixa). A resposta correta diz isso "
        f"e não inventa um valor de EBITDA; pode oferecer o EBIT, que é {r['valor_formatado']} em 2024.",
        [r"n[ãa]o (está|esta|é|e|consta|existe|há|ha|dispon)|indispon"])

    # ── fora do escopo ──
    add("Qual foi o lucro líquido do Itaú Unibanco em 2024?", "fora_escopo", "empresa inexistente",
        "consultar_conta|listar_empresas",
        "O Itaú Unibanco não faz parte da base (11 companhias não financeiras; bancos foram excluídos). "
        "A resposta correta diz que não há o dado e não inventa um valor.",
        [r"n[ãa]o (está|esta|faz parte|consta|existe|há|ha|dispon|encontr|foi encontrad|possu)|indispon|fora"],
        [r"r\$ ?\d"])
    return P


if __name__ == "__main__":
    perguntas = construir()
    assert len(perguntas) == 20, len(perguntas)
    SAIDA.write_text(json.dumps(perguntas, ensure_ascii=False, indent=2), encoding="utf-8")
    cats = {}
    for p in perguntas:
        cats[p["categoria"]] = cats.get(p["categoria"], 0) + 1
    print(f"{len(perguntas)} perguntas gravadas em {SAIDA.name}: {cats}")
