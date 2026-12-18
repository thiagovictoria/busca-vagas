"""
Coleta de vagas do INDEED (Brasil) para o garimpo, com a biblioteca JobSpy (sem login).

Mesmas regras das outras plataformas:
- Busca: os termos da Gupy em Rio, Curitiba, BH e Montes Claros (raio de ~40 km, que cobre Niteroi,
  Sao Jose dos Pinhais, Contagem e Nova Lima) + remotas no Brasil.
- O buscador do Indeed e solto (traz "Analista Comercial" para "analista de dados"): a vaga so entra se
  o TITULO tiver um dos termos (mesma lista da Greenhouse/Ashby/Lever).
- Filtros antes da IA: cargo fora do perfil -> local (CIDADES_ALVO ou remoto) -> periodo/fim de semana.
- Periodo: o Indeed informa so o DIA da publicacao (como a Solides). Entra a vaga publicada desde o dia
  da ultima coleta com sucesso - 2 h (min. 3 h, max. 72 h); a mesma vaga nao entra duas vezes (chave).
- Repetidas: o Indeed junta vagas de outros sites. Se o mesmo titulo + empresa ja veio de outra
  plataforma nos ultimos 30 dias, a copia do Indeed e ignorada.
- Chave: indeed:<jk>. Tabelas: garimpo_vagas (plataforma='indeed'), garimpo_candidaturas, indeed_execucoes.
- Encerradas: o Indeed nao informa; a vaga fica aberta no garimpo (voce descarta pelo painel/Telegram).

Uso:
  python robo/indeed_coletar.py
  python robo/indeed_coletar.py --forcar
  python robo/indeed_coletar.py --horas 72
"""

import argparse
import json
import math
import re
import sys
import time
from datetime import datetime, timedelta, timezone

from alertas import alertar, resolver
from banco import Supabase, filtro_em
from coletar_vagas import BRT, CIDADES_ALVO, CIDADES_PERMITIDAS, TERMOS, cargo_fora_do_perfil, separar_porta1, separar_estudo, normalizar
from greenhouse_coletar import HORARIOS_DO_DIA, inicio_periodo, termos_do_titulo

PLATAFORMA = "indeed"
# capitais + Montes Claros; o raio cobre as cidades vizinhas da lista CIDADES_ALVO
LOCAIS = [("Rio de Janeiro, RJ", False), ("Curitiba, PR", False), ("Belo Horizonte, MG", False),
          ("Montes Claros, MG", False), ("Brasil", True)]
RAIO_MILHAS = 25          # ~40 km
POR_BUSCA = 50
PAUSA = 1.5
UFS = {c[3]: c[1] for c in CIDADES_ALVO}


def vazio(x):
    return x is None or (isinstance(x, float) and math.isnan(x)) or str(x).strip() in ("", "nan", "NaT", "None")


def texto(x):
    return "" if vazio(x) else str(x).strip()


def buscar(termo, local, remoto, horas):
    from jobspy import scrape_jobs
    df = scrape_jobs(site_name=["indeed"], search_term=termo, location=local, country_indeed="Brazil",
                     is_remote=remoto, distance=RAIO_MILHAS, hours_old=horas, results_wanted=POR_BUSCA,
                     description_format="markdown", verbose=0)
    return df.to_dict("records") if df is not None and len(df) else []


def dia_publicacao(v):
    d = v.get("date_posted")
    if vazio(d):
        return None
    try:
        return d if hasattr(d, "weekday") and not hasattr(d, "hour") else datetime.fromisoformat(str(d)[:10]).date()
    except ValueError:
        return None


def jk(v):
    m = re.search(r"jk=([0-9a-f]+)", texto(v.get("job_url")))
    return m.group(1) if m else texto(v.get("id")).replace("in-", "")


def titulo_base(t):
    return re.sub(r"[^a-z0-9]+", " ", normalizar(t)).strip()


