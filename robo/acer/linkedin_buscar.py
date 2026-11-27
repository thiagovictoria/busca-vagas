"""
Garimpo - notebook (Acer), ETAPA 1: busca as vagas do LinkedIn SEM LOGIN (JobSpy), do IP de casa.
Nenhuma conta e usada: o risco para o seu LinkedIn e zero.

O que faz (seg-sex, 09h-21h, de hora em hora):
  1. Busca os mesmos termos e cidades do garimpo, na janela padrao
     (desde a ultima coleta valida - 2 h; min. 3 h, max. 72 h; sem vagas de sabado/domingo).
  2. Filtro do garimpo: presencial/hibrida fora de Rio/Curitiba/BH -> eliminada (gravada sem abrir a pagina).
  3. Abre a pagina PUBLICA de cada vaga aprovada: descricao + (teste) link do botao de candidatura e "ha X horas".
  4. Envia tudo para o Supabase pela funcao linkedin-fila (o notebook nao tem a chave do banco).
Se o LinkedIn bloquear tambem aqui (429), para logo e avisa no Telegram.

Arquivos (pasta ~/garimpo):
  linkedin_buscar.py   este script
  config.env           ACER_TOKEN=...
  linkedin_buscar.log  historico (o cron grava aqui)

Uso:
  uv run python linkedin_buscar.py           rodada normal (o cron chama assim)
  uv run python linkedin_buscar.py --agora   roda mesmo fora do horario (teste)
"""

import random
import re
import signal
import sys
import time
import traceback
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import requests
from bs4 import BeautifulSoup
from curl_cffi import requests as curl
import jobspy.linkedin as jobspy_li
from jobspy.linkedin import LinkedIn
from jobspy.model import ScraperInput

PASTA = Path(__file__).resolve().parent
CONFIG = PASTA / "config.env"
FILA = "https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/linkedin-fila"
BRT = timezone(timedelta(hours=-3))

# Iguais ao garimpo (robo/coletar_vagas.py)
TERMOS = ["economista", "analista de dados", "analista de BI", "business intelligence", "analista financeiro",
          "FP&A", "planejamento financeiro", "inteligência econômica", "analista econômico"]
CIDADES_PERMITIDAS = {"rio de janeiro", "curitiba", "belo horizonte"}
LOCAIS = [("rio", "Rio de Janeiro, Brazil", False), ("curitiba", "Curitiba, Brazil", False),
          ("bh", "Belo Horizonte, Brazil", False), ("remoto", "Brazil", True)]

HORAS_MIN, HORAS_MAX, FOLGA = 3, 72, 2
POR_BUSCA = 100
LIMITE_BUSCA_S = 90             # uma busca/pagina sem resposta e abortada
LIMITE_BUSCAS_S = 15 * 60       # etapa de buscas
LIMITE_GERAL_S = 40 * 60        # execucao inteira (o cron roda de hora em hora)
PAUSA_BUSCA = (6, 12)           # segundos entre buscas (mais calmo que no GitHub)
PAUSA_PAGINA = (3, 7)           # segundos entre paginas de vaga
INICIO = time.time()


def log(msg):
    print(f"{datetime.now():%d/%m %H:%M:%S}  {msg}", flush=True)


def normalizar(texto):
    if not texto:
        return ""
    t = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in t if not unicodedata.combining(c)).lower().strip()


def token():
    for linha in CONFIG.read_text().splitlines() if CONFIG.exists() else []:
        if linha.strip().startswith("ACER_TOKEN="):
            return linha.split("=", 1)[1].strip()
    sys.exit("Falta o arquivo config.env com ACER_TOKEN=...")


CAB = {}


def fila(corpo):
    r = requests.post(FILA, headers=CAB, json=corpo, timeout=90)
    if r.status_code >= 300:
        raise RuntimeError(f"linkedin-fila {corpo.get('acao')}: HTTP {r.status_code} {r.text[:200]}")
    return r.json()


def alertar(tipo, texto, horas=6):
    try:
        fila({"acao": "alerta", "tipo": tipo, "texto": texto, "horas": horas})
    except Exception as e:
        log(f"alerta {tipo} nao enviado: {e}")


def resolver(tipo, texto):
    try:
        fila({"acao": "resolver", "tipo": tipo, "texto": texto})
    except Exception as e:
        log(f"resolver {tipo}: {e}")


# ---------------- JobSpy ----------------
class Demorou(Exception):
    pass


def _alarme(*_):
    raise Demorou("sem resposta")


class LinkedInGarimpo(LinkedIn):
    """JobSpy + filtros que ele nao repassa: remoto (f_WT=2) e contrato (f_JT=F,C)."""
    remoto = False

    def _search_params(self):
        p = super()._search_params()
        p["f_JT"] = "F,C"
        if self.remoto:
            p["f_WT"] = "2"
        return p


