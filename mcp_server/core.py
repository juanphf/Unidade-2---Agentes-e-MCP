"""Lógica das ferramentas (sem dependência do MCP), consultando o SQLite em modo somente leitura.

Toda entrada inválida gera ErroFerramenta com uma mensagem que diz o que estava errado
e o que o modelo pode fazer para corrigir (valores válidos, ferramenta mais adequada etc.).
"""
from __future__ import annotations

import math
import os
import sqlite3
import unicodedata
from functools import lru_cache
from pathlib import Path

DB_PATH = Path(os.environ.get("CVM_DB", Path(__file__).resolve().parents[1] / "data" / "processed" / "cvm.db"))


class ErroFerramenta(Exception):
    """Erro de uso da ferramenta, com orientação para o modelo se recuperar."""


# ---------------------------------------------------------------- conexão e catálogos

@lru_cache(maxsize=1)
def _con() -> sqlite3.Connection:
    if not DB_PATH.exists():
        raise RuntimeError(f"Banco não encontrado em {DB_PATH}. Rode: python etl/build_db.py")
    con = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def _q(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    return _con().execute(sql, params).fetchall()


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return " ".join(s.lower().replace("-", " ").replace("_", " ").split())


@lru_cache(maxsize=1)
def empresas() -> list[dict]:
    return [dict(r) for r in _q("SELECT * FROM empresas ORDER BY setor, nome_curto")]


@lru_cache(maxsize=1)
def contas_disponiveis() -> dict[str, dict]:
    return {r["metrica"]: dict(r) for r in _q("SELECT * FROM dicionario_contas")}


@lru_cache(maxsize=1)
def anos_disponiveis() -> list[int]:
    return [r[0] for r in _q("SELECT DISTINCT ano FROM contas ORDER BY ano")]


@lru_cache(maxsize=1)
def anos_governanca() -> list[int]:
    return [r[0] for r in _q("SELECT DISTINCT ano_exercicio FROM governanca ORDER BY 1")]


def setores() -> list[str]:
    return sorted({e["setor"] for e in empresas()})


# Indicadores calculados: nome -> (descrição, fórmula, unidade, contas necessárias)
INDICADORES: dict[str, tuple[str, str, str, list[str]]] = {
    "margem_bruta": ("Margem bruta", "lucro_bruto / receita_liquida x 100", "%", ["lucro_bruto", "receita_liquida"]),
    "margem_ebit": ("Margem EBIT", "ebit / receita_liquida x 100", "%", ["ebit", "receita_liquida"]),
    "margem_liquida": ("Margem líquida", "lucro_liquido / receita_liquida x 100", "%", ["lucro_liquido", "receita_liquida"]),
    "roe": ("Retorno sobre o patrimônio (ROE)", "lucro_liquido / patrimonio_liquido x 100", "%", ["lucro_liquido", "patrimonio_liquido"]),
    "roa": ("Retorno sobre o ativo (ROA)", "lucro_liquido / ativo_total x 100", "%", ["lucro_liquido", "ativo_total"]),
    "liquidez_corrente": ("Liquidez corrente", "ativo_circulante / passivo_circulante", "x", ["ativo_circulante", "passivo_circulante"]),
    "endividamento_geral": ("Endividamento geral", "(passivo_circulante + passivo_nao_circulante) / ativo_total x 100", "%", ["passivo_circulante", "passivo_nao_circulante", "ativo_total"]),
    "divida_bruta": ("Dívida bruta", "emprestimos_cp + emprestimos_lp", "R$", ["emprestimos_cp", "emprestimos_lp"]),
    "divida_liquida": ("Dívida líquida", "emprestimos_cp + emprestimos_lp - caixa - aplicacoes_financeiras", "R$", ["emprestimos_cp", "emprestimos_lp", "caixa", "aplicacoes_financeiras"]),
    "divida_liquida_pl": ("Dívida líquida / PL", "divida_liquida / patrimonio_liquido", "x", ["emprestimos_cp", "emprestimos_lp", "caixa", "aplicacoes_financeiras", "patrimonio_liquido"]),
    "divida_liquida_ebit": ("Dívida líquida / EBIT", "divida_liquida / ebit", "x", ["emprestimos_cp", "emprestimos_lp", "caixa", "aplicacoes_financeiras", "ebit"]),
    "crescimento_receita": ("Crescimento da receita no ano", "(receita_liquida[ano] / receita_liquida[ano-1] - 1) x 100", "%", ["receita_liquida"]),
}

# Nomes alternativos que um modelo costuma usar
APELIDOS = {
    "receita": "receita_liquida", "faturamento": "receita_liquida", "receita liquida": "receita_liquida",
    "lucro": "lucro_liquido", "lucro liquido": "lucro_liquido", "resultado liquido": "lucro_liquido",
    "pl": "patrimonio_liquido", "patrimonio": "patrimonio_liquido", "patrimonio liquido": "patrimonio_liquido",
    "ativo": "ativo_total", "ativos": "ativo_total", "caixa e equivalentes": "caixa",
    "resultado operacional": "ebit", "lucro operacional": "ebit",
    "fco": "fluxo_caixa_operacional", "geracao de caixa operacional": "fluxo_caixa_operacional",
    "divida": "divida_bruta", "endividamento": "endividamento_geral", "liquidez": "liquidez_corrente",
    "alavancagem": "divida_liquida_ebit",
}

NAO_DISPONIVEIS = {
    "ebitda": "EBITDA não é conta padronizada da DFP (depreciação não é conta fixa). Use 'ebit' ou 'divida_liquida_ebit'.",
    "dividendos": "Dividendos pagos não estão na base (não são conta fixa da DFP).",
    "preco": "Cotação/preço da ação não faz parte da base (somente demonstrações financeiras e governança).",
    "cotacao": "Cotação/preço da ação não faz parte da base (somente demonstrações financeiras e governança).",
    "valor de mercado": "Valor de mercado não faz parte da base (somente demonstrações financeiras e governança).",
    "producao": "Dados operacionais (produção, toneladas, barris) não fazem parte da base.",
    "lucro por acao": "Lucro por ação não está na base.",
}


def metricas_validas() -> list[str]:
    return list(contas_disponiveis()) + list(INDICADORES)


def resolver_metrica(metrica: str) -> str:
    if not metrica or not str(metrica).strip():
        raise ErroFerramenta("Parâmetro 'metrica' vazio. Métricas válidas: " + ", ".join(metricas_validas()))
    m = _norm(metrica)
    chave = m.replace(" ", "_")
    if chave in contas_disponiveis() or chave in INDICADORES:
        return chave
    if m in APELIDOS:
        return APELIDOS[m]
    for termo, msg in NAO_DISPONIVEIS.items():
        if termo in m:
            raise ErroFerramenta(f"Métrica '{metrica}' indisponível. {msg}")
    raise ErroFerramenta(
        f"Métrica '{metrica}' desconhecida. Contas: {', '.join(contas_disponiveis())}. "
        f"Indicadores: {', '.join(INDICADORES)}.")


def resolver_empresa(empresa: str) -> dict:
    if not empresa or not str(empresa).strip():
        raise ErroFerramenta("Parâmetro 'empresa' vazio. Informe o nome ou ticker, ex.: 'Petrobras' ou 'VALE3'.")
    alvo = _norm(empresa)
    digitos = "".join(ch for ch in str(empresa) if ch.isdigit())
    for e in empresas():
        nomes = {_norm(e["nome_curto"]), _norm(e["razao_social"] or "")}
        nomes |= {_norm(t) for t in e["tickers"].split(",")}
        if alvo in nomes or (len(digitos) == 14 and digitos == "".join(c for c in e["cnpj"] if c.isdigit())):
            return e
    # correspondência parcial (ex.: 'petroleo brasileiro', 'usiminas s.a.')
    parciais = [e for e in empresas()
                if alvo and (alvo in _norm(e["razao_social"] or "") or _norm(e["nome_curto"]) in alvo)]
    if len(parciais) == 1:
        return parciais[0]
    if len(parciais) > 1:
        raise ErroFerramenta(f"'{empresa}' é ambíguo: {', '.join(p['nome_curto'] for p in parciais)}. Use um nome exato.")
    raise ErroFerramenta(
        f"Empresa '{empresa}' não está na base. Empresas disponíveis: "
        + ", ".join(f"{e['nome_curto']} ({e['ticker']})" for e in empresas())
        + ". Se a pergunta for sobre outra empresa, responda que ela não faz parte da base.")


def validar_ano(ano, anos: list[int] | None = None) -> int:
    anos = anos or anos_disponiveis()
    try:
        a = int(ano)
    except (TypeError, ValueError):
        raise ErroFerramenta(f"Ano inválido: '{ano}'. Use um inteiro entre {anos[0]} e {anos[-1]}.")
    if a not in anos:
        raise ErroFerramenta(f"Ano {a} fora da cobertura. Anos disponíveis: {anos[0]} a {anos[-1]}.")
    return a


def resolver_setor(setor: str | None) -> str | None:
    if setor is None or str(setor).strip() == "":
        return None
    alvo = _norm(setor)
    for s in setores():
        if alvo == _norm(s) or alvo in _norm(s):
            return s
    raise ErroFerramenta(f"Setor '{setor}' inválido. Setores: {', '.join(setores())}.")


# ---------------------------------------------------------------- formatação

def _fmt_reais(v: float) -> str:
    sinal = "-" if v < 0 else ""
    a = abs(v)
    if a >= 1e9:
        return f"{sinal}R$ {a / 1e9:,.2f} bilhões".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sinal}R$ {a / 1e6:,.1f} milhões".replace(",", "X").replace(".", ",").replace("X", ".")


