"""Validação das ferramentas sem LLM.

Os valores esperados são recalculados de forma independente com pandas a partir de
data/processed/contas.csv (gerado pelo ETL), e alguns são checados contra números públicos.
"""
from pathlib import Path

import pandas as pd
import pytest

from mcp_server import core
from mcp_server.core import ErroFerramenta

CSV = Path(__file__).resolve().parents[1] / "data" / "processed" / "contas.csv"


@pytest.fixture(scope="module")
def df():
    return pd.read_csv(CSV)


def v(df, emp, met, ano):
    r = df[(df.nome_curto == emp) & (df.metrica == met) & (df.ano == ano)]
    assert len(r) == 1
    return float(r.valor.iloc[0])


# ------------------------------------------------------------ dados e ETL

def test_cobertura_completa(df):
    assert df.nome_curto.nunique() == 11
    assert sorted(df.ano.unique()) == list(range(2020, 2026))
    assert df.groupby(["nome_curto", "ano"]).size().eq(len(core.contas_disponiveis())).all()


@pytest.mark.parametrize("ano,bilhoes", [(2022, 188.3), (2023, 124.6), (2024, 36.6)])
def test_lucro_petrobras_bate_com_release(df, ano, bilhoes):
    # Lucro atribuído aos acionistas da Petrobras divulgado nos releases anuais
    assert v(df, "Petrobras", "lucro_liquido_controladores", ano) / 1e9 == pytest.approx(bilhoes, abs=0.1)


def test_balanco_fecha(df):
    # Ativo total = passivo circulante + não circulante + PL (tolerância de arredondamento)
    for (emp, ano), g in df.groupby(["nome_curto", "ano"]):
        x = g.set_index("metrica").valor
        assert x["ativo_total"] == pytest.approx(
            x["passivo_circulante"] + x["passivo_nao_circulante"] + x["patrimonio_liquido"], rel=1e-3), (emp, ano)


# ------------------------------------------------------------ ferramentas: valores

def test_consultar_conta(df):
    r = core.consultar_conta("Petrobras", "lucro_liquido", 2024)
    assert r["valor_r_milhoes"] == pytest.approx(v(df, "Petrobras", "lucro_liquido", 2024) / 1e6, abs=0.1)
    assert r["conta_cvm"].startswith("3.11")


def test_aliases_empresa_e_metrica():
    a = core.consultar_conta("VALE3", "receita", "2023")
    b = core.consultar_conta("vale s.a.", "receita_liquida", 2023)
    assert a["valor_r_milhoes"] == b["valor_r_milhoes"]


def test_calcular_indicador_margem(df):
    r = core.calcular_indicador("Vale", "margem_liquida", 2024)
    esperado = v(df, "Vale", "lucro_liquido", 2024) / v(df, "Vale", "receita_liquida", 2024) * 100
    assert r["valor"] == pytest.approx(esperado, rel=1e-4)


def test_divida_liquida(df):
    r = core.calcular_indicador("Petrobras", "divida_liquida", 2024)
    esp = sum(v(df, "Petrobras", m, 2024) for m in ("emprestimos_cp", "emprestimos_lp")) \
        - v(df, "Petrobras", "caixa", 2024) - v(df, "Petrobras", "aplicacoes_financeiras", 2024)
    assert r["valor_r_milhoes"] == pytest.approx(esp / 1e6, abs=0.1)


def test_crescimento_receita(df):
    r = core.calcular_indicador("Petrobras", "crescimento_receita", 2022)
    esp = (v(df, "Petrobras", "receita_liquida", 2022) / v(df, "Petrobras", "receita_liquida", 2021) - 1) * 100
    assert r["valor"] == pytest.approx(esp, rel=1e-4)


def test_comparar(df):
    r = core.comparar_empresas(["Petrobras", "Vale"], "receita_liquida", 2024)
    assert r["maior"] == "Petrobras" and r["menor"] == "Vale"
    esp = v(df, "Petrobras", "receita_liquida", 2024) / v(df, "Vale", "receita_liquida", 2024)
    assert r["razao_maior_sobre_menor"] == pytest.approx(esp, abs=0.01)


def test_ranking_ordenado(df):
    r = core.ranking_empresas("receita_liquida", 2024, "desc", 11)
    valores = [x["valor_r_milhoes"] for x in r["ranking"]]
    assert valores == sorted(valores, reverse=True)
    top = df[(df.metrica == "receita_liquida") & (df.ano == 2024)].sort_values("valor").nome_curto.iloc[-1]
    assert r["ranking"][0]["empresa"] == top


