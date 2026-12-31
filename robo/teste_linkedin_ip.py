"""
Teste unico (nao grava nada): o LinkedIn deixa este servidor (GitHub) abrir a busca publica?
Faz poucos pedidos, espacados, imitando um Firefox. Mostra o codigo HTTP e quantas vagas vieram.
"""
import re
import time

from curl_cffi import requests as curl

BUSCA = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
VAGA = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{}"
UNIDADES = [
    ("analista de dados", "Rio de Janeiro, Brasil"),
    ("analista de negocios", "Curitiba, Parana, Brasil"),
    ("analista financeiro", "Belo Horizonte, Minas Gerais, Brasil"),
    ("economista", "Rio de Janeiro, Brasil"),
    ("business intelligence", "Curitiba, Parana, Brasil"),
]

s = curl.Session(impersonate="firefox", timeout=60)
s.headers.update({"accept-language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7"})
primeiro_id = None
ok = bloqueio = 0
for termo, local in UNIDADES:
    r = s.get(BUSCA, params={"keywords": termo, "location": local, "f_TPR": "r3600", "start": 0})
    ids = re.findall(r'data-entity-urn="urn:li:jobPosting:(\d+)"', r.text)
    print(f"busca [{termo} | {local}] -> HTTP {r.status_code} | vagas na pagina: {len(set(ids))}", flush=True)
    if r.status_code == 200:
        ok += 1
        primeiro_id = primeiro_id or (ids[0] if ids else None)
    else:
        bloqueio += 1
    time.sleep(20)
if primeiro_id:
    r = s.get(VAGA.format(primeiro_id))
    botao = re.search(r"apply-button[^>]*>\s*([^<]{3,40})", r.text)
    print(f"pagina da vaga {primeiro_id} -> HTTP {r.status_code} | {len(r.text)} bytes | botao: {botao.group(1).strip() if botao else 'nao apareceu'}")
print(f"RESUMO: {ok} buscas ok, {bloqueio} bloqueadas")
