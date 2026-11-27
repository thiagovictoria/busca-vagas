"""
Coleta LinkedIn (sem login) - roda no GitHub junto com a coleta da Gupy, de hora em hora.

1. Faz as MESMAS buscas do garimpo (termos x Rio/Curitiba/BH/remoto) na busca publica do LinkedIn,
   vagas das ultimas HORAS_BUSCA horas.
2. Grava as vagas novas na tabela linkedin_vagas (separada do painel).
3. Para cada vaga nova, le a pagina publica (uma unica visita) e grava:
   - o tipo do botao: easy_apply (Candidatura simplificada) | externa (site da empresa) | desconhecida
   - a descricao completa da vaga, o nivel de experiencia e o tipo de emprego.
4. Confere a saude da coleta e avisa no Telegram se algo mudou (robo/alertas.py).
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
from alertas import alertar  # noqa: E402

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


def texto_html(trecho):
    """HTML da descricao -> texto com quebras de linha."""
    t = re.sub(r"<br\s*/?>|</p>|</li>|</h\d>|</div>", "\n", trecho or "", flags=re.I)
    t = re.sub(r"<li[^>]*>", "• ", t, flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\n\s*\n+", "\n\n", "\n".join(l.strip() for l in t.splitlines())).strip()


def detalhes(jid):
    """Uma visita a pagina publica da vaga: tipo do botao, descricao e criterios."""
    txt = pegar(f"{BASE}/jobPosting/{jid}", tentativas=2)
    if txt is None:
        return None
    if "offsite-apply" in txt:
        botao = "externa"
    elif "apply-link-onsite" in txt:
        botao = "easy_apply"
    else:
        botao = "desconhecida"
    desc = re.search(r'class="show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', txt, re.S)
    crit = {limpo(k).lower(): limpo(v) for k, v in re.findall(
        r'description__job-criteria-subheader[^>]*>(.*?)</h3>.*?description__job-criteria-text[^>]*>(.*?)</span>',
        txt, re.S)}
    pega = lambda *chaves: next((v for k, v in crit.items() if any(c in k for c in chaves)), None)
    return {"tipo_botao": botao,
            "descricao": texto_html(desc.group(1))[:20000] if desc else None,
            "senioridade": pega("nível", "nivel", "seniority"),
            "tipo_emprego": pega("tipo de emprego", "employment")}


def checar_saude(banco, vagas, falhas, novas):
    """Avisa no Telegram quando algo foge do normal (no maximo 1 aviso de cada tipo a cada 6 h)."""
    total = len(TERMOS) * len(LOCAIS)
    if falhas >= total * 0.5:
        alertar("li_bloqueio", f"⚠️ LinkedIn: {falhas} de {total} buscas falharam nesta coleta "
                               "(bloqueio do LinkedIn ou mudanca no endereco da busca).")
    elif not vagas:
        alertar("li_zero", "⚠️ LinkedIn: a busca respondeu, mas nao veio nenhuma vaga. "
                           "O formato da busca publica pode ter mudado.")
    if vagas:
        ruins = sum(1 for v in vagas if not v.get("titulo") or not v.get("empresa"))
        if ruins > len(vagas) * 0.3:
            alertar("li_cartao", f"⚠️ LinkedIn: {ruins} de {len(vagas)} vagas vieram sem cargo ou empresa. "
                                 "O formato da lista de vagas mudou.")
    if len(novas) >= 5:
        lidas = [v for v in novas if v.get("tipo_botao")]
        if len(lidas) < len(novas) * 0.5:
            alertar("li_detalhe", f"⚠️ LinkedIn: so {len(lidas)} de {len(novas)} paginas de vaga abriram "
                                  "(bloqueio do LinkedIn).")
        elif len(lidas) >= 5:
            com_desc = sum(1 for v in lidas if v.get("descricao"))
            desconh = sum(1 for v in lidas if v["tipo_botao"] == "desconhecida")
            if com_desc < len(lidas) * 0.7:
                alertar("li_descricao", f"⚠️ LinkedIn: so {com_desc} de {len(lidas)} vagas vieram com descricao. "
                                        "O formato da pagina da vaga mudou.")
            if desconh > len(lidas) * 0.5:
                alertar("li_botao", f"⚠️ LinkedIn: em {desconh} de {len(lidas)} vagas nao deu para saber o tipo "
                                    "do botao. O formato do botao mudou.")
    # Acer parado: vagas externas encontradas ha mais de 3 h e nunca lidas pelo notebook (11h-22h)
    if 11 <= datetime.now(timezone(timedelta(hours=-3))).hour <= 22:
        limite = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        paradas = banco.selecionar("linkedin_vagas", "job_id", filtros={
            "tipo_botao": "eq.externa", "link_lido_em": "is.null", "encontrado_em": f"lt.{limite}"})
        if len(paradas) >= 5:
            alertar("acer_parado", f"⚠️ Notebook: {len(paradas)} vagas do LinkedIn esperam ha mais de 3 h pelo "
                                   "link do botao. O Acer pode estar desligado, sem internet ou com erro.", horas=12)


def main():
    banco = Supabase()
    vagas, falhas = buscar()
    print(f"LinkedIn: {len(vagas)} vagas unicas nas buscas ({falhas} buscas falharam)")
    if not vagas:
        checar_saude(banco, vagas, falhas, [])
        return

    ids = [v["job_id"] for v in vagas]
    ja = set()
    for i in range(0, len(ids), 150):
        ja |= {l["job_id"] for l in banco.selecionar("linkedin_vagas", "job_id",
                                                      filtros={"job_id": filtro_em(ids[i:i + 150])})}
    novas = [v for v in vagas if v["job_id"] not in ja]
    print(f"LinkedIn: {len(novas)} vagas novas")

    vazio = {"tipo_botao": None, "descricao": None, "senioridade": None, "tipo_emprego": None}
    for v in novas:
        v.update(detalhes(v["job_id"]) or vazio)
        time.sleep(1.5)
    banco.upsert("linkedin_vagas", novas, conflito="job_id", ignorar_existentes=True)

    # vagas recentes ainda sem botao ou sem descricao (bloqueio numa rodada anterior)
    pendentes = banco.selecionar("linkedin_vagas", "job_id", filtros={
        "or": "(tipo_botao.is.null,descricao.is.null)",
        "encontrado_em": f"gte.{(datetime.now(timezone.utc) - timedelta(days=3)).isoformat()}"})[:60]
    for p in pendentes:
        d = detalhes(p["job_id"])
        if d:
            banco.atualizar("linkedin_vagas", {"job_id": f"eq.{p['job_id']}"}, {k: v for k, v in d.items() if v})
        time.sleep(1.5)
    print(f"LinkedIn: {len(pendentes)} vagas antigas completadas (botao/descricao)")

    from collections import Counter
    print("LinkedIn: botoes das novas:", dict(Counter(v["tipo_botao"] for v in novas)))
    print("LinkedIn: novas com descricao:", sum(1 for v in novas if v.get("descricao")), "de", len(novas))
    checar_saude(banco, vagas, falhas, novas)


if __name__ == "__main__":
    main()
