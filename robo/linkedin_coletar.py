"""
Coleta LinkedIn com JobSpy (sem login) - roda no GitHub junto com a coleta da Gupy.

Mesma logica do garimpo (robo/coletar_vagas.py):
- Termos e locais iguais (9 termos x Rio / Curitiba / BH / remoto no Brasil).
- Seg-sex, 09h-21h, de hora em hora (despertador do Supabase).
- Periodo: desde a ultima coleta do LinkedIn que deu certo, com 2 h de folga (minimo 3 h, maximo 72 h).
  O garimpo busca sempre 48 h; no LinkedIn isso faria ~150 consultas por hora e o LinkedIn bloqueia (429).
  Mesmo principio do garimpo: coleta perdida (bloqueio, fim de semana) e recuperada na seguinte.
  Vaga ja gravada nao e duplicada.
- Filtro de cidade: presencial/hibrida fora de Rio, Curitiba e BH fica gravada, mas eliminada ('local').
- Contrato: so "Tempo integral" e "Contrato" no proprio filtro do LinkedIn (f_JT=F,C).

Para cada vaga NOVA, uma visita a pagina publica (pelo JobSpy) traz descricao completa, senioridade,
tipo de emprego, funcao e setores. O botao e a hora exata ficam para o notebook (robo/acer/linkedin_links.py).
Problemas (bloqueio, formato mudou, notebook parado) viram alertas no Telegram (robo/alertas.py).

Carga de datas especificas:  python robo/linkedin_coletar.py --desde 2026-11-25 --ate 2026-11-26
"""

import argparse
import os
import random
import signal
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from jobspy.linkedin import LinkedIn
from jobspy.linkedin.constant import headers as LI_HEADERS
from jobspy.model import ScraperInput
from jobspy.util import RequestsRotating, create_session

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from alertas import alertar, resolver  # noqa: E402
from banco import Supabase, filtro_em  # noqa: E402
from coletar_vagas import CIDADES_PERMITIDAS, TERMOS, normalizar  # noqa: E402  (iguais ao garimpo)

BRT = timezone(timedelta(hours=-3))
LOCAIS = [  # (tag do garimpo, location do LinkedIn, remoto)
    ("rio", "Rio de Janeiro, Brazil", False),
    ("curitiba", "Curitiba, Brazil", False),
    ("bh", "Belo Horizonte, Brazil", False),
    ("remoto", "Brazil", True),
]
HORAS_BUSCA, HORAS_MAX = 48, 72      # 48 h so na primeira vez (sem coleta anterior)
POR_BUSCA = 100           # maximo de vagas por busca (4 paginas)


class LinkedInGarimpo(LinkedIn):
    """JobSpy + filtros do LinkedIn que ele nao repassa: remoto (f_WT=2) e contrato (f_JT=F,C)."""
    remoto = False

    def _search_params(self):
        p = super()._search_params()
        p["f_JT"] = "F,C"                 # tempo integral + contrato (no lugar de CLT/PJ)
        if self.remoto:
            p["f_WT"] = "2"
        return p


