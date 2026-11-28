"""Gera notebooks/T2_colab.ipynb (o notebook do Colab) a partir das células abaixo.

    python notebooks/gerar_notebook.py
"""
import json
from pathlib import Path

cells = []


def md(s):
    cells.append({"cell_type": "markdown", "metadata": {}, "source": s.strip("\n").splitlines(True)})


def code(s):
    cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
                  "source": s.strip("\n").splitlines(True)})


md("""
# Trabalho 2 · Agentes, MCP e sistemas multiagente · dados da CVM

**DCA0305 · UFRN · 2026.2**

Três sistemas no LangGraph, todos com o `qwen3:8b` no Ollama e o mesmo servidor MCP `cvm-dados`:

| Sistema | Padrão da aula 12 | Por que neste problema |
|---|---|---|
| **Agente único** | o grafo modelo ⇄ ferramentas (Parte 1) | linha de base, com as 9 ferramentas |
| **Gerador + verificador** | Parte 2 | a resposta é um número com unidade e ano; o verificador confere contra os resultados das ferramentas e só aceita objeção com evidência |
| **Supervisor + especialistas** | Parte 3 | duas fontes com vocabulário próprio: DFP (financeiro, 7 ferramentas) e CGVN (governança, 3 ferramentas) |

**Como rodar.** Ambiente de execução → Alterar o tipo → **T4 GPU**. Troque a `REPO_URL` na primeira célula e rode de cima a baixo.
As 60 execuções levam por volta de 1 hora. O arquivo de resultados é retomável: se o Colab cair, rode a célula de novo.
""")

code(r'''
# @title 🧰 Preparação: baixa o repositório, instala as bibliotecas, o Ollama e o modelo (só o que faltar)
import os, shutil, subprocess, sys, time, requests

REPO_URL = "https://github.com/SEU_USUARIO/t2-agentes-cvm.git"   # ← troque pela URL do repositório do grupo
IN_COLAB = "google.colab" in sys.modules
PASTA = "/content/t2-agentes-cvm" if IN_COLAB else os.path.abspath("..")
OLLAMA_URL = "http://localhost:11434"
MODEL = "qwen3:8b"
sh = get_ipython().system
os.environ["PATH"] = os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]
NOTEBOOK_LIBS = ("langgraph==1.2.20 langchain-ollama==1.1.0 langchain-mcp-adapters==0.3.2 "
                 "langchain-google-genai==4.5.3 langchain-anthropic==1.7.13 psutil")
RESTART = ("o pip atualizou bibliotecas que esta sessão já tinha carregado. Reinicie a sessão "
           "(Ambiente de execução → Reiniciar sessão) e rode esta célula de novo.")

# 1 · O repositório (código, banco processado e perguntas) está aqui?
if IN_COLAB and not os.path.exists(os.path.join(PASTA, "mcp_server")):
    url = REPO_URL
    try:                                                      # repositório privado: token nos Secrets do Colab
        from google.colab import userdata
        url = REPO_URL.replace("https://", "https://" + userdata.get("GITHUB_TOKEN") + "@")
    except Exception:
        pass
    sh(f"git clone -q {url} {PASTA}")
os.chdir(PASTA)
sys.path.insert(0, PASTA)
print(f"✅ repositório em {PASTA}")

# 2 · As bibliotecas do notebook (LangGraph, adaptador MCP, clientes do juiz)
try:
    import langgraph, langchain_mcp_adapters, langchain_ollama, psutil
    print("✅ LangGraph já instalado")
except ImportError:
    print("⏳ instalando LangGraph, o adaptador MCP e os clientes do juiz (cerca de 2 minutos)...")
    sh(f"pip -q install --disable-pip-version-check {NOTEBOOK_LIBS}")
try:
    from langgraph.graph import StateGraph
    from langchain_mcp_adapters.client import MultiServerMCPClient
except ImportError as e:
    raise RuntimeError(RESTART) from e

# 3 · O servidor tem as bibliotecas dele, numa pasta separada (mcp 2.x), como na aula 12
if os.path.exists("servidor_libs/fastmcp"):
    print("✅ bibliotecas do servidor já estão em servidor_libs/")
else:
    print("⏳ instalando o FastMCP 4.1.4 só para o servidor, em servidor_libs/ ...")
    sh("pip -q install --disable-pip-version-check --target servidor_libs fastmcp==4.1.4 > /dev/null 2>&1")
    if not os.path.exists("servidor_libs/fastmcp"):
        raise RuntimeError("a instalação do FastMCP falhou. Rode a célula de novo.")
    print("✅ bibliotecas do servidor instaladas")


def server_is_up() -> bool:
    try:
        return requests.get(f"{OLLAMA_URL}/api/version", timeout=2).ok
    except requests.RequestException:
        return False


# 4 · Ollama instalado e de pé
if not shutil.which("ollama"):
    if not IN_COLAB:
        raise RuntimeError("Ollama não encontrado. Instale em https://ollama.com/download")
    print("⏳ instalando o Ollama (cerca de 1 minuto)...")
    sh("apt-get install -y -qq zstd > /dev/null 2>&1 || "
       "(apt-get update -qq > /dev/null 2>&1 && apt-get install -y -qq zstd > /dev/null 2>&1)")
    sh("curl -fsSL https://ollama.com/install.sh | sh 2>&1 | tail -n 2")
if not server_is_up():
    subprocess.Popen(["ollama", "serve"], stdout=open("ollama.log", "w"), stderr=subprocess.STDOUT,
                     start_new_session=True)
    for _ in range(30):
        if server_is_up():
            break
        time.sleep(1)
    if not server_is_up():
        raise RuntimeError("o servidor do Ollama não respondeu. Veja ollama.log")
print("✅ servidor do Ollama de pé")

# 5 · O modelo
installed = [m["name"] for m in requests.get(f"{OLLAMA_URL}/api/tags").json()["models"]]
if MODEL not in installed:
    print(f"⏳ baixando {MODEL} (~5 GB)...")
    sh(f"ollama pull {MODEL}")
versao = requests.get(f"{OLLAMA_URL}/api/version").json()["version"]
print(f"\n🚀 pronto · Ollama {versao} · {MODEL} · {'Colab' if IN_COLAB else 'máquina local'}")
''')

