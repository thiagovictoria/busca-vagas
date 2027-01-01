"""Teste C (nao grava nada): a nota muda quando as REGRAS passam do perfil.md para o cerebro?
Pega 10 vagas ja avaliadas (notas variadas) e da nota de duas formas, so com o texto das regras diferente:
  md = secoes de regras do perfil.md + candidato do cerebro (como era em producao)
  cb = regras do cerebro (cerebro.criterios) + candidato do cerebro (como fica)
Passa se a diferenca de cada vaga for de ate 2 pontos. Diferencas maiores sao listadas para conferir se vem de
uma decisao nova (junior entra, pricing/analista comercial entram, venda operacional) ou de erro."""
import match
import criterios as cr
from banco import Supabase

N, TOLERANCIA = 10, 2
banco = Supabase()
c, fonte = cr.carregar(banco)
regras = cr.Regras(c, match.DESCRICOES)
md, _ = match.ler_perfil()
candidato, _ = cr.perfil_do_cerebro(banco)
texto_md = match.regras_do_perfil_md(md) + "\n" + candidato + "\n"
texto_cb = regras.texto() + "\n" + candidato + "\n"
print(f"regras do md: {len(match.regras_do_perfil_md(md))} caracteres | regras do cerebro ({fonte}): {len(regras.texto())} caracteres\n")

vagas = banco.selecionar("garimpo_vagas", match.COLUNAS + ",nota_match",
                         filtros={"match_avaliado_em": "not.is.null", "passou_filtro": "eq.true",
                                  "plataforma": "eq.gupy", "descricao": "not.is.null"},
                         ordem="nota_match.desc")
vagas = [v for v in vagas if v.get("nota_match") is not None and len(v.get("descricao") or "") > 300]
passo = max(1, len(vagas) // N)
amostra = vagas[::passo][:N]

ia = match.ClienteIA()
print(f"Modelo: {ia.modelo} | vagas: {len(amostra)}\n")
print(f"{'gravada':>7} {'md':>4} {'cerebro':>7} {'dif':>4}  vaga")
difs = []
for v in amostra:
    notas = {}
    for nome, texto in (("md", texto_md), ("cb", texto_cb)):
        r = ia.avaliar([{"role": "system", "content": match.montar_instrucoes(texto, regras)},
                        {"role": "user", "content": match.texto_vaga(v)}])
        notas[nome] = match.calcular(r, v, regras)
    d = notas["cb"]["nota_match"] - notas["md"]["nota_match"]
    difs.append(d)
    print(f"{v['nota_match']:>7} {notas['md']['nota_match']:>4} {notas['cb']['nota_match']:>7} {d:>+4}  "
          f"{(v.get('titulo') or '')[:45]} | {(v.get('empresa') or '')[:18]}")
    if abs(d) > TOLERANCIA:
        print(f"        lacunas md: {notas['md']['match_lacunas'][:3]}")
        print(f"        lacunas cb: {notas['cb']['match_lacunas'][:3]}")
fora = [d for d in difs if abs(d) > TOLERANCIA]
print(f"\nDiferenca media (cerebro - md): {sum(difs)/len(difs):+.1f} | maior queda {min(difs):+d} | maior alta {max(difs):+d}")
print(f"RESULTADO: {len(difs) - len(fora)} de {len(difs)} dentro de +-{TOLERANCIA} pontos" + ("  => PASSOU" if not fora else "  => CONFERIR as listadas acima"))
