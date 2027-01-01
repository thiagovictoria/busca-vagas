"""Teste (nao grava nada): compara a nota de match com o perfil.md INTEIRO e com o perfil do CEREBRO.
Pega vagas ja avaliadas, de notas variadas, e mostra lado a lado: nota gravada, nota com o md, nota com o cerebro."""
import match
from banco import Supabase

N = 10
banco = Supabase()
md, numero = match.ler_perfil()
cb = match.perfil_do_cerebro(banco)
if not cb:
    raise SystemExit("Cerebro indisponivel: nada a comparar.")
novo = match.regras_do_perfil_md(md) + "\n" + cb + "\n"
print(f"perfil.md inteiro: {len(md)} caracteres | perfil com cerebro: {len(novo)} caracteres\n")

vagas = banco.selecionar("garimpo_vagas", match.COLUNAS + ",nota_match",
                         filtros={"match_avaliado_em": "not.is.null", "passou_filtro": "eq.true",
                                  "plataforma": "eq.gupy", "descricao": "not.is.null"},
                         ordem="nota_match.desc")
vagas = [v for v in vagas if v.get("nota_match") is not None and len(v.get("descricao") or "") > 300]
passo = max(1, len(vagas) // N)
amostra = vagas[::passo][:N]

ia = match.ClienteIA()
print(f"Modelo: {ia.modelo} | vagas: {len(amostra)}\n")
print(f"{'gravada':>7} {'md':>4} {'cerebro':>7}  vaga")
dif = []
for v in amostra:
    notas = {}
    for nome, perfil in (("md", md), ("cb", novo)):
        r = ia.avaliar([{"role": "system", "content": match.montar_instrucoes(perfil)},
                        {"role": "user", "content": match.texto_vaga(v)}])
        notas[nome] = match.calcular(r, v)
    dif.append(notas["cb"]["nota_match"] - notas["md"]["nota_match"])
    print(f"{v['nota_match']:>7} {notas['md']['nota_match']:>4} {notas['cb']['nota_match']:>7}  "
          f"{(v.get('titulo') or '')[:45]} | {(v.get('empresa') or '')[:18]}")
    print(f"        lacunas md: {notas['md']['match_lacunas'][:3]}")
    print(f"        lacunas cb: {notas['cb']['match_lacunas'][:3]}")
print(f"\nDiferenca media (cerebro - md): {sum(dif)/len(dif):+.1f} pontos | maior queda {min(dif):+d} | maior alta {max(dif):+d}")
