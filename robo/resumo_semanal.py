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
                   "ashby": "Ashby", "lever": "Lever", "indeed": "Indeed", "linkedin": "LinkedIn"}
REC = {"candidatar": ("Candidatar", "#1f8a68"), "avaliar": ("Avaliar", "#a8770c"),
       "pular": ("Pular", "#3a72c0"), "eliminado": ("Eliminada", "#dc5f4c"), None: ("Aguardando IA", "#8250DF")}
STATUS = {"case": "teste / case", "entrevista": "entrevista", "proposta": "proposta", "contratado": "contratado",
          "reprovado": "não avançou", "sem_retorno": "sem retorno"}
AVANCOU = ("case", "entrevista", "proposta", "contratado")
INSCRITA = ("inscrita", "em_analise", "case", "entrevista", "proposta", "contratado", "reprovado", "sem_retorno")

# cores do garimpo (versao clara, que funciona em qualquer leitor de e-mail)
COR = {"fundo": "#f5f1e8", "card": "#fffdf8", "linha": "#e3dccd", "tinta": "#17231e", "suave": "#5b665f",
       "fraco": "#8c938c", "verde": "#1f5c4c", "verde_claro": "#e2efe9", "ouro": "#8a6410", "ouro_claro": "#fbf0d6"}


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


# ------------------------------------------------------------------ dados
def ler_banco():
    from banco import Supabase
    b = Supabase()
    vagas = b.selecionar("garimpo_vagas", "chave_unica,plataforma,titulo,empresa,cidade,estado,modalidade,link,"
                         "nota_match,match_recomendacao,encerrada_na_plataforma,primeiro_visto_em")
    cand = {c["chave_unica"]: c for c in b.selecionar("garimpo_candidaturas",
                                                      "chave_unica,status,data_inscricao,atualizado_em")}
    hist = b.selecionar("garimpo_historico", "chave_unica,status_anterior,status_novo,alterado_em",
                        filtros={"status_novo": "in.(" + ",".join(STATUS) + ")"})
    return vagas, cand, hist


def calcular(vagas, cand, hist, agora=None):
    agora = (agora or datetime.now(SP)).astimezone(SP)
    ini, fim = semana_anterior(agora)
    ini_antes = ini - timedelta(days=7)
    por_chave = {v["chave_unica"]: v for v in vagas}
    na = lambda d, a, b: d is not None and a <= d < b

    novas = [v for v in vagas if na(data(v.get("primeiro_visto_em")), ini, fim)]
    novas_antes = [v for v in vagas if na(data(v.get("primeiro_visto_em")), ini_antes, ini)]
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
            respostas.append({**por_chave[h["chave_unica"]], "status_novo": h["status_novo"]})
    teve_resposta = [c for c in insc if c["status"] in AVANCOU + ("reprovado",)]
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
def e(x):
    return html.escape(str(x or ""))


def local(v):
    if v.get("modalidade") == "remote":
        return "Remoto"
    return ", ".join(x for x in (v.get("cidade"), v.get("estado")) if x) or ""


