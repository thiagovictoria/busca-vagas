"""
TESTE (nao grava nada): separa as vagas do LinkedIn que sao da Gupy.

Descoberta do 1o teste: sem login, o LinkedIn NAO mostra mais o link do botao de candidatura.
A pagina publica so diz se o botao e "Easy Apply" (onsite) ou externo (offsite).

Entao, para cada vaga:
  1. pagina publica da vaga -> easy_apply | externa | desconhecida | bloqueada (429)
  2. externas/sem resposta: pergunta a propria Gupy (mesma busca publica do coletor) se existe
     vaga com esse cargo nessa empresa -> se sim, e da Gupy
  3. compara tambem com as vagas da Gupy ja gravadas no Supabase

Saida: resumo no log + saida/teste_linkedin.json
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

import requests
from jobspy import scrape_jobs

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from banco import Supabase  # noqa: E402
from coletar_vagas import ClienteMCP  # noqa: E402

TERMOS = ["analista de dados", "business intelligence", "economista", "analista financeiro"]
LOCAIS = [("Rio de Janeiro, Brazil", False), ("Belo Horizonte, Brazil", False),
          ("Curitiba, Brazil", False), ("Brazil", True)]
HORAS = int(os.environ.get("HORAS") or 48)
POR_BUSCA = int(os.environ.get("POR_BUSCA") or 25)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0 Safari/537.36", "Accept-Language": "pt-BR,pt;q=0.9"}


def norm(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", t)
    t = re.sub(r"\b(ltda|s a|sa|eireli|grupo|group|brasil|brazil|cia|companhia)\b", " ", re.sub(r"[^a-z0-9]+", " ", t))
    return re.sub(r"\s+", " ", t).strip()


def mesma_empresa(a, b):
    a, b = norm(a), norm(b)
    return bool(a and b and (a == b or a in b or b in a or SequenceMatcher(None, a, b).ratio() >= 0.85))


def mesmo_cargo(a, b):
    return SequenceMatcher(None, norm(a), norm(b)).ratio() >= 0.8


def tipo_botao(job_id, tentativas=3):
    for i in range(tentativas):
        try:
            r = requests.get(f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}", headers=UA, timeout=20)
        except Exception:
            r = None
        if r is not None and r.status_code == 200:
            t = r.text
            if "offsite-apply" in t:
                return "externa"
            if "apply-link-onsite" in t:
                return "easy_apply"
            return "desconhecida"
        time.sleep(8 * (i + 1))
    return "bloqueada"


def buscar_linkedin():
    todas, falhas = {}, 0
    for termo in TERMOS:
        for local, remoto in LOCAIS:
            try:
                df = scrape_jobs(site_name=["linkedin"], search_term=termo, location=local, is_remote=remoto,
                                 hours_old=HORAS, results_wanted=POR_BUSCA, verbose=0)
                for _, j in df.iterrows():
                    todas.setdefault(j["job_url"], {"titulo": j["title"], "empresa": j["company"],
                                                    "local": j["location"], "linkedin": j["job_url"],
                                                    "publicado": str(j["date_posted"])})
                print(f"  {termo!r:24} {local:24} -> {len(df):3}", flush=True)
            except Exception as e:
                falhas += 1
                print(f"  {termo!r:24} {local:24} -> ERRO {str(e)[:120]}", flush=True)
            time.sleep(6)
    return list(todas.values()), falhas


def main():
    print(f"=== TESTE LINKEDIN x GUPY === ultimas {HORAS}h, ate {POR_BUSCA} por busca\n")
    vagas, falhas = buscar_linkedin()
    print(f"\nVagas unicas: {len(vagas)} (buscas com erro: {falhas})\n")

    print("Lendo o botao de cada vaga...", flush=True)
    for i, v in enumerate(vagas, 1):
        v["botao"] = tipo_botao(v["linkedin"].rstrip("/").split("/")[-1])
        time.sleep(2.5)
        if i % 25 == 0:
            print(f"  {i}/{len(vagas)} {dict(Counter(x['botao'] for x in vagas[:i]))}", flush=True)

    gupy_mcp = ClienteMCP()
    print("\nPerguntando a Gupy pelas externas/sem resposta...", flush=True)
    for v in vagas:
        v["gupy_busca"] = None
        if v["botao"] == "easy_apply":
            continue
        termo = re.sub(r"\s+", " ", re.sub(r"[\(\)\[\]|/–-]", " ", v["titulo"]))[:80]
        res = gupy_mcp.buscar({"term": termo, "limit": 50}) or []
        time.sleep(1)
        for g in res:
            if mesma_empresa(v["empresa"], g.get("careerPageName")) and mesmo_cargo(v["titulo"], g.get("name")):
                v["gupy_busca"] = f"{g.get('name')} | {g.get('careerPageName')} | {g.get('jobUrl') or g.get('id')}"
                break

    banco = Supabase()
    desde = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    base = banco.selecionar("vagas", "titulo,empresa", filtros={"plataforma": "eq.gupy", "publicado_em": f"gte.{desde}"})
    for v in vagas:
        v["gupy_base"] = any(mesma_empresa(v["empresa"], g["empresa"]) and mesmo_cargo(v["titulo"], g["titulo"]) for g in base)
        v["e_gupy"] = bool(v["gupy_busca"] or v["gupy_base"])

    n = len(vagas)
    c = Counter(v["botao"] for v in vagas)
    ext = [v for v in vagas if v["botao"] != "easy_apply"]
    print("\n=== RESULTADO ===")
    print(f"Vagas: {n}")
    print(f"Botao: easy_apply={c['easy_apply']} externa={c['externa']} desconhecida={c['desconhecida']} bloqueada(429)={c['bloqueada']}")
    print(f"Externas/sem resposta verificadas na Gupy: {len(ext)}")
    print(f"  achadas pela busca na Gupy: {sum(1 for v in ext if v['gupy_busca'])}")
    print(f"  achadas na base do garimpo: {sum(1 for v in vagas if v['gupy_base'])}")
    print(f"Sairiam por serem da Gupy: {sum(1 for v in vagas if v['e_gupy'])} | ficariam: {sum(1 for v in vagas if not v['e_gupy'])}")
    print(f"  das que ficam: easy_apply={sum(1 for v in vagas if not v['e_gupy'] and v['botao'] == 'easy_apply')} "
          f"outras plataformas={sum(1 for v in vagas if not v['e_gupy'] and v['botao'] != 'easy_apply')}")
    print("\nAmostra das identificadas como Gupy:")
    for v in [v for v in vagas if v["e_gupy"]][:15]:
        print(f"  {v['titulo'][:42]:42} | {str(v['empresa'])[:20]:20} | {v['botao']:11} | {(v['gupy_busca'] or 'base')[:70]}")
    print("\nAmostra das externas que NAO sao Gupy:")
    for v in [v for v in ext if not v["e_gupy"]][:15]:
        print(f"  {v['titulo'][:42]:42} | {str(v['empresa'])[:20]:20} | {v['botao']}")

    os.makedirs("saida", exist_ok=True)
    with open("saida/teste_linkedin.json", "w", encoding="utf-8") as f:
        json.dump(vagas, f, ensure_ascii=False, indent=1, default=str)


if __name__ == "__main__":
    main()
