"""Validação do servidor MCP pelo protocolo, sem LLM (Parte 4 da aula 11: o Client do FastMCP).

Sobe o mcp_server/server.py como subprocesso (stdio), lista ferramentas/recursos/prompts, chama
cada ferramenta com argumentos válidos e inválidos e grava a evidência em validation/relatorio_mcp.{json,md}.

Uso (o Client do FastMCP 4 vem de servidor_libs/):
    PowerShell:  $env:PYTHONPATH="servidor_libs"; python validation/validar_mcp.py
    bash:        PYTHONPATH=servidor_libs python validation/validar_mcp.py
"""
import asyncio
import json

import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SAIDA = Path(__file__).resolve().parent
# o mesmo formato do dicionário SERVIDOR da aula 12 (e do mcp.json)
SERVIDOR = {"mcpServers": {"cvm-dados": {
    "command": sys.executable, "args": [str(RAIZ / "mcp_server" / "server.py")],
    "env": {"FASTMCP_LOG_LEVEL": "ERROR", "FASTMCP_SHOW_SERVER_BANNER": "false", "PYTHONIOENCODING": "utf-8"}}}}

import fastmcp                  # noqa: E402
from fastmcp import Client      # noqa: E402

CASOS = [
    # (ferramenta, argumentos, espera_erro)
    ("listar_empresas", {}, False),
    ("listar_empresas", {"setor": "Mineração"}, False),
    ("consultar_conta", {"empresa": "Petrobras", "metrica": "lucro_liquido", "ano": 2024}, False),
    ("calcular_indicador", {"empresa": "Vale", "indicador": "divida_liquida_ebit", "ano": 2024}, False),
    ("calcular_indicador", {"empresa": "Usiminas", "indicador": "divida_liquida_ebit", "ano": 2025}, False),
    ("comparar_empresas", {"empresas": ["Petrobras", "Vale"], "metrica": "margem_liquida", "ano": 2024}, False),
    ("ranking_empresas", {"metrica": "receita_liquida", "ano": 2025, "limite": 3}, False),
    ("filtrar_empresas", {"metrica": "roe", "ano": 2024, "operador": ">", "valor": 20}, False),
    ("serie_historica", {"empresa": "Vale", "metrica": "lucro_liquido"}, False),
    ("consultar_governanca", {"empresa": "Petrobras", "ano": 2024}, False),
    ("consultar_governanca", {"empresa": "Petrobras", "ano": 2024, "id_item": "1.1.1"}, False),
    ("ranking_governanca", {"ano": 2024, "setor": "Siderurgia"}, False),
    # chamadas incorretas: devem voltar isError=True com mensagem orientando a correção
    ("consultar_conta", {"empresa": "Itaú", "metrica": "receita", "ano": 2024}, True),
    ("consultar_conta", {"empresa": "Vale", "metrica": "ebitda", "ano": 2024}, True),
    ("consultar_conta", {"empresa": "Vale", "metrica": "receita", "ano": 2030}, True),
    ("calcular_indicador", {"empresa": "Vale", "indicador": "receita_liquida", "ano": 2024}, True),
    ("comparar_empresas", {"empresas": ["Vale"], "metrica": "receita", "ano": 2024}, True),
    ("filtrar_empresas", {"metrica": "roe", "ano": 2024, "operador": "maior que muito", "valor": 20}, True),
    ("consultar_conta", {"empresa": "Vale", "ano": 2024}, True),                   # argumento obrigatório ausente
    ("ranking_empresas", {"metrica": "receita", "ano": 2024, "ordem": "lateral"}, True),  # fora do enum
    ("consultar_conta", {"empresa": "Vale", "metrica": "receita", "ano": "barato"}, True),  # tipo errado (aula 11)
]