def montar_email(r):
    """(assunto, html) do resumo."""
    periodo = f'{r["ini"]:%d/%m} a {r["fim"]:%d/%m}'
    assunto = (f'garimpo · semana {periodo}: {r["novas"]} vagas novas, '
               f'{r["insc_semana"]} {"inscrição" if r["insc_semana"] == 1 else "inscrições"}')
    dif = r["novas"] - r["novas_antes"]
    dif_txt = (f"+{dif}" if dif > 0 else str(dif)) + " vs. semana anterior" if r["novas_antes"] else "primeira semana com comparação"
    C = COR

    def card(titulo, corpo):
        return (f'<tr><td style="padding:0 0 14px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                f'style="background:{C["card"]};border:1px solid {C["linha"]};border-radius:12px">'
                f'<tr><td style="padding:16px 18px"><div style="font-size:15px;font-weight:700;color:{C["tinta"]};'
                f'margin:0 0 10px">{titulo}</div>{corpo}</td></tr></table></td></tr>')

    def numero(valor, rotulo, cor=C["tinta"]):
        return (f'<td style="padding:4px 6px;text-align:center;width:25%"><div style="font-size:26px;font-weight:700;'
                f'color:{cor}">{valor}</div><div style="font-size:12px;color:{C["suave"]}">{rotulo}</div></td>')

    def vaga_linha(v, extra="", cor=None):
        rec = REC.get(v.get("match_recomendacao"), REC[None])
        titulo = f'<a href="{e(v.get("link") or PAINEL)}" style="color:{C["tinta"]};text-decoration:none;font-weight:600">{e(v.get("titulo"))}</a>'
        sub = " · ".join(x for x in (e(v.get("empresa")), e(local(v)),
                                      NOME_PLATAFORMA.get(v.get("plataforma"), "")) if x)
        return (f'<tr><td style="padding:7px 0;border-top:1px solid {C["linha"]}">{titulo}'
                f'<div style="font-size:12px;color:{C["suave"]};margin-top:2px">{sub}</div></td>'
                f'<td style="padding:7px 0 7px 10px;border-top:1px solid {C["linha"]};text-align:right;white-space:nowrap;'
                f'font-size:13px;color:{cor or rec[1]};font-weight:700">{extra or v.get("nota_match", "")}</td></tr>')

    # números da semana
    topo = ('<table role="presentation" width="100%"><tr>'
            + numero(r["novas"], "vagas novas") + numero(r["insc_semana"], "inscrições", C["verde"])
            + numero(len(r["respostas"]), "respostas") + numero(f'{r["taxa"]}%', "taxa de retorno")
            + f'</tr></table><div style="font-size:12px;color:{C["fraco"]};text-align:center;margin-top:6px">{dif_txt}</div>')

    # de onde vieram
    maior = max([d["total"] for _, d in r["por_plat"]] or [1])
    origem = "".join(
        f'<tr><td style="padding:4px 0;font-size:13px;color:{C["tinta"]};width:96px">{e(p)}</td>'
        f'<td style="padding:4px 8px"><div style="height:6px;border-radius:3px;background:{C["verde"]};'
        f'width:{max(4, round(d["total"] / maior * 100))}%"></div></td>'
        f'<td style="padding:4px 0;font-size:13px;text-align:right;color:{C["tinta"]};width:30px"><b>{d["total"]}</b></td>'
        f'<td style="padding:4px 0 4px 8px;font-size:12px;text-align:right;color:{C["suave"]};width:84px;white-space:nowrap">'
        f'{round(d["boas"] / d["total"] * 100)}% boas</td></tr>' for p, d in r["por_plat"])
    recs = " &nbsp; ".join(f'<span style="color:{REC[k][1]}">●</span> {REC[k][0]} <b>{n}</b>'
                           for k, n in sorted(r["por_rec"].items(), key=lambda x: -x[1]) if k in REC)
    origem_html = (f'<table role="presentation" width="100%">{origem}</table>'
                   f'<div style="font-size:12px;color:{C["suave"]};margin-top:10px">{recs}</div>') if r["por_plat"] else \
        f'<div style="font-size:13px;color:{C["suave"]}">Nenhuma vaga nova nesta semana.</div>'

    melhores = (f'<table role="presentation" width="100%">{"".join(vaga_linha(v) for v in r["melhores"])}</table>'
                f'<div style="font-size:12px;color:{C["fraco"]};margin-top:8px">{r["abertas"]} vagas boas esperando sua decisão no painel</div>'
                if r["melhores"] else f'<div style="font-size:13px;color:{C["suave"]}">Nenhuma vaga esperando avaliação. Tudo em dia.</div>')

    resp = ('<table role="presentation" width="100%">'
            + "".join(vaga_linha(v, STATUS.get(v["status_novo"], v["status_novo"]),
                              "#dc5f4c" if v["status_novo"] in ("reprovado", "sem_retorno") else C["verde"])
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
             f'<tr><td style="padding:0 0 16px"><div style="font-size:22px;font-weight:800;color:{C["verde"]}">garimpo</div>'
             f'<div style="font-size:14px;color:{C["suave"]}">Resumo da semana · {periodo}</div></td></tr>'
             + card("A semana em números", topo)
             + card("De onde vieram as vagas novas", origem_html)
             + card("⭐ Melhores vagas abertas", melhores)
             + card("📩 Respostas das empresas", resp)
             + paradas
             + f'<tr><td align="center" style="padding:6px 0 18px"><a href="{PAINEL}" style="display:inline-block;'
             f'background:{C["verde"]};color:#ffffff;text-decoration:none;font-weight:700;font-size:14px;'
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


def main():
    previa = "--previa" in sys.argv or "--exemplo" in sys.argv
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
        return 1
    print(f"Enviado pelo Resend (id {enviar(assunto, corpo)}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
