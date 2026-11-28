"""Constrói o banco SQLite a partir dos zips da CVM (DFP e CGVN).

Uso:
    python etl/build_db.py --raw data/raw --out data/processed/cvm.db

Tratamentos aplicados (armadilhas dos dados abertos da CVM):
  * ORDEM_EXERC: cada DFP traz o exercício atual (ÚLTIMO) e o anterior (PENÚLTIMO);
    só o ÚLTIMO é mantido para não duplicar anos.
  * VERSAO: reapresentações geram várias versões; fica a de maior número.
  * ESCALA_MOEDA: valores em MIL são multiplicados por 1000 (tudo em R$).
  * CGVN: o arquivo do ano N traz o informe do exercício N-1; o ano gravado é o
    do exercício (Data_Fim_Exercicio_Social), não o do arquivo.
"""
from __future__ import annotations

import argparse
import io
import sqlite3
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import ANOS, ANOS_ARQUIVO_CGVN, ARQUIVOS_DFP, CONTAS, EMPRESAS  # noqa: E402

ENC = "latin1"
SEP = ";"
CNPJS = {e[0] for e in EMPRESAS}


def _read(zf: zipfile.ZipFile, name: str) -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(zf.read(name)), sep=SEP, encoding=ENC, dtype=str)


def carregar_dfp(raw: Path) -> pd.DataFrame:
    codigos = {(dem, cod): met for met, (dem, cod, _) in CONTAS.items()}
    linhas = []
    for ano in ANOS:
        zpath = raw / "dfp" / f"dfp_cia_aberta_{ano}.zip"
        with zipfile.ZipFile(zpath) as zf:
            nomes = set(zf.namelist())
            for dem, sufixos in ARQUIVOS_DFP.items():
                for suf in sufixos:
                    nome = f"dfp_cia_aberta_{suf}_{ano}.csv"
                    if nome not in nomes:
                        continue
                    df = _read(zf, nome)
                    df = df[df.CNPJ_CIA.isin(CNPJS) & (df.ORDEM_EXERC.str.upper() == "ÚLTIMO")]
                    df = df[[(dem, c) in codigos for c in df.CD_CONTA]]
                    if df.empty:
                        continue
                    df = df.assign(demonstracao=dem, arquivo=suf)
                    linhas.append(df)
    df = pd.concat(linhas, ignore_index=True)
    df["VERSAO"] = df.VERSAO.astype(int)
    df["ano"] = pd.to_datetime(df.DT_REFER).dt.year
    # maior versão por empresa/ano/demonstração
    vmax = df.groupby(["CNPJ_CIA", "ano", "demonstracao"]).VERSAO.transform("max")
    df = df[df.VERSAO == vmax]
    escala = df.ESCALA_MOEDA.str.upper().map({"MIL": 1000.0, "UNIDADE": 1.0})
    if escala.isna().any():
        raise ValueError(f"ESCALA_MOEDA inesperada: {df.ESCALA_MOEDA[escala.isna()].unique()}")
    if (df.MOEDA.str.upper() != "REAL").any():
        raise ValueError("Moeda diferente de REAL encontrada")
    df["valor"] = df.VL_CONTA.astype(float) * escala
    df["metrica"] = [codigos[(d, c)] for d, c in zip(df.demonstracao, df.CD_CONTA)]
    df = df.drop_duplicates(["CNPJ_CIA", "ano", "metrica"], keep="first")
    return df.rename(columns={"CNPJ_CIA": "cnpj", "CD_CONTA": "codigo_conta",
                              "DS_CONTA": "descricao_conta", "VERSAO": "versao",
                              "DT_REFER": "dt_refer"})[
        ["cnpj", "ano", "metrica", "demonstracao", "codigo_conta", "descricao_conta",
         "valor", "versao", "dt_refer"]]


