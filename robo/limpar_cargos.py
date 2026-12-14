"""Reaplica o filtro "Cargo fora do perfil" nas vagas que ja estao no banco.

Pega as vagas ainda nao decididas no painel (candidatura com status "nova" e que nao estao eliminadas) e,
se o titulo tiver um termo da lista CARGO_FORA (mais os EXTRAS abaixo, enquanto estiverem em teste),
marca a vaga como eliminada, com o mesmo formato que o match.py usa. Nada e apagado.
Vagas em que voce ja agiu (inscrita, descartada, etc.) nunca sao tocadas.

Uso:
  python limpar_cargos.py            -> previa: so lista o que sairia (nao grava)
  python limpar_cargos.py --aplicar  -> grava
"""
import sys

from banco import Supabase, filtro_em
from coletar_vagas import CARGO_FORA, normalizar
import re

# Termos novos em avaliacao (entram na CARGO_FORA depois de aprovados)
EXTRAS = ["data center", "datacenter", "controle de manutencao",
          "supervisor administrativo", "supervisora administrativa", "supervisor(a) administrativo",
          "supervisor(a) administrativo(a)",
          "coordenador financeiro", "coordenadora financeira", "coordenador(a) financeiro",
          "coordenador(a) financeiro(a)"]

TERMOS = sorted(set(CARGO_FORA) | set(EXTRAS), key=len, reverse=True)
_RE = [(t, re.compile(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])")) for t in TERMOS]


def termo_no_titulo(titulo):
    t = normalizar(titulo)
    for termo, rx in _RE:
        if rx.search(t):
            return termo
    return None


def resultado(termo):
    return {"nota_match": 0,
            "motivo_match": f"Cargo fora do perfil: o titulo tem o termo excluido \"{termo}\".",
            "match_recomendacao": "eliminado",
            "match_eliminatorio": f"Cargo fora do perfil ({termo})"}


def main():
    aplicar = "--aplicar" in sys.argv
    banco = Supabase()
    novas = {c["chave_unica"] for c in banco.selecionar("garimpo_candidaturas", "chave_unica,status",
                                                         filtros={"status": "eq.nova"})}
    vagas = banco.selecionar("garimpo_vagas", "chave_unica,titulo,empresa,plataforma,nota_match,"
                                              "match_recomendacao,encerrada_na_plataforma")
    alvo = []
    for v in vagas:
        if v["chave_unica"] not in novas or v.get("match_recomendacao") == "eliminado":
            continue
        termo = termo_no_titulo(v.get("titulo") or "")
        if termo:
            alvo.append((termo, v))

    alvo.sort(key=lambda x: (x[0], -(x[1].get("nota_match") or 0)))
    print(f"{'PREVIA' if not aplicar else 'APLICANDO'}: {len(alvo)} vagas sairiam de 'Para avaliar'/'Encerradas'")
    print("termo | nota | situacao | plataforma | titulo | empresa")
    for termo, v in alvo:
        sit = "encerrada" if v.get("encerrada_na_plataforma") else "para avaliar"
        nota = v.get("nota_match")
        print(f"{termo} | {'-' if nota is None else nota} | {sit} | {v.get('plataforma')} | "
              f"{(v.get('titulo') or '')[:90]} | {(v.get('empresa') or '')[:40]}")

    if aplicar and alvo:
        por_termo = {}
        for termo, v in alvo:
            por_termo.setdefault(termo, []).append(v["chave_unica"])
        for termo, chaves in por_termo.items():
            for i in range(0, len(chaves), 100):
                banco.atualizar("garimpo_vagas", {"chave_unica": filtro_em(chaves[i:i + 100])}, resultado(termo))
        print("gravado.")


if __name__ == "__main__":
    main()
