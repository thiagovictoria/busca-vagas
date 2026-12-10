"""
Aviso no Telegram quando aparecem vagas novas.

Chamado pelo match.py ao final de cada execucao, com as vagas que acabaram de ser avaliadas.
Avisa todas as vagas avaliadas (candidatar, avaliar, pular e eliminado), menos as encerradas
na plataforma e as que voce ja descartou no painel. As eliminadas vem depois das outras e trazem
o motivo dado pela IA (requisito obrigatorio que voce nao tem ou salario abaixo do minimo).
Manda UMA MENSAGEM POR VAGA (maior nota primeiro), com botoes "Ver na <plataforma>", "✅ Inscrito"
e "🗑 Descartar". Os botoes sao tratados pela funcao "telegram" do Supabase (supabase/functions/telegram):
Inscrito marca a vaga como "Em analise", Descartar manda para "Descartadas", e a mensagem some.
O numero de cada mensagem fica na tabela telegram_mensagens, para a mensagem sumir tambem quando
a vaga e marcada (inscrita ou descartada) pelo site.
Todas chegam com som. Se nao houver nada novo, nao manda nada.

Destino: o grupo "Garimpo" no Telegram, separado em topicos (Vagas, E-mails, Robos).
As vagas vao para o topico Vagas; o resto (alertas, resumo, empresas) vai para Robos.
Variaveis (no GitHub: secret TELEGRAM_TOKEN). TELEGRAM_GRUPO_ID e opcional (padrao abaixo).
Sem o token, nao faz nada.

Teste manual:  python robo/avisar.py --teste
"""

import html
import os
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

PAINEL = "https://thiagovictoria.github.io/garimpo/"
NAO_AVISAR = ()   # todas as recomendacoes sao avisadas (eliminadas com o motivo)
# eliminadas avaliadas antes disto nao sao reenviadas pela rede de seguranca (o aviso delas comecou aqui)
ELIMINADAS_DESDE = "2026-12-01T15:45:00+00:00"
MAX_POR_COLETA = 25   # acima disso, manda as 25 melhores e um aviso com o restante
ICONE = {"candidatar": "🟢", "avaliar": "🟡", "pular": "🔵", "eliminado": "🔴"}
NOME_REC = {"candidatar": "Candidatar", "avaliar": "Avaliar", "pular": "Pular", "eliminado": "Eliminada"}
CONTRATO = {"vacancy_type_effective": "CLT", "vacancy_legal_entity": "PJ",
            "Prazo indeterminado": "Prazo indeterminado", "Prazo determinado": "Prazo determinado"}
SP = ZoneInfo("America/Sao_Paulo")
MODALIDADE = {"remote": "Remoto", "hybrid": "Híbrido", "on-site": "Presencial"}
NOME_PLATAFORMA = {"gupy": "Gupy", "solides": "Sólides", "greenhouse": "Greenhouse", "ashby": "Ashby", "lever": "Lever", "indeed": "Indeed", "firjan": "Firjan"}
SO_DIA = {"solides", "indeed", "firjan"}   # plataformas que informam so o dia da publicacao (sem hora)

# Grupo "Garimpo" (com topicos). O numero do grupo e de cada topico nao sao segredo.
GRUPO = os.environ.get("TELEGRAM_GRUPO_ID") or "-1005893270047"
TOPICOS = {"vagas": 2, "emails": 4, "robos": 6}


def configurado():
    return bool(os.environ.get("TELEGRAM_TOKEN"))


def enviar(texto, botoes=None, silencioso=False, topico="robos"):
    """Manda no grupo, no topico indicado ("vagas", "emails" ou "robos")."""
    token = os.environ["TELEGRAM_TOKEN"]
    corpo = {"chat_id": GRUPO, "message_thread_id": TOPICOS[topico], "text": texto, "parse_mode": "HTML", "disable_web_page_preview": True,
             "disable_notification": silencioso}
    if botoes:  # (texto, url) abre link; (texto, None, dados) e botao de acao
        links = [{"text": b[0], "url": b[1]} for b in botoes if b[1]]
        acoes = [{"text": b[0], "callback_data": b[2]} for b in botoes if not b[1]]
        linhas = [links] + ([acoes] if len(acoes) <= 2 else [acoes[i:i + 2] for i in range(0, len(acoes), 2)])
        corpo["reply_markup"] = {"inline_keyboard": [linha for linha in linhas if linha]}
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=30, json=corpo)
    if not r.ok:
        # nunca imprime o token: so o status e a descricao do Telegram
        raise RuntimeError(f"Telegram respondeu {r.status_code}: {r.json().get('description', '')}")
    return r.json()["result"]["message_id"]