def test_ranking_exclui_indicador_sem_sentido():
    # Usiminas teve EBIT negativo em 2025: dívida líquida/EBIT não tem interpretação e sai do ranking
    r = core.ranking_empresas("divida_liquida_ebit", 2025, "desc", 11)
    assert all(x["empresa"] != "Usiminas" for x in r["ranking"])
    assert any(x["empresa"] == "Usiminas" for x in r.get("excluidas_do_ranking", []))
    ind = core.calcular_indicador("Usiminas", "divida_liquida_ebit", 2025)
    assert ind["valor"] is None and "negativo" in ind["observacao"]


def test_pl_negativo_sem_roe():
    # nenhuma empresa da base tem PL negativo hoje; a regra continua valendo
    c = {"lucro_liquido": -500.0, "patrimonio_liquido": -2000.0}
    assert "patrimônio líquido negativo" in core._motivo_sem_sentido("roe", c)
    assert core._motivo_sem_sentido("roe", {"lucro_liquido": 1.0, "patrimonio_liquido": 10.0}) is None


def test_filtrar(df):
    r = core.filtrar_empresas("lucro_liquido", 2024, ">", 10000)
    esp = set(df[(df.metrica == "lucro_liquido") & (df.ano == 2024) & (df.valor > 1e10)].nome_curto)
    assert {x["empresa"] for x in r["empresas"]} == esp


def test_filtrar_setor():
    r = core.filtrar_empresas("receita_liquida", 2024, ">", 0, setor="Siderurgia")
    assert {x["empresa"] for x in r["empresas"]} == {"Gerdau", "CSN", "Usiminas"}


def test_serie_historica(df):
    r = core.serie_historica("Vale", "lucro_liquido", 2020, 2025)
    assert len(r["serie"]) == 6
    s = df[(df.nome_curto == "Vale") & (df.metrica == "lucro_liquido")].set_index("ano").valor
    assert r["maior_valor"]["ano"] == int(s.idxmax())


def test_governanca_petrobras():
    r = core.consultar_governanca("Petrobras", 2024)
    assert r["total_praticas"] == 54
    assert sum(r["contagem"].values()) == 54
    assert any(i["id_item"] == "1.1.1" and i["status"] == "Não" for i in r["itens"])


def test_governanca_item():
    r = core.consultar_governanca("Petrobras", 2024, id_item="1.1.1")
    assert "ordinárias" in r["pratica_recomendada"] and r["explicacao"]


def test_ranking_governanca():
    r = core.ranking_governanca(2024)
    pct = [x["percentual_adocao_plena"] for x in r["ranking"]]
    assert pct == sorted(pct, reverse=True)


# ------------------------------------------------------------ ferramentas: erros recuperáveis

@pytest.mark.parametrize("chamada,trecho", [
    (lambda: core.consultar_conta("Itaú", "receita", 2024), "não está na base"),
    (lambda: core.consultar_conta("Vale", "ebitda", 2024), "EBITDA"),
    (lambda: core.consultar_conta("Vale", "receita", 2019), "Anos disponíveis"),
    (lambda: core.consultar_conta("Vale", "receita", "dois mil"), "Ano inválido"),
    (lambda: core.consultar_conta("Vale", "margem_liquida", 2024), "calcular_indicador"),
    (lambda: core.calcular_indicador("Vale", "receita_liquida", 2024), "consultar_conta"),
    (lambda: core.calcular_indicador("Vale", "crescimento_receita", 2020), "ano anterior"),
    (lambda: core.comparar_empresas(["Vale"], "receita", 2024), "pelo menos 2"),
    (lambda: core.ranking_empresas("receita", 2024, "lateral"), "ordem"),
    (lambda: core.ranking_empresas("receita", 2024, "desc", 50), "limite"),
    (lambda: core.filtrar_empresas("receita", 2024, "~", 10), "Operador"),
    (lambda: core.filtrar_empresas("receita", 2024, ">", 10, setor="Bancos"), "Setor"),
    (lambda: core.serie_historica("Vale", "receita", 2024, 2021), "menor que"),
    (lambda: core.consultar_governanca("Vale", 2024, status="talvez"), "Status"),
    (lambda: core.consultar_governanca("Vale", 2024, id_item="9.9.9"), "não existe"),
    (lambda: core.consultar_governanca("Vale", 2024, capitulo="Marketing"), "Capítulo"),
    (lambda: core.listar_empresas(setor="Varejo"), "Setor"),
    (lambda: core.consultar_conta("", "receita", 2024), "vazio"),
])
def test_erros_com_orientacao(chamada, trecho):
    with pytest.raises(ErroFerramenta) as e:
        chamada()
    assert trecho.lower() in str(e.value).lower()


def test_banco_somente_leitura():
    import sqlite3
    with pytest.raises(sqlite3.OperationalError):
        core._con().execute("DELETE FROM contas")
