"""Reaplica o filtro "Cargo fora do perfil" (CARGO_FORA) nas vagas que ja estao no banco.

Segue a regra da porta 1 das coletas: vaga com cargo fora do perfil nao fica gravada (nem em "Para avaliar",
nem em "Eliminadas"). Use depois de acrescentar termos na CARGO_FORA (robo/coletar_vagas.py), para tirar
do banco as vagas que entraram antes do termo existir.

So mexe em vagas ainda nao decididas no painel (candidatura com status "nova"). Vagas em que voce ja agiu
(inscrita, descartada, eliminada confirmada, etc.) nunca sao tocadas.

Uso:
  python limpar_cargos.py            -> previa: so lista o que sairia (nao grava)
  python limpar_cargos.py --aplicar  -> apaga as vagas listadas (candidatura, historico e avisos vao junto)
"""
import sys

from banco import Supabase, filtro_em
from coletar_vagas import cargo_fora_do_perfil


def main():
    aplicar = "--aplicar" in sys.argv
    banco = Supabase()
    cands = banco.selecionar("garimpo_candidaturas", "chave_unica,status,repetida_de,possivel_repetida_de")
    novas = {c["chave_unica"] for c in cands if c["status"] == "nova"}
    vagas = banco.selecionar("garimpo_vagas", "chave_unica,titulo,empresa,plataforma,nota_match,"
                                              "match_recomendacao,encerrada_na_plataforma")
    alvo = []
    for v in vagas:
        if v["chave_unica"] not in novas:
            continue
        termo = cargo_fora_do_perfil(v.get("titulo") or "")
        if termo:
            alvo.append((termo, v))

    alvo.sort(key=lambda x: (x[0], -(x[1].get("nota_match") or 0)))
    print(f"{'APLICANDO' if aplicar else 'PREVIA'}: {len(alvo)} vagas com cargo fora do perfil sairiam do banco")
    print("termo | nota | situacao | plataforma | titulo | empresa")
    for termo, v in alvo:
        sit = ("eliminada" if v.get("match_recomendacao") == "eliminado"
               else "encerrada" if v.get("encerrada_na_plataforma") else "para avaliar")
        nota = v.get("nota_match")
        print(f"{termo} | {'-' if nota is None else nota} | {sit} | {v.get('plataforma')} | "
              f"{(v.get('titulo') or '')[:90]} | {(v.get('empresa') or '')[:40]}")

    if aplicar and alvo:
        chaves = [v["chave_unica"] for _, v in alvo]
        conj = set(chaves)
        # outras vagas que apontavam para estas como repetidas perdem a referencia
        for campo in ("repetida_de", "possivel_repetida_de"):
            ref = [c["chave_unica"] for c in cands if c.get(campo) in conj and c["chave_unica"] not in conj]
            for i in range(0, len(ref), 100):
                banco.atualizar("garimpo_candidaturas", {"chave_unica": filtro_em(ref[i:i + 100])}, {campo: None})
        for i in range(0, len(chaves), 100):
            banco.apagar("garimpo_vagas", {"chave_unica": filtro_em(chaves[i:i + 100])})
        print(f"apagadas: {len(chaves)}")


if __name__ == "__main__":
    main()
