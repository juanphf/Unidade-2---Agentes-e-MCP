"""O avaliador: roda as 20 perguntas em cada um dos 3 sistemas (60 execuções) e grava uma linha por execução.

Saída: resultados/execucoes.jsonl (com o trace, para o juiz e a verificação manual) e resultados/ambiente.json
(hardware, modelo, quantização e versões). O arquivo é retomável: se o Colab cair, rodar de novo continua
de onde parou (pula o que já está gravado).

    python avaliacao/executar.py                     # tudo
    python avaliacao/executar.py --sistemas agente_unico --perguntas 1 2 3

No notebook:  from avaliacao.executar import executar;  await executar()
"""
from __future__ import annotations

import argparse
import asyncio
import json
import platform
import re
import subprocess
import sys
from datetime import datetime
from importlib import metadata
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import psutil  # noqa: E402

from agentes import MODEL, carregar_ferramentas, montar_sistemas  # noqa: E402
from agentes.comum import modelo  # noqa: E402

PERGUNTAS = RAIZ / "avaliacao" / "perguntas.json"
SAIDA = RAIZ / "resultados"
EXECUCOES = SAIDA / "execucoes.jsonl"


def carregar_perguntas() -> list[dict]:
    return json.loads(PERGUNTAS.read_text(encoding="utf-8"))


def trajetoria_ok(p: dict, ferramentas: list[str]) -> bool:
    """A métrica de trajetória: a ferramenta esperada (ou uma das alternativas) foi chamada?"""
    return any(re.fullmatch(p["ferramenta_esperada"], f) for f in ferramentas)


def checagem(p: dict, resposta: str) -> list[str]:
    """Checagem automática da resposta (aula 12, Parte 4): o que devia estar e o que não podia estar."""
    r = resposta.lower()
    falhas = [f"faltou {d}" for d in p["deve"] if not re.search(d, r)]
    falhas += [f"não devia ter {x}" for x in p.get("proibido", []) if re.search(x, r)]
    return falhas


def ambiente() -> dict:
    """Hardware, modelo, quantização e versões das bibliotecas, para o relatório."""
    info = {"data": datetime.now().isoformat(timespec="seconds"), "python": platform.python_version(),
            "sistema": platform.platform(), "cpu": platform.processor() or platform.machine(),
            "nucleos_cpu": psutil.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
            "modelo": MODEL, "bibliotecas": {}}
    for lib in ["langgraph", "langchain-core", "langchain-ollama", "langchain-mcp-adapters", "mcp", "psutil"]:
        try:
            info["bibliotecas"][lib] = metadata.version(lib)
        except metadata.PackageNotFoundError:
            pass
    try:
        info["gpu"] = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                                     capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        info["gpu"] = None
    try:
        import requests
        base = "http://localhost:11434"
        info["ollama"] = requests.get(f"{base}/api/version", timeout=5).json().get("version")
        det = requests.post(f"{base}/api/show", json={"model": MODEL}, timeout=10).json().get("details", {})
        info["quantizacao"], info["parametros"] = det.get("quantization_level"), det.get("parameter_size")
    except Exception:
        pass
    return info


def ja_feitas() -> set[tuple[str, int]]:
    if not EXECUCOES.exists():
        return set()
    feitas = set()
    for linha in EXECUCOES.read_text(encoding="utf-8").splitlines():
        if linha.strip():
            d = json.loads(linha)
            if not d.get("erro"):                          # execução que falhou (ex.: Ollama caiu) é refeita
                feitas.add((d["sistema"], d["id"]))
    return feitas


async def executar(sistemas: list[str] | None = None, ids: list[int] | None = None, ver: bool = True) -> Path:
    SAIDA.mkdir(exist_ok=True)
    (SAIDA / "ambiente.json").write_text(json.dumps(ambiente(), ensure_ascii=False, indent=2), encoding="utf-8")
    perguntas = [p for p in carregar_perguntas() if not ids or p["id"] in ids]
    todos = await montar_sistemas(await carregar_ferramentas())
    feitas = ja_feitas()
    print(f"⏳ aquecendo o modelo (a 1ª chamada carrega o {MODEL} na GPU e não entra na medição)...")
    await modelo(max_tokens=5).ainvoke("ok")
    for nome, sistema in todos.items():
        if sistemas and nome not in sistemas:
            continue
        print(f"── {nome} " + "─" * 50)
        for p in perguntas:
            if (nome, p["id"]) in feitas:
                print(f"  {p['id']:>2}. já executada, pulando")
                continue
            r = await sistema.answer(p["pergunta"])
            falhas = checagem(p, r["resposta"])
            linha = {"id": p["id"], "categoria": p["categoria"], "tipo": p["tipo"],
                     "ferramenta_esperada": p["ferramenta_esperada"],
                     "trajetoria_ok": trajetoria_ok(p, r["ferramentas"]),
                     "checagem_ok": not falhas, "checagem_falhas": "; ".join(falhas), **r}
            with EXECUCOES.open("a", encoding="utf-8") as f:
                f.write(json.dumps(linha, ensure_ascii=False) + "\n")
            if ver:
                print(f"  {p['id']:>2}. traj {'✅' if linha['trajetoria_ok'] else '❌'} auto {'✅' if not falhas else '❌'} "
                      f"{r['chamadas_modelo']:>2} LLM {r['chamadas_ferramentas']:>2} tools {r['tokens_total']:>6} tok "
                      f"{r['latencia_s']:>6} s  {(r['erro'] or '; '.join(falhas))[:70]}")
    return EXECUCOES


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--sistemas", nargs="*")
    ap.add_argument("--perguntas", nargs="*", type=int)
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(executar(a.sistemas, a.perguntas))