def _unidade(metrica: str) -> str:
    return INDICADORES[metrica][2] if metrica in INDICADORES else "R$"


def _fmt(metrica: str, v: float | None) -> str:
    if v is None:
        return "indisponível"
    u = _unidade(metrica)
    if u == "R$":
        return _fmt_reais(v)
    if u == "%":
        return f"{v:.2f}%".replace(".", ",")
    return f"{v:.2f}x".replace(".", ",")


def _item(metrica: str, v: float | None) -> dict:
    d = {"valor_formatado": _fmt(metrica, v)}
    if v is None:
        d["valor"] = None
    elif _unidade(metrica) == "R$":
        d["valor_r_milhoes"] = round(v / 1e6, 1)
    else:
        d["valor"] = round(v, 4)
        d["unidade"] = _unidade(metrica)
    return d


# ---------------------------------------------------------------- cálculo base

def _conta(cnpj: str, metrica: str, ano: int) -> float | None:
    r = _q("SELECT valor FROM contas WHERE cnpj=? AND metrica=? AND ano=?", (cnpj, metrica, ano))
    return r[0]["valor"] if r else None


def _motivo_sem_sentido(metrica: str, c: dict) -> str | None:
    """Indicadores cujo quociente perde o significado econômico (ex.: PL negativo)."""
    pl = c.get("patrimonio_liquido")
    if metrica in ("roe", "divida_liquida_pl") and pl is not None and pl <= 0:
        return (f"patrimônio líquido negativo ({_fmt_reais(pl)}): {metrica} não tem interpretação econômica "
                "(passivo a descoberto).")
    if metrica == "divida_liquida_ebit" and c.get("ebit") is not None and c["ebit"] <= 0:
        return f"EBIT negativo ou nulo ({_fmt_reais(c['ebit'])}): dívida líquida/EBIT não tem interpretação."
    return None


