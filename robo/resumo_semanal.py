"""
Resumo semanal do garimpo por e-mail (enviado pelo Resend).

Roda toda segunda de manha (workflow "resumo-semanal.yml") e manda para o seu e-mail um retrato
da SEMANA ANTERIOR (segunda 00:00 a domingo 23:59, horario de Brasilia):
  - vagas novas (total, por plataforma e pela classificacao da IA), comparando com a semana antes
  - as 5 melhores vagas ainda abertas para avaliar
  - inscricoes feitas na semana e respostas recebidas (avancou / nao avancou)
  - taxa de retorno das inscricoes
  - inscricoes paradas ha mais de 21 dias (para cobrar ou encerrar)

So LE o banco (nada e alterado). O e-mail sai pelo Resend: a chave so permite ENVIAR e-mails.

Variaveis (secrets no GitHub):
  SUPABASE_URL, SUPABASE_SECRET_KEY  (as mesmas das coletas)
  RESEND_API_KEY                     (chave do Resend, so de envio)
  RESUMO_EMAIL                       (seu e-mail: o mesmo da conta do Resend)

Uso:
  python robo/resumo_semanal.py            -> monta e envia
  python robo/resumo_semanal.py --previa   -> so monta e salva em saida/resumo_semanal.html (nao envia)
  python robo/resumo_semanal.py --exemplo  -> previa com dados inventados (nao usa o banco)
"""

import html
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

SP = ZoneInfo("America/Sao_Paulo")
PAINEL = "https://thiagovictoria.github.io/garimpo/"
DIAS_PARADA = 21
REMETENTE = "garimpo <onboarding@resend.dev>"   # sem dominio proprio, o Resend so entrega para o e-mail da conta

NOME_PLATAFORMA = {"gupy": "Gupy", "solides": "Sólides", "greenhouse": "Greenhouse",
                   "ashby": "Ashby", "lever": "Lever", "indeed": "Indeed", "firjan": "Firjan", "linkedin": "LinkedIn"}
REC = {"candidatar": "Candidatar", "avaliar": "Avaliar", "pular": "Pular", "eliminado": "Eliminada", None: "Aguardando IA"}
STATUS = {"case": "teste / case", "entrevista": "entrevista", "proposta": "proposta", "contratado": "contratado",
          "reprovado": "não avançou", "sem_retorno": "sem retorno"}
AVANCOU = ("case", "entrevista", "proposta", "contratado")
INSCRITA = ("inscrita", "em_analise", "case", "entrevista", "proposta", "contratado", "reprovado", "sem_retorno")

# cores do design system do garimpo (as mesmas variaveis do painel, nos temas claro e escuro)
TEMAS = {
    "claro": {"fundo": "#f5f1e8", "mata": "#0f2e26", "card": "#fffdf8", "linha": "#e3dccd", "tinta": "#17231e",
              "suave": "#5b665f", "fraco": "#8c938c", "verde": "#1f5c4c", "barra": "#2f6b5a", "botao": "#1f5c4c",
              "botao_tinta": "#ffffff", "ouro": "#8a6410", "alerta": "#b8321f", "topo_texto": "#a9bdb4",
              "rec": {"candidatar": "#0b8a6a", "avaliar": "#d99a0b", "pular": "#2a78d6", "eliminado": "#d9483b", None: "#8250DF"}},
    "escuro": {"fundo": "#0c1411", "mata": "#0f2e26", "card": "#131d19", "linha": "#24332d", "tinta": "#ece7dc",
               "suave": "#a3aca5", "fraco": "#6e7a73", "verde": "#7fd0b8", "barra": "#5fae96", "botao": "#5bb79d",
               "botao_tinta": "#0c1411", "ouro": "#f0c25a", "alerta": "#ff8f7d", "topo_texto": "#a9bdb4",
               "rec": {"candidatar": "#1a9a77", "avaliar": "#c98500", "pular": "#3987e5", "eliminado": "#e0604c", None: "#A78BFA"}},
}
TEMA = os.environ.get("RESUMO_TEMA", "claro")
# marca (o simbolo faz o papel do "g"), publicada junto com o painel
MARCA = os.environ.get("RESUMO_MARCA", "https://thiagovictoria.github.io/garimpo/marca-email.png")


