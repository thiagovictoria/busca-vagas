"""
Aviso no Telegram quando aparecem vagas novas.

Chamado pelo match.py ao final de cada execucao, com as vagas que acabaram de ser avaliadas.
Avisa so as recomendadas pela IA ("candidatar" e "avaliar") e ainda abertas na plataforma.
Manda UMA mensagem por execucao; se nao houver nada novo, nao manda nada.

Variaveis (no GitHub: secrets TELEGRAM_TOKEN e TELEGRAM_CHAT_ID). Sem elas, nao faz nada.

Teste manual:  python robo/avisar.py --teste
"""

import html
import os
import sys

import requests

PAINEL = "https://thiagovictoria.github.io/busca-vagas-painel/"
AVISAR = ("candidatar", "avaliar")
MAX_NA_MENSAGEM = 15
ICONE = {"candidatar": "🟢", "avaliar": "🟡"}
MODALIDADE = {"remote": "Remoto", "hybrid": "Híbrido", "on-site": "Presencial"}


def configurado():
    return bool(os.environ.get("TELEGRAM_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def enviar(texto):
    token, chat = os.environ["TELEGRAM_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]
    r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=30, json={
        "chat_id": chat, "text": texto, "parse_mode": "HTML", "disable_web_page_preview": True})
    if not r.ok:
        # nunca imprime o token: so o status e a descricao do Telegram
        raise RuntimeError(f"Telegram respondeu {r.status_code}: {r.json().get('description', '')}")


def local(v):
    mod = MODALIDADE.get(v.get("modalidade") or "", "")
    if mod == "Remoto" or not v.get("cidade"):
        return mod or "-"
    return f"{v['cidade']} · {mod}" if mod else v["cidade"]


def montar(vagas):
    vagas = sorted(vagas, key=lambda v: -(v.get("nota_match") or 0))
    n = len(vagas)
    linhas = [f"<b>Garimpo · {n} vaga{'s' if n > 1 else ''} nova{'s' if n > 1 else ''}</b>", ""]
    for v in vagas[:MAX_NA_MENSAGEM]:
        e = lambda x: html.escape(str(x or ""))
        titulo = f'<a href="{e(v["link"])}">{e(v.get("titulo"))}</a>' if v.get("link") else e(v.get("titulo"))
        linhas.append(f'{ICONE.get(v.get("match_recomendacao"), "•")} <b>{v.get("nota_match", "")}</b> · {titulo}')
        linhas.append(f'      {e(v.get("empresa"))} · {e(local(v))}')
    if n > MAX_NA_MENSAGEM:
        linhas.append(f"\n+ {n - MAX_NA_MENSAGEM} outras no painel")
    linhas.append(f'\n<a href="{PAINEL}">Abrir o painel</a>')
    return "\n".join(linhas)


def avisar_novas(vagas):
    """vagas: dicts com titulo, empresa, cidade, modalidade, link, nota_match, match_recomendacao,
    encerrada_na_plataforma. Nunca derruba a execucao: erros so sao impressos."""
    if not configurado():
        print("Aviso no Telegram: nao configurado (sem TELEGRAM_TOKEN/TELEGRAM_CHAT_ID).")
        return
    novas = [v for v in vagas if v.get("match_recomendacao") in AVISAR and not v.get("encerrada_na_plataforma")]
    if not novas:
        print("Aviso no Telegram: nenhuma vaga nova recomendada.")
        return
    try:
        enviar(montar(novas))
        print(f"Aviso no Telegram: enviado ({len(novas)} vagas).")
    except Exception as e:
        print(f"Aviso no Telegram: FALHOU ({e})")


if __name__ == "__main__":
    if "--teste" in sys.argv:
        if not configurado():
            print("Faltam os secrets TELEGRAM_TOKEN e/ou TELEGRAM_CHAT_ID.")
            sys.exit(1)
        exemplo = [{"titulo": "Analista de BI (exemplo)", "empresa": "Empresa Teste", "cidade": "Rio de Janeiro",
                    "modalidade": "hybrid", "link": PAINEL, "nota_match": 90, "match_recomendacao": "candidatar"},
                   {"titulo": "Analista de Dados (exemplo)", "empresa": "Outra Empresa", "cidade": "",
                    "modalidade": "remote", "link": PAINEL, "nota_match": 68, "match_recomendacao": "avaliar"}]
        enviar("✅ Teste do Garimpo: os avisos estão funcionando.\n\n" + montar(exemplo))
        print("Mensagem de teste enviada.")
