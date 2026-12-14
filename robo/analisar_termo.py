"""Somente leitura: lista as vagas do banco cujo titulo contem um termo (mesma regra de palavra inteira da CARGO_FORA).
Serve para avaliar o impacto de incluir um termo novo na CARGO_FORA, sem gravar nada.
Uso: python analisar_termo.py tecnico
"""
import re
import sys

from banco import Supabase
from coletar_vagas import normalizar


def main():
    termo = normalizar(sys.argv[1])
    rx = re.compile(r"(?<![a-z0-9])" + re.escape(termo) + r"(?![a-z0-9])")
    banco = Supabase()
    status = {c["chave_unica"]: c["status"] for c in banco.selecionar("garimpo_candidaturas", "chave_unica,status")}
    vagas = banco.selecionar("garimpo_vagas", "chave_unica,titulo,empresa,plataforma,nota_match,match_recomendacao")
    achadas = [v for v in vagas if rx.search(normalizar(v.get("titulo") or ""))]
    achadas.sort(key=lambda v: (status.get(v["chave_unica"]) != "nova", -(v.get("nota_match") or 0)))
    print(f"TERMO '{termo}': {len(achadas)} vagas no banco (de {len(vagas)})")
    print("status | recomendacao | nota | plataforma | titulo | empresa")
    for v in achadas:
        nota = v.get("nota_match")
        print(f"{status.get(v['chave_unica'], '?')} | {v.get('match_recomendacao') or '-'} | {'-' if nota is None else nota} | "
              f"{v.get('plataforma')} | {(v.get('titulo') or '')[:95]} | {(v.get('empresa') or '')[:35]}")


if __name__ == "__main__":
    main()