async def main() -> int:
    rel = {"ferramentas": [], "recursos": [], "prompts": [], "chamadas": []}
    falhas = 0
    async with Client(SERVIDOR) as client:                              # sobe o server.py (stdio)
        rel["servidor"] = {"arquivo": "mcp_server/server.py", "fastmcp": fastmcp.__version__}
        for t in await client.list_tools():                              # tools/list
            rel["ferramentas"].append({"nome": t.name, "descricao": (t.description or "").split("\n")[0],
                                       "parametros": list(t.input_schema.get("properties", {}))})
        for r in await client.list_resources():                          # resources/list
            txt = (await client.read_resource(str(r.uri)))[0].text      # resources/read
            rel["recursos"].append({"uri": str(r.uri), "mime": r.mime_type, "tamanho": len(txt), "inicio": txt[:200]})
        for p in await client.list_prompts():                            # prompts/list
            args = {a.name: ("Vale" if a.name == "empresa_b" else "Petrobras" if "empresa" in a.name
                             else "2024" if a.name == "ano" else "Qual o lucro da Vale em 2024?")
                    for a in (p.arguments or [])}
            g = await client.get_prompt(p.name, args)                    # prompts/get
            rel["prompts"].append({"nome": p.name, "argumentos": args, "inicio": g.messages[0].content.text[:200]})
        for nome, args, espera_erro in CASOS:
            t0 = time.perf_counter()
            res = await client.call_tool(nome, args, raise_on_error=False)   # tools/call
            ms = (time.perf_counter() - t0) * 1000
            ok = bool(res.is_error) == espera_erro
            falhas += not ok
            texto = "".join(getattr(c, "text", "") for c in res.content)
            rel["chamadas"].append({"ferramenta": nome, "argumentos": args, "espera_erro": espera_erro,
                                    "is_error": bool(res.is_error), "passou": ok, "latencia_ms": round(ms, 1),
                                    "resposta": texto[:500]})

    rel["resumo"] = {"ferramentas": len(rel["ferramentas"]), "recursos": len(rel["recursos"]),
                     "prompts": len(rel["prompts"]), "chamadas": len(rel["chamadas"]), "falhas": falhas}
    (SAIDA / "relatorio_mcp.json").write_text(json.dumps(rel, ensure_ascii=False, indent=2), encoding="utf-8")

    md = ["# Validação do servidor MCP (sem LLM)", "",
          f"Servidor `{rel['servidor']['arquivo']}` com FastMCP {rel['servidor']['fastmcp']}, testado pelo `Client` "
          f"do FastMCP (stdio). {rel['resumo']['ferramentas']} ferramentas, {rel['resumo']['recursos']} recursos, "
          f"{rel['resumo']['prompts']} prompts. **{rel['resumo']['chamadas'] - falhas}/{rel['resumo']['chamadas']} "
          "chamadas com o comportamento esperado.**", "", "## Ferramentas", ""]
    md += [f"- `{t['nome']}({', '.join(t['parametros'])})`: {t['descricao']}" for t in rel["ferramentas"]]
    md += ["", "## Recursos", ""] + [f"- `{x['uri']}` ({x['mime']}, {x['tamanho']} caracteres)" for x in rel["recursos"]]
    md += ["", "## Prompts", ""] + [f"- `{x['nome']}`" for x in rel["prompts"]]
    md += ["", "## Chamadas", "", "| # | Ferramenta | Argumentos | Esperado | isError | OK | Resposta (início) |",
           "|---|---|---|---|---|---|---|"]
    for i, c in enumerate(rel["chamadas"], 1):
        resp = c["resposta"].replace("\n", " ").replace("|", "\\|")[:160]
        md.append(f"| {i} | `{c['ferramenta']}` | `{json.dumps(c['argumentos'], ensure_ascii=False)}` | "
                  f"{'erro' if c['espera_erro'] else 'sucesso'} | {c['is_error']} | {'✅' if c['passou'] else '❌'} | {resp} |")
    (SAIDA / "relatorio_mcp.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(rel["resumo"], ensure_ascii=False))
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")              # console do Windows (cp1252) não imprime ✅/❌
    sys.exit(asyncio.run(main()))
