"""Diagnostico: o que a pagina publica de cada vaga do LinkedIn diz sobre o botao de candidatura."""
import re, time, html
from urllib.parse import unquote
import requests
from jobspy import scrape_jobs

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8"}
df = scrape_jobs(site_name=["linkedin"], search_term="analista de dados", location="Rio de Janeiro, Brazil",
                 hours_old=72, results_wanted=15, verbose=0)
ids = [u.rstrip("/").split("/")[-1] for u in df["job_url"]]
print("ids:", len(ids))
for jid in ids:
    for nome, url in (("guest", f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{jid}"),
                      ("view", f"https://www.linkedin.com/jobs/view/{jid}")):
        try:
            r = requests.get(url, headers=UA, timeout=20)
        except Exception as e:
            print(jid, nome, "ERRO", e); continue
        t = r.text
        m = re.search(r'id="applyUrl"[^>]*>\s*<!--"?(.*?)"?-->', t, re.S)
        ext = unquote(m.group(1)) if m else None
        alvo = re.search(r'[?&]url=([^&"]+)', ext or "")
        print(f"{jid} {nome:5} {r.status_code} len={len(t):6} applyUrl={'S' if m else 'N'} "
              f"externalApply={'externalApply' in t} offsite={'offsite' in t.lower()} "
              f"easy={'easy apply' in t.lower() or 'candidatura simplificada' in t.lower()} gupy={'gupy' in t.lower()}"
              f" -> {(unquote(alvo.group(1)) if alvo else ext or '')[:110]}", flush=True)
        if nome == "guest" and not m:
            for k in ("apply", "candidat"):
                for mm in list(re.finditer(k, t, re.I))[:3]:
                    print("     ..", html.unescape(t[max(0, mm.start()-80):mm.start()+120]).replace("\n", " ")[:200])
        time.sleep(3)