def motivo_indisponivel(cnpj: str, metrica: str, ano: int) -> str | None:
    if metrica not in INDICADORES:
        return None
    return _motivo_sem_sentido(metrica, {m: _conta(cnpj, m, ano) for m in INDICADORES[metrica][3]})


def _valor(cnpj: str, metrica: str, ano: int) -> float | None:
    """Valor de uma conta ou indicador; None se não for calculável."""
    if metrica in contas_disponiveis():
        return _conta(cnpj, metrica, ano)
    c = {m: _conta(cnpj, m, ano) for m in INDICADORES[metrica][3]}
    if any(v is None for v in c.values()):
        return None

    def div(a, b, pct=False):
        if b == 0:
            return None
        return a / b * (100 if pct else 1)

    divida_bruta = (c.get("emprestimos_cp") or 0) + (c.get("emprestimos_lp") or 0)
    divida_liq = divida_bruta - (c.get("caixa") or 0) - (c.get("aplicacoes_financeiras") or 0)
    if _motivo_sem_sentido(metrica, c):
        return None
    match metrica:
        case "margem_bruta": return div(c["lucro_bruto"], c["receita_liquida"], True)
        case "margem_ebit": return div(c["ebit"], c["receita_liquida"], True)
        case "margem_liquida": return div(c["lucro_liquido"], c["receita_liquida"], True)
        case "roe": return div(c["lucro_liquido"], c["patrimonio_liquido"], True)
        case "roa": return div(c["lucro_liquido"], c["ativo_total"], True)
        case "liquidez_corrente": return div(c["ativo_circulante"], c["passivo_circulante"])
        case "endividamento_geral":
            return div(c["passivo_circulante"] + c["passivo_nao_circulante"], c["ativo_total"], True)
        case "divida_bruta": return divida_bruta
        case "divida_liquida": return divida_liq
        case "divida_liquida_pl": return div(divida_liq, c["patrimonio_liquido"])
        case "divida_liquida_ebit": return div(divida_liq, c["ebit"])
        case "crescimento_receita":
            ant = _conta(cnpj, "receita_liquida", ano - 1)
            return None if ant in (None, 0) else (c["receita_liquida"] / ant - 1) * 100
    return None


