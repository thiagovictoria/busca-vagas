"""
Garimpo - notebook (Acer): abre, LOGADO, cada vaga do LinkedIn aprovada pela coleta e grava:
  - Gupy (botao leva a *.gupy.io)      -> marca como Gupy e para (nenhuma outra analise)
  - botao externo (nao Gupy)           -> link do botao + hora de publicacao + modalidade
  - Candidatura simplificada           -> hora de publicacao + modalidade
Nao clica em nada. Pausas variadas entre as vagas.

Roda de segunda a sexta, 09h20-21h20 (cron), 20 min depois de cada coleta.
Avisa no Telegram se: o login expirar, o botao ou a hora deixarem de ser reconhecidos, ou o script der erro.

Arquivos (pasta ~/garimpo):
  linkedin_links.py    este script
  config.env           ACER_TOKEN=...  (mesmo valor do secret ACER_TOKEN no GitHub)
  perfil_navegador/    login do LinkedIn (so neste notebook)
  linkedin_links.log   historico das rodadas

Uso:
  uv run python linkedin_links.py            rodada normal (o cron chama assim)
  uv run python linkedin_links.py --agora    roda mesmo fora do horario (teste)
  uv run python linkedin_links.py --login    abre o navegador para voce entrar no LinkedIn
"""

import html
import os
import random
import re
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import requests
from playwright.sync_api import sync_playwright

PASTA = Path(__file__).resolve().parent
PERFIL = PASTA / "perfil_navegador"
CONFIG = PASTA / "config.env"
FILA = "https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/linkedin-fila"
BRT = timezone(timedelta(hours=-3))
PAUSA = (8, 20)                 # segundos entre uma vaga e outra


def log(msg):
    print(f"{datetime.now():%d/%m %H:%M:%S}  {msg}", flush=True)


def token():
    for linha in CONFIG.read_text().splitlines() if CONFIG.exists() else []:
        if linha.strip().startswith("ACER_TOKEN="):
            return linha.split("=", 1)[1].strip()
    sys.exit("Falta o arquivo config.env com ACER_TOKEN=... (veja as instrucoes).")


def post(cab, corpo):
    try:
        return requests.post(FILA, headers=cab, json=corpo, timeout=60)
    except requests.RequestException as e:
        log(f"falha ao falar com a fila: {e}")


# ---------- leitura da pagina (logado) ----------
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


def botao(pag):
    """('externa', link) | ('easy_apply', None) | ('desconhecida', None)"""
    hrefs = pag.eval_on_selector_all(
        "a[aria-label*='site da empresa'], a[aria-label*='company website']",
        "els => els.map(e => e.href).join(' ')")
    link = achar_link(hrefs)
    if link:
        return "externa", link
    simplificada = pag.eval_on_selector_all(
        "button[aria-label*='Candidatura simplificada'], button[aria-label*='Easy Apply'], "
        "a[aria-label*='Candidatura simplificada'], a[aria-label*='Easy Apply']", "els => els.length")
    if simplificada:
        return "easy_apply", None
    outros = pag.eval_on_selector_all("a[href*='safety/go'], a[href*='externalApply']",
                                      "els => els.map(e => e.href).join(' ')")
    link = achar_link(outros)
    return ("externa", link) if link else ("desconhecida", None)


SEGUNDOS = {"minuto": 60, "minute": 60, "hora": 3600, "hour": 3600, "dia": 86400, "day": 86400,
            "semana": 604800, "week": 604800, "mes": 2592000, "month": 2592000}


def hora_publicacao(pag, respostas):
    """(iso, 'exata'|'aproximada') ou (None, None)."""
    for texto in respostas + [pag.content()]:
        m = re.search(r'(?:original)?[Ll]istedAt(?:&quot;|")\s*:\s*(\d{13})', texto)
        if m:
            return datetime.fromtimestamp(int(m.group(1)) / 1000, BRT).isoformat(), "exata"
    topo = pag.evaluate("() => (document.querySelector('main') || document.body).innerText.slice(0, 1500)")
    m = re.search(r"h[áa]\s+(\d+)\s+(minuto|hora|dia|semana|m[eê]s)|(\d+)\s+(minute|hour|day|week|month)s?\s+ago",
                  topo, re.I)
    if m:
        n = int(m.group(1) or m.group(3))
        unidade = (m.group(2) or m.group(4)).lower().replace("ê", "e")
        return (datetime.now(BRT) - timedelta(seconds=n * SEGUNDOS[unidade])).isoformat(), "aproximada"
    return None, None


