"""Teste temporario: valida tokens Greenhouse e conta vagas no Brasil/remoto."""
import json, re, unicodedata, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

CANDIDATOS = """
nubank stone stonepagamentos stoneco ifood quintoandar creditas loft ebanx wildlifestudios
picpay xpinc xpinvestimentos btgpactual c6bank bancointer inter olist vtex cloudwalk pismo
dock hotmart gympass wellhub zenvia rdstation contabilizei madeiramadeira pipefy neon
willbank cora warren nuvemshop tiendanube contaazul totvs ambev globo incognia unico
sympla zup cielo getnet mercadobitcoin buser loggi frete cargox kovi petlove dasa
alice sami vittude zenklub conexasaude afya arco descomplica stoodi passei
mercadolibre mercadolivre rappi kavak clip bitso nuvem jusbrasil ebanxbr
blip take takeblip sanar 99 dlocal paypal stripe datadog mongodb databricks gitlab
canonical okta twilio airbnb doordash cloudflare elastic hashicorp confluent
remote deel toptal automattic shopify wise revolut n26 nubankbr nu
thoughtworks ciandt cit stefanini accenture globant endava encora
zapsign vindi asaas iugu pagarme pagseguro pagbank ebanxpay omie conta
gupy kenoby solides vagas catho
justos azos pier minuto mutant ultragaz raizen vale
""".split()

TERMOS = ["economista", "dados", "data", "bi", "business intelligence", "financeiro",
          "financ", "fp&a", "planejamento", "econ", "analytics", "analista", "analyst"]
LOCAIS = ["rio de janeiro", "curitiba", "belo horizonte", "brazil", "brasil", "remote",
          "remoto", "latam", "latin america", "sao paulo"]

def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return s.lower()

def testar(tok):
    url = f"https://boards-api.greenhouse.io/v1/boards/{tok}/jobs"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "garimpo"}), timeout=20) as r:
            jobs = json.load(r).get("jobs", [])
    except urllib.error.HTTPError as e:
        return tok, {"status": e.code}
    except Exception as e:
        return tok, {"status": str(e)[:60]}
    br, alvo = [], []
    for j in jobs:
        loc = norm((j.get("location") or {}).get("name"))
        t = norm(j.get("title"))
        if any(l in loc for l in LOCAIS):
            br.append(j)
            if any(re.search(r"\b" + re.escape(x), t) for x in TERMOS):
                alvo.append(f"{j.get('title')} | {(j.get('location') or {}).get('name')} | {j.get('updated_at','')[:10]}")
    return tok, {"status": 200, "total": len(jobs), "br_remoto": len(br), "alvo": alvo[:15], "n_alvo": len(alvo)}

with ThreadPoolExecutor(8) as ex:
    res = dict(ex.map(testar, sorted(set(CANDIDATOS))))

ok = {k: v for k, v in res.items() if v["status"] == 200}
linhas = [f"Validos: {len(ok)} de {len(res)}", ""]
for k, v in sorted(ok.items(), key=lambda kv: -kv[1]["n_alvo"]):
    linhas.append(f"## {k}: total={v['total']} br/remoto={v['br_remoto']} alvo={v['n_alvo']}")
    linhas += ["   - " + a for a in v["alvo"]]
linhas += ["", "Invalidos: " + " ".join(f"{k}({v['status']})" for k, v in res.items() if v["status"] != 200)]
open("robo/teste/greenhouse_resultado.txt", "w").write("\n".join(linhas) + "\n")
print("\n".join(linhas))
