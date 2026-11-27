"""
Garimpo - notebook (Acer): le o link do botao "Candidatar-se" das vagas do LinkedIn.

Roda de hora em hora (cron). A cada rodada:
  1. Pega na fila (funcao linkedin-fila do Supabase) as vagas com botao externo ainda sem link.
  2. Abre cada vaga no navegador LOGADO, com pausas variadas, e le o link do botao
     "Candidatar-se no site da empresa". Nao clica em nada.
  3. Devolve os links para a fila (que marca quais sao da Gupy).
Avisa no Telegram se o login do LinkedIn expirar ou se o link deixar de aparecer na maioria das vagas.

Arquivos (na pasta ~/garimpo):
  linkedin_links.py    este script
  config.env           ACER_TOKEN=...  (segredo do notebook; o mesmo valor do secret ACER_TOKEN no GitHub)
  perfil_navegador/    login do LinkedIn (so neste notebook)
  linkedin_links.log   historico das rodadas

Uso:
  uv run python linkedin_links.py           rodada normal (o cron chama assim)
  uv run python linkedin_links.py --login   abre o navegador para voce entrar no LinkedIn
"""

import html
import os
import random
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import requests
from playwright.sync_api import sync_playwright

PASTA = Path(__file__).resolve().parent
PERFIL = PASTA / "perfil_navegador"
CONFIG = PASTA / "config.env"
FILA = "https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/linkedin-fila"
HORARIO = range(8, 23)          # so roda entre 08h e 22h59, como uma pessoa
PAUSA = (8, 20)                 # segundos entre uma vaga e outra


def log(msg):
    print(f"{datetime.now():%d/%m %H:%M:%S}  {msg}", flush=True)


def token():
    for linha in CONFIG.read_text().splitlines() if CONFIG.exists() else []:
        if linha.strip().startswith("ACER_TOKEN="):
            return linha.split("=", 1)[1].strip()
    sys.exit("Falta o arquivo config.env com ACER_TOKEN=... (veja as instrucoes).")


def fila(cab):
    r = requests.get(FILA, headers=cab, timeout=60)
    r.raise_for_status()
    return r.json()


def enviar(cab, resultados):
    if resultados:
        r = requests.post(FILA, headers=cab, json={"resultados": resultados}, timeout=60)
        log(f"gravados na fila: {r.json().get('gravados') if r.ok else 'ERRO ' + str(r.status_code)}")


def limpar(u):
    u = u.replace("\\u002F", "/").replace("\\/", "/")
    u = html.unescape(unquote(u)) if "%3A%2F%2F" in u else html.unescape(u)
    q = parse_qs(urlparse(u).query)
    if "linkedin.com" in u and "url" in q:
        u = q["url"][0]
    return u


def achar_link(texto):
    for p in (r'linkedin\.com/safety/go/?\?url=([^"&\'\s]+)',
              r'"companyApplyUrl"\s*:\s*"([^"]+)"',
              r'externalApply/[^"\'\s]*?[?&]url=([^"&\'\s]+)'):
        m = re.search(p, texto or "")
        if m:
            return limpar(m.group(1))
    return None


def ler_botao(pag):
    botao = pag.eval_on_selector_all(
        "a[aria-label*='site da empresa'], a[aria-label*='company website']",
        "els => els.map(e => e.href).join(' ')")
    outros = pag.eval_on_selector_all("a[href*='safety/go'], a[href*='externalApply']",
                                      "els => els.map(e => e.href).join(' ')")
    return achar_link(botao) or achar_link(outros)


def logado(pag):
    pag.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=120000)
    time.sleep(5)
    return not any(x in pag.url for x in ("login", "authwall", "checkpoint", "signup", "uas/"))


def main():
    modo_login = "--login" in sys.argv
    if not modo_login and datetime.now().hour not in HORARIO:
        return
    cab = {"x-acer-token": token()}
    vagas = [] if modo_login else fila(cab)
    if not modo_login and not vagas:
        log("fila vazia")
        return
    log(f"{len(vagas)} vagas na fila")

    with sync_playwright() as pw:
        nav = pw.chromium.launch_persistent_context(
            str(PERFIL), headless=not os.environ.get("DISPLAY"), locale="pt-BR",
            viewport={"width": 1280, "height": 800}, timeout=600000, args=["--disable-gpu"])
        pag = nav.pages[0] if nav.pages else nav.new_page()
        try:
            if not logado(pag):
                if modo_login:
                    input(">>> Entre no LinkedIn na janela que abriu e, quando o feed aparecer, aperte Enter aqui... ")
                else:
                    log("LOGIN EXPIRADO - avisando no Telegram")
                    requests.post(FILA, headers=cab, json={"aviso": "login_expirado"}, timeout=60)
                    return
            if modo_login:
                log("login ok")
                return

            resultados, achados = [], 0
            for i, v in enumerate(vagas, 1):
                link, erro = None, None
                try:
                    pag.goto(v["link_linkedin"], wait_until="domcontentloaded", timeout=120000)
                    time.sleep(random.uniform(5, 9))
                    link = ler_botao(pag) or achar_link(pag.content())
                except Exception as e:
                    erro = str(e)[:200]
                dom = urlparse(link).netloc if link else "-"
                log(f"[{i}/{len(vagas)}] {'GUPY' if 'gupy.io' in dom else ('ok  ' if link else 'SEM ')} "
                    f"{(v.get('titulo') or '')[:40]:40} | {dom}")
                resultados.append({"job_id": v["job_id"], "link": link, "erro": erro})
                achados += bool(link)
                if len(resultados) >= 10:
                    enviar(cab, resultados)
                    resultados = []
                time.sleep(random.uniform(*PAUSA))
            enviar(cab, resultados)
            log(f"fim: link encontrado em {achados} de {len(vagas)}")
            if len(vagas) >= 5 and achados < len(vagas) * 0.5:   # algo mudou no botao: avisa no Telegram
                requests.post(FILA, headers=cab, timeout=60,
                              json={"aviso": "botao_mudou", "achados": achados, "total": len(vagas)})
        finally:
            nav.close()


if __name__ == "__main__":
    main()