# ---------------------------------------------------------------- ferramentas

def listar_empresas(setor: str | None = None) -> dict:
    s = resolver_setor(setor)
    lista = [{"empresa": e["nome_curto"], "razao_social": e["razao_social"], "ticker": e["ticker"],
              "setor": e["setor"], "cnpj": e["cnpj"]}
             for e in empresas() if s is None or e["setor"] == s]
    return {"setor_filtro": s, "total": len(lista), "empresas": lista,
            "anos_cobertos": f"{anos_disponiveis()[0]}-{anos_disponiveis()[-1]}"}


def consultar_conta(empresa: str, metrica: str, ano: int) -> dict:
    e = resolver_empresa(empresa)
    m = resolver_metrica(metrica)
    if m in INDICADORES:
        raise ErroFerramenta(f"'{m}' é um indicador calculado, não uma conta. Use a ferramenta calcular_indicador.")
    a = validar_ano(ano)
    r = _q("SELECT * FROM contas WHERE cnpj=? AND metrica=? AND ano=?", (e["cnpj"], m, a))
    if not r:
        raise ErroFerramenta(f"Sem valor de {m} para {e['nome_curto']} em {a}.")
    r = r[0]
    return {"empresa": e["nome_curto"], "ano": a, "metrica": m,
            "conta_cvm": f"{r['codigo_conta']} - {r['descricao_conta']}", "demonstracao": r["demonstracao"],
            **_item(m, r["valor"]), "fonte": f"DFP consolidada {a}, versão {r['versao']}"}


def calcular_indicador(empresa: str, indicador: str, ano: int) -> dict:
    e = resolver_empresa(empresa)
    m = resolver_metrica(indicador)
    if m not in INDICADORES:
        raise ErroFerramenta(f"'{m}' é uma conta da DFP, não um indicador. Use consultar_conta. "
                             f"Indicadores: {', '.join(INDICADORES)}.")
    a = validar_ano(ano)
    if m == "crescimento_receita" and a == anos_disponiveis()[0]:
        raise ErroFerramenta(f"crescimento_receita precisa do ano anterior; o primeiro ano calculável é {a + 1}.")
    nome, formula, _, comps = INDICADORES[m]
    v = _valor(e["cnpj"], m, a)
    componentes = {c: _fmt(c, _conta(e["cnpj"], c, a)) for c in comps}
    if m == "crescimento_receita":
        componentes[f"receita_liquida_{a - 1}"] = _fmt("receita_liquida", _conta(e["cnpj"], "receita_liquida", a - 1))
    if v is None:
        motivo = motivo_indisponivel(e["cnpj"], m, a)
        if motivo:  # resposta válida: o indicador existe, mas não tem sentido econômico
            return {"empresa": e["nome_curto"], "ano": a, "indicador": m, "descricao": nome, "formula": formula,
                    "valor": None, "valor_formatado": "não aplicável", "observacao": motivo,
                    "componentes": componentes}
        raise ErroFerramenta(f"Não foi possível calcular {m} para {e['nome_curto']} em {a} "
                             f"(denominador zero ou conta ausente). Componentes: {componentes}")
    return {"empresa": e["nome_curto"], "ano": a, "indicador": m, "descricao": nome,
            "formula": formula, **_item(m, v), "componentes": componentes}


