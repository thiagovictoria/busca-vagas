"""Teste B (nao grava nada): a decisao da fase 1 muda quando as listas passam do codigo para o cerebro?
Roda a decisao ANTIGA (listas do codigo) e a NOVA (listas do cerebro) sobre TODOS os titulos ja coletados
(garimpo_vagas + garimpo_estudo) mais titulos sinteticos que exercitam cada termo de cada lista.
Decisoes comparadas: cargo barrado (termo), tema de estudo, peneira de titulo (termos_do_titulo), local (cidade).
Diferenca esperada: so titulos com 'auditor' ou 'auditora' (decisao nova R2). Qualquer outra diferenca reprova."""
import re
import coletar_vagas as cv
import termos
import criterios as cr
from banco import Supabase

banco = Supabase()
c, fonte = cr.carregar_fase1(banco)
print(f"listas do cerebro lidas (origem: {fonte})")

# ---- 1) titulos reais + sinteticos
titulos = []
for tabela in ("garimpo_vagas", "garimpo_estudo"):
    titulos += [l["titulo"] for l in banco.selecionar(tabela, "titulo") if l.get("titulo")]
reais = len(titulos)
sint = []
for t in set(cv.CARGO_FORA) | set(c["cargos.barrados"]):
    sint += [f"Analista de Dados {t} Pleno", f"{t.title()} de Dados", f"Analista {t}"]
for t in list(termos.TERMOS_BUSCA) + list(termos.TERMOS_TITULO) + list(c["cargos.peneira"]):
    sint += [f"Analista {t.strip()} Senior", f"{t.strip().upper()}/Analytics (Sr)"]
for _, lista in cv.ESTUDO_TEMAS:
    for x in lista:
        sint += [f"{x} Pleno", f"Analista {x}", f"{x} financeiro", f"{x} BI"]
sint += ["AI Engineer Machine Learning", "Cientista de Dados e Machine Learning", "Engenheiro(a) de Dados IA",
         "Auditor Interno", "Auditora de Dados", "Analista de Auditoria", "Analista Comercial", "Analista Comercial de Vendas"]
titulos += sint
print(f"titulos: {reais} reais + {len(sint)} sinteticos")


def decisoes(t):
    return (cv.cargo_fora_do_perfil(t), cv.tema_estudo(t), tuple(sorted(termos.termos_do_titulo(t))))


antigo = {t: decisoes(t) for t in titulos}

# ---- 2) troca as listas do codigo pelas do cerebro (as funcoes leem as variaveis na hora da chamada)
cv.CARGO_FORA = list(c["cargos.barrados"])
cv._CARGO_FORA_RE = [(t, re.compile(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])")) for t in
                     sorted(cv.CARGO_FORA, key=len, reverse=True)]
cv.ESTUDO_TEMAS = [(n, list(l)) for n, l in c["estudo.temas"]]
cv.SINAIS_FOCO_PALAVRAS = list(c["estudo.sinais_palavras"])
cv.SINAIS_FOCO_RAIZES = list(c["estudo.sinais_raizes"])
termos.TERMOS_TITULO = list(c["cargos.peneira"])
novo = {t: decisoes(t) for t in titulos}

esperadas, inesperadas = [], []
for t in titulos:
    if antigo[t] != novo[t]:
        eh_auditor = re.search(r"(?<![a-z0-9])audit(or|ora)(?![a-z0-9])", termos.normalizar(t))
        (esperadas if eh_auditor else inesperadas).append((t, antigo[t], novo[t]))

# ---- 3) itens que nao sao funcao de titulo: comparacao direta
igualdades = {
    "busca (termos digitados)": list(termos.TERMOS_BUSCA) == list(c["cargos.busca"]),
    "cidades (ordem e campos)": [list(x) for x in cv.CIDADES_ALVO] == [list(x) for x in c["local.cidades"]],
    "janela de repetidas": c["repetidas.janela_dias"] == __import__("repetidas").JANELA_DIAS,
    "tipos de contrato Gupy": cv.TIPOS_CONTRATO == ",".join(k for k, _ in c["coleta.tipos_contrato_gupy"]),
}
print("\nItens comparados direto:")
for nome, ok in igualdades.items():
    print(f"  {'OK  ' if ok else 'ERRO'} {nome}")
print(f"\nDiferencas esperadas (auditor/auditora, decisao nova): {len(esperadas)}")
for t, a, n in esperadas[:6]:
    print(f"  {t[:50]} | antes {a[0]} -> agora {n[0]}")
print(f"Diferencas INESPERADAS: {len(inesperadas)}")
for t, a, n in inesperadas[:20]:
    print(f"  {t[:60]} | antigo {a} | novo {n}")
ok = not inesperadas and all(igualdades.values())
print("\nRESULTADO: " + ("PASSOU (nenhuma diferenca fora do esperado)" if ok else "REPROVOU"))
raise SystemExit(0 if ok else 1)
