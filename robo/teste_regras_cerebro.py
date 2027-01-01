"""Teste C (nao grava nada): a nota muda quando as REGRAS passam do perfil.md para o cerebro?
Pega 10 vagas ja avaliadas (notas variadas) e da nota de duas formas, so com o texto das regras diferente:
  md = secoes de regras do perfil.md + candidato do cerebro (como era em producao)
  cb = regras do cerebro (cerebro.criterios) + candidato do cerebro (como fica)
A IA varia de uma rodada para outra mesmo com o texto igual (ruido). Por isso o texto antigo roda DUAS vezes (md e md2):
  ruido = |md2 - md|   mudanca das regras = |cb - md|
Passa se a mudanca media das regras nao passar o ruido medio em mais de 2 pontos e nao houver vies (media de cb - md perto de 0)."""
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
print(f"{'gravada':>7} {'md':>4} {'md2':>4} {'cerebro':>7} {'dif':>4} {'ruido':>6}  vaga")
difs, ruidos = [], []
for v in amostra:
    notas = {}
    for nome, texto in (("md", texto_md), ("md2", texto_md), ("cb", texto_cb)):
        r = ia.avaliar([{"role": "system", "content": match.montar_instrucoes(texto, regras)},
                        {"role": "user", "content": match.texto_vaga(v)}])
        notas[nome] = match.calcular(r, v, regras)
    d = notas["cb"]["nota_match"] - notas["md"]["nota_match"]
    ruido = notas["md2"]["nota_match"] - notas["md"]["nota_match"]
    difs.append(d); ruidos.append(ruido)
    print(f"{v['nota_match']:>7} {notas['md']['nota_match']:>4} {notas['md2']['nota_match']:>4} {notas['cb']['nota_match']:>7} {d:>+4} {ruido:>+6}  "
          f"{(v.get('titulo') or '')[:40]} | {(v.get('empresa') or '')[:15]}")
media = lambda xs: sum(xs) / len(xs)
mud, rui = media([abs(d) for d in difs]), media([abs(r) for r in ruidos])
vies = media(difs)
print(f"\nRuido (md2 vs md): media |dif| {rui:.1f} | Mudanca das regras (cb vs md): media |dif| {mud:.1f} | vies (cb - md) {vies:+.1f}")
print(f"Fora de +-{TOLERANCIA}: ruido {sum(abs(r) > TOLERANCIA for r in ruidos)} de {len(ruidos)} | regras {sum(abs(d) > TOLERANCIA for d in difs)} de {len(difs)}")
ok = mud <= rui + TOLERANCIA and abs(vies) <= TOLERANCIA
print("RESULTADO: " + ("PASSOU (a mudanca das regras esta dentro do ruido da IA)" if ok else "CONFERIR: a mudanca das regras passa do ruido"))
