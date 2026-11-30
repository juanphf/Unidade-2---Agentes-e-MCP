# Trabalho 2 – Agentes, MCP e Sistemas Multiagente

**DCA0305 – Projeto de sistemas baseados em aprendizado de máquina (UFRN, 2026.2)**

Continuação do Trabalho 1 (RAG sobre as normas da Petrobras e da Vale), agora com **dados estruturados e numéricos**:
as demonstrações financeiras padronizadas (DFP) e o informe do Código Brasileiro de Governança Corporativa (CGVN)
publicados pela CVM, para 11 companhias abertas não financeiras, de 5 setores, nos exercícios de 2020 a 2025.

Um servidor MCP expõe esses dados como ferramentas. Três sistemas construídos com LangGraph usam o mesmo modelo local
(`qwen3:8b`) e o mesmo servidor para responder 20 perguntas: um agente único, um gerador com verificador e um supervisor
com especialistas. Um juiz (Gemini) confere cada resposta com acesso somente leitura ao mesmo servidor.

**Resultado principal:** o gerador + verificador acertou 95% das perguntas, contra 85% do agente único e 70% do
supervisor + especialistas, ao custo de cerca de 3 vezes a latência do agente único (detalhes em [Resultados](#resultados)).

**Vídeo da apresentação:** [Google Drive](https://drive.google.com/file/d/1VeNB6MR2XGGa9J31rw_AZxs-jUARSf3O/view?usp=sharing) ·
**Slides:** [`apresentacao/T2_apresentacao.pdf`](apresentacao/T2_apresentacao.pdf)

## Dados

| Fonte | Conteúdo | Uso |
|---|---|---|
| [DFP](https://dados.cvm.gov.br/dataset/cia_aberta-doc-dfp) | BPA, BPP, DRE e DFC consolidados | 23 contas fixas por empresa/ano, 12 indicadores calculados |
| [CGVN](https://dados.cvm.gov.br/dataset/cia_aberta-doc-cgvn) | 54 práticas do Código de Governança: Sim / Não / Parcialmente / Não se Aplica + justificativa | contagens, % de adoção e explicações |

**Empresas (11), em 5 setores:**

| Setor | Empresas |
|---|---|
| Petróleo e Gás | Petrobras, PRIO |
| Distribuição de Combustíveis | Vibra, Ultrapar |
| Mineração | Vale, CSN Mineração |
| Siderurgia | Gerdau, CSN, Usiminas |
| Papel e Celulose | Suzano, Klabin |

Todo setor tem pelo menos duas empresas, para que os filtros e as comparações por setor façam sentido. Instituições
financeiras ficam de fora porque o plano de contas delas é diferente.

### Tratamentos do ETL (`etl/build_db.py`)
- `ORDEM_EXERC`: cada DFP repete o exercício anterior (`PENÚLTIMO`); só o `ÚLTIMO` é mantido.
- `VERSAO`: reapresentações geram versões duplicadas; fica a maior.
- `ESCALA_MOEDA`: valores em `MIL` são convertidos para R$.
- CGVN: o arquivo do ano N traz o informe do **exercício N-1**; a base grava o ano do exercício.
- Informes que chegam sem respostas na fonte da CVM são marcados como `Não informado`.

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
- ROE e dívida líquida/PL com PL negativo (nenhuma empresa da base tem PL negativo, mas a regra está testada);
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
- `executar.py`: o avaliador. Roda as 60 execuções (20 perguntas × 3 sistemas) e grava `resultados/execucoes.jsonl`, com o trace de cada uma, mais `resultados/ambiente.json` (hardware, quantização, versões).
  - Calcula a **trajetória** (a ferramenta esperada foi chamada?) e uma checagem automática por regex, como na aula 12.
  - É retomável: se a execução cair, rodar de novo continua de onde parou.
- `juiz.py`: modelo de fronteira (`gemini-3.5-flash-lite` por padrão, ou Claude) com acesso **somente leitura** ao mesmo servidor MCP.
  - Recebe pergunta, gabarito e resposta, pode consultar o servidor e registra veredito, justificativa e consultas em `resultados/vereditos.jsonl`.
- `analise.py`: gera em `resultados/`:
  - `resultados.csv`, uma linha por execução com todas as métricas;
  - a tabela comparativa (acerto, trajetória, latência média, mediana e p95, tokens, chamadas, CPU, RAM, GPU);
  - acerto por categoria, erros por pergunta e o gráfico acerto × custo;
  - a concordância do juiz com a checagem automática e com a **verificação manual** (`verificacao_manual.csv`, coluna `manual` preenchida pelo grupo).

## Resultados

Ambiente: Google Colab com GPU Tesla T4 (15 GB), 2 núcleos de CPU, 12,7 GB de RAM; `qwen3:8b` (8,2 B parâmetros,
quantização Q4_K_M) no Ollama 0.40.19. Juiz: `gemini-3.5-flash-lite`. As 60 execuções terminaram sem falha.

### Tabela comparativa

| Sistema | Acerto (juiz) | Acerto (checagem automática) | Trajetória | Latência média | Latência p95 | Tokens por pergunta | Chamadas ao modelo | Chamadas a ferramentas | Erros de ferramenta | GPU média |
|---|---|---|---|---|---|---|---|---|---|---|
| Agente único | 85% | 95% | 95% | 7,9 s | 14,1 s | 6.926 | 2,4 | 1,5 | 5 | 63% |
| Gerador + verificador | **95%** | 95% | 95% | 23,1 s | 41,1 s | 8.387 | 3,6 | 1,5 | 5 | 83% |
| Supervisor + especialistas | 70% | 70% | 100% | 19,3 s | 39,4 s | 7.260 | 5,8 | 1,9 | 11 | 77% |

Médias por pergunta, exceto os erros de ferramenta (total nas 20). A tabela completa, com mediana, CPU e RAM, está em
[`resultados/tabela_comparativa.md`](resultados/tabela_comparativa.md).

### Acerto por categoria (juiz)

| Categoria | Perguntas | Agente único | Gerador + verificador | Supervisor + especialistas |
|---|---|---|---|---|
| Item específico | 4 | 75% | 75% | 75% |
| Comparação e cálculo | 9 | 100% | 100% | 100% |
| Busca com filtro | 4 | 75% | 100% | 25% |
| Capciosa | 2 | 50% | 100% | 0% |
| Fora do escopo | 1 | 100% | 100% | 100% |

![Acerto × custo](resultados/grafico_acerto_custo.png)

### O que os números mostram

- **Comparações e cálculos não diferenciam os sistemas.** Os três acertaram as 9 perguntas, que dependem de uma única
  ferramenta bem descrita. Também acertaram a pergunta fora do escopo (Itaú).
- **O gerador + verificador foi o único a não cair em nenhuma pegadinha.** Na pergunta de premissa falsa, os outros dois
  aceitaram que a Petrobras teve prejuízo em 2020. O agente único leu o lucro de R$ 6,25 bilhões como prejuízo, e o
  supervisor inventou causas para ele. O gerador cometeu o mesmo erro na primeira versão, e o verificador o apontou com
  base no resultado da ferramenta; a resposta final corrigiu a premissa. O custo é de cerca de 3 vezes a latência do
  agente único e 21% mais tokens.
- **O supervisor + especialistas teve o pior acerto, mesmo com 100% de trajetória.** Ele chamou a ferramenta certa,
  mas, nas buscas com filtro, restringiu a busca a um único setor e respondeu sobre ele. Também chamou o EBIT de EBITDA
  e teve o dobro de erros de ferramenta.
- **A pergunta 3 (governança da Petrobras) foi errada pelos três.** O agente único e o supervisor disseram que a Petrobras
  adota a prática. O gerador consultou o item errado do informe e não concluiu.
- **Mais de um agente só compensou quando o segundo agente confere o primeiro.** Dividir o trabalho entre especialistas
  aumentou o custo e piorou o acerto nesta base.

Os erros de cada execução, com a resposta e o motivo, estão em [`resultados/erros_por_pergunta.md`](resultados/erros_por_pergunta.md).

### Juiz × checagem automática × verificação manual

As 60 respostas também foram conferidas à mão contra o gabarito e o banco
([`resultados/verificacao_manual.csv`](resultados/verificacao_manual.csv), com o motivo de cada erro).
O juiz concordou com a checagem automática em 96,7% das execuções e com a verificação manual também em 96,7%
([`resultados/concordancia.md`](resultados/concordancia.md)).

| Sistema | Acerto (juiz) | Acerto (manual) |
|---|---|---|
| Agente único | 85% | 85% |
| Gerador + verificador | 95% | 90% |
| Supervisor + especialistas | 70% | 65% |

- **Juiz × checagem automática:** nas duas divergências, o juiz marcou como errada uma resposta que a checagem aceitou,
  e o juiz estava certo.
  - Pergunta 3, agente único: a regex aceitou a palavra "lei" dentro de "brasi**lei**ro".
  - Pergunta 17, agente único: a resposta listou também empresas abaixo de 100% de adoção plena.
- **Juiz × verificação manual:** as duas divergências são da pergunta 17. Os três sistemas deram a mesma resposta,
  incluindo Petrobras (96%), Ultrapar (92%) e Suzano (90,2%) entre as que adotam todas as práticas. O juiz marcou
  como errada só a do agente único; na verificação manual, as três estão erradas.

A ordem dos sistemas é a mesma nos dois critérios.

## Como executar

### No Colab (recomendado: T4 GPU)

Abra `notebooks/T2_colab.ipynb` e rode de cima a baixo. A célula de preparação é a da aula 12: clona este repositório,
instala as bibliotecas, o `servidor_libs/`, o Ollama e o `qwen3:8b`. Os resultados podem ser gravados no Google Drive
durante a execução. Para o juiz, coloque `GOOGLE_API_KEY` (ou `ANTHROPIC_API_KEY`) nos Secrets do Colab.

### Na máquina local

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
resultados/     execucoes.jsonl, vereditos.jsonl, resultados.csv, tabelas, gráfico e verificação manual
tests/          test_core.py (ferramentas), test_agentes.py (grafos com modelo falso)
validation/     validar_mcp.py, validar_adaptador_langgraph.py, relatorio_mcp.md/json
```
