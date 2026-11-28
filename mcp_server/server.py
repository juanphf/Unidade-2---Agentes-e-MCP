"""Servidor MCP 'cvm-dados': demonstrações financeiras (DFP) e governança (CGVN) de companhias abertas.

Segue o padrão das aulas 11 e 12: FastMCP 4.1.4 (especificação MCP de 2026), instalado numa pasta
separada, servidor_libs/, porque ele precisa do mcp 2.x e o LangGraph ainda usa o mcp 1.x.

Execução (stdio):      python mcp_server/server.py   (o próprio arquivo põe servidor_libs/ no sys.path)
Inspeção sem LLM:      fastmcp list mcp.json --resources --prompts --input-schema
                       fastmcp call mcp.json consultar_conta empresa=Vale metrica=receita_liquida ano=2024
                       (com servidor_libs no PYTHONPATH e servidor_libs/bin no PATH; ver README)
MCP Inspector:         npx @modelcontextprotocol/inspector python mcp_server/server.py
"""
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))                                   # para achar o pacote mcp_server
if (RAIZ / "servidor_libs").is_dir():                           # as bibliotecas do servidor (fastmcp 4 + mcp 2.x) vêm
    sys.path.insert(0, str(RAIZ / "servidor_libs"))             # antes das do ambiente; dispensa PYTHONPATH em qualquer host

from pydantic import Field                                      # noqa: E402

from fastmcp import FastMCP                                     # noqa: E402  o FastMCP da aula 11
from fastmcp.exceptions import ToolError                        # noqa: E402

from mcp_server import core                                     # noqa: E402

mcp = FastMCP(
    "cvm-dados",
    instructions=(
        "Base somente leitura com demonstrações financeiras consolidadas (DFP, 2020-2025) e o informe do "
        "Código Brasileiro de Governança de 14 companhias abertas brasileiras não financeiras. "
        "Leia o recurso cvm://dicionario para ver empresas, contas e indicadores disponíveis. "
        "Se a ferramenta retornar erro, leia a mensagem: ela diz como corrigir a chamada."),
)


@contextmanager
def erros_para_o_modelo():
    """Transforma ErroFerramenta num erro de execução (isError: true), que o modelo lê e usa para se corrigir."""
    try:
        yield
    except core.ErroFerramenta as e:
        raise ToolError(f"ERRO: {e}") from None


Empresa = Annotated[str, Field(description="Nome curto, razão social ou ticker. Ex.: 'Petrobras', 'VALE3', 'Gerdau'.")]
Ano = Annotated[int, Field(description="Ano do exercício social, de 2020 a 2025.")]
Metrica = Annotated[str, Field(description=(
    "Conta (ex.: receita_liquida, lucro_liquido, ebit, ativo_total, patrimonio_liquido, caixa, "
    "fluxo_caixa_operacional) ou indicador (ex.: margem_liquida, roe, divida_liquida, divida_liquida_ebit, "
    "liquidez_corrente, crescimento_receita). Lista completa no recurso cvm://dicionario."))]
Setor = Annotated[str | None, Field(description=(
    "Filtro opcional de setor: Petróleo e Gás, Distribuição de Combustíveis, Mineração, Siderurgia, "
    "Papel e Celulose, Petroquímica, Bens de Capital, Aeroespacial."))]


# ─── TOOLS: o modelo decide quando chamar ───

@mcp.tool
def listar_empresas(setor: Setor = None) -> dict:
    """Lista as empresas da base (nome, ticker, setor, CNPJ), opcionalmente filtradas por setor."""
    with erros_para_o_modelo():
        return core.listar_empresas(setor)


@mcp.tool
def consultar_conta(empresa: Empresa, metrica: Metrica, ano: Ano) -> dict:
    """Retorna o valor de UMA conta da DFP consolidada (ex.: receita_liquida, lucro_liquido) de uma empresa em um ano.
    Valores em R$ milhões. Para indicadores (margens, ROE, dívida líquida), use calcular_indicador."""
    with erros_para_o_modelo():
        return core.consultar_conta(empresa, metrica, ano)


@mcp.tool
def calcular_indicador(empresa: Empresa, indicador: Metrica, ano: Ano) -> dict:
    """Calcula um indicador financeiro (margem_bruta, margem_ebit, margem_liquida, roe, roa, liquidez_corrente,
    endividamento_geral, divida_bruta, divida_liquida, divida_liquida_pl, divida_liquida_ebit, crescimento_receita)
    e retorna o valor, a fórmula e as contas usadas."""
    with erros_para_o_modelo():
        return core.calcular_indicador(empresa, indicador, ano)


@mcp.tool
def comparar_empresas(
    empresas: Annotated[list[str], Field(description="Lista de 2 a 14 empresas. Ex.: ['Petrobras', 'Vale'].")],
    metrica: Metrica, ano: Ano) -> dict:
    """Compara uma conta ou indicador entre empresas no mesmo ano; informa a maior, a menor, a diferença e a razão."""
    with erros_para_o_modelo():
        return core.comparar_empresas(empresas, metrica, ano)


@mcp.tool
def ranking_empresas(
    metrica: Metrica, ano: Ano,
    ordem: Annotated[Literal["desc", "asc"], Field(description="'desc' = maiores primeiro; 'asc' = menores primeiro.")] = "desc",
    limite: Annotated[int, Field(description="Quantas posições retornar (1 a 14).")] = 5,
    setor: Setor = None) -> dict:
    """Ordena as empresas por uma conta ou indicador em um ano (ex.: as 3 maiores margens líquidas de 2024)."""
    with erros_para_o_modelo():
        return core.ranking_empresas(metrica, ano, ordem, limite, setor)


