"""
TESTE (nao grava nada): busca vagas do LinkedIn com o JobSpy e descobre para onde vai o botao
de candidatura de cada uma, para separar as que sao da Gupy.

Para cada vaga:
  1. link_candidatura = job_url_direct do JobSpy (linkedin_fetch_description=True).
     Sem link = Easy Apply (ou o LinkedIn nao informou).
  2. Se o dominio nao for de uma plataforma conhecida, segue os redirecionamentos para achar
     o destino final.
  3. Checagem extra: compara empresa + cargo com as vagas da Gupy ja gravadas no Supabase
     (ultimos 10 dias) para achar repetidas mesmo sem o link.

Saida: resumo no log + saida/teste_linkedin.json (artefato do workflow).
"""

import json
import os
import re
import sys
import time
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from urllib.parse import parse_qs, unquote, urlparse

import requests
from jobspy import scrape_jobs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from banco import Supabase  # noqa: E402

TERMOS = ["analista de dados", "business intelligence", "economista", "analista financeiro"]
LOCAIS = [("Rio de Janeiro, Brazil", False), ("Belo Horizonte, Brazil", False),
          ("Curitiba, Brazil", False), ("Brazil", True)]
HORAS = int(os.environ.get("HORAS", "48"))
POR_BUSCA = int(os.environ.get("POR_BUSCA", "25"))

PLATAFORMAS = {  # trecho do dominio -> nome
    "gupy.io": "gupy", "greenhouse.io": "greenhouse", "lever.co": "lever", "workday": "workday",
    "myworkdayjobs": "workday", "smartrecruiters": "smartrecruiters", "inhire": "inhire",
    "solides": "solides", "vagas.com": "vagas.com", "kenoby": "kenoby", "pandape": "pandape",
    "infojobs": "infojobs", "catho": "catho", "indeed": "indeed", "recrutei": "recrutei",
    "quickin": "quickin", "taqe": "taqe", "breezy": "breezy", "ashbyhq": "ashby",
    "teamtailor": "teamtailor", "successfactors": "successfactors", "oraclecloud": "oracle",
    "icims": "icims", "jobvite": "jobvite", "bamboohr": "bamboohr", "abler": "abler",
    "99jobs": "99jobs", "trampos": "trampos", "programathor": "programathor",
}


