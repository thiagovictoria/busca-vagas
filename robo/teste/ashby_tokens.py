"""Teste temporario: valida paineis Ashby e conta vagas no filtro do garimpo."""
import json, sys, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, "robo")
from greenhouse_coletar import classificar_local, termos_do_titulo

CANDIDATOS = """
nubank skydropx doctoralia-brasil docplanner enter-ai cambly Cambly hopper sardine agent elevenlabs canals openai hiya halter
cloudwalk pismo dock creditas loft picpay olist neon cora warren hotmart contaazul conta-azul zup mercadobitcoin buser kovi
alice sami vammo tembici vtex gympass wellhub unico idwall caju flash swile pipefy rdstation omie asaas iugu tractian merama
pier justos magie klavi belvo pluggy stark starkbank transfero vitta petlove livup daki jokr openco rebel carefy
quintoandar ebanx stone inter btgpactual xp c6bank ifood rappi kavak bitso clip konfio nuvemshop tiendanube
deel remote toptal oyster rippling ramp brex mercury plaid notion figma linear vercel supabase posthog anthropic
cohere mistral perplexity scale scaleai harvey ashby multiverse lemon lemoncash ualá uala addi truora
dlocal ebury wise payoneer airwallex nium thunes onafriq paddle tigerdata datatonic emergence leadbank
""".split()

def info(j):
    partes = [j.get("location") or ""] + [(s.get("location") or "") for s in j.get("secondaryLocations") or []]
    pa = ((j.get("address") or {}).get("postalAddress") or {})
    partes.append(pa.get("addressCountry") or "")
    loc = "; ".join(p for p in partes if p)
    if j.get("isRemote") or j.get("workplaceType") == "Remote":
        loc += " (Remote)"
    return loc

def testar(tok):
    url = f"https://api.ashbyhq.com/posting-api/job-board/{tok}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "garimpo"}), timeout=30) as r:
            jobs = json.load(r).get("jobs", [])
    except urllib.error.HTTPError as e:
        return tok, {"status": e.code}
    except Exception as e:
        return tok, {"status": str(e)[:50]}
    bons, brasil = [], 0
    for j in jobs:
        loc = info(j)
        cid, uf, mod, passou = classificar_local(loc, j.get("title"))
        if any(x in loc.lower() for x in ("brazil", "brasil", "rio de janeiro", "curitiba", "belo horizonte", "sao paulo", "são paulo")):
            brasil += 1
        if passou and termos_do_titulo(j.get("title")):
            bons.append(f"{j.get('title')} | {loc[:90]} | pub {str(j.get('publishedAt'))[:10]}")
    return tok, {"status": 200, "total": len(jobs), "brasil": brasil, "bons": bons, "campos": sorted(jobs[0].keys()) if jobs else []}

with ThreadPoolExecutor(8) as ex:
    res = dict(ex.map(testar, list(dict.fromkeys(CANDIDATOS))))
ok = {k: v for k, v in res.items() if v["status"] == 200}
L = [f"Validos: {len(ok)} de {len(res)}", ""]
for k, v in sorted(ok.items(), key=lambda kv: (-len(kv[1]["bons"]), -kv[1]["brasil"])):
    L.append(f"## {k}: total={v['total']} brasil={v['brasil']} no_filtro={len(v['bons'])}")
    L += ["   - " + b for b in v["bons"][:12]]
L += ["", "Invalidos: " + " ".join(f"{k}({v['status']})" for k, v in res.items() if v["status"] != 200)]
L.append("campos: " + ", ".join(next((v["campos"] for v in ok.values() if v["campos"]), [])))
open("robo/teste/ashby_resultado.txt", "w").write("\n".join(L) + "\n")
