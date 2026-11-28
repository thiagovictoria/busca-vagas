"""Teste temporario 2: filtro real (cidades do Thiago + remoto Brasil) e termos do garimpo."""
import json, re, unicodedata, urllib.request

EMPRESAS = "btgpactual quintoandar inter c6bank xpinc stone ebanx gympass wildlifestudios jusbrasil getnet vtex incognia nuvem rdstation blip datadog".split()
TERMOS = ["economista", "economist", "analista de dados", "data analyst", "analista de bi", "bi analyst",
          "business intelligence", "analista financeiro", "financial analyst", "fp&a", "planejamento financeiro",
          "financial planning", "inteligencia economica", "analista economico", "economic", "analytics", "dados", "data"]
CIDADES = ["rio de janeiro", "curitiba", "belo horizonte"]

def norm(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()

def local_ok(loc, titulo):
    l = norm(loc) + " " + norm(titulo)
    if any(c in l for c in CIDADES) or re.search(r"\b(rj|bh)\b", l):
        return "cidade"
    if re.search(r"remot|remote|home ?office", l) and not re.search(r"united states|\bus\b|usa|canada|mexico|ireland|kingdom|europe", l):
        return "remoto"
    if norm(loc).strip() in ("brasil", "brazil"):
        return "brasil"
    return None

linhas = []
for emp in EMPRESAS:
    with urllib.request.urlopen(f"https://boards-api.greenhouse.io/v1/boards/{emp}/jobs", timeout=30) as r:
        jobs = json.load(r)["jobs"]
    campos = sorted(jobs[0].keys()) if jobs else []
    bons = []
    for j in jobs:
        loc = (j.get("location") or {}).get("name", "")
        tipo = local_ok(loc, j["title"])
        if tipo and any(t in norm(j["title"]) for t in TERMOS):
            bons.append(f"[{tipo}] {j['title'].strip()} | {loc} | pub {str(j.get('first_published',''))[:10]} | upd {j['updated_at'][:10]}")
    linhas.append(f"## {emp}: total={len(jobs)} no_filtro={len(bons)}")
    linhas += ["   - " + b for b in bons]
linhas.append("campos: " + ", ".join(campos))
open("robo/teste/greenhouse_resultado.txt", "w").write("\n".join(linhas) + "\n")