md("""
## 1 · Validação sem LLM

Os testes das ferramentas e dos três grafos (com um modelo falso no lugar do qwen3) e o adaptador do LangGraph falando com o servidor, como na aula 12.
""")
code(r'''
sh("python -m pytest -q")
sh("python validation/validar_adaptador_langgraph.py")
''')

md("""
## 2 · Os três sistemas, uma pergunta cada

Todos expõem a mesma interface: `await sistema.answer(pergunta)` devolve a resposta, a trajetória, as chamadas ao modelo e às ferramentas, os tokens, a latência e o uso de CPU, RAM e GPU.
""")
code(r'''
from agentes import montar_sistemas, mostrar
SISTEMAS = await montar_sistemas()
r = await SISTEMAS["agente_unico"].answer("Qual foi a margem líquida da Suzano em 2023?")   # a 1ª chamada carrega o modelo
mostrar(r)
''')
code(r'''
r = await SISTEMAS["gerador_verificador"].answer("Por que a Petrobras teve prejuízo em 2020?")
mostrar(r)
''')
code(r'''
r = await SISTEMAS["supervisor"].answer("No exercício de 2024, quem tinha o maior percentual de adoção plena "
                                        "das práticas do Código de Governança: Suzano ou Klabin?")
mostrar(r)
''')

md("""
## 3 · As 60 execuções

20 perguntas (`avaliacao/perguntas.json`, com categoria, ferramenta esperada e gabarito calculado dos dados) × 3 sistemas.
Grava `resultados/execucoes.jsonl` linha a linha; se a sessão cair, rode de novo e ele continua de onde parou.
""")
code(r'''
from avaliacao.executar import executar
await executar()
''')

md("""
## 4 · O juiz

Modelo de fronteira com acesso **somente leitura** ao mesmo servidor MCP: recebe pergunta, gabarito e resposta, pode consultar o servidor e registra veredito, justificativa e consultas em `resultados/vereditos.jsonl`.

Coloque a chave nos **Secrets** do Colab (ícone de chave na barra lateral): `GOOGLE_API_KEY` (Gemini, padrão) ou `ANTHROPIC_API_KEY` (Claude, com `JUIZ_PROVEDOR = "anthropic"`).
""")
code(r'''
from google.colab import userdata
JUIZ_PROVEDOR = "google"                 # ou "anthropic"
os.environ["JUIZ_PROVEDOR"] = JUIZ_PROVEDOR
# os.environ["JUIZ_MODELO"] = "gemini-2.5-pro"   # opcional: outro modelo do provedor
chave = {"google": "GOOGLE_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}[JUIZ_PROVEDOR]
os.environ[chave] = userdata.get(chave)

from avaliacao.juiz import julgar_tudo
await julgar_tudo()
''')

md("""
## 5 · Análise

Tabela comparativa, acerto por categoria, erros por pergunta, concordância do juiz e o gráfico acerto × custo.
Na primeira vez, cria `resultados/verificacao_manual.csv`: o grupo preenche a coluna `manual` (1 = correta, 0 = errada) e roda esta célula de novo para obter a concordância juiz × verificação manual.
""")
code(r'''
import pandas as pd
from IPython.display import Image, Markdown, display
from avaliacao import analise
analise.main()
display(pd.read_csv("resultados/tabela_comparativa.csv").set_index("sistema").T)
display(Image("resultados/grafico_acerto_custo.png"))
display(Markdown(open("resultados/erros_por_pergunta.md", encoding="utf-8").read()))
''')

md("""
## 6 · Levar os resultados para o repositório

Baixe o zip e copie a pasta `resultados/` para o repositório.
""")
code(r'''
sh("zip -qr resultados.zip resultados")
if IN_COLAB:
    from google.colab import files
    files.download("resultados.zip")
''')

nb = {"cells": cells,
      "metadata": {"accelerator": "GPU", "colab": {"gpuType": "T4", "provenance": []},
                   "kernelspec": {"display_name": "Python 3", "name": "python3"}, "language_info": {"name": "python"}},
      "nbformat": 4, "nbformat_minor": 0}
destino = Path(__file__).resolve().parent / "T2_colab.ipynb"
destino.write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"{len(cells)} células em {destino.name}")
