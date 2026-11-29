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
# Trabalho 2: agentes, MCP e sistemas multiagente com dados da CVM

**DCA0305, UFRN, 2026.2**

Comparamos três sistemas feitos no LangGraph. Os três usam o mesmo modelo (`qwen3:8b` no Ollama) e o mesmo servidor MCP (`cvm-dados`):

| Sistema | Padrão da aula 12 | Por que usamos aqui |
|---|---|---|
| Agente único | modelo e ferramentas em laço (Parte 1) | É a linha de base, com as 9 ferramentas. |
| Gerador + verificador | Parte 2 | A resposta é um número com unidade e ano. O verificador confere esse número com o que as ferramentas devolveram e só aceita uma objeção se houver evidência. |
| Supervisor + especialistas | Parte 3 | Temos duas fontes com vocabulário próprio: a DFP (especialista financeiro, 7 ferramentas) e o CGVN (especialista em governança, 3 ferramentas). |

**Antes de rodar**

1. Ambiente de execução > Alterar o tipo de ambiente de execução > **T4 GPU**.
2. Para o juiz, coloque a chave `GOOGLE_API_KEY` nos Secrets (ícone de chave na barra lateral) e ligue o acesso ao notebook. Sem a chave, o notebook roda tudo e só pula o juiz.
3. Rode a preparação e a célula do Drive. Depois clique na seção 1 e use Ambiente de execução > Executar após.