def nova_sessao():
    """Sessao que se apresenta como um Firefox de verdade (assinatura TLS + cabecalhos do navegador).
    O JobSpy usa o 'requests' do Python, cuja assinatura o LinkedIn reconhece e bloqueia (429),
    enquanto o Firefox comum, do mesmo IP, abre a busca normalmente."""
    for perfil in ("firefox", "chrome"):
        try:
            s = curl.Session(impersonate=perfil, timeout=60)
            break
        except Exception:
            continue
    s.headers.update({"accept-language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7"})
    try:   # visita a pagina de vagas antes, como uma pessoa (recebe os cookies normais do site)
        s.get("https://www.linkedin.com/jobs/search?keywords=economista&location=Brasil")
        time.sleep(random.uniform(2, 4))
    except Exception as e:
        log(f"aviso: pagina inicial nao abriu ({e})")
    return s


SESSAO = None


def usar_sessao_navegador():
    global SESSAO
    SESSAO = nova_sessao()
    # o JobSpy cria a sessao dele a cada busca: troca pela sessao "Firefox", compartilhada
    jobspy_li.create_session = lambda *_a, **_k: SESSAO


class Gravador:
    """Guarda a ultima pagina baixada (para ler o botao de candidatura da pagina publica)."""

    def __init__(self, sessao):
        self._s, self.ultimo = sessao, None

    def get(self, *a, **k):
        k.setdefault("timeout", 60)
        self.ultimo = self._s.get(*a, **k)
        return self.ultimo

    def __getattr__(self, nome):
        return getattr(self._s, nome)


