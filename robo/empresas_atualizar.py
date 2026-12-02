"""Atualiza as listas de empresas da Greenhouse, Ashby e Lever (tabela garimpo_empresas). Mensal.

1. Checa as empresas da lista: o painel ainda responde? quantas vagas no Brasil? quantas passariam
   pelos filtros do garimpo (termo no titulo, cargo e local)?
2. Procura empresas novas:
   a) links de paineis Greenhouse/Ashby/Lever citados nas vagas ja gravadas (Indeed, Gupy, LinkedIn...);
   b) nomes das empresas das outras plataformas, testados como painel nas tres (ex.: "AB InBev" -> abinbev).
3. Inclui sozinho (origem 'auto') quem tem painel no ar e pelo menos 1 vaga que passaria hoje.
   Nunca tira ninguem: painel fora do ar e empresa sem vaga no Brasil ha 90+ dias viram so aviso.
   Empresa desligada a mao (ativo = false) nao volta.
Avisa no Telegram o inicio e o fim (com o resumo). --previa: so mostra, nao grava nem avisa.
"""

import argparse
import html
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

import ashby_coletar as ashby
import lever_coletar as lever
from banco import Supabase
from coletar_vagas import cargo_fora_do_perfil, normalizar
from greenhouse_coletar import EMPRESAS as GH_PADRAO, classificar_local, termos_do_titulo

PLATAFORMAS = ("greenhouse", "ashby", "lever")
NOME_PLAT = {"greenhouse": "Greenhouse", "ashby": "Ashby", "lever": "Lever"}
PADRAO = {"greenhouse": {p: None for p in GH_PADRAO}, "ashby": ashby.EMPRESAS, "lever": lever.EMPRESAS}
MAX_NOVAS = 15            # no maximo por execucao (as com mais vagas passando primeiro)
DIAS_SEM_VAGA = 90
BRASIL = re.compile(r"brasil|brazil|\bbr\b|sao paulo|rio de janeiro|belo horizonte|curitiba|campinas|"
                    r"florianopolis|porto alegre|recife|niteroi")
LINKS = {
    "greenhouse": re.compile(r"(?:job-)?boards(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([a-z0-9_-]+)", re.I),
    "ashby": re.compile(r"jobs\.ashbyhq\.com/([a-z0-9._-]+)", re.I),
    "lever": re.compile(r"jobs\.(?:eu\.)?lever\.co/([a-z0-9._-]+)", re.I),
}
GENERICAS = {"banco", "companhia", "cia", "instituto", "empresa", "the", "de", "da", "do", "e"}
NAO_PAINEL = {"embed", "jobs", "job", "apply", "careers", "v1", "boards", "api"}
SESSAO = requests.Session()
SESSAO.headers.update({"User-Agent": "garimpo"})


# ---------- leitura de um painel (leve: so o que precisa para contar) ----------
def vagas_greenhouse(painel):
    for host in ("https://boards-api.greenhouse.io", "https://boards-api.eu.greenhouse.io"):
        r = SESSAO.get(f"{host}/v1/boards/{painel}/jobs", timeout=40)
        if r.status_code == 404:
            continue
        r.raise_for_status()
        jobs = r.json().get("jobs", [])
        nome = next((j.get("company_name") for j in jobs if j.get("company_name")), None)
        if not nome:
            try:
                nome = SESSAO.get(f"{host}/v1/boards/{painel}", timeout=20).json().get("name")
            except Exception:
                nome = None
        return nome, [(j.get("title") or "", (j.get("location") or {}).get("name") or "", j) for j in jobs]
    return None, None


def vagas_ashby(painel):
    r = SESSAO.get(ashby.API.format(painel), timeout=40)
    if r.status_code == 404:
        return None, None
    r.raise_for_status()
    jobs = [j for j in r.json().get("jobs", []) if j.get("isListed", True)]
    return None, [(j.get("title") or "", ashby.local_texto(j), j) for j in jobs]


def vagas_lever(painel):
    for host in lever.HOSTS:
        r = SESSAO.get(f"{host}/v0/postings/{painel}", params={"mode": "json"}, timeout=60)
        if r.status_code == 404:
            continue
        r.raise_for_status()
        jobs = r.json()
        if not isinstance(jobs, list):
            return None, None
        return None, [(j.get("text") or "", lever.local_texto(j), j) for j in jobs]
    return None, None


LER = {"greenhouse": vagas_greenhouse, "ashby": vagas_ashby, "lever": vagas_lever}