As 60 execuções levam cerca de uma hora. Se o Colab cair, rode de novo: o que já foi feito não é refeito.
""")

code(r'''
# @title Preparação: baixa o repositório e instala as bibliotecas, o Ollama e o modelo
import os, shutil, subprocess, sys, time, requests

REPO_URL = "https://github.com/juanphf/Unidade-2---Agentes-e-MCP.git"
IN_COLAB = "google.colab" in sys.modules
PASTA = "/content/t2-agentes-cvm" if IN_COLAB else os.path.abspath("..")
OLLAMA_URL = "http://localhost:11434"
MODEL = "qwen3:8b"
sh = get_ipython().system
os.environ["PATH"] = os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"]
NOTEBOOK_LIBS = ("langgraph==1.2.20 langchain-ollama==1.1.0 langchain-mcp-adapters==0.3.2 "
                 "langchain-google-genai==4.5.3 langchain-anthropic==1.7.13 psutil")
REINICIAR = ("O pip atualizou bibliotecas que já estavam carregadas. Reinicie a sessão "
             "(Ambiente de execução > Reiniciar sessão) e rode esta célula de novo.")

# 1. Código, banco de dados e perguntas
if IN_COLAB and not os.path.exists(os.path.join(PASTA, "mcp_server")):
    url = REPO_URL
    try:                                                      # só para repositório privado
        from google.colab import userdata
        url = REPO_URL.replace("https://", "https://" + userdata.get("GITHUB_TOKEN") + "@")
    except Exception:
        pass
    sh(f"git clone -q {url} {PASTA}")
elif IN_COLAB:
    sh(f"git -C {PASTA} pull -q")                             # traz as correções mais recentes
os.chdir(PASTA)
sys.path.insert(0, PASTA)
print(f"Repositório em {PASTA}")

# 2. Bibliotecas dos agentes e do juiz
try:
    import langgraph, langchain_mcp_adapters, langchain_ollama, psutil
    print("LangGraph já estava instalado")
except ImportError:
    print("Instalando LangGraph, o adaptador MCP e os clientes do juiz (uns 2 minutos)...")
    sh(f"pip -q install --disable-pip-version-check {NOTEBOOK_LIBS}")
try:
    from langgraph.graph import StateGraph
    from langchain_mcp_adapters.client import MultiServerMCPClient
except ImportError as e:
    raise RuntimeError(REINICIAR) from e

# 3. Bibliotecas do servidor, numa pasta separada (mcp 2.x), como na aula 12
if os.path.exists("servidor_libs/fastmcp"):
    print("Bibliotecas do servidor já estavam em servidor_libs/")
else:
    print("Instalando o FastMCP 4.1.4 em servidor_libs/...")
    sh("pip -q install --disable-pip-version-check --target servidor_libs fastmcp==4.1.4 > /dev/null 2>&1")
    if not os.path.exists("servidor_libs/fastmcp"):
        raise RuntimeError("A instalação do FastMCP falhou. Rode a célula de novo.")
    print("Bibliotecas do servidor instaladas")


def ollama_no_ar() -> bool:
    try:
        return requests.get(f"{OLLAMA_URL}/api/version", timeout=2).ok
    except requests.RequestException:
        return False


# 4. Ollama (o llama-server é a parte que roda o modelo; se faltar, a instalação ficou incompleta)
import glob
ollama_completo = shutil.which("ollama") and (not IN_COLAB or glob.glob("/usr/local/lib/ollama/**/llama-server", recursive=True))
if not ollama_completo:
    if not IN_COLAB:
        raise RuntimeError("Ollama não encontrado. Instale em https://ollama.com/download")
    print("Instalando o Ollama (cerca de 1 minuto)...")
    sh("pkill -f 'ollama serve' || true")
    sh("apt-get install -y -qq zstd > /dev/null 2>&1 || "
       "(apt-get update -qq > /dev/null 2>&1 && apt-get install -y -qq zstd > /dev/null 2>&1)")
    sh("curl -fsSL https://ollama.com/install.sh | sh 2>&1 | grep -v '^#' | tail -n 8")
    if not glob.glob("/usr/local/lib/ollama/**/llama-server", recursive=True):
        raise RuntimeError("A instalação do Ollama ficou incompleta (sem llama-server). Rode a célula de novo.")
if not ollama_no_ar():
    subprocess.Popen(["ollama", "serve"], stdout=open("ollama.log", "w"), stderr=subprocess.STDOUT,
                     start_new_session=True)
    for _ in range(30):
        if ollama_no_ar():
            break
        time.sleep(1)
    if not ollama_no_ar():
        raise RuntimeError("O Ollama não respondeu. Veja o arquivo ollama.log")
print("Ollama no ar")

# 5. Modelo
instalados = [m["name"] for m in requests.get(f"{OLLAMA_URL}/api/tags").json()["models"]]
if MODEL not in instalados:
    print(f"Baixando o {MODEL} (cerca de 5 GB)...")
    sh(f"ollama pull {MODEL}")
versao = requests.get(f"{OLLAMA_URL}/api/version").json()["version"]
print(f"\nTudo pronto: Ollama {versao}, {MODEL}, {'Colab' if IN_COLAB else 'máquina local'}")
''')

code(r'''
# @title Resultados no Google Drive (opcional, mas recomendado)
# Cada execução é gravada no Drive na hora. Se o Colab cair, nada se perde.
# O Colab pede autorização uma vez. Se a sua conta não permitir, a célula avisa e o resto segue normalmente.
SALVAR_NO_DRIVE = True

if IN_COLAB and SALVAR_NO_DRIVE:
    try:
        from google.colab import drive
        drive.mount("/content/drive")
        NO_DRIVE = "/content/drive/MyDrive/T2-agentes-cvm/resultados"
        os.makedirs(NO_DRIVE, exist_ok=True)
        local = os.path.join(PASTA, "resultados")
        if not os.path.islink(local):
            if os.path.isdir(local):                          # o que já foi gravado nesta sessão vai junto
                for nome in os.listdir(local):
                    if not os.path.exists(os.path.join(NO_DRIVE, nome)):
                        shutil.move(os.path.join(local, nome), NO_DRIVE)
                shutil.rmtree(local)
            os.symlink(NO_DRIVE, local)
        feitas = os.path.join(NO_DRIVE, "execucoes.jsonl")
        n = sum(1 for _ in open(feitas, encoding="utf-8")) if os.path.exists(feitas) else 0
        print(f"Os resultados vão para Meu Drive/T2-agentes-cvm/resultados. Já há {n} execuções gravadas lá.")
    except Exception as e:
        print(f"Não consegui usar o Drive ({type(e).__name__}). Os resultados ficam no Colab e são baixados pelo navegador.")
''')

md("""
## 1. Validação sem LLM