def _valores_por_empresa(lista: list[dict], m: str, a: int) -> list[dict]:
    out = []
    for e in lista:
        v = _valor(e["cnpj"], m, a)
        d = {"empresa": e["nome_curto"], "setor": e["setor"], "_v": v, **_item(m, v)}
        if v is None and (mot := motivo_indisponivel(e["cnpj"], m, a)):
            d["valor_formatado"] = "não aplicável"
            d["observacao"] = mot
        out.append(d)
    return out


def _excluidas(vals: list[dict]) -> list[dict]:
    return [{"empresa": v["empresa"], "motivo": v.get("observacao", "valor indisponível")}
            for v in vals if v["_v"] is None]


def comparar_empresas(empresas_: list[str], metrica: str, ano: int) -> dict:
    if not isinstance(empresas_, list) or len(empresas_) < 2:
        raise ErroFerramenta("Informe uma lista com pelo menos 2 empresas, ex.: ['Petrobras', 'Vale'].")
    if len(empresas_) > 14:
        raise ErroFerramenta("No máximo 14 empresas por comparação. Para todas, use ranking_empresas.")
    lista = [resolver_empresa(x) for x in empresas_]
    if len({e["cnpj"] for e in lista}) < len(lista):
        raise ErroFerramenta("A lista tem empresas repetidas; informe empresas diferentes.")
    m = resolver_metrica(metrica)
    a = validar_ano(ano)
    vals = _valores_por_empresa(lista, m, a)
    validos = sorted([v for v in vals if v["_v"] is not None], key=lambda x: x["_v"], reverse=True)
    res = {"ano": a, "metrica": m, "unidade": _unidade(m), "resultado": []}
    for v in vals:
        res["resultado"].append({k: x for k, x in v.items() if k != "_v"})
    if len(validos) >= 2:
        maior, menor = validos[0], validos[-1]
        res["maior"] = maior["empresa"]
        res["menor"] = menor["empresa"]
        dif = maior["_v"] - menor["_v"]
        res["diferenca_maior_menor"] = _fmt(m, dif) if _unidade(m) == "R$" else (
            f"{dif:.2f} p.p.".replace(".", ",", 1) if _unidade(m) == "%" else _fmt(m, dif))
        if menor["_v"] > 0:
            res["razao_maior_sobre_menor"] = round(maior["_v"] / menor["_v"], 2)
    return res


def ranking_empresas(metrica: str, ano: int, ordem: str = "desc", limite: int = 5,
                     setor: str | None = None) -> dict:
    m = resolver_metrica(metrica)
    a = validar_ano(ano)
    o = _norm(ordem or "desc")
    if o not in ("desc", "asc", "decrescente", "crescente", "maior", "menor"):
        raise ErroFerramenta("Parâmetro 'ordem' deve ser 'desc' (maiores primeiro) ou 'asc' (menores primeiro).")
    desc = o in ("desc", "decrescente", "maior")
    try:
        limite = int(limite)
    except (TypeError, ValueError):
        raise ErroFerramenta("Parâmetro 'limite' deve ser inteiro entre 1 e 14.")
    if not 1 <= limite <= 14:
        raise ErroFerramenta("Parâmetro 'limite' deve estar entre 1 e 14.")
    s = resolver_setor(setor)
    lista = [e for e in empresas() if s is None or e["setor"] == s]
    todos = _valores_por_empresa(lista, m, a)
    vals = [v for v in todos if v["_v"] is not None]
    vals.sort(key=lambda x: x["_v"], reverse=desc)
    res = {"ano": a, "metrica": m, "ordem": "maiores primeiro" if desc else "menores primeiro",
           "setor_filtro": s, "total_avaliadas": len(vals),
           "ranking": [{"posicao": i + 1, **{k: x for k, x in v.items() if k != "_v"}}
                       for i, v in enumerate(vals[:limite])]}
    if exc := _excluidas(todos):
        res["excluidas_do_ranking"] = exc
    return res


