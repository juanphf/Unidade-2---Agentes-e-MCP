# Trabalho 2 – Agentes, MCP e Sistemas Multiagente

**DCA0305 – Projeto de sistemas baseados em aprendizado de máquina (UFRN, 2026.2)**

Continuação do Trabalho 1 (RAG sobre as normas da Petrobras e da Vale), agora com **dados estruturados e numéricos**:
as demonstrações financeiras padronizadas (DFP) e o informe do Código Brasileiro de Governança Corporativa (CGVN)
publicados pela CVM, para 14 companhias abertas não financeiras, nos exercícios de 2020 a 2025.

> Status: ✅ dados + ETL · ✅ servidor MCP · ✅ validação sem LLM · ⏳ agentes (LangGraph) · ⏳ perguntas e juiz · ⏳ análise

## Dados

| Fonte | Conteúdo | Uso |
|---|---|---|
| [DFP](https://dados.cvm.gov.br/dataset/cia_aberta-doc-dfp) | BPA, BPP, DRE e DFC consolidados | 23 contas fixas por empresa/ano, 12 indicadores calculados |
| [CGVN](https://dados.cvm.gov.br/dataset/cia_aberta-doc-cgvn) | 54 práticas do Código de Governança: Sim / Não / Parcialmente / Não se Aplica + justificativa | contagens, % de adoção e explicações |

**Empresas (14):** Petrobras, PRIO, Vibra, Ultrapar, Vale, CSN Mineração, Gerdau, CSN, Usiminas, Suzano, Klabin,
Braskem, WEG, Embraer. Bancos foram excluídos porque o plano de contas de instituição financeira é diferente.

### Tratamentos do ETL (`etl/build_db.py`)
- `ORDEM_EXERC`: cada DFP repete o exercício anterior (`PENÚLTIMO`); só o `ÚLTIMO` é mantido.
- `VERSAO`: reapresentações geram versões duplicadas; fica a maior.
- `ESCALA_MOEDA`: valores em `MIL` são convertidos para R$.
- CGVN: o arquivo do ano N traz o informe do **exercício N-1**; a base grava o ano do exercício.
- O informe da WEG do exercício 2025 chegou sem respostas na fonte da CVM e foi marcado como `Não informado`.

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
- ROE e dívida líquida/PL com PL negativo (é o caso da Braskem);
- dívida líquida/EBIT com EBIT ≤ 0.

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
python -m pytest                                              # 39 testes das funções das ferramentas
$env:PYTHONPATH="servidor_libs"; python validation/validar_mcp.py; $env:PYTHONPATH=""   # Client do FastMCP (aula 11, Parte 4)
python validation/validar_adaptador_langgraph.py              # LangGraph + ToolNode falando com o servidor (aula 12)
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
  - o balanço tem de fechar (ativo = passivo + PL) nas 84 combinações de empresa e ano;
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
tests/          test_core.py
validation/     validar_mcp.py, validar_adaptador_langgraph.py, relatorio_mcp.md/json
```

## Próximos passos
1. Escrever os três sistemas no LangGraph com `qwen3:8b` (`ChatOllama(temperature=0, num_ctx=8192)`, como na aula 12), com interface comum `answer(question)` que devolve resposta, ferramentas chamadas, tokens, latência e número de chamadas:
   - agente único;
   - supervisor com especialistas (financeiro × governança);
   - uma segunda arquitetura multiagente (paralelização ou gerador + verificador).
2. Montar 20 perguntas com categoria e ferramenta esperada, incluindo:
   - uma capciosa (ROE da Braskem, EBITDA, ano do informe CGVN);
   - uma fora do escopo (Itaú, cotação).
3. Escrever o juiz com modelo de fronteira e acesso somente leitura ao MCP, e fazer a verificação manual.
4. Fazer a análise: tabela, gráfico acerto × custo, erros por pergunta e conclusão.
