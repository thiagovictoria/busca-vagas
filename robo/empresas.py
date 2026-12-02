"""Listas de empresas da Greenhouse, Ashby e Lever (tabela garimpo_empresas no Supabase).

Os robos de coleta chamam carregar() no inicio. Se a tabela nao responder (ou estiver vazia), usam a
lista fixa do proprio robo, para a coleta nunca parar por causa disso.
A tabela e mantida pelo robo empresas_atualizar.py (mensal) e pode ser editada a mao.
"""


def carregar(plataforma, padrao, banco=None):
    """-> dict painel -> nome (nome pode ser None na Greenhouse, que traz o nome pela API)."""
    padrao = dict(padrao) if isinstance(padrao, dict) else {p: None for p in padrao}
    try:
        if banco is None:
            from banco import Supabase
            banco = Supabase()
        linhas = banco.selecionar("garimpo_empresas", "painel,nome",
                                  filtros={"plataforma": f"eq.{plataforma}", "ativo": "is.true"})
    except Exception as e:
        print(f"Lista de empresas ({plataforma}): tabela indisponivel ({e}); usando a lista do codigo.", flush=True)
        return padrao
    if not linhas:
        print(f"Lista de empresas ({plataforma}): tabela vazia; usando a lista do codigo.", flush=True)
        return padrao
    print(f"Lista de empresas ({plataforma}): {len(linhas)} empresas da tabela.", flush=True)
    return {l["painel"]: l.get("nome") or padrao.get(l["painel"]) for l in linhas}