def local(v):
    mod = MODALIDADE.get(v.get("modalidade") or "", "")
    if mod == "Remoto" or not v.get("cidade"):
        return mod or "-"
    return f"{v['cidade']} · {mod}" if mod else v["cidade"]


def quando(v):
    publicado = bool(v.get("publicado_em"))
    valor = v.get("publicado_em") or v.get("primeiro_visto_em")
    try:
        d = datetime.fromisoformat(str(valor).replace("Z", "+00:00")).astimezone(SP)
    except Exception:
        return ""
    hoje = datetime.now(SP).date()
    dia = "hoje" if d.date() == hoje else ("ontem" if (hoje - d.date()).days == 1 else d.strftime("%d/%m"))
    if not publicado:
        return f"Encontrada {dia}, {d:%H:%M}"
    if v.get("plataforma") in SO_DIA:
        return f"Publicada {dia}"
    return f"Publicada {dia}, {d:%H:%M}"


def montar(v):
    """Texto e botoes de uma vaga."""
    e = lambda x: html.escape(str(x or ""))
    rec = v.get("match_recomendacao")
    detalhes = " · ".join(x for x in (e(v.get("empresa")), e(local(v)),
                                       CONTRATO.get(v.get("tipo_contrato"), "")) if x)
    fonte = NOME_PLATAFORMA.get(v.get("plataforma") or "gupy", "")
    linhas = [f'{ICONE.get(rec, "•")} <b>{NOME_REC.get(rec, rec or "")} · {v.get("nota_match", "")}</b> · {fonte}',
              f'<b>{e(v.get("titulo"))}</b>', detalhes]
    if rec == "eliminado":
        motivo = v.get("match_eliminatorio") or v.get("motivo_match")
        if motivo:
            linhas.append(f"<b>Motivo:</b> {e(motivo)[:300]}")
    if quando(v):
        linhas.append(f"<i>{quando(v)}</i>")
    p = v.get("possivel")
    if p:
        st = {"nova": "para avaliar", "descartada": "descartada", "eliminada": "eliminada"}.get(p.get("status"), "você já se inscreveu")
        linhas.append(f"⚠️ <b>Possível repetida</b> de: {e(p.get('titulo'))} · {e(p.get('empresa'))} "
                      f"({NOME_PLATAFORMA.get(p.get('plataforma'), '')}, {st})")
    chave = v.get("chave_unica") or "teste"
    nome = NOME_PLATAFORMA.get(v.get("plataforma") or "gupy", "site")
    # vaga eliminada pela maquina: "Eliminar" confirma a eliminacao (nao conta em nada), nao e um descarte
    fim = ("⛔ Eliminar", None, f"elim:{chave}") if rec == "eliminado" else ("🗑 Descartar", None, f"desc:{chave}")
    botoes = (([(f"Ver na {nome}", v["link"])] if v.get("link") else [])
              + [("✅ Inscrito", None, f"insc:{chave}"), fim])
    if p:   # possivel repetida: voce confirma ou dispensa
        botoes += [("🔁 É a mesma", None, f"rep:{chave}"), ("Não é", None, f"nrep:{chave}")]
    return "\n".join(linhas), botoes


def guardar_mensagens(enviadas):
    """Guarda {chave_unica: message_id} para a funcao do Telegram apagar a mensagem depois."""
    if not enviadas:
        return
    try:
        from banco import Supabase
        Supabase().upsert("telegram_mensagens", [{"chave_unica": c, "chat_id": GRUPO, "message_id": m}
                                              for c, m in enviadas.items()])
    except Exception as e:
        print(f"Aviso no Telegram: nao consegui guardar os numeros das mensagens ({e})")


