# Trabalho 2 – Agentes, MCP e Sistemas Multiagente

**DCA0305 – Projeto de sistemas baseados em aprendizado de máquina (UFRN, 2026.2)**

Continuação do Trabalho 1 (RAG sobre as normas da Petrobras e da Vale), agora com **dados estruturados e numéricos**:
as demonstrações financeiras padronizadas (DFP) e o informe do Código Brasileiro de Governança Corporativa (CGVN)
publicados pela CVM, para 11 companhias abertas não financeiras, de 5 setores, nos exercícios de 2020 a 2025.

> Status: ✅ dados + ETL · ✅ servidor MCP · ✅ validação sem LLM · ✅ três sistemas (LangGraph) · ✅ 20 perguntas, avaliador e juiz · ⏳ 60 execuções no Colab · ⏳ verificação manual e análise · ⏳ slides e vídeo

## Dados

| Fonte | Conteúdo | Uso |
|---|---|---|
| [DFP](https://dados.cvm.gov.br/dataset/cia_aberta-doc-dfp) | BPA, BPP, DRE e DFC consolidados | 23 contas fixas por empresa/ano, 12 indicadores calculados |
| [CGVN](https://dados.cvm.gov.br/dataset/cia_aberta-doc-cgvn) | 54 práticas do Código de Governança: Sim / Não / Parcialmente / Não se Aplica + justificativa | contagens, % de adoção e explicações |

**Empresas (11), em 5 setores com pelo menos duas cada:**

| Setor | Empresas |
|---|---|
| Petróleo e Gás | Petrobras, PRIO |
| Distribuição de Combustíveis | Vibra, Ultrapar |
| Mineração | Vale, CSN Mineração |
| Siderurgia | Gerdau, CSN, Usiminas |
| Papel e Celulose | Suzano, Klabin |

Braskem (Petroquímica), WEG (Bens de Capital) e Embraer (Aeroespacial) saíram porque ficariam sozinhas no setor, e os filtros e comparações por setor precisam de pelo menos duas empresas. Bancos foram excluídos porque o plano de contas de instituição financeira é diferente.

### Tratamentos do ETL (`etl/build_db.py`)
- `ORDEM_EXERC`: cada DFP repete o exercício anterior (`PENÚLTIMO`); só o `ÚLTIMO` é mantido.
- `VERSAO`: reapresentações geram versões duplicadas; fica a maior.
- `ESCALA_MOEDA`: valores em `MIL` são convertidos para R$.
- CGVN: o arquivo do ano N traz o informe do **exercício N-1**; a base grava o ano do exercício.
- Informes que chegam sem respostas na fonte da CVM são marcados como `Não informado` (era o caso da WEG em 2025, antes de ela sair da base).

Os arquivos são `latin1` com separador `;`. O resultado fica em `data/processed/cvm.db` (SQLite), com cópias em CSV para conferência manual.

## Servidor MCP (`mcp_server/`)

| Tipo | Nome | Função |
|---|---|---|
| Ferramenta | `listar_empresas(setor?)` | filtro por setor |
| Ferramenta | `consultar_conta(empresa, metrica, ano)` | item específico da DFP |
| Ferramenta | `calcular_indicador(empresa, indicador, ano)` | **cálculo**: margens, ROE, ROA, liquidez, dívida líquida, dívida/EBIT, crescimento |
| Ferramenta | `comparar_empresas(empresas, metrica, ano)` | **comparação**: maior, menor, diferença, razão |
| Ferramenta | `ranking_empresas(metrica, ano, ordem, limite, setor?)` | **ordenação** |
| Ferramenta | `filtrar_empresas(metrica, ano, operador, valor, setor?)` | busca com filtro numérico |
| Ferramenta | `serie_historica(empresa, metrica, ano_inicio?, ano_fim?)` | **agregação**: variação, CAGR, média, máx/mín |
| Ferramenta | `consultar_governanca(empresa, ano, status?, capitulo?, id_item?)` | práticas adotadas e justificativas |
| Ferramenta | `ranking_governanca(ano, setor?, ordem)` | % de adoção plena por empresa |
| Recurso | `cvm://dicionario` | empresas, contas, fórmulas dos indicadores e o que **não** está na base |
| Recurso | `cvm://empresas`, `cvm://governanca/praticas` | cadastro e catálogo das 54 práticas |
| Prompt | `analise_comparativa(empresa_a, empresa_b, ano)` | roteiro de comparação |
| Prompt | `responder_pergunta(pergunta)` | instruções padrão do agente |

**Tratamento de erros:** chamadas incorretas retornam `isError=True` com uma mensagem que diz como corrigir. Exemplos:
- empresa inexistente: a mensagem lista as empresas válidas;
- métrica `ebitda`: a mensagem explica que a conta não existe na DFP e sugere `ebit`;
- ano fora da cobertura: a mensagem informa o intervalo válido;
- conta pedida em `calcular_indicador`: a mensagem indica `consultar_conta`.

O banco é aberto em modo **somente leitura**, de modo que o juiz pode usar o mesmo servidor.

**Indicadores sem sentido econômico:** quando o quociente não tem interpretação, a ferramenta retorna "não aplicável" com uma observação em vez de um número enganoso. Os casos são:
- ROE e dívida líquida/PL com PL negativo (nenhuma empresa da base hoje, mas a regra está testada);
- dívida líquida/EBIT com EBIT ≤ 0 (é o caso da Usiminas em 2025).

## Sistemas (`agentes/`)

Os três usam o `qwen3:8b` no Ollama (`ChatOllama(temperature=0, num_ctx=8192)`, como na aula 12), o mesmo servidor MCP e
a mesma interface: `await sistema.answer(pergunta)` devolve a resposta, as ferramentas chamadas, as chamadas ao modelo e às
ferramentas, os tokens de entrada e de saída (somados entre todos os agentes), a latência e o uso de CPU, RAM e GPU.

| Sistema | Padrão (aula 12) | Justificativa no problema |
|---|---|---|
| `agente_unico` | modelo ⇄ ferramentas (Parte 1) | linha de base com as 9 ferramentas |
| `gerador_verificador` | gerador + verificador (Parte 2) | a resposta é um número com unidade e ano. O erro típico de um modelo de 8B é trocar unidade, empresa ou ano, ou dar um valor quando a ferramenta disse "não aplicável". O verificador (com raciocínio ligado) confere a resposta contra os resultados das ferramentas. Ele só aceita objeção cujos números aparecem nesses resultados, ou que aponta um número da resposta que o **código** não encontrou em nenhum resultado. |
| `supervisor` | supervisor + especialistas (Parte 3) | o domínio tem duas fontes com vocabulário próprio: a DFP (especialista financeiro, 7 ferramentas) e o CGVN (especialista em governança, 3 ferramentas). O supervisor decompõe perguntas e passa tarefas autocontidas; um redator escreve a resposta final. |

Medição (`agentes/comum.py`): um callback do LangChain conta chamadas e soma tokens dentro de todos os subgrafos, e uma
thread amostra CPU, RAM e GPU (`nvidia-smi`) a cada 0,5 s durante a pergunta.

## Avaliação (`avaliacao/`)

- `perguntas.py` → `perguntas.json`: 20 perguntas, cada uma com categoria, ferramenta esperada e gabarito.
  - O gabarito é **calculado dos dados** pelas mesmas funções do servidor.
  - Categorias: 4 itens específicos, 9 comparações e cálculos, 4 buscas com filtro, 2 capciosas ("Por que a Petrobras teve prejuízo em 2020?", com premissa falsa; EBITDA, que não existe na DFP) e 1 fora do escopo (Itaú).
- `executar.py`: o avaliador. Roda as 60 execuções e grava `resultados/execucoes.jsonl`, com o trace de cada uma, mais `resultados/ambiente.json` (hardware, quantização, versões).
  - Calcula a **trajetória** (a ferramenta esperada foi chamada?) e uma checagem automática por regex, como na aula 12.
  - É retomável: se a execução cair, rodar de novo continua de onde parou.
- `juiz.py`: modelo de fronteira (Gemini por padrão, ou Claude) com acesso **somente leitura** ao mesmo servidor MCP.
  - Recebe pergunta, gabarito e resposta, pode consultar o servidor e registra veredito, justificativa e consultas em `resultados/vereditos.jsonl`.
- `analise.py`: gera em `resultados/`:
  - `resultados.csv`, uma linha por execução com todas as métricas;
  - a tabela comparativa (acerto, trajetória, latência média, mediana e p95, tokens, chamadas, CPU, RAM, GPU);
  - acerto por categoria, erros por pergunta e o gráfico acerto × custo;
  - a concordância do juiz com a checagem automática e com a **verificação manual** (`verificacao_manual.csv`, coluna `manual` preenchida pelo grupo).

### No Colab (recomendado: T4 GPU)

Abra `notebooks/T2_colab.ipynb` e rode de cima a baixo (a `REPO_URL` já aponta para o repositório do grupo). A célula de preparação é a
da aula 12: clona o repositório, instala as bibliotecas, o `servidor_libs/`, o Ollama e o `qwen3:8b`. Para o juiz, coloque
`GOOGLE_API_KEY` (ou `ANTHROPIC_API_KEY`) nos Secrets do Colab. Se o repositório for privado, coloque também um `GITHUB_TOKEN`.

## Como executar

O projeto segue o stack das aulas 11 e 12:
- **Servidor:** FastMCP 4.1.4, que fala a especificação MCP de 2026 e precisa do `mcp` 2.x.
- **Agentes:** LangGraph 1.2.20 + `langchain-mcp-adapters` 0.3.2, que ainda usam o `mcp` 1.x.
- **Modelo:** `qwen3:8b` no Ollama.

As duas versões do `mcp` não cabem no mesmo ambiente. Por isso, como na aula 12, as bibliotecas do servidor ficam numa pasta só delas, `servidor_libs/`. O `server.py` coloca essa pasta no `sys.path` sozinho, de modo que qualquer host consegue subi-lo com o Python do ambiente.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt                                   # notebook/agentes (mcp 1.x)
pip install --target servidor_libs -r requirements-servidor.txt   # servidor (fastmcp 4.1.4 + mcp 2.x)

python etl/download.py          # ~105 MB da CVM (opcional: o banco processado já está no repositório)
python etl/build_db.py          # gera data/processed/cvm.db
```

**Validação sem LLM**, nas mesmas formas das aulas 11 e 12:

```powershell
python -m pytest                                              # 48 testes: ferramentas (39) e os três grafos com um modelo falso (9)
$env:PYTHONPATH="servidor_libs"; python validation/validar_mcp.py; $env:PYTHONPATH=""   # Client do FastMCP (aula 11, Parte 4)
python validation/validar_adaptador_langgraph.py              # LangGraph + ToolNode falando com o servidor (aula 12)
```

**Experimento** (precisa do Ollama com o `qwen3:8b`; no Colab, use o notebook):

```powershell
python avaliacao/perguntas.py        # (re)gera perguntas.json a partir dos dados
python avaliacao/executar.py         # 60 execuções → resultados/execucoes.jsonl
$env:GOOGLE_API_KEY="..."; python avaliacao/juiz.py   # vereditos → resultados/vereditos.jsonl
python avaliacao/analise.py          # tabela, gráfico, erros por pergunta, concordância
```

**Inspeção manual**, equivalente às Partes 2 da aula 11:

```powershell
$env:PYTHONPATH="servidor_libs"; $env:PATH="$PWD\servidor_libs\bin;$env:PATH"
fastmcp list mcp.json --resources --prompts --input-schema
fastmcp call mcp.json consultar_conta empresa=Petrobras metrica=lucro_liquido ano=2024
npx @modelcontextprotocol/inspector python mcp_server/server.py   # MCP Inspector no navegador
claude mcp add cvm -- python mcp_server/server.py                # usar o servidor no Claude Code
```

> No Windows, o `fastmcp call` recebe o `mcp.json` em vez do `server.py`. Ao subir um `.py`, o CLI abre o servidor com um ambiente sem o `PYTHONPATH` e não encontra o `servidor_libs/`.

## Validação sem LLM

- `tests/test_core.py` contém **39 testes**:
  - os valores esperados são recalculados de forma independente com pandas;
  - o balanço tem de fechar (ativo = passivo + PL) nas 66 combinações de empresa e ano;
  - o lucro da Petrobras tem de bater com os releases oficiais: R$ 188,3 bi (2022), R$ 124,6 bi (2023) e R$ 36,6 bi (2024);
  - 18 chamadas inválidas têm de gerar mensagens de orientação;
  - o banco tem de recusar escrita.
- `validation/validar_mcp.py` usa o `Client` do FastMCP para subir o servidor e listar ferramentas, recursos e prompts. Em seguida executa 21 chamadas, válidas e inválidas, e grava a evidência em `validation/relatorio_mcp.md` e `.json`. Resultado: **21/21**.
- `validation/validar_adaptador_langgraph.py` usa o `MultiServerMCPClient` e o `ToolNode(handle_tool_errors=True)` da aula 12. Ele confirma que o lado dos agentes (`mcp` 1.x) lista as 9 ferramentas e recebe tanto o resultado quanto a mensagem de erro do servidor (`mcp` 2.x).

## Estrutura

```
etl/            config.py (empresas e contas), download.py, build_db.py
mcp_server/     core.py (lógica pura, sem MCP), server.py (FastMCP 4.1.4)
mcp.json        configuração padrão do servidor (fastmcp CLI, Claude Code, Inspector)
servidor_libs/  bibliotecas do servidor (não versionada; criada pelo pip --target)
data/processed/ cvm.db, contas.csv, governanca.csv
agentes/        comum.py (modelo, servidor, medição, answer), sistemas.py (os três grafos)
avaliacao/      perguntas.py/.json, executar.py (avaliador), juiz.py, analise.py
notebooks/      T2_colab.ipynb (gerado por gerar_notebook.py)
resultados/     execucoes.jsonl, vereditos.jsonl, resultados.csv, tabelas e gráfico (gerados no Colab)
tests/          test_core.py (ferramentas), test_agentes.py (grafos com modelo falso)
validation/     validar_mcp.py, validar_adaptador_langgraph.py, relatorio_mcp.md/json
```

## Próximos passos
1. Rodar o notebook no Colab: as 60 execuções e o juiz.
2. Preencher a verificação manual (`resultados/verificacao_manual.csv`) e rodar a análise de novo.
3. Escrever a discussão e a conclusão (o uso de mais de um agente se justifica?), os slides e o vídeo, com o link aqui.