@mcp.tool
def filtrar_empresas(
    metrica: Metrica, ano: Ano,
    operador: Annotated[str, Field(description="Um de: >, >=, <, <=, ==")],
    valor: Annotated[float, Field(description=(
        "Limiar. Contas em R$ são em R$ MILHÕES (10 bilhões = 10000). Margens/ROE/ROA/endividamento em %. "
        "Liquidez e dívida/PL, dívida/EBIT em vezes."))],
    setor: Setor = None) -> dict:
    """Retorna as empresas cujo valor de uma conta/indicador em um ano satisfaz uma condição (ex.: ROE > 20)."""
    with erros_para_o_modelo():
        return core.filtrar_empresas(metrica, ano, operador, valor, setor)


@mcp.tool
def serie_historica(
    empresa: Empresa, metrica: Metrica,
    ano_inicio: Annotated[int | None, Field(description="Ano inicial (padrão 2020).")] = None,
    ano_fim: Annotated[int | None, Field(description="Ano final (padrão 2025).")] = None) -> dict:
    """Série anual de uma conta ou indicador de uma empresa, com variação total, CAGR, média, maior e menor valor."""
    with erros_para_o_modelo():
        return core.serie_historica(empresa, metrica, ano_inicio, ano_fim)


@mcp.tool
def consultar_governanca(
    empresa: Empresa,
    ano: Annotated[int, Field(description="Ano do EXERCÍCIO a que o informe se refere (2020 a 2025).")],
    status: Annotated[str | None, Field(description="Filtro: Sim, Parcialmente, Não, Não se Aplica. Sem filtro lista só Não/Parcialmente.")] = None,
    capitulo: Annotated[str | None, Field(description="Filtro: Acionistas, Conselho de Administração, Diretoria, Órgãos de Fiscalização e Controle, Ética e Conflito de Interesses.")] = None,
    id_item: Annotated[str | None, Field(description="Código de uma prática (ex.: '2.3.2') para ver texto completo e justificativa.")] = None,
) -> dict:
    """Práticas do Código Brasileiro de Governança Corporativa declaradas pela empresa em um exercício:
    contagem por resposta, % de adoção e a justificativa (explicação) de práticas não adotadas."""
    with erros_para_o_modelo():
        return core.consultar_governanca(empresa, ano, status, capitulo, id_item)


@mcp.tool
def ranking_governanca(
    ano: Annotated[int, Field(description="Ano do exercício (2020 a 2025).")],
    setor: Setor = None,
    ordem: Annotated[Literal["desc", "asc"], Field(description="'desc' = maior adoção primeiro.")] = "desc") -> dict:
    """Ordena as empresas pelo percentual de práticas de governança plenamente adotadas (Sim) em um exercício."""
    with erros_para_o_modelo():
        return core.ranking_governanca(ano, setor, ordem)


# ─── RESOURCES: a aplicação lê, por um endereço ───

@mcp.resource("cvm://dicionario", mime_type="text/markdown")
def dicionario() -> str:
    """Empresas, contas, indicadores (com fórmulas), anos cobertos e o que NÃO está na base."""
    return core.texto_dicionario()


@mcp.resource("cvm://empresas", mime_type="application/json")
def recurso_empresas() -> str:
    """Cadastro das empresas da base em JSON."""
    return json.dumps(core.empresas(), ensure_ascii=False, indent=2)


@mcp.resource("cvm://governanca/praticas", mime_type="application/json")
def recurso_praticas() -> str:
    """Catálogo das 54 práticas do Código Brasileiro de Governança (id, capítulo, princípio, texto)."""
    return json.dumps(core.catalogo_praticas(), ensure_ascii=False, indent=2)


# ─── PROMPTS: o usuário escolhe usar ───

@mcp.prompt
def analise_comparativa(empresa_a: str, empresa_b: str, ano: str) -> str:
    """Roteiro para comparar duas empresas em desempenho financeiro, endividamento e governança."""
    return (
        f"Compare {empresa_a} e {empresa_b} no exercício de {ano} usando SOMENTE as ferramentas do servidor cvm-dados.\n"
        "1. Receita líquida e lucro líquido (comparar_empresas).\n"
        "2. Margem líquida e ROE (comparar_empresas com os indicadores).\n"
        "3. Dívida líquida / EBIT (calcular_indicador para cada empresa).\n"
        "4. Percentual de adoção do Código de Governança (ranking_governanca ou consultar_governanca).\n"
        "Responda em português, cite os números com unidade e o ano, e diga explicitamente quando um dado não existir na base."
    )


@mcp.prompt
def responder_pergunta(pergunta: str) -> str:
    """Instruções padrão para responder a uma pergunta sobre a base com uso de ferramentas."""
    return (
        "Você responde perguntas sobre demonstrações financeiras e governança de companhias abertas brasileiras.\n"
        "Regras: (1) use as ferramentas para obter qualquer número; nunca invente valores; "
        "(2) se a empresa, o ano ou a métrica não existirem na base, diga isso claramente; "
        "(3) se uma ferramenta retornar ERRO, leia a mensagem e corrija a chamada; "
        "(4) responda de forma curta, com valores, unidades e ano.\n\n"
        f"Pergunta: {pergunta}"
    )


if __name__ == "__main__":
    mcp.run()                                                   # fala MCP pelo stdio