def carregar_cgvn(raw: Path) -> pd.DataFrame:
    partes = []
    for ano_arq in ANOS_ARQUIVO_CGVN:
        zpath = raw / "cgvn" / f"cgvn_cia_aberta_{ano_arq}.zip"
        with zipfile.ZipFile(zpath) as zf:
            cab = _read(zf, f"cgvn_cia_aberta_{ano_arq}.csv")
            pra = _read(zf, f"cgvn_cia_aberta_praticas_{ano_arq}.csv")
        cab = cab[cab.CNPJ_Companhia.isin(CNPJS)].copy()
        cab["Versao"] = cab.Versao.astype(int)
        cab["ano_exercicio"] = pd.to_datetime(cab.Data_Fim_Exercicio_Social).dt.year
        # documento mais recente por empresa/exercício
        cab = cab.sort_values(["Versao", "Data_Entrega"]).drop_duplicates(
            ["CNPJ_Companhia", "ano_exercicio"], keep="last")
        cab = cab[["ID_Documento", "ano_exercicio", "Data_Entrega", "Link_Download"]]
        p = pra.merge(cab, on="ID_Documento", how="inner")
        p["ano_arquivo"] = ano_arq
        partes.append(p)
    g = pd.concat(partes, ignore_index=True)
    g = g[g.ano_exercicio.isin(ANOS)]
    g = g.drop_duplicates(["CNPJ_Companhia", "ano_exercicio", "ID_Item"], keep="last")
    g["Explicacao"] = g.Explicacao.fillna("").str.strip()
    # alguns informes chegam sem resposta na fonte (ex.: WEG, exercício 2025, antes de sair da base)
    g["Pratica_Adotada"] = g.Pratica_Adotada.fillna("Não informado").str.strip()
    return g.rename(columns={
        "CNPJ_Companhia": "cnpj", "ID_Documento": "id_documento", "Versao": "versao",
        "ID_Item": "id_item", "Capitulo": "capitulo", "Principio": "principio",
        "Pratica_Recomendada": "pratica_recomendada", "Pratica_Adotada": "pratica_adotada",
        "Explicacao": "explicacao", "Data_Entrega": "data_entrega",
        "Link_Download": "link_documento"})[
        ["cnpj", "ano_exercicio", "ano_arquivo", "id_documento", "versao", "data_entrega",
         "id_item", "capitulo", "principio", "pratica_recomendada", "pratica_adotada",
         "explicacao", "link_documento"]]


def construir(raw: Path, out: Path) -> None:
    contas = carregar_dfp(raw)
    gov = carregar_cgvn(raw)
    cd_cvm = {}
    with zipfile.ZipFile(raw / "dfp" / f"dfp_cia_aberta_{ANOS[-1]}.zip") as zf:
        cad = _read(zf, f"dfp_cia_aberta_{ANOS[-1]}.csv")
    for _, r in cad.iterrows():
        cd_cvm[r.CNPJ_CIA] = (r.CD_CVM, r.DENOM_CIA)
    empresas = pd.DataFrame([
        {"cnpj": c, "nome_curto": n, "razao_social": cd_cvm.get(c, (None, None))[1],
         "cd_cvm": cd_cvm.get(c, (None, None))[0], "ticker": t[0], "tickers": ",".join(t),
         "setor": s}
        for c, n, t, s in EMPRESAS])
    dicionario = pd.DataFrame([
        {"metrica": m, "demonstracao": d, "codigo_conta": c, "descricao": desc}
        for m, (d, c, desc) in CONTAS.items()])

    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    with sqlite3.connect(out) as con:
        empresas.to_sql("empresas", con, index=False)
        contas.to_sql("contas", con, index=False)
        gov.to_sql("governanca", con, index=False)
        dicionario.to_sql("dicionario_contas", con, index=False)
        pd.DataFrame([
            {"chave": "fonte", "valor": "Portal Dados Abertos CVM: DFP e CGVN (cia_aberta)"},
            {"chave": "anos", "valor": f"{ANOS[0]}-{ANOS[-1]}"},
            {"chave": "unidade_valores", "valor": "R$ (reais), demonstrações consolidadas"},
            {"chave": "gerado_em", "valor": datetime.now(timezone.utc).isoformat()},
        ]).to_sql("metadados", con, index=False)
        con.execute("CREATE UNIQUE INDEX ix_contas ON contas(cnpj, ano, metrica)")
        con.execute("CREATE INDEX ix_gov ON governanca(cnpj, ano_exercicio)")

    # cópias em CSV para conferência manual e para o juiz
    contas.merge(empresas[["cnpj", "nome_curto"]], on="cnpj").to_csv(
        out.parent / "contas.csv", index=False, encoding="utf-8")
    gov.merge(empresas[["cnpj", "nome_curto"]], on="cnpj").to_csv(
        out.parent / "governanca.csv", index=False, encoding="utf-8")

    print(f"Banco gerado em {out}")
    print(f"  contas: {len(contas)} linhas | governanca: {len(gov)} linhas")
    cob = contas.pivot_table(index="cnpj", columns="ano", values="metrica", aggfunc="count")
    cob.index = cob.index.map(dict(zip(empresas.cnpj, empresas.nome_curto)))
    print("  métricas por empresa/ano (esperado %d):" % len(CONTAS))
    print(cob.fillna(0).astype(int).to_string())
    gcob = gov.pivot_table(index="cnpj", columns="ano_exercicio", values="id_item", aggfunc="count")
    gcob.index = gcob.index.map(dict(zip(empresas.cnpj, empresas.nome_curto)))
    print("  práticas de governança por empresa/exercício:")
    print(gcob.fillna(0).astype(int).to_string())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, default=Path("data/raw"))
    ap.add_argument("--out", type=Path, default=Path("data/processed/cvm.db"))
    a = ap.parse_args()
    construir(a.raw, a.out)
