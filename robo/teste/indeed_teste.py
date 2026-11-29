"""Teste temporario (so leitura): Indeed Brasil via JobSpy, a partir do GitHub."""
import time
from collections import Counter
import pandas as pd
from jobspy import scrape_jobs

TERMOS = ["analista de dados", "economista", "analista financeiro", "business intelligence"]
LOCAIS = [("Rio de Janeiro, RJ", False), ("Curitiba, PR", False), ("Belo Horizonte, MG", False), ("Brasil", True)]
L, todas = [], []
for termo in TERMOS:
    for local, remoto in LOCAIS:
        t0 = time.time()
        try:
            df = scrape_jobs(site_name=["indeed"], search_term=termo, location=local, country_indeed="Brazil",
                             is_remote=remoto, hours_old=72, results_wanted=50, description_format="markdown",
                             verbose=0)
            n = len(df)
            L.append(f"OK   {termo!r:28} {local:20} remoto={remoto!s:5} -> {n:3} vagas em {time.time()-t0:4.1f}s")
            if n:
                df["_termo"], df["_local"] = termo, local
                todas.append(df)
        except Exception as e:
            L.append(f"ERRO {termo!r:28} {local:20} -> {type(e).__name__}: {str(e)[:150]}")
        time.sleep(3)

if todas:
    d = pd.concat(todas, ignore_index=True)
    L += ["", f"Total linhas: {len(d)} | unicas por job_url: {d['job_url'].nunique()}",
          f"Colunas: {', '.join(d.columns)}",
          f"date_posted preenchido: {d['date_posted'].notna().sum()} | descricao preenchida: {d['description'].notna().sum()}",
          f"is_remote: {dict(Counter(d['is_remote'].astype(str)))}",
          f"datas: {dict(sorted(Counter(d['date_posted'].astype(str)).items()))}",
          f"locais mais comuns: {Counter(d['location'].astype(str)).most_common(12)}", "", "Amostra (unicas):"]
    for _, r in d.drop_duplicates("job_url").head(40).iterrows():
        L.append(f" - {r['title']} | {r['company']} | {r['location']} | remoto={r['is_remote']} | {r['date_posted']} | "
                 f"desc={len(str(r['description'] or ''))} | {r['job_url']}")
open("robo/teste/indeed_resultado.txt", "w").write("\n".join(L) + "\n")
print("\n".join(L))