def avaliar(plataforma, painel):
    """-> dict com painel_ok, nome, total, brasil, passam, exemplos (mesmos filtros da porta 1 do garimpo)."""
    try:
        nome, vagas = LER[plataforma](painel)
    except Exception as e:
        return {"painel_ok": False, "erro": str(e)[:120]}
    if vagas is None:
        return {"painel_ok": False, "erro": "painel nao existe"}
    brasil, passam = 0, []
    for titulo, local, j in vagas:
        if plataforma == "lever":
            _, _, _, passou = lever.classificar_lever(j)
        else:
            _, _, _, passou = classificar_local(local, titulo)
        if passou or BRASIL.search(normalizar(local)):
            brasil += 1
        if passou and termos_do_titulo(titulo) and not cargo_fora_do_perfil(titulo):
            passam.append(titulo)
    return {"painel_ok": True, "nome": nome, "total": len(vagas), "brasil": brasil,
            "passam": len(passam), "exemplos": passam[:3]}


# ---------- candidatas ----------
def variantes(nome):
    """'AB InBev' -> abinbev, ab-inbev; 'Grupo Boticário S.A.' -> grupoboticario, boticario..."""
    n = normalizar(nome)
    n = re.sub(r"\b(s\.?a\.?|ltda\.?|me|eireli|inc\.?|llc|group|grupo|brasil|brazil|do brasil)\b", " ", n)
    palavras = re.findall(r"[a-z0-9]+", n)
    if not palavras:
        return set()
    v = {"".join(palavras), "-".join(palavras)}
    sem_generico = [w for w in palavras if w not in GENERICAS]
    if sem_generico and sem_generico != palavras:          # "banco btg pactual" -> btgpactual
        v |= {"".join(sem_generico), "-".join(sem_generico)}
    if len(sem_generico) > 1 and len(sem_generico[0]) >= 4:  # 1a palavra so se nao for generica
        v.add(sem_generico[0])
    return {x for x in v if len(x) >= 3 and x not in NAO_PAINEL}


def candidatas(banco, conhecidas):
    vagas = banco.selecionar("garimpo_vagas", "plataforma,empresa,link,descricao")
    achadas = {}   # (plataforma, painel) -> nome sugerido
    for v in vagas:
        texto = f"{v.get('link') or ''} {v.get('descricao') or ''}"
        for plat, rx in LINKS.items():
            for painel in rx.findall(texto):
                painel = painel.lower().strip(".-_")
                if painel and painel not in NAO_PAINEL:
                    achadas.setdefault((plat, painel), None)
    nomes = {v["empresa"] for v in vagas if v.get("empresa") and v.get("plataforma") not in PLATAFORMAS
             and "confidencial" not in normalizar(v["empresa"])}
    for nome in nomes:
        for painel in variantes(nome):
            for plat in PLATAFORMAS:
                achadas.setdefault((plat, painel), nome)
    return {k: n for k, n in achadas.items() if k not in conhecidas}


# ---------- programa ----------
def telegram(texto):
    try:
        from avisar import configurado, enviar
        if configurado():
            enviar(texto)
    except Exception as e:
        print(f"Aviso no Telegram falhou: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--previa", action="store_true", help="so mostra o resultado: nao grava nem avisa")
    op = ap.parse_args()
    if not op.previa:
        telegram("🔄 <b>Atualização das listas de empresas iniciada</b>\nGreenhouse, Ashby e Lever")
    try:
        return rodar(op.previa)
    except Exception as e:
        if not op.previa:
            telegram(f"⚠️ <b>Atualização das listas de empresas falhou</b>\n{html.escape(str(e)[:300])}")
        raise


