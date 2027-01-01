"""Teste 3.6: importa o coletor com FASE1_FONTE=codigo e FASE1_FONTE=cerebro e compara TUDO que deriva das listas
(listas, regex de cargos barrados, consultas, cidades, contratos) e as decisoes em todas as vagas do banco."""
import json, os, subprocess, sys

DUMP = r'''
import json, sys
import coletar_vagas as cv, termos as t
from banco import Supabase
b = Supabase()
titulos = set()
for tab in ("garimpo_vagas", "garimpo_estudo"):
    titulos |= {x["titulo"] for x in b.selecionar(tab, "titulo") if x.get("titulo")}
titulos = sorted(titulos) + ["Analista de Dados", "Auditor Financeiro", "Data Engineer", "GIS Analyst", "Analista BI (Lead)"]
out = {
  "busca": list(t.TERMOS_BUSCA), "peneira": list(t.TERMOS_TITULO), "barrados": sorted(cv.CARGO_FORA),
  "regex": sorted(p for _, rx in cv._CARGO_FORA_RE for p in [rx.pattern]),
  "cidades": [list(c) for c in cv.CIDADES_ALVO], "permitidas": sorted(cv.CIDADES_PERMITIDAS), "nomes": cv.NOMES_CIDADES,
  "consultas": cv.CONSULTAS, "contrato": cv.TIPOS_CONTRATO,
  "temas": [[n, list(x)] for n, x in cv.ESTUDO_TEMAS], "sinais": [list(cv.SINAIS_FOCO_PALAVRAS), list(cv.SINAIS_FOCO_RAIZES)],
  "decisoes": {x: [cv.cargo_fora_do_perfil(x), cv.tema_estudo(x), sorted(t.termos_do_titulo(x))] for x in titulos},
}
print("JSON:" + json.dumps(out, ensure_ascii=False, default=str))
'''

def rodar(fonte):
    env = dict(os.environ, FASE1_FONTE=fonte, FASE1_SOMBRA="0")
    r = subprocess.run([sys.executable, "-c", DUMP], capture_output=True, text=True, env=env, cwd=os.path.dirname(__file__) or ".")
    if r.returncode != 0:
        print(r.stdout[-800:], r.stderr[-800:]); sys.exit(2)
    print(f"[{fonte}]", [l for l in r.stdout.splitlines() if l.startswith(("FASE 1", "SOMBRA"))])
    return json.loads(next(l for l in r.stdout.splitlines() if l.startswith("JSON:"))[5:])

a, b = rodar("codigo"), rodar("cerebro")
inesperadas = []
for k in a:
    if k == "decisoes": continue
    if a[k] != b[k]:
        so_a = [x for x in a[k] if x not in b[k]] if isinstance(a[k], list) else a[k]
        so_b = [x for x in b[k] if x not in a[k]] if isinstance(b[k], list) else b[k]
        esperado = k in ("barrados", "regex") and not [x for x in so_a if "auditor" not in str(x)] and not [x for x in so_b if "auditor" not in str(x)]
        print(("esperado  " if esperado else "DIFERENTE ") + k, "so_codigo:", str(so_a)[:120], "so_cerebro:", str(so_b)[:120])
        if not esperado: inesperadas.append(k)
dec = [(x, a["decisoes"][x], b["decisoes"][x]) for x in a["decisoes"] if a["decisoes"][x] != b["decisoes"][x]]
ruins = [d for d in dec if "auditor" not in d[0].lower()]
print(f"titulos: {len(a['decisoes'])} | decisoes diferentes: {len(dec)} (so auditor/auditora esperado) | inesperadas: {len(ruins)}")
for d in ruins[:10]: print("  ", d)
ok = not inesperadas and not ruins
print("RESULTADO:", "PASSOU" if ok else "FALHOU")
sys.exit(0 if ok else 1)
