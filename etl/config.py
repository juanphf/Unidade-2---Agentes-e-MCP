"""Configuração do ETL: empresas selecionadas, contas e anos cobertos."""

# Anos de exercício social cobertos (DFP do ano N = exercício N).
ANOS = list(range(2020, 2026))

# Arquivo CGVN do ano N traz o informe do exercício N-1.
ANOS_ARQUIVO_CGVN = [a + 1 for a in ANOS]

# Empresas não financeiras (bancos têm plano de contas diferente e quebram a comparação).
EMPRESAS = [
    # cnpj, nome_curto, tickers (o primeiro é o principal), setor
    ("33.000.167/0001-01", "Petrobras", ["PETR4", "PETR3"], "Petróleo e Gás"),
    ("10.629.105/0001-68", "PRIO", ["PRIO3"], "Petróleo e Gás"),
    ("34.274.233/0001-02", "Vibra", ["VBBR3"], "Distribuição de Combustíveis"),
    ("33.256.439/0001-39", "Ultrapar", ["UGPA3"], "Distribuição de Combustíveis"),
    ("33.592.510/0001-54", "Vale", ["VALE3"], "Mineração"),
    ("08.902.291/0001-15", "CSN Mineração", ["CMIN3"], "Mineração"),
    ("33.611.500/0001-19", "Gerdau", ["GGBR4", "GGBR3"], "Siderurgia"),
    ("33.042.730/0001-04", "CSN", ["CSNA3"], "Siderurgia"),
    ("60.894.730/0001-05", "Usiminas", ["USIM5", "USIM3"], "Siderurgia"),
    ("16.404.287/0001-55", "Suzano", ["SUZB3"], "Papel e Celulose"),
    ("89.637.490/0001-45", "Klabin", ["KLBN11", "KLBN4"], "Papel e Celulose"),
]
# Braskem (Petroquímica), WEG (Bens de Capital) e Embraer (Aeroespacial) saíram: ficariam sozinhas no setor,
# e todo setor da base precisa de ao menos duas empresas para os filtros e comparações por setor fazerem sentido.

# Contas fixas (ST_CONTA_FIXA = S) das demonstrações consolidadas.
# metrica -> (demonstração, código CVM, descrição amigável)
CONTAS = {
    # DRE
    "receita_liquida": ("DRE", "3.01", "Receita de venda de bens e/ou serviços"),
    "custo_vendas": ("DRE", "3.02", "Custo dos bens e/ou serviços vendidos"),
    "lucro_bruto": ("DRE", "3.03", "Resultado bruto"),
    "despesas_operacionais": ("DRE", "3.04", "Despesas/receitas operacionais"),
    "ebit": ("DRE", "3.05", "Resultado antes do resultado financeiro e dos tributos (EBIT)"),
    "resultado_financeiro": ("DRE", "3.06", "Resultado financeiro"),
    "lucro_antes_ir": ("DRE", "3.07", "Resultado antes dos tributos sobre o lucro"),
    "ir_csll": ("DRE", "3.08", "Imposto de renda e contribuição social sobre o lucro"),
    "lucro_liquido": ("DRE", "3.11", "Lucro/prejuízo consolidado do período"),
    "lucro_liquido_controladores": ("DRE", "3.11.01", "Lucro atribuído aos sócios da controladora"),
    # BPA
    "ativo_total": ("BPA", "1", "Ativo total"),
    "ativo_circulante": ("BPA", "1.01", "Ativo circulante"),
    "caixa": ("BPA", "1.01.01", "Caixa e equivalentes de caixa"),
    "aplicacoes_financeiras": ("BPA", "1.01.02", "Aplicações financeiras (circulante)"),
    "ativo_nao_circulante": ("BPA", "1.02", "Ativo não circulante"),
    # BPP
    "passivo_circulante": ("BPP", "2.01", "Passivo circulante"),
    "emprestimos_cp": ("BPP", "2.01.04", "Empréstimos e financiamentos (curto prazo)"),
    "passivo_nao_circulante": ("BPP", "2.02", "Passivo não circulante"),
    "emprestimos_lp": ("BPP", "2.02.01", "Empréstimos e financiamentos (longo prazo)"),
    "patrimonio_liquido": ("BPP", "2.03", "Patrimônio líquido consolidado"),
    # DFC (método indireto ou direto; mesmos códigos)
    "fluxo_caixa_operacional": ("DFC", "6.01", "Caixa líquido das atividades operacionais"),
    "fluxo_caixa_investimento": ("DFC", "6.02", "Caixa líquido das atividades de investimento"),
    "fluxo_caixa_financiamento": ("DFC", "6.03", "Caixa líquido das atividades de financiamento"),
}

# Arquivos consolidados lidos de cada zip DFP (DFC_MI e DFC_MD são mesclados).
ARQUIVOS_DFP = {
    "DRE": ["DRE_con"],
    "BPA": ["BPA_con"],
    "BPP": ["BPP_con"],
    "DFC": ["DFC_MI_con", "DFC_MD_con"],
}
