"""
Coleta de vagas da ASHBY para o garimpo (mesmas regras da Greenhouse/Gupy).

Fonte: Job Posting API publica da Ashby (api.ashbyhq.com/posting-api/job-board/<empresa>), sem login.
Como na Greenhouse, nao ha busca geral: cada empresa tem o seu painel (EMPRESAS abaixo).
- Termos no TITULO, filtro de local, periodo pela data de publicacao (publishedAt), fim de semana
  descartado, seg-sex 09-21h: tudo igual a greenhouse_coletar.py (funcoes reaproveitadas).
- Chave: ashby:<id>. Tabelas: garimpo_vagas (plataforma='ashby'), garimpo_candidaturas, ashby_execucoes.
- Encerradas: vaga Ashby aberta no banco que sumiu do painel da empresa (so empresas que responderam).

Uso:
  python robo/ashby_coletar.py
  python robo/ashby_coletar.py --forcar
  python robo/ashby_coletar.py --horas 168
"""

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

from alertas import alertar, resolver
from banco import Supabase, filtro_em
from empresas import carregar as carregar_empresas
from coletar_vagas import BRT, cargo_fora_do_perfil, separar_porta1, separar_estudo
from greenhouse_coletar import (HORARIOS_DO_DIA, classificar_local, inicio_periodo, marcar_encerradas,
                                termos_do_titulo)

PLATAFORMA = "ashby"
EMPRESAS = {   # painel -> nome da empresa (a API da Ashby nao traz o nome)
    "nubank": "Nubank", "docplanner": "Docplanner", "doctoralia-brasil": "Doctoralia", "enter-ai": "Enter",
    "skydropx": "Frenet (Skydropx)", "belvo": "Belvo", "sardine": "Sardine", "canals": "Canals",
    "cambly": "Cambly", "hopper": "Hopper", "elevenlabs": "ElevenLabs", "halter": "Halter", "agent": "Agent",
    "oyster": "Oyster", "harvey": "Harvey", "airwallex": "Airwallex", "openai": "OpenAI", "supabase": "Supabase",
    "kraken.com": "Kraken", "trm-labs": "TRM Labs",
}
API = "https://api.ashbyhq.com/posting-api/job-board/{}"
PAUSA = 0.5


def baixar(empresa):
    erro = None
    for _ in range(2):
        try:
            r = requests.get(API.format(empresa), headers={"User-Agent": "garimpo"}, timeout=40)
            r.raise_for_status()
            return [j for j in r.json().get("jobs", []) if j.get("isListed", True)]
        except Exception as e:
            erro = e
            time.sleep(5)
    raise RuntimeError(f"painel {empresa} nao respondeu ({erro})")


def local_texto(j):
    partes = [j.get("location") or ""] + [(s.get("location") or "") for s in j.get("secondaryLocations") or []]
    pa = (j.get("address") or {}).get("postalAddress") or {}
    if pa.get("addressCountry"):
        partes.append(pa["addressCountry"])
    loc = "; ".join(dict.fromkeys(p for p in partes if p))
    if j.get("workplaceType") == "Hybrid":
        loc += " (Hybrid)"
    elif j.get("isRemote") or j.get("workplaceType") == "Remote":
        loc += " (Remote)"
    return loc


def publicado(j):
    try:
        return datetime.fromisoformat(j["publishedAt"].replace("Z", "+00:00")).astimezone(timezone.utc)
    except (KeyError, ValueError, AttributeError):
        return None


def para_linha(j, empresa, termos, agora_utc, ciclo):
    local = local_texto(j)
    cidade, estado, modalidade, passou = classificar_local(local, j.get("title"))
    cargo = cargo_fora_do_perfil(j.get("title") or "")
    pub = publicado(j)
    return {
        "chave_unica": f"{PLATAFORMA}:{j['id']}",
        "plataforma": PLATAFORMA,
        "id_externo": None,                      # id da Ashby e texto (uuid); fica na chave
        "titulo": (j.get("title") or "").strip(),
        "empresa": EMPRESAS.get(empresa) or empresa,
        "cidade": cidade,
        "estado": estado,
        "pais": "Brasil" if passou else None,
        "modalidade": modalidade,
        "tipo_contrato": None,
        "salario_label": None,
        "descricao": f"Local informado: {local}\nArea: {j.get('department') or '-'} / {j.get('team') or '-'}\n\n"
                     f"{(j.get('descriptionPlain') or '').strip()}",
        "publicado_em": pub.isoformat() if pub else None,
        "link": j.get("jobUrl"),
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
    EMPRESAS = carregar_empresas("ashby", EMPRESAS, banco)   # tabela garimpo_empresas (fallback: lista acima)
    execucoes = banco.selecionar("ashby_execucoes", "ciclo,sucesso")
    inicio = ciclo - timedelta(hours=op.horas) if op.horas else inicio_periodo(ciclo, execucoes)
    ini_utc, fim_utc = inicio.astimezone(timezone.utc), ciclo.astimezone(timezone.utc) + timedelta(hours=1)

    print("=== COLETA ASHBY - SUPABASE ===", flush=True)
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
            termos = termos_do_titulo(j.get("title"))
            if not termos:
                continue
            por_termo += 1
            pub = publicado(j)
            if pub and ini_utc <= pub < fim_utc:
                candidatas.setdefault(j["id"], (j, emp, termos))
                n += 1
        print(f"   {emp}: {len(jobs)} abertas, {n} com os termos no periodo", flush=True)
        time.sleep(PAUSA)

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
        "rastreio": {"porta1_nao_gravadas": porta1, "publicadas_fim_de_semana": len(fds), "falhas": falhas[:20], "horas_manual": op.horas},
    }
    banco.upsert("ashby_execucoes", [relatorio], conflito="ciclo")

    print("\n" + "=" * 60)
    print(json.dumps({k: v for k, v in relatorio.items() if k not in ("rastreio", "novas_chaves")},
                     ensure_ascii=False, indent=1))
    for l in novas:
        print(f"   {'OK ' if l['passou_filtro'] else 'X  '} {l['empresa']} | {l['titulo']} | "
              f"{l['cidade'] or l['modalidade'] or '-'}", flush=True)
    if sucesso:
        resolver("ashby_falhou", "Ashby: a coleta voltou a funcionar.")
        if falhas:
            alertar("ashby_empresa", "⚠️ Ashby: painel sem resposta: " +
                    ", ".join(f.split(":")[0] for f in falhas[:10]), horas=24)
        else:
            resolver("ashby_empresa", "Ashby: todos os painéis voltaram a responder.")
        return 0
    alertar("ashby_falhou", f"⚠️ Ashby: {len(falhas)} de {len(EMPRESAS)} painéis falharam.\n{falhas[0][:200]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
