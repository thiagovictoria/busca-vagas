"""
Coleta LinkedIn (sem login) - roda no GitHub junto com a coleta da Gupy, de hora em hora.

1. Faz as MESMAS buscas do garimpo (termos x Rio/Curitiba/BH/remoto) na busca publica do LinkedIn,
   vagas das ultimas HORAS_BUSCA horas.
2. Grava as vagas novas na tabela linkedin_vagas (separada do painel).
3. Para cada vaga nova, le a pagina publica e anota o tipo do botao:
   easy_apply (Candidatura simplificada) | externa (Candidatar-se no site da empresa) | desconhecida.
O link de destino do botao so aparece logado: quem preenche e o notebook (robo/acer/linkedin_links.py).
"""

import html
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from banco import Supabase, filtro_em  # noqa: E402
from coletar_vagas import TERMOS  # noqa: E402  (mesmos termos da coleta Gupy)

LOCAIS = [  # (consulta, location do LinkedIn, remoto)
    ("rio", "Rio de Janeiro, Brazil", False),
    ("curitiba", "Curitiba, Brazil", False),
    ("bh", "Belo Horizonte, Brazil", False),
    ("remoto", "Brazil", True),
]
HORAS_BUSCA = int(os.environ.get("LINKEDIN_HORAS") or 48)
PAGINAS = 2           # 25 vagas por pagina
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0 Safari/537.36", "Accept-Language": "pt-BR,pt;q=0.9"}
BASE = "https://www.linkedin.com/jobs-guest/jobs/api"


def pegar(url, tentativas=3):
    for i in range(tentativas):
        try:
            r = requests.get(url, headers=UA, timeout=25)
            if r.status_code == 200:
                return r.text
        except requests.RequestException:
            pass
        time.sleep(10 * (i + 1))
    return None


def limpo(t):
    return html.unescape(re.sub(r"<[^>]+>", "", t or "")).strip()


def buscar():
    vagas = {}
    falhas = 0
    for termo in TERMOS:
        for consulta, local, remoto in LOCAIS:
            for pagina in range(PAGINAS):
                url = (f"{BASE}/seeMoreJobPostings/search?keywords={quote(termo)}&location={quote(local)}"
                       f"&f_TPR=r{HORAS_BUSCA * 3600}&start={pagina * 25}" + ("&f_WT=2" if remoto else ""))
                txt = pegar(url)
                if txt is None:
                    falhas += 1
                    break
                cartoes = re.split(r"<li[ >]", txt)[1:]
                for c in cartoes:
                    jid = re.search(r"urn:li:jobPosting:(\d+)", c)
                    if not jid:
                        continue
                    jid = jid.group(1)
                    data = re.search(r'datetime="([0-9-]+)"', c)
                    vagas.setdefault(jid, {
                        "job_id": jid,
                        "titulo": limpo((re.search(r'base-search-card__title[^>]*>(.*?)</h3>', c, re.S) or [None, ""])[1]),
                        "empresa": limpo((re.search(r'base-search-card__subtitle[^>]*>(.*?)</h4>', c, re.S) or [None, ""])[1]),
                        "local": limpo((re.search(r'job-search-card__location[^>]*>(.*?)</span>', c, re.S) or [None, ""])[1]),
                        "remoto": remoto,
                        "publicado_em": f"{data.group(1)}T00:00:00-03:00" if data else None,
                        "termo": termo,
                        "consulta": consulta,
                        "link_linkedin": f"https://www.linkedin.com/jobs/view/{jid}/",
                    })
                if len(cartoes) < 25:
                    break
                time.sleep(2)
            time.sleep(3)
    return list(vagas.values()), falhas


def tipo_botao(jid):
    txt = pegar(f"{BASE}/jobPosting/{jid}", tentativas=2)
    if txt is None:
        return None
    if "offsite-apply" in txt:
        return "externa"
    if "apply-link-onsite" in txt:
        return "easy_apply"
    return "desconhecida"


def main():
    banco = Supabase()
    vagas, falhas = buscar()
    print(f"LinkedIn: {len(vagas)} vagas unicas nas buscas ({falhas} buscas falharam)")
    if not vagas:
        return

    ids = [v["job_id"] for v in vagas]
    ja = set()
    for i in range(0, len(ids), 150):
        ja |= {l["job_id"] for l in banco.selecionar("linkedin_vagas", "job_id",
                                                      filtros={"job_id": filtro_em(ids[i:i + 150])})}
    novas = [v for v in vagas if v["job_id"] not in ja]
    print(f"LinkedIn: {len(novas)} vagas novas")

    for v in novas:
        v["tipo_botao"] = tipo_botao(v["job_id"])
        time.sleep(1.5)
    banco.upsert("linkedin_vagas", novas, conflito="job_id", ignorar_existentes=True)

    # vagas antigas cujo botao ainda nao foi lido (bloqueio na hora anterior)
    pendentes = banco.selecionar("linkedin_vagas", "job_id", filtros={
        "tipo_botao": "is.null",
        "encontrado_em": f"gte.{(datetime.now(timezone.utc) - timedelta(days=3)).isoformat()}"})[:40]
    for p in pendentes:
        t = tipo_botao(p["job_id"])
        if t:
            banco.atualizar("linkedin_vagas", {"job_id": f"eq.{p['job_id']}"}, {"tipo_botao": t})
        time.sleep(1.5)

    from collections import Counter
    print("LinkedIn: botoes das novas:", dict(Counter(v["tipo_botao"] for v in novas)))


if __name__ == "__main__":
    main()