def horas_busca(agora):
    try:
        valor = fila({"acao": "marcador"}).get("valor")
        ok = datetime.fromisoformat(valor) if valor else None
    except Exception as e:
        log(f"marcador indisponivel ({e}): janela minima")
        ok = None
    if ok is None:
        return HORAS_MIN
    horas = int((agora - ok).total_seconds() // 3600) + FOLGA
    return max(HORAS_MIN, min(HORAS_MAX, horas))


def buscar(horas):
    vagas, falhas, feitas, bloqueado = {}, [], 0, False
    for termo in TERMOS:
        for tag, local, remoto in LOCAIS:
            if time.time() - INICIO > LIMITE_BUSCAS_S:
                falhas.append(f"{termo} | {tag}: sem tempo")
                continue
            bloqueado = bloqueado or (feitas >= 4 and len(falhas) == feitas and not vagas)
            if bloqueado:
                falhas.append(f"{termo} | {tag}: nao tentada (LinkedIn bloqueando)")
                continue
            feitas += 1
            li, posts = LinkedInGarimpo(), []
            li.remoto = remoto
            signal.alarm(LIMITE_BUSCA_S)
            try:
                posts = li.scrape(ScraperInput(site_name=["linkedin"], search_term=termo, location=local,
                                               hours_old=horas, results_wanted=POR_BUSCA, verbose=0))
            except Exception as e:
                li.error = str(e)
            finally:
                signal.alarm(0)
            if li.error:
                falhas.append(f"{termo} | {tag}: {li.error}")
            for p in posts:
                jid = p.id.replace("li-", "")
                v = vagas.setdefault(jid, {
                    "job_id": jid, "titulo": p.title, "empresa": p.company,
                    "cidade": p.location.city if p.location else None,
                    "estado": p.location.state if p.location else None,
                    "local_texto": p.location.display_location() if p.location else None,
                    "remoto": False, "publicado_dia": p.date_posted.isoformat() if p.date_posted else None,
                    "termos_busca": [], "consultas": [], "link_linkedin": f"https://www.linkedin.com/jobs/view/{jid}/",
                })
                v["remoto"] = v["remoto"] or remoto
                if termo not in v["termos_busca"]:
                    v["termos_busca"].append(termo)
                if tag not in v["consultas"]:
                    v["consultas"].append(tag)
            time.sleep(random.uniform(*PAUSA_BUSCA))
    return vagas, falhas


def botao_publico(html):
    """Le, na pagina publica, o link do botao de candidatura (quando o LinkedIn o publica sem login)."""
    soup = BeautifulSoup(html or "", "html.parser")
    link = None
    code = soup.find("code", id="applyUrl")
    if code:
        m = re.search(r'"(https?://[^"]+)"', code.decode_contents())
        if m:
            bruto = m.group(1).replace("&amp;", "&")
            alvo = parse_qs(urlparse(bruto).query).get("url", [None])[0]
            link = unquote(alvo) if alvo else bruto
    btn = soup.select_one("button[class*='apply-button'], a[class*='apply-button']")
    texto = " ".join(btn.get_text(" ", strip=True).split()) if btn else None
    ha = soup.select_one(".posted-time-ago__text")
    return link, texto, (ha.get_text(strip=True) if ha else None)


def detalhes(li, jid):
    for tentativa in range(2):
        signal.alarm(LIMITE_BUSCA_S)
        try:
            d = li._fetch_details(jid)
        except Demorou:
            d = {}
        finally:
            signal.alarm(0)
        if d:
            break
        time.sleep(20)
    if not d:
        return {}
    link, texto, ha = botao_publico(li.session.ultimo.text if li.session.ultimo is not None else "")
    dominio = (urlparse(link).hostname or "").lower() if link else None
    tipo = d.get("job_type") or []
    return {"descricao": d.get("description"), "senioridade": d.get("job_level"),
            "tipo_emprego": ", ".join(getattr(t, "name", str(t)).lower() for t in tipo) or None,
            "funcao": d.get("job_function"), "setores": d.get("company_industry"),
            "link_publico": link, "dominio_publico": dominio,
            "e_gupy_publico": (dominio.endswith("gupy.io") if dominio else None),
            "botao_publico": texto, "ha_quanto": ha}


VAZIO = {"descricao": None, "senioridade": None, "tipo_emprego": None, "funcao": None, "setores": None,
         "link_publico": None, "dominio_publico": None, "e_gupy_publico": None, "botao_publico": None,
         "ha_quanto": None}


def main():
    agora = datetime.now(BRT)
    if "--agora" not in sys.argv and (agora.weekday() >= 5 or not 9 <= agora.hour <= 21):
        log("fora de seg-sex 09-21h - nada a fazer")
        return
    CAB.update({"x-acer-token": token(), "content-type": "application/json"})
    signal.signal(signal.SIGALRM, _alarme)
    usar_sessao_navegador()

    horas = horas_busca(agora)
    total = len(TERMOS) * len(LOCAIS)
    log(f"buscando vagas das ultimas {horas} h ({total} buscas, sem login)")
    vagas, falhas = buscar(horas)
    fds = [k for k, v in vagas.items() if v["publicado_dia"] and date.fromisoformat(v["publicado_dia"]).weekday() >= 5]
    for k in fds:
        del vagas[k]
    log(f"{len(vagas)} vagas unicas | {len(falhas)} buscas falharam | {len(fds)} de fim de semana descartadas")
    for f in falhas[:3]:
        log(f"   falha: {f[:160]}")

    ja = set(fila({"acao": "existentes", "ids": list(vagas)})["ids"]) if vagas else set()
    novas = [v for k, v in vagas.items() if k not in ja]
    for v in novas:
        filtro_ok = v["remoto"] or normalizar(v.get("cidade")) in CIDADES_PERMITIDAS
        v["passou_filtro"], v["motivo_descarte"] = filtro_ok, (None if filtro_ok else "local")
        v.update(VAZIO)
    eliminadas = [v for v in novas if not v["passou_filtro"]]
    aprovadas = [v for v in novas if v["passou_filtro"]]
    for i in range(0, len(eliminadas), 100):
        fila({"acao": "gravar", "vagas": eliminadas[i:i + 100]})
    log(f"{len(novas)} novas: {len(aprovadas)} aprovadas, {len(eliminadas)} eliminadas (local, gravadas)")

    li = LinkedInGarimpo()
    li.scraper_input = ScraperInput(site_name=["linkedin"], fetch_description=True, verbose=0)
    li.session = Gravador(SESSAO)
    lote, lidas, com_link, gupy, sem_tempo = [], 0, 0, 0, 0
    for i, v in enumerate(aprovadas, 1):
        if time.time() - INICIO > LIMITE_GERAL_S:
            sem_tempo = len(aprovadas) - i + 1
            log(f"tempo esgotado: {sem_tempo} vagas ficam para a proxima")
            break
        d = detalhes(li, v["job_id"])
        if not d:                       # pagina nao abriu: nao grava, tenta de novo na proxima
            continue
        v.update(d)
        lidas += 1
        com_link += bool(d["link_publico"])
        gupy += bool(d["e_gupy_publico"])
        lote.append(v)
        if len(lote) >= 20:
            fila({"acao": "gravar", "vagas": lote, "completar": True})
            lote = []
        time.sleep(random.uniform(*PAUSA_PAGINA))
    if lote:
        fila({"acao": "gravar", "vagas": lote, "completar": True})
    log(f"paginas: {lidas}/{len(aprovadas)} abriram | link do botao sem login: {com_link} | Gupy: {gupy}")

    # Saude
    if len(falhas) >= total * 0.5:
        alertar("li_bloqueio", f"⚠️ LinkedIn (Acer, sem login): {len(falhas)} de {total} buscas falharam.\n"
                               f"Exemplo: {falhas[0][:200]}")
    elif not vagas:
        alertar("li_zero", "⚠️ LinkedIn (Acer): as buscas responderam, mas nao veio nenhuma vaga.")
    else:
        resolver("li_bloqueio", "LinkedIn (Acer): as buscas voltaram a funcionar.")
        resolver("li_zero", "LinkedIn (Acer): as buscas voltaram a trazer vagas.")
    if len(aprovadas) >= 5 and lidas < (len(aprovadas) - sem_tempo) * 0.5:
        alertar("li_detalhe", f"⚠️ LinkedIn (Acer): so {lidas} de {len(aprovadas)} paginas de vaga abriram.")
    if len(falhas) < total * 0.2:
        fila({"acao": "marcar", "valor": agora.isoformat()})
        log("coleta valida: proxima busca a partir daqui")
    resolver("acer_erro_busca", "Notebook: a busca do LinkedIn voltou a rodar.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("ERRO: " + traceback.format_exc())
        if CAB:
            alertar("acer_erro_busca", f"⚠️ Notebook: a busca do LinkedIn (etapa 1) deu erro e parou.\n{str(e)[:300]}")
        sys.exit(1)