def horas_busca(banco, agora, desde):
    if desde:
        inicio = datetime.combine(desde, datetime.min.time(), BRT)
        return int((agora - inicio).total_seconds() // 3600) + 1
    try:
        ult = banco.selecionar("robo_estado", "valor", filtros={"chave": "eq.linkedin_ultima_coleta_ok"})
        desde_ok = datetime.fromisoformat(ult[0]["valor"]) if ult else None
    except Exception:
        desde_ok = None
    if desde_ok is None:
        return HORAS_BUSCA
    horas = int((agora - desde_ok).total_seconds() // 3600) + 2
    return max(3, min(HORAS_MAX, horas))


CALMO = bool(os.environ.get("LINKEDIN_DESDE"))   # carga de dias: bem mais devagar, para nao ser bloqueado


LIMITE_BUSCA_S = 90          # uma busca travada (sem resposta) e abortada
LIMITE_TOTAL_S = 12 * 60     # a etapa de buscas nunca passa de 12 min
LIMITE_GERAL_S = 20 * 60     # a execucao inteira para de abrir paginas aos 20 min (o GitHub corta aos 25)
INICIO_GERAL = time.time()


class Demorou(Exception):
    pass


def _alarme(*_):
    raise Demorou("busca sem resposta (travou)")


def buscar(horas):
    vagas, falhas, avisos = {}, [], 0
    inicio = time.time()
    signal.signal(signal.SIGALRM, _alarme)
    feitas, bloqueado = 0, False
    for termo in TERMOS:
        for tag, local, remoto in LOCAIS:
            if time.time() - inicio > LIMITE_TOTAL_S:
                falhas.append(f"{termo} | {tag}: interrompida (limite de {LIMITE_TOTAL_S // 60} min)")
                continue
            bloqueado = bloqueado or (feitas >= 4 and len(falhas) == feitas and not vagas)
            if bloqueado:                    # as 4 primeiras buscas falharam: LinkedIn bloqueando, desiste logo
                falhas.append(f"{termo} | {tag}: nao tentada (LinkedIn bloqueando)")
                continue
            feitas += 1
            posts = []
            for tentativa in range(3):                       # 429 (bloqueio temporario): espera e tenta de novo
                li = LinkedInGarimpo()
                li.remoto = remoto
                signal.alarm(LIMITE_BUSCA_S)
                try:
                    posts += li.scrape(ScraperInput(site_name=["linkedin"], search_term=termo, location=local,
                                                    hours_old=horas, results_wanted=POR_BUSCA, verbose=0))
                except Exception as e:
                    li.error = str(e)
                finally:
                    signal.alarm(0)
                avisos += sum(1 for w in li.warnings if "skipping job" in w)
                if not li.error:
                    break
                if tentativa < 2:
                    time.sleep(45 * (tentativa + 1))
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
            time.sleep(random.uniform(20, 40) if CALMO else random.uniform(4, 8))
    return vagas, falhas, avisos


def filtro_garimpo(v):
    """Mesma regra do garimpo: nao remota e fora de Rio/Curitiba/BH -> eliminada por local."""
    if v["remoto"] or normalizar(v.get("cidade")) in CIDADES_PERMITIDAS:
        return True, None
    return False, "local"


def detalhes(sessao_li, jid):
    """Pagina publica da vaga (parser do JobSpy): descricao e criterios. {} se bloqueou."""
    d = {}
    for tentativa in range(2):
        signal.alarm(LIMITE_BUSCA_S)
        try:
            d = sessao_li._fetch_details(jid)
        except Demorou:
            d = {}
        finally:
            signal.alarm(0)
        if d:
            break
        time.sleep(30)
    if not d:
        return {}
    tipo = d.get("job_type") or []
    return {"descricao": d.get("description"),
            "senioridade": d.get("job_level"),
            "tipo_emprego": ", ".join(getattr(t, "name", str(t)).lower() for t in tipo) or None,
            "funcao": d.get("job_function"),
            "setores": d.get("company_industry")}


def checar_saude(banco, vagas, falhas, avisos, novas, total_buscas):
    """Alertas no Telegram (cada tipo no maximo 1 vez a cada 6 h)."""
    if len(falhas) >= total_buscas * 0.5:
        alertar("li_bloqueio", f"⚠️ LinkedIn (JobSpy): {len(falhas)} de {total_buscas} buscas falharam.\n"
                               f"Exemplo: {falhas[0][:200]}")
    elif not vagas:
        alertar("li_zero", "⚠️ LinkedIn (JobSpy): as buscas responderam, mas nao veio nenhuma vaga. "
                           "O formato da busca publica pode ter mudado.")
    else:
        resolver("li_bloqueio", "LinkedIn (JobSpy): as buscas voltaram a funcionar.")
        resolver("li_zero", "LinkedIn (JobSpy): as buscas voltaram a trazer vagas.")
    resolver("li_falhou", "LinkedIn: a coleta voltou a rodar sem erro.")
    if avisos and avisos > max(5, len(vagas) * 0.3):
        alertar("li_cartao", f"⚠️ LinkedIn (JobSpy): {avisos} vagas da lista foram ignoradas por falta de cargo/"
                             "empresa/local. O formato da lista mudou (atualizar o JobSpy?).")
    if len(novas) >= 5:
        lidas = [v for v in novas if v.get("_lida")]
        if len(lidas) < len(novas) * 0.5:
            alertar("li_detalhe", f"⚠️ LinkedIn (JobSpy): so {len(lidas)} de {len(novas)} paginas de vaga abriram "
                                  "(bloqueio do LinkedIn).")
        elif sum(1 for v in lidas if v.get("descricao")) < len(lidas) * 0.7:
            alertar("li_descricao", f"⚠️ LinkedIn (JobSpy): poucas vagas vieram com descricao "
                                    f"({sum(1 for v in lidas if v.get('descricao'))} de {len(lidas)}). "
                                    "O formato da pagina da vaga mudou (atualizar o JobSpy?).")
    # Acer parado: vagas aprovadas esperando o notebook ha mais de 3 h (seg-sex, 12h-21h)
    agora = datetime.now(BRT)
    if agora.weekday() < 5 and 12 <= agora.hour <= 21:
        limite = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        paradas = banco.selecionar("linkedin_vagas", "job_id", filtros={
            "passou_filtro": "is.true", "acer_lido_em": "is.null", "encontrado_em": f"lt.{limite}"})
        if len(paradas) >= 5:
            alertar("acer_parado", f"⚠️ Notebook: {len(paradas)} vagas do LinkedIn esperam ha mais de 3 h pelo Acer "
                                   "(botao e hora). Ele pode estar desligado, sem internet ou com erro.", horas=12)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", default=os.environ.get("LINKEDIN_DESDE") or None)
    ap.add_argument("--ate", default=os.environ.get("LINKEDIN_ATE") or None)
    op = ap.parse_args()
    desde = date.fromisoformat(op.desde) if op.desde else None
    ate = date.fromisoformat(op.ate) if op.ate else None

    agora = datetime.now(BRT)
    if not desde and os.environ.get("FORCAR") != "true" and (agora.weekday() >= 5 or not 9 <= agora.hour <= 21):
        print("LinkedIn: fora de seg-sex 09-21h - nada a fazer.")
        return
    banco = Supabase()
    horas = horas_busca(banco, agora, desde)
    total_buscas = len(TERMOS) * len(LOCAIS)
    print(f"LinkedIn: buscando vagas das ultimas {horas} h"
          + (f" (dias {desde} a {ate or agora.date()})" if desde else ""), flush=True)

    vagas, falhas, avisos = buscar(horas)
    if desde:  # carga por datas: so os dias pedidos
        fim = ate or agora.date()
        vagas = {k: v for k, v in vagas.items()
                 if v["publicado_dia"] and desde <= date.fromisoformat(v["publicado_dia"]) <= fim}
    fds = [k for k, v in vagas.items()                  # publicadas no sabado/domingo: descartadas
           if v["publicado_dia"] and date.fromisoformat(v["publicado_dia"]).weekday() >= 5]
    for k in fds:
        del vagas[k]
    lista = list(vagas.values())
    print(f"LinkedIn: {len(fds)} vagas de fim de semana descartadas")
    print(f"LinkedIn: {len(lista)} vagas unicas | {len(falhas)} buscas falharam | {avisos} cartoes ignorados")
    for f in falhas[:5]:
        print("   falha:", f[:160])

    ja = set()
    ids = [v["job_id"] for v in lista]
    for i in range(0, len(ids), 150):
        ja |= {l["job_id"] for l in banco.selecionar("linkedin_vagas", "job_id",
                                                      filtros={"job_id": filtro_em(ids[i:i + 150])})}
    novas = [v for v in lista if v["job_id"] not in ja]
    print(f"LinkedIn: {len(novas)} vagas novas", flush=True)

    sessao = LinkedInGarimpo()                                      # sessao do JobSpy so para as paginas
    sessao.scraper_input = ScraperInput(site_name=["linkedin"], fetch_description=True, verbose=0)
    sessao.session = create_session(RequestsRotating(None, clear_cookies=True), sessao.scraper_input, LI_HEADERS)
    vazio = {"descricao": None, "senioridade": None, "tipo_emprego": None, "funcao": None, "setores": None}
    gravar = lambda lote: banco.upsert("linkedin_vagas", [{k: x for k, x in v.items() if not k.startswith("_")}
                                                          for v in lote], conflito="job_id", ignorar_existentes=True)
    for v in novas:
        v["passou_filtro"], v["motivo_descarte"] = filtro_garimpo(v)
        v.update(vazio)
    eliminadas = [v for v in novas if not v["passou_filtro"]]
    aprovadas = [v for v in novas if v["passou_filtro"]]
    gravar(eliminadas)                       # eliminadas (local): gravadas sem abrir a pagina, como registro
    lote = []
    for i, v in enumerate(aprovadas, 1):     # so as aprovadas recebem descricao (uma visita cada)
        if time.time() - INICIO_GERAL > LIMITE_GERAL_S:   # sem tempo: o resto fica para a proxima coleta
            print(f"   tempo esgotado: {len(aprovadas) - i + 1} vagas ficam para a proxima coleta", flush=True)
            break
        d = detalhes(sessao, v["job_id"])
        v["_lida"] = bool(d)
        v.update(d)
        lote.append(v)
        if len(lote) >= 25:                  # grava aos poucos: nada se perde se a execucao cair
            gravar(lote)
            lote = []
            print(f"   detalhes {i}/{len(aprovadas)}", flush=True)
        time.sleep(random.uniform(5, 9) if CALMO else random.uniform(1.5, 3))
    gravar(lote)

    print("LinkedIn: aprovadas:", sum(v["passou_filtro"] for v in novas),
          "| eliminadas (local):", sum(not v["passou_filtro"] for v in novas),
          "| com descricao:", sum(1 for v in novas if v.get("descricao")),
          "| por dia:", dict(Counter(v["publicado_dia"] for v in novas)))
    checar_saude(banco, lista, falhas, avisos, aprovadas, total_buscas)
    if len(falhas) < total_buscas * 0.2:   # coleta valida: a proxima busca a partir daqui
        marco = agora if not desde else datetime.combine((ate or agora.date()) + timedelta(days=1),
                                                         datetime.min.time(), BRT)   # carga: dia seguinte ao ultimo
        banco.upsert("robo_estado", [{"chave": "linkedin_ultima_coleta_ok", "valor": min(marco, agora).isoformat(),
                                      "atualizado_em": datetime.now(timezone.utc).isoformat()}], conflito="chave")


if __name__ == "__main__":
    main()