def situacao(chaves):
    """-> (fora, possiveis): chaves que nao devem ser avisadas (descartadas, eliminadas ou repetidas de outra
    vaga) e {chave: vaga original sugerida} para as possiveis repetidas. Se der erro, nada."""
    if not chaves:
        return set(), {}
    try:
        from banco import Supabase, filtro_em
        banco = Supabase()
        linhas = banco.selecionar("garimpo_candidaturas", "chave_unica,status,repetida_de,possivel_repetida_de",
                                  filtros={"chave_unica": filtro_em(list(chaves))})
        fora = {l["chave_unica"] for l in linhas if l["status"] in ("descartada", "eliminada") or l.get("repetida_de")}
        sug = {l["chave_unica"]: l["possivel_repetida_de"] for l in linhas
               if l.get("possivel_repetida_de") and l["possivel_repetida_de"] != "-"}
        possiveis = {}
        if sug:
            orig = {o["chave_unica"]: o for o in banco.selecionar("garimpo_vagas", "chave_unica,plataforma,titulo,empresa",
                                                                 filtros={"chave_unica": filtro_em(list(set(sug.values())))})}
            st = {c["chave_unica"]: c["status"] for c in banco.selecionar("garimpo_candidaturas", "chave_unica,status",
                                                                         filtros={"chave_unica": filtro_em(list(set(sug.values())))})}
            for k, o in sug.items():
                if o in orig:
                    possiveis[k] = {**orig[o], "status": st.get(o)}
        return fora, possiveis
    except Exception as e:
        print(f"Aviso no Telegram: nao consegui checar descartadas/repetidas ({e})")
        return set(), {}


def descartadas(chaves):
    return situacao(chaves)[0]


def avisar_novas(vagas):
    """vagas: dicts com titulo, empresa, cidade, modalidade, link, nota_match, match_recomendacao,
    encerrada_na_plataforma. Nunca derruba a execucao: erros so sao impressos."""
    if not configurado():
        print("Aviso no Telegram: nao configurado (sem TELEGRAM_TOKEN).")
        return
    novas = [v for v in vagas if v.get("match_recomendacao") not in NAO_AVISAR and not v.get("encerrada_na_plataforma")]
    fora, possiveis = situacao({v.get("chave_unica") for v in novas} - {None})
    novas = [{**v, "possivel": possiveis.get(v.get("chave_unica"))} for v in novas if v.get("chave_unica") not in fora]
    if not novas:
        print("Aviso no Telegram: nenhuma vaga nova para avisar.")
        return
    # as boas primeiro (maior nota antes); as eliminadas no fim
    novas.sort(key=lambda v: (v.get("match_recomendacao") == "eliminado", -(v.get("nota_match") or 0)))
    enviadas = {}
    for v in novas[:MAX_POR_COLETA]:
        try:
            texto, botoes = montar(v)
            enviadas[v["chave_unica"]] = enviar(texto, botoes, topico="vagas")
        except Exception as e:
            print(f"Aviso no Telegram: FALHOU em {v.get('chave_unica')} ({e})")
        time.sleep(1.1)  # o Telegram aceita ~1 mensagem por segundo no mesmo chat
    resto = len(novas) - MAX_POR_COLETA
    if resto > 0:
        try:
            enviar(f"+ {resto} outras vagas novas nesta coleta. Veja no painel.", [("Abrir o painel", PAINEL)],
                   topico="vagas")
        except Exception as e:
            print(f"Aviso no Telegram: FALHOU no resumo ({e})")
    guardar_mensagens(enviadas)
    print(f"Aviso no Telegram: {len(enviadas)} de {len(novas)} vagas enviadas.")


