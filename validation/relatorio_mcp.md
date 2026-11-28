# Validação do servidor MCP (sem LLM)

Servidor `mcp_server/server.py` com FastMCP 4.1.4, testado pelo `Client` do FastMCP (stdio). 9 ferramentas, 3 recursos, 2 prompts. **21/21 chamadas com o comportamento esperado.**

## Ferramentas

- `listar_empresas(setor)`: Lista as empresas da base (nome, ticker, setor, CNPJ), opcionalmente filtradas por setor.
- `consultar_conta(empresa, metrica, ano)`: Retorna o valor de UMA conta da DFP consolidada (ex.: receita_liquida, lucro_liquido) de uma empresa em um ano.
- `calcular_indicador(empresa, indicador, ano)`: Calcula um indicador financeiro (margem_bruta, margem_ebit, margem_liquida, roe, roa, liquidez_corrente,
- `comparar_empresas(empresas, metrica, ano)`: Compara uma conta ou indicador entre empresas no mesmo ano; informa a maior, a menor, a diferença e a razão.
- `ranking_empresas(metrica, ano, ordem, limite, setor)`: Ordena as empresas por uma conta ou indicador em um ano (ex.: as 3 maiores margens líquidas de 2024).
- `filtrar_empresas(metrica, ano, operador, valor, setor)`: Retorna as empresas cujo valor de uma conta/indicador em um ano satisfaz uma condição (ex.: ROE > 20).
- `serie_historica(empresa, metrica, ano_inicio, ano_fim)`: Série anual de uma conta ou indicador de uma empresa, com variação total, CAGR, média, maior e menor valor.
- `consultar_governanca(empresa, ano, status, capitulo, id_item)`: Práticas do Código Brasileiro de Governança Corporativa declaradas pela empresa em um exercício:
- `ranking_governanca(ano, setor, ordem)`: Ordena as empresas pelo percentual de práticas de governança plenamente adotadas (Sim) em um exercício.

## Recursos

- `cvm://dicionario` (text/markdown, 4354 caracteres)
- `cvm://empresas` (application/json, 2411 caracteres)
- `cvm://governanca/praticas` (application/json, 27150 caracteres)

## Prompts

- `analise_comparativa`
- `responder_pergunta`

## Chamadas

| # | Ferramenta | Argumentos | Esperado | isError | OK | Resposta (início) |
|---|---|---|---|---|---|---|
| 1 | `listar_empresas` | `{}` | sucesso | False | ✅ | {"setor_filtro":null,"total":11,"empresas":[{"empresa":"Ultrapar","razao_social":"ULTRAPAR PARTICIPACOES S.A.","ticker":"UGPA3","setor":"Distribuição de Combust |
| 2 | `listar_empresas` | `{"setor": "Mineração"}` | sucesso | False | ✅ | {"setor_filtro":"Mineração","total":2,"empresas":[{"empresa":"CSN Mineração","razao_social":"CSN MINERAÇÃO S.A.","ticker":"CMIN3","setor":"Mineração","cnpj":"08 |
| 3 | `consultar_conta` | `{"empresa": "Petrobras", "metrica": "lucro_liquido", "ano": 2024}` | sucesso | False | ✅ | {"empresa":"Petrobras","ano":2024,"metrica":"lucro_liquido","conta_cvm":"3.11 - Lucro/Prejuízo Consolidado do Período","demonstracao":"DRE","valor_formatado":"R |
| 4 | `calcular_indicador` | `{"empresa": "Vale", "indicador": "divida_liquida_ebit", "ano": 2024}` | sucesso | False | ✅ | {"empresa":"Vale","ano":2024,"indicador":"divida_liquida_ebit","descricao":"Dívida líquida / EBIT","formula":"divida_liquida / ebit","valor_formatado":"1,17x"," |
| 5 | `calcular_indicador` | `{"empresa": "Usiminas", "indicador": "divida_liquida_ebit", "ano": 2025}` | sucesso | False | ✅ | {"empresa":"Usiminas","ano":2025,"indicador":"divida_liquida_ebit","descricao":"Dívida líquida / EBIT","formula":"divida_liquida / ebit","valor":null,"valor_for |
| 6 | `comparar_empresas` | `{"empresas": ["Petrobras", "Vale"], "metrica": "margem_liquida", "ano": 2024}` | sucesso | False | ✅ | {"ano":2024,"metrica":"margem_liquida","unidade":"%","resultado":[{"empresa":"Petrobras","setor":"Petróleo e Gás","valor_formatado":"7,54%","valor":7.5401,"unid |
| 7 | `ranking_empresas` | `{"metrica": "receita_liquida", "ano": 2025, "limite": 3}` | sucesso | False | ✅ | {"ano":2025,"metrica":"receita_liquida","ordem":"maiores primeiro","setor_filtro":null,"total_avaliadas":11,"ranking":[{"posicao":1,"empresa":"Petrobras","setor |
| 8 | `filtrar_empresas` | `{"metrica": "roe", "ano": 2024, "operador": ">", "valor": 20}` | sucesso | False | ✅ | {"ano":2024,"criterio":"roe > 20,00%","setor_filtro":null,"total":4,"empresas":[{"empresa":"CSN Mineração","setor":"Mineração","valor_formatado":"44,09%","valor |
| 9 | `serie_historica` | `{"empresa": "Vale", "metrica": "lucro_liquido"}` | sucesso | False | ✅ | {"empresa":"Vale","metrica":"lucro_liquido","periodo":"2020-2025","serie":[{"ano":2020,"valor_formatado":"R$ 24,90 bilhões","valor_r_milhoes":24902.3},{"ano":20 |
| 10 | `consultar_governanca` | `{"empresa": "Petrobras", "ano": 2024}` | sucesso | False | ✅ | {"empresa":"Petrobras","exercicio":2024,"fonte":"Informe do Código Brasileiro de Governança (entregue em 2025-07-04)","contagem":{"Sim":48,"Não":2,"Não se Aplic |
| 11 | `consultar_governanca` | `{"empresa": "Petrobras", "ano": 2024, "id_item": "1.1.1"}` | sucesso | False | ✅ | {"empresa":"Petrobras","exercicio":2024,"fonte":"Informe do Código Brasileiro de Governança (entregue em 2025-07-04)","id_item":"1.1.1","capitulo":"Acionistas", |
| 12 | `ranking_governanca` | `{"ano": 2024, "setor": "Siderurgia"}` | sucesso | False | ✅ | {"exercicio":2024,"setor_filtro":"Siderurgia","criterio":"percentual_adocao_plena = Sim / (total - Não se Aplica) x 100","ranking":[{"posicao":1,"empresa":"Gerd |
| 13 | `consultar_conta` | `{"empresa": "Itaú", "metrica": "receita", "ano": 2024}` | erro | True | ✅ | ERRO: Empresa 'Itaú' não está na base. Empresas disponíveis: Ultrapar (UGPA3), Vibra (VBBR3), CSN Mineração (CMIN3), Vale (VALE3), Klabin (KLBN11), Suzano (SUZB |
| 14 | `consultar_conta` | `{"empresa": "Vale", "metrica": "ebitda", "ano": 2024}` | erro | True | ✅ | ERRO: Métrica 'ebitda' indisponível. EBITDA não é conta padronizada da DFP (depreciação não é conta fixa). Use 'ebit' ou 'divida_liquida_ebit'. |
| 15 | `consultar_conta` | `{"empresa": "Vale", "metrica": "receita", "ano": 2030}` | erro | True | ✅ | ERRO: Ano 2030 fora da cobertura. Anos disponíveis: 2020 a 2025. |
| 16 | `calcular_indicador` | `{"empresa": "Vale", "indicador": "receita_liquida", "ano": 2024}` | erro | True | ✅ | ERRO: 'receita_liquida' é uma conta da DFP, não um indicador. Use consultar_conta. Indicadores: margem_bruta, margem_ebit, margem_liquida, roe, roa, liquidez_co |
| 17 | `comparar_empresas` | `{"empresas": ["Vale"], "metrica": "receita", "ano": 2024}` | erro | True | ✅ | ERRO: Informe uma lista com pelo menos 2 empresas, ex.: ['Petrobras', 'Vale']. |
| 18 | `filtrar_empresas` | `{"metrica": "roe", "ano": 2024, "operador": "maior que muito", "valor": 20}` | erro | True | ✅ | ERRO: Operador 'maior que muito' inválido. Use um de: >, >=, <, <=, ==. |
| 19 | `consultar_conta` | `{"empresa": "Vale", "ano": 2024}` | erro | True | ✅ | 1 validation error for call[consultar_conta] metrica   Missing required argument [type=missing_argument, input_value={'empresa': 'Vale', 'ano': 2024}, input_typ |
| 20 | `ranking_empresas` | `{"metrica": "receita", "ano": 2024, "ordem": "lateral"}` | erro | True | ✅ | 1 validation error for call[ranking_empresas] ordem   Input should be 'desc' or 'asc' [type=literal_error, input_value='lateral', input_type=str]     For furthe |
| 21 | `consultar_conta` | `{"empresa": "Vale", "metrica": "receita", "ano": "barato"}` | erro | True | ✅ | 1 validation error for call[consultar_conta] ano   Input should be a valid integer, unable to parse string as an integer [type=int_parsing, input_value='barato' |