def modalidade(pag):
    return pag.evaluate("""() => {
        const ok = /^(✓\\s*)?(Presencial|Híbrido|Hibrido|Remoto|On-site|Hybrid|Remote)$/i;
        for (const e of document.querySelectorAll('button, span, li')) {
            const t = (e.innerText || '').trim();
            if (ok.test(t)) return t.replace(/^✓\\s*/, '');
        }
        return null; }""")


def logado(pag):
    pag.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded", timeout=120000)
    time.sleep(5)
    return not any(x in pag.url for x in ("login", "authwall", "checkpoint", "signup", "uas/"))


def guardar_resposta(lista, r):
    if "voyager/api" in r.url and r.ok:
        try:
            lista.append(r.text())
        except Exception:
            pass


# ---------- rodada ----------
def rodada(cab, modo_login):
    vagas = [] if modo_login else requests.get(FILA, headers=cab, timeout=60).json()
    if not modo_login and not vagas:
        log("fila vazia")
        return
    log(f"{len(vagas)} vagas na fila")

    with sync_playwright() as pw:
        nav = pw.chromium.launch_persistent_context(
            str(PERFIL), headless=not os.environ.get("DISPLAY"), locale="pt-BR",
            viewport={"width": 1280, "height": 800}, timeout=600000, args=["--disable-gpu"])
        pag = nav.pages[0] if nav.pages else nav.new_page()
        respostas = []
        pag.on("response", lambda r: guardar_resposta(respostas, r))
        try:
            if not logado(pag):
                if modo_login:
                    input(">>> Entre no LinkedIn na janela que abriu e, quando o feed aparecer, aperte Enter aqui... ")
                else:
                    log("LOGIN EXPIRADO - avisando no Telegram")
                    post(cab, {"aviso": "login_expirado"})
                    return
            if modo_login:
                log("login ok")
                return

            lote, cont = [], {"gupy": 0, "externa": 0, "easy_apply": 0, "desconhecida": 0, "sem_hora": 0}
            for i, v in enumerate(vagas, 1):
                r = {"job_id": v["job_id"]}
                try:
                    respostas.clear()
                    pag.goto(v["link_linkedin"], wait_until="domcontentloaded", timeout=120000)
                    time.sleep(random.uniform(5, 9))
                    tipo, link = botao(pag)
                    if link and urlparse(link).netloc.lower().endswith("gupy.io"):
                        tipo = "gupy"                      # Gupy: para aqui, nenhuma outra analise
                    r.update({"tipo": tipo, "link": link})
                    if tipo in ("externa", "easy_apply"):
                        hora, fonte = hora_publicacao(pag, list(respostas))
                        r.update({"publicado_em": hora, "hora_fonte": fonte, "modalidade": modalidade(pag)})
                        cont["sem_hora"] += hora is None
                except Exception as e:
                    r.update({"tipo": "desconhecida", "erro": str(e)[:200]})
                cont[r["tipo"]] += 1
                log(f"[{i}/{len(vagas)}] {r['tipo']:12} {(v.get('titulo') or '')[:38]:38} | "
                    f"{urlparse(r.get('link') or '').netloc or '-'} | {r.get('hora_fonte') or '-'} | "
                    f"{r.get('modalidade') or '-'}")
                lote.append(r)
                if len(lote) >= 10:
                    resp = post(cab, {"resultados": lote})
                    log(f"gravados: {resp.json().get('gravados') if resp is not None and resp.ok else 'ERRO'}")
                    lote = []
                time.sleep(random.uniform(*PAUSA))
            if lote:
                resp = post(cab, {"resultados": lote})
                log(f"gravados: {resp.json().get('gravados') if resp is not None and resp.ok else 'ERRO'}")
            log(f"fim: {cont}")

            total = len(vagas)
            if total >= 5 and cont["desconhecida"] > total * 0.5:
                post(cab, {"aviso": "botao_mudou", "falhas": cont["desconhecida"], "total": total})
            lidas = cont["externa"] + cont["easy_apply"]
            if lidas >= 5 and cont["sem_hora"] > lidas * 0.5:
                post(cab, {"aviso": "hora_mudou", "falhas": cont["sem_hora"], "total": lidas})
        finally:
            nav.close()


def main():
    modo_login = "--login" in sys.argv
    agora = datetime.now(BRT)
    if not modo_login and "--agora" not in sys.argv and not (agora.weekday() < 5 and 9 <= agora.hour <= 21):
        return
    cab = {"x-acer-token": token()}
    try:
        rodada(cab, modo_login)
    except Exception:
        detalhe = traceback.format_exc()
        log("ERRO\n" + detalhe)
        if not modo_login:
            post(cab, {"aviso": "erro_acer", "detalhe": detalhe[-300:]})


if __name__ == "__main__":
    main()