def avisar_pendentes(plataforma, horas=48):
    """Rede de seguranca: avisa vagas desta plataforma que ja tem nota (inclusive eliminadas), continuam
    "nova" e nunca tiveram mensagem no Telegram (ex.: a execucao anterior parou antes do aviso)."""
    if not configurado():
        return
    from datetime import timedelta, timezone
    from banco import Supabase, filtro_em
    banco = Supabase()
    desde = (datetime.now(timezone.utc) - timedelta(hours=horas)).isoformat()
    vagas = banco.selecionar("garimpo_vagas", "chave_unica,plataforma,titulo,empresa,cidade,estado,modalidade,"
                             "tipo_contrato,link,nota_match,match_recomendacao,match_eliminatorio,motivo_match,"
                             "encerrada_na_plataforma,publicado_em,primeiro_visto_em,match_avaliado_em",
                             filtros={"plataforma": f"eq.{plataforma}", "match_avaliado_em": f"gte.{desde}"})
    limite = datetime.fromisoformat(ELIMINADAS_DESDE)
    vagas = [v for v in vagas if v.get("match_recomendacao") != "eliminado"
             or (v.get("match_avaliado_em") and datetime.fromisoformat(v["match_avaliado_em"].replace("Z", "+00:00")) >= limite)]
    if not vagas:
        return
    chaves = [v["chave_unica"] for v in vagas]
    ja, novas = set(), set()
    for i in range(0, len(chaves), 100):
        lote = filtro_em(chaves[i:i + 100])
        ja |= {x["chave_unica"] for x in banco.selecionar("telegram_mensagens", "chave_unica", filtros={"chave_unica": lote})}
        novas |= {x["chave_unica"] for x in banco.selecionar("garimpo_candidaturas", "chave_unica",
                                                             filtros={"chave_unica": lote, "status": "eq.nova"})}
    faltam = [v for v in vagas if v["chave_unica"] not in ja and v["chave_unica"] in novas]
    print(f"Pendentes de aviso ({plataforma}): {len(faltam)}")
    if faltam:
        avisar_novas(faltam)


if __name__ == "__main__":
    if "--pendentes" in sys.argv:
        avisar_pendentes(sys.argv[sys.argv.index("--pendentes") + 1])
        sys.exit(0)
    if "--teste" in sys.argv:
        if not configurado():
            print("Falta o secret TELEGRAM_TOKEN.")
            sys.exit(1)
        agora = datetime.now(SP).isoformat()
        exemplo = [{"titulo": "Analista de BI SR (exemplo)", "empresa": "Empresa Teste", "cidade": "",
                    "modalidade": "remote", "tipo_contrato": "vacancy_type_effective", "link": PAINEL,
                    "nota_match": 97, "match_recomendacao": "candidatar", "publicado_em": agora},
                   {"titulo": "Analista de Dados Sênior (exemplo)", "empresa": "Outra Empresa",
                    "cidade": "Rio de Janeiro", "modalidade": "on-site", "tipo_contrato": "vacancy_legal_entity",
                    "plataforma": "solides",
                    "link": PAINEL, "nota_match": 68, "match_recomendacao": "avaliar", "publicado_em": agora},
                   {"titulo": "Analista de Pricing Pl (exemplo)", "empresa": "Mais Uma", "cidade": "Rio de Janeiro",
                    "modalidade": "hybrid", "link": PAINEL, "nota_match": 41, "match_recomendacao": "pular",
                    "publicado_em": agora},
                   {"titulo": "Analista Financeiro (exemplo)", "empresa": "Empresa Exemplo", "cidade": "Florianópolis",
                    "modalidade": "remote", "plataforma": "indeed", "link": PAINEL, "nota_match": 15,
                    "match_recomendacao": "eliminado", "publicado_em": agora,
                    "match_eliminatorio": "exige atuação híbrida presencial em Florianópolis/SC"}]
        enviar("✅ Teste do Garimpo: toque em \"✅ Inscrito\" ou \"🗑 Descartar\" numa das vagas de exemplo; ela deve sumir.",
               topico="vagas")
        for v in exemplo:
            time.sleep(1.1)
            texto, botoes = montar(v)
            enviar(texto, botoes, topico="vagas")
        if "--todos" in sys.argv:
            time.sleep(1.1)
            enviar("📧 Teste: aqui chegam as respostas de recrutadores.", topico="emails", silencioso=True)
            time.sleep(1.1)
            enviar("⚙️ Teste: aqui chegam falhas e avisos dos robôs.", topico="robos", silencioso=True)
        print("Mensagens de teste enviadas.")
