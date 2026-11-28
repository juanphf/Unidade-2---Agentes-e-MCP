"""Baixa os zips de DFP e CGVN do Portal de Dados Abertos da CVM para data/raw/.

Uso: python etl/download.py
"""
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import ANOS, ANOS_ARQUIVO_CGVN  # noqa: E402

BASE = "https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC"
RAW = Path(__file__).resolve().parents[1] / "data" / "raw"

ARQUIVOS = (
    [(f"{BASE}/DFP/DADOS/dfp_cia_aberta_{a}.zip", RAW / "dfp") for a in ANOS]
    + [(f"{BASE}/DFP/META/meta_dfp_cia_aberta_txt.zip", RAW / "dfp")]
    + [(f"{BASE}/CGVN/DADOS/cgvn_cia_aberta_{a}.zip", RAW / "cgvn") for a in ANOS_ARQUIVO_CGVN]
    + [(f"{BASE}/CGVN/META/meta_cgvn_cia_aberta.zip", RAW / "cgvn")]
)

if __name__ == "__main__":
    for url, pasta in ARQUIVOS:
        pasta.mkdir(parents=True, exist_ok=True)
        destino = pasta / url.rsplit("/", 1)[1]
        if destino.exists():
            print(f"já existe: {destino.name}")
            continue
        print(f"baixando {url}")
        urllib.request.urlretrieve(url, destino)
    print("ok")