OPERADORES = {">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "<": lambda a, b: a < b,
              "<=": lambda a, b: a <= b, "==": lambda a, b: math.isclose(a, b, rel_tol=1e-3)}


def filtrar_empresas(metrica: str, ano: int, operador: str, valor: float, setor: str | None = None) -> dict:
    m = resolver_metrica(metrica)
    a = validar_ano(ano)
    op = (operador or "").strip().replace("=>", ">=").replace("=<", "<=")
    op = {"=": "==", "maior": ">", "menor": "<", "maior ou igual": ">=", "menor ou igual": "<="}.get(op, op)
    if op not in OPERADORES:
        raise ErroFerramenta(f"Operador '{operador}' inválido. Use um de: {', '.join(OPERADORES)}.")
    try:
        limiar = float(valor)
    except (TypeError, ValueError):
        raise ErroFerramenta(f"Valor '{valor}' não é numérico.")
    u = _unidade(m)
    limiar_interno = limiar * 1e6 if u == "R$" else limiar
    s = resolver_setor(setor)
    lista = [e for e in empresas() if s is None or e["setor"] == s]
    todos = _valores_por_empresa(lista, m, a)
    vals = [v for v in todos if v["_v"] is not None]
    hits = sorted([v for v in vals if OPERADORES[op](v["_v"], limiar_interno)], key=lambda x: x["_v"], reverse=True)
    criterio = f"{m} {op} " + (_fmt_reais(limiar_interno) if u == "R$" else _fmt(m, limiar))
    res = {"ano": a, "criterio": criterio, "setor_filtro": s, "total": len(hits),
           "empresas": [{k: x for k, x in v.items() if k != "_v"} for v in hits]}
    if u == "R$":
        res["nota_unidade"] = "Para contas em R$, 'valor' é interpretado em R$ milhões (ex.: 10 bilhões = 10000)."
    if exc := _excluidas(todos):
        res["nao_avaliadas"] = exc
    return res


def serie_historica(empresa: str, metrica: str, ano_inicio: int | None = None, ano_fim: int | None = None) -> dict:
    e = resolver_empresa(empresa)
    m = resolver_metrica(metrica)
    anos = anos_disponiveis()
    ai = validar_ano(ano_inicio if ano_inicio is not None else anos[0])
    af = validar_ano(ano_fim if ano_fim is not None else anos[-1])
    if ai >= af:
        raise ErroFerramenta(f"ano_inicio ({ai}) deve ser menor que ano_fim ({af}).")
    serie = []
    for a in range(ai, af + 1):
        v = None if (m == "crescimento_receita" and a == anos[0]) else _valor(e["cnpj"], m, a)
        serie.append((a, v))
    pontos = [{"ano": a, **_item(m, v)} for a, v in serie]
    validos = [(a, v) for a, v in serie if v is not None]
    res = {"empresa": e["nome_curto"], "metrica": m, "periodo": f"{ai}-{af}", "serie": pontos}
    if len(validos) >= 2:
        (a0, v0), (a1, v1) = validos[0], validos[-1]
        mx = max(validos, key=lambda x: x[1])
        mn = min(validos, key=lambda x: x[1])
        res["maior_valor"] = {"ano": mx[0], "valor_formatado": _fmt(m, mx[1])}
        res["menor_valor"] = {"ano": mn[0], "valor_formatado": _fmt(m, mn[1])}
        res["media"] = _fmt(m, sum(v for _, v in validos) / len(validos))
        if _unidade(m) == "%":
            res["variacao_total"] = f"{v1 - v0:+.2f} p.p. ({a0}->{a1})"
        elif v0 != 0:
            res["variacao_total"] = f"{(v1 / v0 - 1) * 100:+.2f}% ({a0}->{a1})"
            if v0 > 0 and v1 > 0:
                res["cagr"] = f"{((v1 / v0) ** (1 / (a1 - a0)) - 1) * 100:.2f}% ao ano"
    return res


