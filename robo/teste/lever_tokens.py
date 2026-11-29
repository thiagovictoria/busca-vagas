"""Teste temporario: valida paineis Lever e conta vagas no filtro do garimpo."""
import json, sys, urllib.request, urllib.error
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
sys.path.insert(0, "robo")
from greenhouse_coletar import classificar_local, termos_do_titulo

CANDIDATOS = """
jobgether ciandt oowlish bluelightconsulting coderio swile alimentiv-2 jumpcloud rws
neon picpay creditas olist vtex cloudwalk pismo dock quintoandar loggi ebanx zenvia hotmart contaazul stone gympass
wildlifestudios rappi kovi buser sympla nubank inter c6bank xpinc btgpactual mercadolivre ifood totvs linx
toptal bairesdev encora avenuecode wizeline globant distillery nearsure crossover turing andela jobsity
truelogic lumenalta cloudwalkinc pipefy unico idwall caju flash zup magalu americanas cobli tractian nuvemshop
kavak bitso clip konfio dlocal ualabis uala addi truora belvo merama vammo justos
""".split()
HOSTS = ("https://api.lever.co", "https://api.eu.lever.co")

def local(j):
    c = j.get("categories") or {}
    partes = c.get("allLocations") or [c.get("location") or ""]
    loc = "; ".join(p for p in partes if p)
    if j.get("country"): loc += f"; {j['country']}"
    wt = (j.get("workplaceType") or "").lower()
    if wt == "remote": loc += " (Remote)"
    elif wt == "hybrid": loc += " (Hybrid)"
    return loc

def testar(tok):
    jobs, erro = None, None
    for h in HOSTS:
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{h}/v0/postings/{tok}?mode=json", headers={"User-Agent": "garimpo"}), timeout=60) as r:
                jobs = json.load(r); break
        except urllib.error.HTTPError as e:
            erro = e.code
        except Exception as e:
            erro = str(e)[:40]
    if jobs is None:
        return tok, {"status": erro}
    bons, br = [], 0
    dias = Counter()
    for j in jobs:
        loc = local(j)
        if "brazil" in loc.lower() or "brasil" in loc.lower() or j.get("country") == "BR": br += 1
        cid, uf, mod, passou = classificar_local(loc, j.get("text"))
        if passou and termos_do_titulo(j.get("text")):
            d = datetime.fromtimestamp(j["createdAt"] / 1000, timezone.utc).date() if j.get("createdAt") else None
            dias[str(d)[:7]] += 1
            bons.append(f"{j.get('text')} | {loc[:70]} | criada {d}")
    return tok, {"status": 200, "total": len(jobs), "brasil": br, "bons": bons, "meses": dict(sorted(dias.items())[-4:]),
                 "campos": sorted(jobs[0].keys()) if jobs else []}

with ThreadPoolExecutor(6) as ex:
    res = dict(ex.map(testar, list(dict.fromkeys(CANDIDATOS))))
ok = {k: v for k, v in res.items() if v["status"] == 200}
L = [f"Validos: {len(ok)} de {len(res)}", ""]
for k, v in sorted(ok.items(), key=lambda kv: (-len(kv[1]["bons"]), -kv[1]["brasil"])):
    L.append(f"## {k}: total={v['total']} brasil={v['brasil']} no_filtro={len(v['bons'])} por_mes_de_criacao={v['meses']}")
    L += ["   - " + b for b in sorted(v["bons"], key=lambda b: b.split("criada ")[-1], reverse=True)[:15]]
L += ["", "Invalidos: " + " ".join(f"{k}({v['status']})" for k, v in res.items() if v["status"] != 200)]
L.append("campos: " + ", ".join(next((v["campos"] for v in ok.values() if v["campos"]), [])))
open("robo/teste/lever_resultado.txt", "w").write("\n".join(L) + "\n")