Testes das ferramentas e dos três grafos (com um modelo falso no lugar do qwen3) e o adaptador do LangGraph conversando com o servidor, como na aula 12. O esperado é `48 passed` e `"falhas": 0`.
""")
code(r'''
sh("python -m pytest -q")
sh("python validation/validar_adaptador_langgraph.py")
''')

md("""
## 2. Uma pergunta em cada sistema

Os três têm a mesma interface: `await sistema.answer(pergunta)`. A resposta vem junto com a trajetória, as chamadas ao modelo e às ferramentas, os tokens, o tempo e o uso de CPU, RAM e GPU.

A primeira pergunta demora mais porque carrega o modelo na GPU. A resposta certa é 35,48%.
""")
code(r'''
from agentes import montar_sistemas, mostrar
SISTEMAS = await montar_sistemas()
r = await SISTEMAS["agente_unico"].answer("Qual foi a margem líquida da Suzano em 2023?")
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
## 3. As 60 execuções

São 20 perguntas (`avaliacao/perguntas.json`) para cada um dos três sistemas. Cada execução é gravada em `resultados/execucoes.jsonl` assim que termina.

Ao fim de cada sistema, o navegador baixa uma cópia do arquivo. Na primeira vez, o Chrome pode perguntar se o site pode baixar vários arquivos: clique em Permitir. A cópia mais recente na pasta Downloads é a mais completa.
""")
code(r'''
from avaliacao.executar import executar

for nome in ["agente_unico", "gerador_verificador", "supervisor"]:
    await executar(sistemas=[nome])
    if IN_COLAB:
        try:
            from google.colab import files
            files.download("resultados/execucoes.jsonl")
        except Exception as e:
            print(f"Não consegui baixar a cópia ({type(e).__name__}); o arquivo continua em resultados/.")
''')

md("""
## 4. O juiz

Um modelo de fronteira julga cada resposta. Ele recebe a pergunta, o gabarito e a resposta, e pode consultar o mesmo servidor MCP, só para leitura. O veredito, a justificativa e as consultas ficam em `resultados/vereditos.jsonl`.

A chave vai nos Secrets: `GOOGLE_API_KEY` para o Gemini (padrão) ou `ANTHROPIC_API_KEY` para o Claude (troque `JUIZ_PROVEDOR` para `"anthropic"`). Sem chave, esta célula avisa e não faz nada; dá para rodar o juiz depois.
""")
code(r'''
JUIZ_PROVEDOR = "google"                    # ou "anthropic"
# os.environ["JUIZ_MODELO"] = "gemini-3.1-flash-lite"   # se quiser outro modelo do mesmo provedor

chave = {"google": "GOOGLE_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}[JUIZ_PROVEDOR]
try:
    from google.colab import userdata
    os.environ[chave] = userdata.get(chave)
except Exception:
    pass

if os.environ.get(chave):
    os.environ["JUIZ_PROVEDOR"] = JUIZ_PROVEDOR
    from avaliacao.juiz import julgar_tudo
    await julgar_tudo()
else:
    print(f"Sem {chave} nos Secrets. Pulei o juiz; a análise abaixo usa só a checagem automática.")
''')

md("""
## 5. Análise

Gera a tabela comparativa, o acerto por categoria, os erros por pergunta, a concordância do juiz e o gráfico de acerto por custo.

Na primeira vez, também cria `resultados/verificacao_manual.csv`. Preencha a coluna `manual` com 1 (correta) ou 0 (errada) e rode esta célula de novo para ver a concordância entre o juiz e a verificação manual.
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
## 6. Baixar tudo

Baixa a pasta `resultados/` inteira num zip, para colocar no repositório. Se você usou o Drive, os arquivos já estão lá também.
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
