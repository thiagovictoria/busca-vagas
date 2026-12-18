"""
Coleta de vagas da LEVER para o garimpo (mesmas regras da Greenhouse/Ashby/Gupy).

Fonte: Postings API publica da Lever (api.lever.co/v0/postings/<empresa>?mode=json), sem login.
Cada empresa tem o seu painel (EMPRESAS abaixo). Destaque: Jobgether, agregador de vagas remotas
que publica vagas de empresas parceiras "based in Brazil".
- Termos no TITULO, filtro de local, periodo pela data de criacao da vaga (createdAt), fim de semana
  descartado, seg-sex 09-21h: tudo igual a greenhouse_coletar.py (funcoes reaproveitadas).
- O Jobgether repete vagas de empresas que ja estao na lista (ex.: CI&T): a copia do Jobgether e
  ignorada quando o mesmo titulo ja veio do painel da empresa (nesta coleta ou nos ultimos 30 dias).
- Chave: lever:<id>. Tabelas: garimpo_vagas (plataforma='lever'), garimpo_candidaturas, lever_execucoes.
- Local: regra geral + meio-termo (remota de outro pais passa se aceitar LATAM/anywhere/contractor-PJ e nao
  exigir morar em outro pais). Do Jobgether so entram as copias que passam (ele publica 1 copia por pais).
- Encerradas: vaga Lever aberta no banco que sumiu do painel da empresa (so empresas que responderam).

Uso:
  python robo/lever_coletar.py
  python robo/lever_coletar.py --forcar
  python robo/lever_coletar.py --horas 168
"""

import argparse
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

from alertas import alertar, resolver
from banco import Supabase, filtro_em
from empresas import carregar as carregar_empresas
from coletar_vagas import BRT
from coletar_vagas import cargo_fora_do_perfil, normalizar, separar_porta1, separar_estudo
from greenhouse_coletar import (HORARIOS_DO_DIA, classificar_local, inicio_periodo, marcar_encerradas,
                                termos_do_titulo, texto_da_descricao)

PLATAFORMA = "lever"
EMPRESAS = {   # painel -> nome da empresa
    "jobgether": "Jobgether (empresa parceira)", "ciandt": "CI&T", "oowlish": "Oowlish", "coderio": "Coderio",
    "bluelightconsulting": "Bluelight", "swile": "Swile", "neon": "Neon", "kavak": "Kavak",
    "jumpcloud": "JumpCloud", "toptal": "Toptal", "base-flowa": "Flowa",
}
HOSTS = ("https://api.lever.co", "https://api.eu.lever.co")
PAUSA = 0.5


def baixar(empresa):
    erro = None
    for host in HOSTS:
        for _ in range(2):
            try:
                r = requests.get(f"{host}/v0/postings/{empresa}", params={"mode": "json"},
                                 headers={"User-Agent": "garimpo"}, timeout=60)
                if r.status_code == 404:
                    break                       # tenta o host europeu
                r.raise_for_status()
                return r.json()
            except Exception as e:
                erro = e
                time.sleep(5)
    raise RuntimeError(f"painel {empresa} nao respondeu ({erro or '404'})")


def local_texto(j):
    c = j.get("categories") or {}
    loc = "; ".join(dict.fromkeys(p for p in (c.get("allLocations") or [c.get("location") or ""]) if p))
    if j.get("country") == "BR" and "brazil" not in loc.lower() and "brasil" not in loc.lower():
        loc += "; Brazil"
    tipo = (j.get("workplaceType") or "").lower()
    if tipo == "remote":
        loc += " (Remote)"
    elif tipo == "hybrid":
        loc += " (Hybrid)"
    return loc


def publicado(j):
    try:
        return datetime.fromtimestamp(j["createdAt"] / 1000, timezone.utc)
    except (KeyError, TypeError, ValueError):
        return None


def descricao(j):
    partes = [j.get("descriptionPlain") or ""]
    for lst in j.get("lists") or []:
        partes.append(f"{lst.get('text', '')}:\n{texto_da_descricao(lst.get('content'))}")
    partes.append(j.get("additionalPlain") or "")
    return "\n\n".join(p.strip() for p in partes if p and p.strip())


def titulo_base(t):
    """Titulo comparavel entre paineis: sem '[Job-123]', sem ', Brazil', sem acento/pontuacao."""
    t = re.sub(r"\[\s*job\s*-?\s*\d+\s*\]", " ", normalizar(t))
    t = re.sub(r",?\s*(brazil|brasil)\s*$", "", t.strip())
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


# Meio-termo (so Lever): remota anunciada em outro pais passa se aceitar America Latina / qualquer lugar /
# contractor-PJ e nao exigir morar em outro pais ("based in Germany", "must reside in the US"...).
ACEITA_DE_FORA = re.compile(r"\blatam\b|america latina|latin america|south america|anywhere|worldwide|"
                            r"\bcontractor\b|independent contractor|\bpj\b")