def norm(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", t)
    t = re.sub(r"\b(ltda|s\.?a|sa|eireli|me|grupo|group|brasil|brazil)\b", " ", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def plataforma(url):
    if not url:
        return None
    host = urlparse(url).netloc.lower()
    for trecho, nome in PLATAFORMAS.items():
        if trecho in host:
            return nome
    return None


def destino_final(url):
    """Desembrulha ?url= de rastreadores e segue redirecionamentos (curto)."""
    q = parse_qs(urlparse(url).query)
    for k in ("url", "u", "redirect", "target"):
        if k in q and q[k][0].startswith("http"):
            url = unquote(q[k][0])
            break
    if plataforma(url):
        return url
    try:
        r = requests.get(url, allow_redirects=True, timeout=15, stream=True,
                         headers={"User-Agent": "Mozilla/5.0"})
        final = r.url
        r.close()
        return final
    except Exception:
        return url


def buscar():
    todas = {}
    bloqueios = 0
    for termo in TERMOS:
        for local, remoto in LOCAIS:
            t0 = time.time()
            try:
                df = scrape_jobs(site_name=["linkedin"], search_term=termo, location=local,
                                 is_remote=remoto, hours_old=HORAS, results_wanted=POR_BUSCA,
                                 linkedin_fetch_description=True, verbose=0)
                n = 0
                for _, j in df.iterrows():
                    d = {k: (None if (isinstance(v, float) and v != v) else v) for k, v in j.to_dict().items()}
                    todas.setdefault(d["job_url"], d)
                    n += 1
                print(f"  {termo!r:24} {local:24} -> {n:3} vagas ({time.time() - t0:.0f}s)", flush=True)
            except Exception as e:
                bloqueios += 1
                print(f"  {termo!r:24} {local:24} -> ERRO: {str(e)[:150]}", flush=True)
            time.sleep(5)
    return list(todas.values()), bloqueios


def main():
    print(f"=== TESTE LINKEDIN === ultimas {HORAS}h, ate {POR_BUSCA} por busca\n")
    vagas, bloqueios = buscar()

    banco = Supabase()
    desde = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    gupy = banco.selecionar("vagas", "chave_unica,titulo,empresa,link",
                            filtros={"plataforma": "eq.gupy", "publicado_em": f"gte.{desde}"})
    gupy_idx = [(norm(g["empresa"]), norm(g["titulo"]), g) for g in gupy]
    print(f"\nVagas Gupy no Supabase (10 dias) para comparar: {len(gupy)}")

    saida = []
    for v in vagas:
        link = v.get("job_url_direct")
        final = destino_final(link) if link else None
        plat = plataforma(final) or ("outra" if final else None)
        emp, tit = norm(v.get("company")), norm(v.get("title"))
        par = None
        for ge, gt, g in gupy_idx:
            if emp and ge and (emp == ge or emp in ge or ge in emp) and SequenceMatcher(None, tit, gt).ratio() >= 0.85:
                par = g
                break
        saida.append({
            "titulo": v.get("title"), "empresa": v.get("company"), "local": v.get("location"),
            "publicado": str(v.get("date_posted")), "linkedin": v.get("job_url"),
            "link_candidatura": link, "destino_final": final,
            "tipo": "gupy" if plat == "gupy" else (plat if plat else "sem_link"),
            "repetida_gupy": bool(par), "par_gupy": par and f"{par['titulo']} | {par['empresa']}",
            "dominio": urlparse(final).netloc if final else None,
        })

    total = len(saida)
    com_link = sum(1 for s in saida if s["link_candidatura"])
    pelo_link = sum(1 for s in saida if s["tipo"] == "gupy")
    pelo_cruz = sum(1 for s in saida if s["repetida_gupy"])
    so_cruz = sum(1 for s in saida if s["repetida_gupy"] and s["tipo"] != "gupy")
    sairiam = sum(1 for s in saida if s["tipo"] == "gupy" or s["repetida_gupy"])

    print("\n=== RESULTADO ===")
    print(f"Buscas com erro/bloqueio: {bloqueios} de {len(TERMOS) * len(LOCAIS)}")
    print(f"Vagas unicas: {total}")
    print(f"Com link de candidatura externo: {com_link} | sem link (Easy Apply ou nao informado): {total - com_link}")
    print(f"Gupy pelo link: {pelo_link}")
    print(f"Gupy pela comparacao empresa+cargo: {pelo_cruz} (so por ela, sem o link: {so_cruz})")
    print(f"Sairiam por serem da Gupy: {sairiam} | ficariam: {total - sairiam}")
    print("\nDestinos (plataforma):")
    for k, n in Counter(s["tipo"] for s in saida).most_common():
        print(f"  {k:16} {n}")
    print("\nDominios de 'outra':")
    for k, n in Counter(s["dominio"] for s in saida if s["tipo"] == "outra").most_common(25):
        print(f"  {k:40} {n}")
    print("\nAmostra Gupy pelo link:")
    for s in [s for s in saida if s["tipo"] == "gupy"][:8]:
        print(f"  {s['titulo'][:45]:45} | {str(s['empresa'])[:22]:22} | {s['destino_final'][:70]}")
    print("\nAmostra so pela comparacao:")
    for s in [s for s in saida if s["repetida_gupy"] and s["tipo"] != "gupy"][:8]:
        print(f"  {s['titulo'][:45]:45} | {str(s['empresa'])[:22]:22} | tipo={s['tipo']} | {s['par_gupy'][:50]}")

    os.makedirs("saida", exist_ok=True)
    with open("saida/teste_linkedin.json", "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
