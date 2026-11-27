"""
Diagnostico do 429 do LinkedIn (Acer). Faz POUCOS pedidos (8), com pausa de 20 s entre eles,
e mostra qual combinacao o LinkedIn aceita. Nao usa login e nao grava nada.

Uso:  cd ~/garimpo && uv run python diagnostico_429.py
"""

import time

import requests
from curl_cffi import requests as curl

BASE = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
SIMPLES = {"keywords": "economista", "location": "Brazil"}
FILTROS = {"keywords": "economista", "location": "Brazil", "f_TPR": "r10800", "f_JT": "F,C", "start": 0}
UA_FIREFOX = "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0"


def testar(nome, fazer):
    try:
        r = fazer()
        n = r.text.count("base-search-card")
        print(f"{nome:<48} -> HTTP {r.status_code} | vagas na pagina: {n}", flush=True)
    except Exception as e:
        print(f"{nome:<48} -> ERRO {str(e)[:80]}", flush=True)
    time.sleep(20)


ff = curl.Session(impersonate="firefox", timeout=60)
ch = curl.Session(impersonate="chrome", timeout=60)

testar("1 requests do Python, busca simples", lambda: requests.get(BASE, params=SIMPLES, timeout=60))
testar("2 requests do Python + user-agent Firefox", lambda: requests.get(
    BASE, params=SIMPLES, headers={"user-agent": UA_FIREFOX}, timeout=60))
testar("3 curl Firefox, busca simples", lambda: ff.get(BASE, params=SIMPLES))
testar("4 curl Firefox, com filtros do robo", lambda: ff.get(BASE, params=FILTROS))
testar("5 curl Chrome, busca simples", lambda: ch.get(BASE, params=SIMPLES))
testar("6 curl Chrome, com filtros do robo", lambda: ch.get(BASE, params=FILTROS))
testar("7 curl Firefox, pagina de busca do site", lambda: ff.get("https://www.linkedin.com/jobs/search?keywords=economista&location=Brasil"))
testar("8 curl Firefox, busca simples de novo", lambda: ff.get(BASE, params=SIMPLES))
print("fim")