NAO_BRASIL = r"(?!brazil|brasil|latam|latin america|america latina|south america|anywhere)"
EXIGE_RESIDENCIA = re.compile(rf"based (?:in|out of) {NAO_BRASIL}|(?:must|need to|required to) (?:reside|live|be based|be located)"
                              rf" (?:in|within) {NAO_BRASIL}|residing in {NAO_BRASIL}|located in {NAO_BRASIL}\w+ (?:only|time ?zone)"
                              rf"|remote (?:with)?in (?:the )?{NAO_BRASIL}|(?:eligible|authori[sz]ed) to work in (?:the )?{NAO_BRASIL}")


def classificar_lever(j):
    """-> (cidade, estado, modalidade, passou). Regra geral + meio-termo para remotas de outro pais."""
    local = local_texto(j)
    cidade, estado, modalidade, passou = classificar_local(local, j.get("text"))
    if passou or modalidade != "remote":
        return cidade, estado, modalidade, passou
    texto = normalizar(f"{local} {j.get('text') or ''} {descricao(j)}")
    if ACEITA_DE_FORA.search(texto) and not EXIGE_RESIDENCIA.search(texto):
        return None, None, "remote", True
    return cidade, estado, modalidade, False


def para_linha(j, empresa, termos, agora_utc, ciclo):
    local = local_texto(j)
    cidade, estado, modalidade, passou = classificar_lever(j)
    cargo = cargo_fora_do_perfil(j.get("text") or "")
    pub = publicado(j)
    return {
        "chave_unica": f"{PLATAFORMA}:{j['id']}",
        "plataforma": PLATAFORMA,
        "id_externo": None,                      # id da Lever e texto (uuid); fica na chave
        "titulo": (j.get("text") or "").strip(),
        "empresa": EMPRESAS.get(empresa) or empresa,
        "cidade": cidade,
        "estado": estado,
        "pais": "Brasil" if passou else None,
        "modalidade": modalidade,
        "tipo_contrato": None,
        "salario_label": None,
        "descricao": f"Local informado: {local}\nArea: {(j.get('categories') or {}).get('department') or '-'} / "
                     f"{(j.get('categories') or {}).get('team') or '-'}\n\n{descricao(j)}",
        "publicado_em": pub.isoformat() if pub else None,
        "link": j.get("hostedUrl"),
        "senioridade_titulo": None,
        "passou_filtro": passou and not cargo,
        "motivo_descarte": f"cargo: {cargo}" if cargo else (None if passou else "local"),
        "termos_busca": sorted(termos),
        "consulta_local": [empresa],
        "ciclo_primeiro_visto": ciclo.isoformat(),
        "primeiro_visto_em": agora_utc.isoformat(),
        "ultimo_visto_em": agora_utc.isoformat(),
        "encerrada_na_plataforma": False,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--forcar", action="store_true")
    ap.add_argument("--horas", type=int, help="periodo manual em horas (ignora a ultima coleta)")
    op = ap.parse_args()

    agora_utc = datetime.now(timezone.utc)
    ciclo = agora_utc.astimezone(BRT).replace(minute=0, second=0, microsecond=0)
    if not op.forcar and not op.horas and (ciclo.weekday() >= 5 or ciclo.hour not in HORARIOS_DO_DIA):
        print(f"Ciclo {ciclo:%Y-%m-%d %H:%M} fora do horario de coleta (seg-sex 09-21). Nada a fazer.")
        return 0

    banco = Supabase()
    global EMPRESAS
    EMPRESAS = carregar_empresas("lever", EMPRESAS, banco)   # tabela garimpo_empresas (fallback: lista acima)
    execucoes = banco.selecionar("lever_execucoes", "ciclo,sucesso")
    inicio = ciclo - timedelta(hours=op.horas) if op.horas else inicio_periodo(ciclo, execucoes)
    ini_utc, fim_utc = inicio.astimezone(timezone.utc), ciclo.astimezone(timezone.utc) + timedelta(hours=1)

    print("=== COLETA LEVER - SUPABASE ===", flush=True)
    print(f"Ciclo: {ciclo:%Y-%m-%d %H:%M} | publicadas de {inicio.astimezone(BRT):%d/%m %H:%M} ate agora", flush=True)

    candidatas, falhas, abertas_por_empresa, brutas, por_termo = {}, [], {}, 0, 0
    for emp in EMPRESAS:
        try:
            jobs = baixar(emp)
        except Exception as e:
            falhas.append(f"{emp}: {e}")
            print(f"   {emp}: FALHOU ({e})", flush=True)
            continue
        abertas_por_empresa[emp] = [j["id"] for j in jobs]
        brutas += len(jobs)
        n = 0
        for j in jobs:
            termos = termos_do_titulo(j.get("text"))
            if not termos:
                continue
            por_termo += 1
            if emp == "jobgether" and not classificar_lever(j)[3]:
                continue    # Jobgether publica a mesma vaga 1x por pais: so interessa a do Brasil/remoto
            pub = publicado(j)
            if pub and ini_utc <= pub < fim_utc:
                candidatas.setdefault(j["id"], (j, emp, termos))
                n += 1
        print(f"   {emp}: {len(jobs)} abertas, {n} com os termos no periodo", flush=True)
        time.sleep(PAUSA)

    # Jobgether repetindo vaga de empresa que ja temos: fica a do painel da empresa
    vistos = {titulo_base(j.get("text")) for j, emp, _ in candidatas.values() if emp != "jobgether"}
    try:
        desde = (agora_utc - timedelta(days=30)).isoformat()
        vistos |= {titulo_base(v["titulo"]) for v in banco.selecionar(
            "garimpo_vagas", "titulo", filtros={"plataforma": "eq.lever", "publicado_em": f"gte.{desde}",
                                                "consulta_local": "not.cs.{jobgether}"})}
    except Exception as e:
        print(f"Conferencia de repetidas falhou: {e}", flush=True)
    repetidas = [k for k, (j, emp, _) in candidatas.items() if emp == "jobgether" and titulo_base(j.get("text")) in vistos]
    for k in repetidas:
        del candidatas[k]
    if repetidas:
        print(f"Jobgether: {len(repetidas)} vaga(s) repetida(s) de outro painel ignorada(s)", flush=True)

    # publicadas no sabado/domingo ENTRAM (a coleta de segunda olha o fim de semana); so contadas no rastreio
    fds = [k for k, (j, _, _) in candidatas.items() if publicado(j).astimezone(BRT).weekday() >= 5]

    chaves = [f"{PLATAFORMA}:{k}" for k in candidatas]
    ja = set()
    for i in range(0, len(chaves), 100):
        ja |= {x["chave_unica"] for x in banco.selecionar("garimpo_vagas", "chave_unica",
                                                          filtros={"chave_unica": filtro_em(chaves[i:i + 100])})}
    novas = [para_linha(j, emp, termos, agora_utc, ciclo)
             for k, (j, emp, termos) in candidatas.items() if f"{PLATAFORMA}:{k}" not in ja]
    novas, porta1 = separar_porta1(novas)   # porta 1: cargo fora do perfil / local fora nao sao gravados
    novas = separar_estudo(banco, novas)   # estudo: vagas de dados/ML/IA vao para garimpo_estudo
    if novas:
        banco.upsert("garimpo_vagas", novas)
        banco.upsert("garimpo_candidaturas", [{"chave_unica": l["chave_unica"], "status": "nova"} for l in novas],
                     ignorar_existentes=True)

    encerradas = 0
    try:
        encerradas = marcar_encerradas(banco, abertas_por_empresa, agora_utc, PLATAFORMA)
    except Exception as e:
        print(f"Conferencia de encerradas falhou: {e}", flush=True)

    sucesso = len(falhas) < len(EMPRESAS) / 2
    aprovadas = [l for l in novas if l["passou_filtro"]]
    relatorio = {
        "ciclo": ciclo.isoformat(),
        "busca_inicio": inicio.isoformat(),
        "executado_em": agora_utc.isoformat(),
        "terminado_em": datetime.now(timezone.utc).isoformat(),
        "sucesso": sucesso,
        "empresas_consultadas": len(EMPRESAS),
        "empresas_falhas": len(falhas),
        "erros": len(falhas),
        "vagas_abertas": brutas,
        "vagas_com_termos": por_termo,
        "vagas_unicas_no_periodo": len(candidatas),
        "descartadas_fim_de_semana": 0,
        "descartadas_local": porta1["local"],
        "novas_no_ciclo": len(novas),
        "novas_aprovadas": len(aprovadas),
        "encerradas_detectadas": encerradas,
        "novas_chaves": [l["chave_unica"] for l in aprovadas],
        "rastreio": {"porta1_nao_gravadas": porta1, "publicadas_fim_de_semana": len(fds), "falhas": falhas[:20], "horas_manual": op.horas, "jobgether_repetidas": len(repetidas)},
    }
    banco.upsert("lever_execucoes", [relatorio], conflito="ciclo")

    print("\n" + "=" * 60)
    print(json.dumps({k: v for k, v in relatorio.items() if k not in ("rastreio", "novas_chaves")},
                     ensure_ascii=False, indent=1))
    for l in novas:
        print(f"   {'OK ' if l['passou_filtro'] else 'X  '} {l['empresa']} | {l['titulo']} | "
              f"{l['cidade'] or l['modalidade'] or '-'}", flush=True)
    if sucesso:
        resolver("lever_falhou", "Lever: a coleta voltou a funcionar.")
        if falhas:
            alertar("lever_empresa", "⚠️ Lever: painel sem resposta: " +
                    ", ".join(f.split(":")[0] for f in falhas[:10]), horas=24)
        else:
            resolver("lever_empresa", "Lever: todos os painéis voltaram a responder.")
        return 0
    alertar("lever_falhou", f"⚠️ Lever: {len(falhas)} de {len(EMPRESAS)} painéis falharam.\n{falhas[0][:200]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