# ------------------------------------------------------------------ datas
def semana_anterior(agora=None):
    """(inicio, fim) da semana anterior completa: segunda 00:00 ate a segunda seguinte 00:00 (Brasilia)."""
    agora = (agora or datetime.now(SP)).astimezone(SP)
    segunda = (agora - timedelta(days=agora.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return segunda - timedelta(days=7), segunda


def data(txt):
    if not txt:
        return None
    return datetime.fromisoformat(str(txt).replace("Z", "+00:00")).astimezone(SP)


def data_vista(v):
    """Mesma regra do painel: vaga encontrada no fim de semana vai para a data de publicacao (se for de ate
    7 dias antes e em dia util); senao, para o dia util anterior."""
    achou = data(v.get("primeiro_visto_em") or v.get("publicado_em"))
    if achou is None or achou.weekday() < 5:
        return achou
    pub = v.get("publicado_em")
    if pub:
        p = datetime.fromisoformat(str(pub).replace("Z", "+00:00"))
        if p.utcoffset() is not None and (p.hour, p.minute, p.second) == (0, 0, 0) and p.utcoffset().total_seconds() == 0:
            p = datetime(p.year, p.month, p.day, 12, tzinfo=SP)   # so o dia (ex.: Indeed): vale o dia local
        p = p.astimezone(SP)
        if p <= achou and (achou - p).days <= 7 and p.weekday() < 5:
            return p
    d = achou
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


# ------------------------------------------------------------------ dados
def ler_banco():
    from banco import Supabase
    b = Supabase()
    vagas = b.selecionar("garimpo_vagas", "chave_unica,plataforma,titulo,empresa,cidade,estado,modalidade,link,"
                         "nota_match,match_recomendacao,encerrada_na_plataforma,primeiro_visto_em,publicado_em")
    cand = {c["chave_unica"]: c for c in b.selecionar("garimpo_candidaturas",
                                                      "chave_unica,status,data_inscricao,atualizado_em,repetida_de,encerrada_por")}
    hist = b.selecionar("garimpo_historico", "chave_unica,status_anterior,status_novo,alterado_em",
                        filtros={"status_novo": "in.(" + ",".join(STATUS) + ")"})
    return vagas, cand, hist


def calcular(vagas, cand, hist, agora=None):
    agora = (agora or datetime.now(SP)).astimezone(SP)
    ini, fim = semana_anterior(agora)
    ini_antes = ini - timedelta(days=7)
    por_chave = {v["chave_unica"]: v for v in vagas}
    na = lambda d, a, b: d is not None and a <= d < b

    # mesma regra do painel: eliminada pela maquina que voce nao aceitou fica fora de todas as contas
    st = lambda v: cand.get(v["chave_unica"], {}).get("status", "nova")
    # repetidas de outra plataforma nao contam (a original ja conta)
    repetidas = {k for k, c in cand.items() if c.get("repetida_de")}
    cand = {k: c for k, c in cand.items() if k not in repetidas}
    vagas = [v for v in vagas if v["chave_unica"] not in repetidas]
    vagas = [v for v in vagas if not (st(v) == "eliminada" or (st(v) == "nova" and v.get("match_recomendacao") == "eliminado"))]
    por_chave = {v["chave_unica"]: v for v in vagas}
    novas = [v for v in vagas if na(data_vista(v), ini, fim)]
    novas_antes = [v for v in vagas if na(data_vista(v), ini_antes, ini)]
    por_plat, por_rec = {}, {}
    for v in novas:
        p = NOME_PLATAFORMA.get(v.get("plataforma"), v.get("plataforma") or "?")
        r = v.get("match_recomendacao")
        d = por_plat.setdefault(p, {"total": 0, "boas": 0})
        d["total"] += 1
        d["boas"] += r in ("candidatar", "avaliar")
        por_rec[r] = por_rec.get(r, 0) + 1

    abertas = [v for v in vagas if cand.get(v["chave_unica"], {}).get("status", "nova") == "nova"
               and not v.get("encerrada_na_plataforma") and v.get("match_recomendacao") in ("candidatar", "avaliar")]
    melhores = sorted(abertas, key=lambda v: -(v.get("nota_match") or 0))[:5]

    insc = [c for c in cand.values() if c["status"] in INSCRITA]
    insc_semana = [c for c in insc if na(data(c.get("data_inscricao")), ini, fim)]
    respostas = []
    for h in hist:
        if na(data(h.get("alterado_em")), ini, fim) and h["chave_unica"] in por_chave:
            # desistencia sua (encerrada_por = "eu") nao e resposta da empresa
            if h["status_novo"] == "reprovado" and cand.get(h["chave_unica"], {}).get("encerrada_por") == "eu":
                continue
            respostas.append({**por_chave[h["chave_unica"]], "status_novo": h["status_novo"]})
    # desistencia sua nao conta como resposta da empresa (a inscricao continua contando)
    teve_resposta = [c for c in insc if c["status"] in AVANCOU
                     or (c["status"] == "reprovado" and c.get("encerrada_por") != "eu")]
    taxa = round(len(teve_resposta) / len(insc) * 100) if insc else 0

    limite = agora - timedelta(days=DIAS_PARADA)
    paradas = []
    for c in insc:
        quando = data(c.get("atualizado_em")) or data(c.get("data_inscricao"))
        if c["status"] in ("inscrita", "em_analise") and quando and quando <= limite and c["chave_unica"] in por_chave:
            paradas.append({**por_chave[c["chave_unica"]], "dias": (agora - quando).days})
    paradas.sort(key=lambda v: -v["dias"])

    return {"ini": ini, "fim": fim - timedelta(days=1), "novas": len(novas), "novas_antes": len(novas_antes),
            "por_plat": sorted(por_plat.items(), key=lambda x: -x[1]["total"]), "por_rec": por_rec,
            "melhores": melhores, "abertas": len(abertas), "insc_semana": len(insc_semana), "insc_total": len(insc),
            "respostas": respostas, "avancou_total": sum(c["status"] in AVANCOU for c in insc),
            "taxa": taxa, "paradas": paradas}


# ------------------------------------------------------------------ e-mail
MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
         "outubro", "novembro", "dezembro")


def periodo_extenso(ini, fim):
    """"23 a 29 de novembro" ou "30 de novembro a 6 de dezembro"."""
    if ini.month == fim.month:
        return f"{ini.day} a {fim.day} de {MESES[fim.month - 1]}"
    return f"{ini.day} de {MESES[ini.month - 1]} a {fim.day} de {MESES[fim.month - 1]}"


def e(x):
    return html.escape(str(x or ""))


def local(v):
    if v.get("modalidade") == "remote":
        return "Remoto"
    return ", ".join(x for x in (v.get("cidade"), v.get("estado")) if x) or ""


def montar_email(r, tema=None):
    """(assunto, html) do resumo."""
    periodo = f'{r["ini"]:%d/%m} a {r["fim"]:%d/%m}'
    assunto = (f'garimpo · semana {periodo}: {r["novas"]} vagas novas, '
               f'{r["insc_semana"]} {"inscrição" if r["insc_semana"] == 1 else "inscrições"}')
    C = TEMAS[tema or TEMA]
    RC = C["rec"]

    def card(titulo, corpo):
        return (f'<tr><td style="padding:0 0 14px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                f'style="background:{C["card"]};border:1px solid {C["linha"]};border-radius:12px">'
                f'<tr><td style="padding:16px 18px"><div style="font-size:15px;font-weight:700;color:{C["tinta"]};'
                f'margin:0 0 10px">{titulo}</div>{corpo}</td></tr></table></td></tr>')

    def numero(valor, rotulo, cor=C["tinta"]):
        return (f'<td style="padding:4px 6px;text-align:center;width:25%"><div style="font-size:26px;font-weight:700;'
                f'color:{cor}">{valor}</div><div style="font-size:12px;color:{C["suave"]}">{rotulo}</div></td>')

    def vaga_linha(v, extra="", cor=None):
        rec_cor = RC.get(v.get("match_recomendacao"), RC[None])
        titulo = f'<a href="{e(v.get("link") or PAINEL)}" style="color:{C["tinta"]};text-decoration:none;font-weight:600">{e(v.get("titulo"))}</a>'
        sub = " · ".join(x for x in (e(v.get("empresa")), e(local(v)),
                                      NOME_PLATAFORMA.get(v.get("plataforma"), "")) if x)
        return (f'<tr><td style="padding:7px 0;border-top:1px solid {C["linha"]}">{titulo}'
                f'<div style="font-size:12px;color:{C["suave"]};margin-top:2px">{sub}</div></td>'
                f'<td style="padding:7px 0 7px 10px;border-top:1px solid {C["linha"]};text-align:right;white-space:nowrap;'
                f'font-size:13px;color:{cor or rec_cor};font-weight:700">{extra or v.get("nota_match", "")}</td></tr>')

    # números da semana
    topo = ('<table role="presentation" width="100%"><tr>'
            + numero(r["novas"], "vagas novas") + numero(r["insc_semana"], "inscrições", C["verde"])
            + numero(len(r["respostas"]), "respostas") + numero(f'{r["taxa"]}%', "taxa de retorno")
            + '</tr></table>')

    # de onde vieram
    maior = max([d["total"] for _, d in r["por_plat"]] or [1])
    origem = "".join(
        f'<tr><td style="padding:4px 0;font-size:13px;color:{C["tinta"]};width:96px">{e(p)}</td>'
        f'<td style="padding:4px 8px"><div style="height:6px;border-radius:3px;background:{C["barra"]};'
        f'width:{max(4, round(d["total"] / maior * 100))}%"></div></td>'
        f'<td style="padding:4px 0;font-size:13px;text-align:right;color:{C["tinta"]};width:30px"><b>{d["total"]}</b></td>'
        f'<td style="padding:4px 0 4px 8px;font-size:12px;text-align:right;color:{C["suave"]};width:84px;white-space:nowrap">'
        f'{round(d["boas"] / d["total"] * 100)}% boas</td></tr>' for p, d in r["por_plat"])
    recs = " &nbsp; ".join(f'<span style="color:{RC[k]}">●</span> {REC[k]} <b>{n}</b>'
                           for k, n in sorted(r["por_rec"].items(), key=lambda x: -x[1]) if k in REC)
    origem_html = (f'<table role="presentation" width="100%">{origem}</table>'
                   f'<div style="font-size:12px;color:{C["suave"]};margin-top:10px">{recs}</div>') if r["por_plat"] else \
        f'<div style="font-size:13px;color:{C["suave"]}">Nenhuma vaga nova nesta semana.</div>'

    melhores = (f'<table role="presentation" width="100%">{"".join(vaga_linha(v) for v in r["melhores"])}</table>'
                f'<div style="font-size:12px;color:{C["fraco"]};margin-top:8px">{r["abertas"]} vagas boas esperando sua decisão no painel</div>'
                if r["melhores"] else f'<div style="font-size:13px;color:{C["suave"]}">Nenhuma vaga esperando avaliação. Tudo em dia.</div>')

    resp = ('<table role="presentation" width="100%">'
            + "".join(vaga_linha(v, STATUS.get(v["status_novo"], v["status_novo"]),
                              C["alerta"] if v["status_novo"] in ("reprovado", "sem_retorno") else C["verde"])
                  for v in r["respostas"][:10])
            + "</table>") if r["respostas"] else \
        f'<div style="font-size:13px;color:{C["suave"]}">Nenhuma resposta registrada nesta semana.</div>'
    resp += (f'<div style="font-size:12px;color:{C["fraco"]};margin-top:8px">{r["insc_total"]} inscrições no total · '
             f'{r["avancou_total"]} avançaram para teste, entrevista ou proposta</div>')

    paradas = ""
    if r["paradas"]:
        paradas = card(f'⏳ Paradas há mais de {DIAS_PARADA} dias ({len(r["paradas"])})',
                       f'<div style="font-size:12px;color:{C["suave"]};margin-bottom:4px">Vale cobrar a empresa ou marcar como "Sem retorno".</div>'
                       f'<table role="presentation" width="100%">'
                       + "".join(vaga_linha(v, f'{v["dias"]} dias', C["ouro"]) for v in r["paradas"][:8]) + "</table>")

    corpo = (f'<!DOCTYPE html><html lang="pt-BR"><body style="margin:0;padding:0;background:{C["fundo"]};'
             f'font-family:Segoe UI,Arial,sans-serif;color:{C["tinta"]}">'
             f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{C["fundo"]}">'
             f'<tr><td align="center" style="padding:24px 12px">'
             f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px">'
             # topo: faixa verde-mata com a marca a esquerda e o titulo + periodo a direita
             f'<tr><td style="padding:0 0 16px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
             f'style="background:{C["mata"]};border-radius:14px"><tr>'
             f'<td style="padding:18px 22px;vertical-align:middle">'
             f'<img src="{MARCA}" width="128" height="35" alt="garimpo" style="display:block;border:0;width:128px;height:35px"></td>'
             f'<td style="padding:18px 22px;text-align:right;vertical-align:middle">'
             f'<div style="font-size:15px;font-weight:700;color:#f3ecdc">Resumo da semana</div>'
             f'<div style="font-size:13px;color:{C["topo_texto"]};margin-top:2px">{periodo_extenso(r["ini"], r["fim"])}</div>'
             f'</td></tr></table></td></tr>'
             + card("A semana em números", topo)
             + card("De onde vieram as vagas novas", origem_html)
             + card("⭐ Melhores vagas abertas", melhores)
             + card("📩 Respostas das empresas", resp)
             + paradas
             + f'<tr><td align="center" style="padding:6px 0 18px"><a href="{PAINEL}" style="display:inline-block;'
             f'background:{C["botao"]};color:{C["botao_tinta"]};text-decoration:none;font-weight:700;font-size:14px;'
             f'padding:11px 22px;border-radius:10px">Abrir o painel</a></td></tr>'
             f'<tr><td style="font-size:11px;color:{C["fraco"]};text-align:center">Enviado automaticamente pelo robô do garimpo '
             f'toda segunda-feira.</td></tr></table></td></tr></table></body></html>')
    return assunto, corpo


def enviar(assunto, corpo):
    resp = requests.post("https://api.resend.com/emails", timeout=30,
                         headers={"Authorization": f'Bearer {os.environ["RESEND_API_KEY"]}'},
                         json={"from": REMETENTE, "to": [os.environ["RESUMO_EMAIL"]],
                               "subject": assunto, "html": corpo})
    if resp.status_code >= 300:
        raise RuntimeError(f"Resend recusou o envio ({resp.status_code}): {resp.text[:300]}")
    return resp.json().get("id")


# ------------------------------------------------------------------ exemplo (sem banco)
def dados_exemplo():
    agora = datetime.now(SP)
    ini, _ = semana_anterior(agora)
    d = lambda dias: (ini + timedelta(days=dias, hours=10)).isoformat()
    v = lambda i, t, emp, p, nota, rec, dias=1, **k: {"chave_unica": f"x:{i}", "titulo": t, "empresa": emp,
                                                      "plataforma": p, "nota_match": nota, "match_recomendacao": rec,
                                                      "primeiro_visto_em": d(dias), "cidade": "Rio de Janeiro",
                                                      "estado": "RJ", "link": PAINEL, **k}
    vagas = [v(1, "Analista de BI SR", "Grupo Exemplo", "gupy", 92, "candidatar"),
             v(2, "Analista de Dados Pleno", "Empresa A", "indeed", 85, "candidatar", 2),
             v(3, "Analista FP&A", "Empresa B", "greenhouse", 74, "avaliar", 3),
             v(4, "Analista Financeiro", "Empresa C", "indeed", 41, "pular", 3),
             v(5, "Analista de Dados", "Empresa D", "indeed", 15, "eliminado", 4),
             v(6, "Especialista de Pricing", "Empresa E", "gupy", 68, "avaliar", 5),
             v(7, "Analista de Inteligência de Dados", "Empresa F", "gupy", 80, "candidatar", -30),
             v(8, "Analista de Dados SR", "Empresa G", "gupy", 77, "candidatar", -25)]
    cand = {"x:7": {"chave_unica": "x:7", "status": "entrevista", "data_inscricao": d(-28), "atualizado_em": d(2)},
            "x:8": {"chave_unica": "x:8", "status": "em_analise", "data_inscricao": d(-25), "atualizado_em": d(-25)},
            "x:2": {"chave_unica": "x:2", "status": "em_analise", "data_inscricao": d(3), "atualizado_em": d(3)}}
    hist = [{"chave_unica": "x:7", "status_anterior": "em_analise", "status_novo": "entrevista", "alterado_em": d(2)}]
    return vagas, cand, hist


def telegram(texto):
    """Aviso no Telegram de que o resumo saiu (ou nao). Nunca derruba o envio do e-mail."""
    try:
        from avisar import configurado, enviar as enviar_tg
        if configurado():
            enviar_tg(texto)
    except Exception as e:
        print(f"Aviso no Telegram falhou: {e}")


def main():
    previa = "--previa" in sys.argv or "--exemplo" in sys.argv
    if previa:
        return montar_e_enviar(True)
    try:
        r = montar_e_enviar(False)
        # registra o envio (a conferencia das 12h de segunda avisa no Telegram se isso nao aparecer)
        try:
            from datetime import datetime, timezone
            from banco import Supabase
            Supabase().upsert("sistema_estado", [{"chave": "resumo_semanal_ultimo_ok",
                                                   "valor": datetime.now(timezone.utc).isoformat()}], conflito="chave")
        except Exception as e:
            print(f"Nao consegui registrar o envio do resumo: {e}")
        return r
    except Exception as e:
        telegram(f"⚠️ <b>Resumo semanal NÃO enviado</b>\n{html.escape(str(e)[:300])}")
        raise


def montar_e_enviar(previa):
    dados = dados_exemplo() if "--exemplo" in sys.argv else ler_banco()
    r = calcular(*dados)
    assunto, corpo = montar_email(r)
    print(f"Assunto: {assunto}")
    saida = Path(__file__).resolve().parent.parent / "saida"
    saida.mkdir(exist_ok=True)
    (saida / "resumo_semanal.html").write_text(corpo, encoding="utf-8")
    print(f"Prévia salva em {saida / 'resumo_semanal.html'}")
    if previa:
        return 0
    faltam = [k for k in ("RESEND_API_KEY", "RESUMO_EMAIL") if not os.environ.get(k)]
    if faltam:
        print(f"Resumo NÃO enviado: faltam os secrets {', '.join(faltam)} no GitHub.")
        telegram(f"⚠️ <b>Resumo semanal NÃO enviado</b>\nFaltam os secrets {', '.join(faltam)} no GitHub.")
        return 1
    print(f"Enviado pelo Resend (id {enviar(assunto, corpo)}).")
    telegram(f"📧 <b>Resumo semanal enviado</b> para o seu e-mail\n{html.escape(assunto)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
