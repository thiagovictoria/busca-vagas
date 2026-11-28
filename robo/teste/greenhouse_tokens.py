"""Teste temporario 2: filtro real (cidades do Thiago + remoto Brasil) e termos do garimpo."""
import json, re, unicodedata, urllib.request

EMPRESAS = """btgpactual quintoandar inter c6bank xpinc stone ebanx gympass wildlifestudios jusbrasil getnet vtex incognia nuvem rdstation blip capco agilize linx ifoodcarreiras agibank zenvia arcoeducacao hotmartcareersbr hotmart assessoriadeinvestimentosxp launchpadtechnologiesinc ilia pismo isaac aurum looqbox olx grupoolx wikimedia meta nubankcareers nubankcarreiras picpaycarreiras creditascarreiras loftcarreiras olistcarreiras hotmartcarreiras zupcarreiras ciandtcarreiras cloudwalkcareers cloudwalkinc docktech dockcarreiras pagbankcarreiras mercadopago rappicarreiras kavakcareers neoncarreiras stonecarreiras stoneco stoneempregos btg btgcarreiras itau itaucarreiras bradesco santander santanderbrasil vivo telefonica tim claro globocarreiras petrobras vale valecarreiras ambevcarreiras natura naturaco boticario grupoboticario magalu luizalabs americanas b3 b3carreiras cvc localiza movida suzano gerdau embraer""".split()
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
invalidos = []
for emp in EMPRESAS:
    jobs, host = None, ""
    for host in ("boards-api.greenhouse.io", "boards-api.eu.greenhouse.io"):
        try:
            with urllib.request.urlopen(f"https://{host}/v1/boards/{emp}/jobs", timeout=30) as r:
                jobs = json.load(r)["jobs"]; break
        except Exception:
            pass
    if jobs is None:
        invalidos.append(emp); continue
    campos = sorted(jobs[0].keys()) if jobs else campos if "campos" in dir() else []
    bons = []
    for j in jobs:
        loc = (j.get("location") or {}).get("name", "")
        tipo = local_ok(loc, j["title"])
        if tipo and any(t in norm(j["title"]) for t in TERMOS):
            bons.append(f"[{tipo}] {j['title'].strip()} | {loc} | pub {str(j.get('first_published',''))[:10]} | upd {j['updated_at'][:10]}")
    linhas.append(f"## {emp} ({host.split('.')[1]}): total={len(jobs)} no_filtro={len(bons)}")
    linhas += ["   - " + b for b in bons]
linhas.append("invalidos: " + " ".join(invalidos))
linhas.append("campos: " + ", ".join(campos))
open("robo/teste/greenhouse_resultado.txt", "w").write("\n".join(linhas) + "\n")
