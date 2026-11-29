"""Teste temporario: valida paineis Lever e conta vagas no filtro do garimpo."""
import json, sys, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, "robo")
from greenhouse_coletar import classificar_local, termos_do_titulo

CANDIDATOS = """
jobgether ciandt oowlish bluelightconsulting bv bancobv granado grupogranado lev jumpcloud neon neonpagamentos
cloudwalk creditas loft olist picpay pismo dock zup hotmart contaazul conta-azul ebanx stone quintoandar vtex
gympass wellhub unico idwall caju flash swile pipefy rdstation omie asaas iugu tractian merama nuvemshop
tiendanube mercadolibre kavak rappi bitso clip konfio ualá uala addi truora belvo dlocal ebury payoneer
globo grupoglobo ambev natura boticario grupoboticario magalu luizalabs americanas b3 localiza movida
vivo tim claro oi petrobras vale suzano gerdau embraer raizen cosan rumo ultrapar ultragaz cielo getnet
xp xpinc btg btgpactual itau bradesco santander sicredi sicoob c6bank inter nubank original bancooriginal
sami alice qsaude dasa fleury hapvida rededor amil sulamerica porto portoseguro
toptal deel remote crossover turing andela bairesdev bairesdev-latam wizeline globant encora endava
thoughtworks stefanini accenture capgemini everis ntt nttdata zallpy ilegra dbserver
spotify netflix palantir shopify mercadopago
""".split()

def loc_de(p):
    c = p.get("categories") or {}
    partes = (c.get("allLocations") or []) or [c.get("location") or ""]
    loc = "; ".join(x for x in partes if x)
    if p.get("country"):
        loc += f"; {p['country']}"
    if p.get("workplaceType") == "remote":
        loc += " (Remote)"
    elif p.get("workplaceType") == "hybrid":
        loc += " (Hybrid)"
    return loc

def testar(tok):
    for host in ("api.lever.co", "api.eu.lever.co"):
        url = f"https://{host}/v0/postings/{tok}?mode=json"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "garimpo"}), timeout=40) as r:
                jobs = json.load(r)
            break
        except urllib.error.HTTPError as e:
            err = e.code
        except Exception as e:
            err = str(e)[:40]
    else:
        return tok, {"status": err}
    bons, brasil = [], 0
    for j in jobs:
        loc = loc_de(j)
        cid, uf, mod, passou = classificar_local(loc, j.get("text"))
        if any(x in loc.lower() for x in ("brazil", "brasil", "rio de janeiro", "curitiba", "belo horizonte", "sao paulo", "são paulo", "; br")):
            brasil += 1
        if passou and termos_do_titulo(j.get("text")):
            bons.append(f"{j.get('text')} | {loc[:90]} | {j.get('createdAt')}")
    return tok, {"status": 200, "host": host, "total": len(jobs), "brasil": brasil, "bons": bons,
                 "campos": sorted(jobs[0].keys()) if jobs else []}

with ThreadPoolExecutor(8) as ex:
    res = dict(ex.map(testar, list(dict.fromkeys(CANDIDATOS))))
ok = {k: v for k, v in res.items() if v["status"] == 200}
L = [f"Validos: {len(ok)} de {len(res)}", ""]
for k, v in sorted(ok.items(), key=lambda kv: (-len(kv[1]["bons"]), -kv[1]["brasil"])):
    L.append(f"## {k} ({v['host']}): total={v['total']} brasil={v['brasil']} no_filtro={len(v['bons'])}")
    L += ["   - " + b for b in v["bons"][:12]]
L += ["", "Invalidos: " + " ".join(f"{k}({v['status']})" for k, v in res.items() if v["status"] != 200)]
L.append("campos: " + ", ".join(next((v["campos"] for v in ok.values() if v["campos"]), [])))
open("robo/teste/lever_resultado.txt", "w").write("\n".join(L) + "\n")