def classificar(v):
    """-> (cidade, estado, modalidade, passou)."""
    local = texto(v.get("location"))
    partes = [p.strip() for p in local.split(",")]
    cidade = partes[0] if partes and partes[0] else None
    tt = normalizar(texto(v.get("title")))
    ir = v.get("is_remote")
    remoto = (not vazio(ir) and bool(ir)) or normalizar(cidade) in ("remoto", "remote")
    modalidade = ("remote" if remoto or re.search(r"remot|home ?office", tt) else
                  "hybrid" if re.search(r"hibrid|hybrid", tt) else None)
    if modalidade == "remote":
        if normalizar(cidade) in ("remoto", "remote", "brasil", "brazil"):
            cidade = None
        return cidade, (partes[1] if len(partes) > 2 else None), "remote", True
    c = normalizar(cidade)
    return cidade, UFS.get(c) or (partes[1] if len(partes) > 2 else None), modalidade, c in CIDADES_PERMITIDAS


def para_linha(v, termos, consultas, agora_utc, ciclo):
    cidade, estado, modalidade, passou = classificar(v)
    cargo = cargo_fora_do_perfil(texto(v.get("title")))
    dia = dia_publicacao(v)
    pub = datetime(dia.year, dia.month, dia.day, tzinfo=BRT) if dia else None
    return {
        "chave_unica": f"{PLATAFORMA}:{jk(v)}",
        "plataforma": PLATAFORMA,
        "id_externo": None,
        "titulo": texto(v.get("title")),
        "empresa": texto(v.get("company")) or None,
        "cidade": cidade,
        "estado": estado,
        "pais": "Brasil",
        "modalidade": modalidade,
        "tipo_contrato": None,
        "salario_label": None,
        "descricao": f"Local informado: {texto(v.get('location'))}\n\n{texto(v.get('description'))}",
        "publicado_em": pub.isoformat() if pub else None,
        "link": texto(v.get("job_url")) or None,
        "senioridade_titulo": None,
        "passou_filtro": passou and not cargo,
        "motivo_descarte": f"cargo: {cargo}" if cargo else (None if passou else "local"),
        "termos_busca": sorted(termos),
        "consulta_local": sorted(consultas),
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
    execucoes = banco.selecionar("indeed_execucoes", "ciclo,sucesso")
    inicio = ciclo - timedelta(hours=op.horas) if op.horas else inicio_periodo(ciclo, execucoes)
    dia_ini, dia_fim = inicio.astimezone(BRT).date(), ciclo.date()
    horas_busca = max(24, math.ceil((agora_utc - inicio.astimezone(timezone.utc)).total_seconds() / 3600) + 24)

    print("=== COLETA INDEED - SUPABASE ===", flush=True)
    print(f"Ciclo: {ciclo:%Y-%m-%d %H:%M} | publicadas de {dia_ini:%d/%m} a {dia_fim:%d/%m}", flush=True)

    vagas, termos_de, consultas_de, falhas, brutas, buscas = {}, {}, {}, [], 0, 0
    for termo in TERMOS:
        for local, remoto in LOCAIS:
            buscas += 1
            tag = "remoto" if remoto else normalizar(local.split(",")[0])
            try:
                achadas = buscar(termo, local, remoto, horas_busca)
            except Exception as e:
                falhas.append(f"{termo} / {local}: {type(e).__name__}: {str(e)[:120]}")
                print(f"   {termo} | {local}: FALHOU ({e})", flush=True)
                time.sleep(PAUSA * 4)
                continue
            brutas += len(achadas)
            for v in achadas:
                if not jk(v):
                    continue
                k = jk(v)
                vagas.setdefault(k, v)
                termos_de.setdefault(k, set()).add(termo)
                consultas_de.setdefault(k, set()).add(tag)
            print(f"   {termo} | {local}: {len(achadas)}", flush=True)
            time.sleep(PAUSA)

    com_termos = {k: v for k, v in vagas.items() if termos_do_titulo(texto(v.get("title")))}
    no_periodo = {k: v for k, v in com_termos.items()
                  if dia_publicacao(v) and dia_ini <= dia_publicacao(v) <= dia_fim}
    # publicadas no sabado/domingo ENTRAM (a coleta de segunda olha o fim de semana); so contadas no rastreio
    fds = [k for k, v in no_periodo.items() if dia_publicacao(v).weekday() >= 5]

    # ja no banco (mesma chave) e repetidas de outra plataforma (titulo + empresa)
    chaves = [f"{PLATAFORMA}:{k}" for k in no_periodo]
    ja = set()
    for i in range(0, len(chaves), 100):
        ja |= {x["chave_unica"] for x in banco.selecionar("garimpo_vagas", "chave_unica",
                                                          filtros={"chave_unica": filtro_em(chaves[i:i + 100])})}
    repetidas = []
    try:
        desde = (agora_utc - timedelta(days=30)).isoformat()
        outras = banco.selecionar("garimpo_vagas", "titulo,empresa",
                                  filtros={"plataforma": f"neq.{PLATAFORMA}", "primeiro_visto_em": f"gte.{desde}"})
        vistas = {(titulo_base(o["titulo"]), normalizar(o.get("empresa") or "")) for o in outras}
        repetidas = [k for k, v in no_periodo.items()
                     if (titulo_base(texto(v.get("title"))), normalizar(texto(v.get("company")))) in vistas]
    except Exception as e:
        print(f"Conferencia de repetidas falhou: {e}", flush=True)
    for k in repetidas:
        del no_periodo[k]

    novas = [para_linha(v, termos_do_titulo(texto(v.get("title"))) | termos_de[k], consultas_de[k], agora_utc, ciclo)
             for k, v in no_periodo.items() if f"{PLATAFORMA}:{k}" not in ja]
    novas, porta1 = separar_porta1(novas)   # porta 1: cargo fora do perfil / local fora nao sao gravados
    novas = separar_estudo(banco, novas)   # estudo: vagas de dados/ML/IA vao para garimpo_estudo
    if novas:
        banco.upsert("garimpo_vagas", novas)
        banco.upsert("garimpo_candidaturas", [{"chave_unica": l["chave_unica"], "status": "nova"} for l in novas],
                     ignorar_existentes=True)

    sucesso = len(falhas) < buscas / 2
    aprovadas = [l for l in novas if l["passou_filtro"]]
    relatorio = {
        "ciclo": ciclo.isoformat(),
        "busca_inicio": inicio.isoformat(),
        "executado_em": agora_utc.isoformat(),
        "terminado_em": datetime.now(timezone.utc).isoformat(),
        "sucesso": sucesso,
        "buscas_feitas": buscas,
        "buscas_falhas": len(falhas),
        "erros": len(falhas),
        "vagas_brutas": brutas,
        "vagas_unicas": len(vagas),
        "vagas_com_termos": len(com_termos),
        "vagas_unicas_no_periodo": len(no_periodo) + len(repetidas),
        "descartadas_fim_de_semana": 0,
        "repetidas_outras_plataformas": len(repetidas),
        "descartadas_local": porta1["local"],
        "novas_no_ciclo": len(novas),
        "novas_aprovadas": len(aprovadas),
        "novas_chaves": [l["chave_unica"] for l in aprovadas],
        "rastreio": {"porta1_nao_gravadas": porta1, "publicadas_fim_de_semana": len(fds),
                     "falhas": falhas[:20], "horas_manual": op.horas, "horas_busca": horas_busca},
    }
    banco.upsert("indeed_execucoes", [relatorio], conflito="ciclo")

    print("\n" + "=" * 60)
    print(json.dumps({k: v for k, v in relatorio.items() if k not in ("rastreio", "novas_chaves")},
                     ensure_ascii=False, indent=1))
    for l in novas:
        print(f"   {'OK ' if l['passou_filtro'] else 'X  '} {l['empresa']} | {l['titulo']} | "
              f"{l['cidade'] or l['modalidade'] or '-'} | {l['motivo_descarte'] or ''}", flush=True)
    if sucesso:
        resolver("indeed_falhou", "Indeed: a coleta voltou a funcionar.")
        return 0
    alertar("indeed_falhou", f"⚠️ Indeed: {len(falhas)} de {buscas} buscas falharam.\n{falhas[0][:200]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