STATUS_GOV = ["Sim", "Parcialmente", "Não", "Não se Aplica", "Não informado"]


MAX_ITENS_GOV = 15


def _resumir(txt: str | None, n: int) -> str:
    txt = " ".join((txt or "").split())
    return txt if len(txt) <= n else txt[:n].rsplit(" ", 1)[0] + "..."


def _resolver_status(status: str | None) -> str | None:
    if status is None or str(status).strip() == "":
        return None
    alvo = _norm(status)
    for s in STATUS_GOV:
        if alvo == _norm(s):
            return s
    raise ErroFerramenta(f"Status '{status}' inválido. Use um de: {', '.join(STATUS_GOV)}.")


def consultar_governanca(empresa: str, ano: int, status: str | None = None,
                         capitulo: str | None = None, id_item: str | None = None) -> dict:
    e = resolver_empresa(empresa)
    a = validar_ano(ano, anos_governanca())
    rows = [dict(r) for r in _q("SELECT * FROM governanca WHERE cnpj=? AND ano_exercicio=? ORDER BY id_item",
                                (e["cnpj"], a))]
    if not rows:
        raise ErroFerramenta(f"Sem informe de governança de {e['nome_curto']} para o exercício {a}.")
    base = {"empresa": e["nome_curto"], "exercicio": a,
            "fonte": f"Informe do Código Brasileiro de Governança (entregue em {rows[0]['data_entrega']})"}
    if id_item:
        it = [r for r in rows if r["id_item"] == str(id_item).strip()]
        if not it:
            raise ErroFerramenta(f"Item '{id_item}' não existe. Itens vão de {rows[0]['id_item']} a "
                                 f"{rows[-1]['id_item']} (ex.: '1.1.1', '2.3.1'). Leia o recurso cvm://governanca/praticas.")
        r = it[0]
        return {**base, "id_item": r["id_item"], "capitulo": r["capitulo"], "principio": r["principio"],
                "pratica_recomendada": r["pratica_recomendada"], "pratica_adotada": r["pratica_adotada"],
                "explicacao": r["explicacao"] or "(sem explicação)"}
    st = _resolver_status(status)
    if capitulo:
        caps = sorted({r["capitulo"] for r in rows})
        alvo = _norm(capitulo)
        escolhido = next((c for c in caps if alvo in _norm(c)), None)
        if not escolhido:
            raise ErroFerramenta(f"Capítulo '{capitulo}' inválido. Capítulos: {', '.join(caps)}.")
        rows = [r for r in rows if r["capitulo"] == escolhido]
        base["capitulo_filtro"] = escolhido
    contagem = {s: sum(r["pratica_adotada"] == s for r in rows) for s in STATUS_GOV}
    aplicaveis = len(rows) - contagem["Não se Aplica"] - contagem["Não informado"]
    base["contagem"] = {k: v for k, v in contagem.items() if v}
    base["total_praticas"] = len(rows)
    base["percentual_adocao_plena"] = round(contagem["Sim"] / aplicaveis * 100, 1) if aplicaveis else None
    if contagem["Não informado"] == len(rows):
        base["aviso"] = "A empresa entregou o informe deste exercício sem respostas preenchidas na base da CVM."
    filtro = [st] if st else ["Não", "Parcialmente"]
    sel = [r for r in rows if r["pratica_adotada"] in filtro]
    base["itens_listados"] = f"status = {', '.join(filtro)}" + ("" if st else " (padrão: só não adotadas/parciais)")
    # na lista, os textos vão resumidos para caber no contexto de um modelo local (num_ctx 8192);
    # o texto completo de uma prática sai com id_item
    base["itens"] = [{"id_item": r["id_item"], "principio": r["principio"], "status": r["pratica_adotada"],
                      "pratica_recomendada": _resumir(r["pratica_recomendada"], 150),
                      "explicacao": _resumir(r["explicacao"], 200)}
                     for r in sel[:MAX_ITENS_GOV]]
    if sel:
        base["texto_completo"] = "Textos resumidos. Para a prática e a justificativa completas, chame de novo com id_item."
    if len(sel) > MAX_ITENS_GOV:
        base["truncado"] = f"{len(sel)} itens; mostrando {MAX_ITENS_GOV}. Filtre por capitulo ou status, ou use id_item."
    return base