def rodar(previa):
    agora = datetime.now(timezone.utc)
    banco = Supabase()
    linhas = banco.selecionar("garimpo_empresas", "plataforma,painel,nome,ativo,incluida_em,ultima_vaga_brasil")
    if not linhas:   # tabela ainda vazia: parte das listas do codigo
        linhas = [{"plataforma": p, "painel": k, "nome": n, "ativo": True, "incluida_em": None,
                   "ultima_vaga_brasil": None} for p, d in PADRAO.items() for k, n in d.items()]
    conhecidas = {(l["plataforma"], l["painel"]) for l in linhas}
    ativas = [l for l in linhas if l.get("ativo")]

    # 1. checagem das atuais
    with ThreadPoolExecutor(8) as ex:
        resultados = list(ex.map(lambda l: avaliar(l["plataforma"], l["painel"]), ativas))
    falhos, sem_vagas, atualizacoes = [], [], []
    for l, r in zip(ativas, resultados):
        rotulo = f"{l.get('nome') or l['painel']} ({NOME_PLAT[l['plataforma']]})"
        valores = {"ultima_checagem": agora.isoformat(), "painel_ok": r["painel_ok"]}
        if not r["painel_ok"]:
            falhos.append(rotulo)
        else:
            valores.update({"vagas_total": r["total"], "vagas_brasil": r["brasil"], "vagas_passam": r["passam"]})
            if r["brasil"]:
                valores["ultima_vaga_brasil"] = agora.isoformat()
            else:
                desde = l.get("ultima_vaga_brasil") or l.get("incluida_em")
                if desde and datetime.fromisoformat(desde) < agora - timedelta(days=DIAS_SEM_VAGA):
                    sem_vagas.append(rotulo)
        atualizacoes.append((l, valores))
    print(f"Checadas: {len(ativas)} | paineis fora do ar: {len(falhos)} | sem vagas no Brasil ha "
          f"{DIAS_SEM_VAGA}+ dias: {len(sem_vagas)}", flush=True)

    # 2. candidatas novas
    cands = candidatas(banco, conhecidas)
    print(f"Candidatas a testar: {len(cands)}", flush=True)
    chaves = list(cands)
    with ThreadPoolExecutor(12) as ex:
        avals = list(ex.map(lambda k: avaliar(*k), chaves))
    aprovadas = sorted(((k, r) for k, r in zip(chaves, avals) if r.get("painel_ok") and r["passam"] >= 1),
                       key=lambda kr: -kr[1]["passam"])[:MAX_NOVAS]
    novas = []
    for (plat, painel), r in aprovadas:
        nome = r.get("nome") or cands[(plat, painel)] or painel.replace("-", " ").title()
        novas.append({"plataforma": plat, "painel": painel, "nome": nome, "ativo": True, "origem": "auto",
                      "incluida_em": agora.isoformat(), "ultima_checagem": agora.isoformat(), "painel_ok": True,
                      "vagas_total": r["total"], "vagas_brasil": r["brasil"], "vagas_passam": r["passam"],
                      "ultima_vaga_brasil": agora.isoformat() if r["brasil"] else None})
        print(f"  + {nome} ({plat}/{painel}): {r['passam']} passariam :: {' | '.join(r['exemplos'])}", flush=True)

    incluidas = [f"{n['nome']} ({NOME_PLAT[n['plataforma']]}, {n['vagas_passam']} vaga(s) hoje)" for n in novas]
    if previa:
        print("\nPRÉVIA (nada gravado):", json.dumps({"incluiria": incluidas, "paineis_fora": falhos,
                                                   "sem_vagas": sem_vagas}, ensure_ascii=False, indent=2))
        return 0

    # 3. gravar
    for l, valores in atualizacoes:
        banco.atualizar("garimpo_empresas", {"plataforma": f"eq.{l['plataforma']}", "painel": f"eq.{l['painel']}"}, valores)
    if novas:
        banco.upsert("garimpo_empresas", novas, conflito="plataforma,painel", ignorar_existentes=True)
    banco.upsert("empresas_execucoes", [{
        "executado_em": agora.isoformat(), "terminado_em": datetime.now(timezone.utc).isoformat(), "sucesso": True,
        "checadas": len(ativas), "candidatas": len(cands), "incluidas": incluidas, "paineis_falhos": falhos,
        "sem_vagas": sem_vagas, "rastreio": {"aprovadas": [f"{p}/{k}" for (p, k), _ in aprovadas]}}],
        conflito="executado_em")

    partes = [f"✅ <b>Listas de empresas atualizadas</b>\n{len(ativas)} empresas checadas · {len(cands)} candidatas testadas"]
    partes.append("➕ Incluídas:\n" + "\n".join(f"• {html.escape(x)}" for x in incluidas) if incluidas
                  else "Nenhuma empresa nova desta vez.")
    if falhos:
        partes.append("⚠️ Painel fora do ar (verificar se mudou de endereço):\n" + "\n".join(f"• {html.escape(x)}" for x in falhos))
    if sem_vagas:
        partes.append(f"💤 Sem vagas no Brasil há {DIAS_SEM_VAGA}+ dias (continuam na lista):\n"
                      + "\n".join(f"• {html.escape(x)}" for x in sem_vagas))
    telegram("\n\n".join(partes))
    return 0


if __name__ == "__main__":
    sys.exit(main())
