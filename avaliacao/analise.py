"""A análise: junta execuções e vereditos e gera tabela comparativa, gráfico acerto × custo, erros por pergunta
e concordância do juiz (com a checagem automática e com a verificação manual).

    python avaliacao/analise.py

Gera em resultados/:
    resultados.csv              uma linha por execução, com todas as métricas (o "arquivo de resultados")
    tabela_comparativa.csv/.md  acerto, trajetória, latência (média, mediana, p95), tokens, chamadas, CPU/RAM/GPU
    acerto_por_categoria.csv
    erros_por_pergunta.md       quem errou o quê e por quê (justificativa do juiz)
    concordancia.md             juiz × checagem automática e juiz × verificação manual
    grafico_acerto_custo.png
    verificacao_manual.csv      criado na 1ª vez: preencha a coluna `manual` com 1 (correta) ou 0 e rode de novo
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
RES = RAIZ / "resultados"
ORDEM = ["agente_unico", "gerador_verificador", "supervisor"]
ROTULO = {"agente_unico": "Agente único", "gerador_verificador": "Gerador + verificador", "supervisor": "Supervisor + especialistas"}


def _ler(arquivo: Path) -> pd.DataFrame:
    linhas = [json.loads(x) for x in arquivo.read_text(encoding="utf-8").splitlines() if x.strip()] if arquivo.exists() else []
    df = pd.DataFrame(linhas)
    return df.drop_duplicates(["sistema", "id"], keep="last") if len(df) else df   # execução refeita substitui a anterior


def md(df: pd.DataFrame) -> str:
    """DataFrame → tabela Markdown (sem depender do tabulate)."""
    cols = [str(c) for c in df.columns]
    linhas = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        linhas.append("| " + " | ".join(str(v).replace("|", "\\|").replace("\n", " ") for v in r.values) + " |")
    return "\n".join(linhas)


def carregar() -> pd.DataFrame:
    ex = _ler(RES / "execucoes.jsonl")
    if ex.empty:
        sys.exit("sem resultados/execucoes.jsonl: rode avaliacao/executar.py primeiro")
    ve = _ler(RES / "vereditos.jsonl")
    if len(ve):
        ve = ve.rename(columns={"correta": "juiz_correta", "justificativa": "juiz_justificativa", "consultas": "juiz_consultas"})
        ex = ex.merge(ve[["sistema", "id", "juiz_correta", "juiz_justificativa", "juiz_consultas", "modelo_juiz"]],
                      on=["sistema", "id"], how="left")
    else:
        ex["juiz_correta"], ex["juiz_justificativa"], ex["juiz_consultas"], ex["modelo_juiz"] = None, "", None, None
    ex["ferramentas"] = ex["ferramentas"].apply(lambda v: ",".join(v) if isinstance(v, list) else v)
    ex["juiz_consultas"] = ex["juiz_consultas"].apply(lambda v: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else "")
    ex["sistema"] = pd.Categorical(ex["sistema"], ORDEM, ordered=True)
    return ex.sort_values(["sistema", "id"]).drop(columns=["trace"], errors="ignore")


def manual(df: pd.DataFrame) -> pd.DataFrame | None:
    """Cria o modelo da verificação manual na 1ª vez; depois lê a coluna `manual` preenchida pelo grupo."""
    arq = RES / "verificacao_manual.csv"
    if not arq.exists():
        df[["sistema", "id", "categoria", "pergunta", "resposta", "juiz_correta", "juiz_justificativa"]].assign(
            manual="", observacao="").to_csv(arq, index=False, encoding="utf-8-sig")
        print(f"Criei {arq.name}: preencha a coluna 'manual' (1 = correta, 0 = errada) e rode de novo")
        return None
    m = pd.read_csv(arq, encoding="utf-8-sig")
    m = m[pd.to_numeric(m["manual"], errors="coerce").notna()]
    return m.astype({"manual": int}) if len(m) else None


def p95(s):
    return s.quantile(0.95)


def main() -> None:
    df = carregar()
    df.to_csv(RES / "resultados.csv", index=False, encoding="utf-8-sig")
    tem_juiz = df["juiz_correta"].notna().any()
    df["acerto"] = df["juiz_correta"].astype(float) if tem_juiz else float("nan")

    g = df.groupby("sistema", observed=True)
    tab = pd.DataFrame({
        "execucoes": g.size(),
        "acerto_juiz_%": (g["acerto"].mean() * 100).round(1),
        "acerto_checagem_%": (g["checagem_ok"].mean() * 100).round(1),
        "trajetoria_%": (g["trajetoria_ok"].mean() * 100).round(1),
        "latencia_media_s": g["latencia_s"].mean().round(1),
        "latencia_mediana_s": g["latencia_s"].median().round(1),
        "latencia_p95_s": g["latencia_s"].agg(p95).round(1),
        "tokens_entrada_total": g["tokens_entrada"].sum(),
        "tokens_saida_total": g["tokens_saida"].sum(),
        "tokens_por_pergunta": g["tokens_total"].mean().round(0),
        "chamadas_modelo_media": g["chamadas_modelo"].mean().round(1),
        "chamadas_ferramentas_media": g["chamadas_ferramentas"].mean().round(1),
        "erros_ferramenta_total": g["erros_ferramenta"].sum(),
        "cpu_media_%": g["cpu_media_pct"].mean().round(1),
        "ram_max_gb": g["ram_max_gb"].max(),
        "gpu_media_%": g["gpu_media_pct"].mean().round(1),
        "gpu_mem_max_mb": g["gpu_mem_max_mb"].max(),
        "falhas_execucao": g["erro"].apply(lambda s: s.notna().sum()),
    })
    tab.index = [ROTULO[s] for s in tab.index]
    tab.index.name = "sistema"
    tab.to_csv(RES / "tabela_comparativa.csv", encoding="utf-8-sig")
    (RES / "tabela_comparativa.md").write_text(md(tab.reset_index()) + "\n", encoding="utf-8")
    print(tab.T.to_string())

    alvo = "acerto" if tem_juiz else "checagem_ok"
    cat = df.pivot_table(index="categoria", columns="sistema", values=alvo, aggfunc="mean", observed=True) * 100
    cat.round(1).to_csv(RES / "acerto_por_categoria.csv", encoding="utf-8-sig")

    # erros por pergunta
    marca = lambda v: "certa" if v == 1 else "errada" if v == 0 else "–"
    piv = df.pivot_table(index=["id", "categoria"], columns="sistema", values=alvo, aggfunc="first", observed=True)
    linhas = ["# Erros por pergunta", "", f"Critério: {'veredito do juiz' if tem_juiz else 'checagem automática (sem juiz ainda)'}.", "",
              "| # | categoria | " + " | ".join(ROTULO[s] for s in piv.columns) + " |", "|---|---|" + "---|" * len(piv.columns)]
    for (i, c), r in piv.iterrows():
        linhas.append(f"| {i} | {c} | " + " | ".join(marca(v) for v in r.values) + " |")
    linhas += ["", "## Execuções erradas", ""]
    errados = df[df[alvo].astype(float) == 0]
    for _, r in errados.iterrows():
        linhas += [f"**{ROTULO[r.sistema]} · pergunta {r.id} ({r.categoria})**: {r.pergunta}",
                   f"- ferramentas: `{r.ferramentas or 'nenhuma'}` · trajetória {'ok' if r.trajetoria_ok else 'errada'}",
                   f"- resposta: {str(r.resposta).replace(chr(10), ' ')[:400]}",
                   f"- juiz: {r.juiz_justificativa}" if tem_juiz else f"- checagem: {r.checagem_falhas}", ""]
    (RES / "erros_por_pergunta.md").write_text("\n".join(linhas) + "\n", encoding="utf-8")

    # concordância
    conc = ["# Concordância do juiz", ""]
    if tem_juiz:
        j = df[df["juiz_correta"].notna()]
        acordo = (j["juiz_correta"].astype(bool) == j["checagem_ok"].astype(bool)).mean() * 100
        conc += [f"- Juiz × checagem automática: **{acordo:.1f}%** de acordo em {len(j)} execuções.", ""]
        dis = j[j["juiz_correta"].astype(bool) != j["checagem_ok"].astype(bool)]
        conc += [f"  - {ROTULO[r.sistema]} · {r.id}: juiz {marca(r.juiz_correta)} · checagem {marca(r.checagem_ok)} "
                 f"({r.checagem_falhas or 'sem falhas'}) · {r.juiz_justificativa}" for _, r in dis.iterrows()]
        m = manual(df)
        if m is not None:
            mm = m.merge(df[["sistema", "id", "juiz_correta"]].astype({"sistema": str}), on=["sistema", "id"], suffixes=("_csv", ""))
            acordo_m = (mm["juiz_correta"].astype(bool) == mm["manual"].astype(bool)).mean() * 100
            conc += ["", f"- Juiz × verificação manual: **{acordo_m:.1f}%** de acordo em {len(mm)} execuções verificadas."]
            conc += [f"  - {ROTULO[r.sistema]} · {r.id}: juiz {marca(r.juiz_correta)} · manual {marca(r.manual)} · {r.get('observacao', '')}"
                     for _, r in mm[mm["juiz_correta"].astype(bool) != mm["manual"].astype(bool)].iterrows()]
    else:
        conc.append("Sem vereditos ainda: rode avaliacao/juiz.py.")
    (RES / "concordancia.md").write_text("\n".join(conc) + "\n", encoding="utf-8")

    # gráfico acerto × custo
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rot_acerto = "acerto_juiz_%" if tem_juiz else "acerto_checagem_%"
    fig, eixos = plt.subplots(1, 2, figsize=(11, 4.2))
    for ax, (col, nome) in zip(eixos, [("tokens_por_pergunta", "tokens por pergunta (média)"),
                                       ("latencia_media_s", "latência média (s)")]):
        for k, (s, r) in enumerate(tab.iterrows()):
            ax.scatter(r[col], r[rot_acerto], s=120)
            ax.annotate(s, (r[col], r[rot_acerto]), textcoords="offset points",
                        xytext=(8, [8, -14, 22][k % 3]), fontsize=9)       # rótulos não se sobrepõem
        ax.set_xlabel(nome)
        ax.set_ylabel(f"{'acerto (juiz)' if tem_juiz else 'acerto (checagem)'} %")
        ax.set_ylim(0, 105)
        ax.grid(alpha=0.3)
    fig.suptitle("Acerto × custo, 20 perguntas por sistema")
    fig.tight_layout()
    fig.savefig(RES / "grafico_acerto_custo.png", dpi=150)
    print(f"\nAnálise gravada em {RES}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