def ranking_governanca(ano: int, setor: str | None = None, ordem: str = "desc") -> dict:
    a = validar_ano(ano, anos_governanca())
    s = resolver_setor(setor)
    desc = _norm(ordem or "desc") in ("desc", "decrescente", "maior")
    out = []
    for e in empresas():
        if s and e["setor"] != s:
            continue
        rows = _q("SELECT pratica_adotada, COUNT(*) n FROM governanca WHERE cnpj=? AND ano_exercicio=? GROUP BY 1",
                  (e["cnpj"], a))
        c = {r["pratica_adotada"]: r["n"] for r in rows}
        aplic = sum(c.values()) - c.get("Não se Aplica", 0) - c.get("Não informado", 0)
        item = {"empresa": e["nome_curto"], "setor": e["setor"], "sim": c.get("Sim", 0),
                "parcialmente": c.get("Parcialmente", 0), "nao": c.get("Não", 0),
                "nao_se_aplica": c.get("Não se Aplica", 0)}
        if aplic:
            item["percentual_adocao_plena"] = round(c.get("Sim", 0) / aplic * 100, 1)
        else:
            item["percentual_adocao_plena"] = None
            item["aviso"] = "informe sem respostas preenchidas"
        out.append(item)
    com = sorted([x for x in out if x["percentual_adocao_plena"] is not None],
                 key=lambda x: (x["percentual_adocao_plena"], x["sim"]), reverse=desc)
    sem = [x for x in out if x["percentual_adocao_plena"] is None]
    return {"exercicio": a, "setor_filtro": s,
            "criterio": "percentual_adocao_plena = Sim / (total - Não se Aplica) x 100",
            "ranking": [{"posicao": i + 1, **x} for i, x in enumerate(com)], "sem_dados": sem}


# ---------------------------------------------------------------- conteúdo dos recursos

def texto_dicionario() -> str:
    linhas = ["# Dicionário da base CVM (DFP + Código de Governança)", "",
              f"Anos de exercício: {anos_disponiveis()[0]} a {anos_disponiveis()[-1]}. "
              "Valores monetários em R$ (demonstrações consolidadas); as ferramentas exibem em R$ milhões/bilhões.",
              "", "## Empresas"]
    linhas += [f"- {e['nome_curto']} ({e['tickers']}) — {e['setor']} — {e['razao_social']}" for e in empresas()]
    linhas += ["", "## Contas (consultar_conta)"]
    linhas += [f"- {m}: {d['codigo_conta']} {d['descricao']} [{d['demonstracao']}]" for m, d in contas_disponiveis().items()]
    linhas += ["", "## Indicadores (calcular_indicador)"]
    linhas += [f"- {k}: {v[0]} = {v[1]} [{v[2]}]" for k, v in INDICADORES.items()]
    linhas += ["", "## Governança (consultar_governanca, ranking_governanca)",
               f"Exercícios: {anos_governanca()[0]} a {anos_governanca()[-1]}. 54 práticas do Código Brasileiro de "
               "Governança Corporativa em 5 capítulos. Respostas: " + ", ".join(STATUS_GOV) + ".",
               "", "## Fora da base", *[f"- {k}: {v}" for k, v in NAO_DISPONIVEIS.items()]]
    return "\n".join(linhas)


def catalogo_praticas() -> list[dict]:
    a = anos_governanca()[-2]
    return [dict(r) for r in _q(
        "SELECT DISTINCT id_item, capitulo, principio, pratica_recomendada FROM governanca "
        "WHERE ano_exercicio=? AND cnpj=(SELECT cnpj FROM empresas WHERE nome_curto='Petrobras') ORDER BY id_item", (a,))]
