"""
Coleta de vagas da GREENHOUSE para o garimpo (mesmas regras da coleta Gupy/Solides).

Fonte: Job Board API publica da Greenhouse (boards-api.greenhouse.io), sem login e sem bloqueio.
A Greenhouse nao tem busca geral: cada empresa tem o seu painel (EMPRESAS abaixo).
- Por empresa: 1 pedido com todas as vagas abertas (com descricao).
- Termos: os termos da Gupy + equivalentes em ingles, procurados no TITULO da vaga.
- Periodo: pela data de PUBLICACAO (first_published), desde a ultima coleta Greenhouse com sucesso
  - 2 h (min. 3 h, max. 72 h); sem sucesso anterior, 72 h. Publicadas sab/dom: descartadas.
  Seg-sex, 09h-21h (o despertador do Supabase dispara).
- Local: Rio/Curitiba/BH, remoto no Brasil ou "Brasil" sem cidade passam; o resto (SP, exterior...)
  e gravado como eliminado por local (igual a Gupy).
- Chave: greenhouse:<id>. Tabelas: garimpo_vagas (plataforma='greenhouse'), garimpo_candidaturas
  e greenhouse_execucoes.
- Encerradas: toda coleta ja traz a lista completa de cada empresa; vaga Greenhouse aberta no banco
  que sumiu do painel da empresa e marcada encerrada (so das empresas que responderam).

Uso:
  python robo/greenhouse_coletar.py              coleta normal (o workflow chama assim)
  python robo/greenhouse_coletar.py --forcar     roda fora do horario
  python robo/greenhouse_coletar.py --horas 168  periodo manual (ex.: carga inicial de 7 dias)
"""

import argparse
import html
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

from alertas import alertar, resolver
from banco import Supabase, filtro_em
from empresas import carregar as carregar_empresas
from coletar_vagas import BRT, CIDADES_ALVO, TERMOS, cargo_fora_do_perfil, separar_porta1, normalizar

EMPRESAS = [
    # bancos, pagamentos e investimentos
    "btgpactual", "inter", "c6bank", "xpinc", "assessoriadeinvestimentosxp", "stone", "ebanx",
    "getnet", "agibank", "clara", "sezzle", "enforce",
    # tecnologia e consumo
    "ifoodcarreiras", "quintoandar", "gympass", "vtex", "jusbrasil", "wildlifestudios", "hotmartcareersbr",
    "rdstation", "nuvem", "incognia", "blip-global", "agilize", "ilia", "launchpadtechnologiesinc", "arcoeducacao",
    # industria e consumo (vagas de dados remotas no Brasil)
    "abinbev",
    # consultoria e remoto global
    "capco", "wikimedia",
]
HOSTS = ("https://boards-api.greenhouse.io", "https://boards-api.eu.greenhouse.io")

TERMOS_GH = sorted({normalizar(t) for t in TERMOS} | {
    "economist", "economic", "economi", "data analyst", "analista de dados", "dados", "data ",
    "analytics", "bi analyst", "power bi", "inteligencia", "intelligence", "financial analyst",
    "financial planning", "fp&a", "financeiro", "planejamento", "planning", "pricing",
})
CIDADES = {c[3]: (c[0], c[1]) for c in CIDADES_ALVO}   # lista unica em coletar_vagas.py
CAPITAIS = {"rio de janeiro", "curitiba", "belo horizonte"}
EXTERIOR = re.compile(r"united states|\bus\b|\busa\b|canada|mexico|ireland|united kingdom|\buk\b|europe|"
                      r"india|germany|spain|portugal|argentina|colombia|chile|london|new york|san francisco")

# remoto so passa se for no Brasil/America Latina/qualquer lugar, ou "Remote" sem pais
BRASIL_OU_GLOBAL = re.compile(r"brasil|brazil|latam|latin america|america latina|south america|global|worldwide|anywhere")

HORARIOS_DO_DIA = range(9, 22)
HORAS_BUSCA, HORAS_FOLGA, HORAS_MIN, HORAS_MAX = 72, 2, 3, 72
PAUSA = 0.5


def texto_da_descricao(conteudo):
    """A API devolve o HTML 'escapado': desfaz e tira as tags."""
    t = html.unescape(conteudo or "")
    t = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", t, flags=re.I)
    t = re.sub(r"<li[^>]*>", "- ", t, flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\n\s*\n+", "\n\n", t).strip()


def baixar(empresa):
    erro = None
    for host in HOSTS:
        for tentativa in range(2):
            try:
                r = requests.get(f"{host}/v1/boards/{empresa}/jobs", params={"content": "true"},
                                 headers={"User-Agent": "garimpo"}, timeout=40)
                if r.status_code == 404:
                    break                       # tenta o outro host (painel europeu)
                r.raise_for_status()
                return r.json().get("jobs", [])
            except Exception as e:
                erro = e
                time.sleep(5)
    raise RuntimeError(f"painel {empresa} nao respondeu ({erro or '404'})")


def publicado(j):
    try:
        return datetime.fromisoformat(j.get("first_published") or j["updated_at"]).astimezone(timezone.utc)
    except (KeyError, ValueError):
        return None


def termos_do_titulo(titulo):
    t = " " + normalizar(titulo) + " "
    return {x.strip() for x in TERMOS_GH if x in t}


def classificar_local(local, titulo):
    """-> (cidade, estado, modalidade, passou)."""
    l, tt = normalizar(local), normalizar(titulo)
    junto = f"{l} {tt}"
    modalidade = ("remote" if re.search(r"remot|remote|home ?office", junto) else
                  "hybrid" if re.search(r"hibrid|hybrid", junto) else
                  "on-site" if re.search(r"presencial|on-site|onsite", junto) else None)
    # cidade no LOCAL; no titulo so as capitais (ex.: "Hibrido - Rio"), para "Contagem de estoque" nao virar
    # a cidade de Contagem. "RJ" sozinho (sem cidade) vale como Rio.
    for chave, (cidade, uf) in CIDADES.items():
        if chave in l or (chave in CAPITAIS and chave in tt):
            return cidade, uf, modalidade, True
    if re.search(r"\brj\b", junto):
        return "Rio de Janeiro", "RJ", modalidade, True
    if modalidade == "remote" and (BRASIL_OU_GLOBAL.search(l) or not EXTERIOR.search(l) and not re.search(r"[a-z]{3,}", re.sub(r"remot\w*|remote|home ?office|\(|\)|-|,|;", "", l))):
        return None, None, "remote", True
    if l.strip(" ,") in ("brasil", "brazil", "remoto, brasil"):
        return None, None, modalidade, True
    cidade = (local or "").split(",")[0].split(";")[0].split("|")[0].strip() or None
    return cidade, None, modalidade, False


def para_linha(j, empresa, termos, agora_utc, ciclo):
    local = (j.get("location") or {}).get("name") or ""
    cidade, estado, modalidade, passou = classificar_local(local, j.get("title"))
    cargo = cargo_fora_do_perfil(j.get("title") or "")
    pub = publicado(j)
    return {
        "chave_unica": f"greenhouse:{j['id']}",
        "plataforma": "greenhouse",
        "id_externo": int(j["id"]),
        "titulo": (j.get("title") or "").strip(),
        "empresa": re.split(r"\s+[-|]\s+", (j.get("company_name") or empresa).strip())[0],   # "Stone - Linkedin" -> "Stone"
        "cidade": cidade,
        "estado": estado,
        "pais": "Brasil" if passou else None,
        "modalidade": modalidade,
        "tipo_contrato": None,
        "salario_label": None,
        "descricao": f"Local informado: {local}\n\n{texto_da_descricao(j.get('content'))}",
        "publicado_em": pub.isoformat() if pub else None,
        "link": j.get("absolute_url"),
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


def inicio_periodo(ciclo, execucoes):
    sucessos = [datetime.fromisoformat(e["ciclo"]) for e in execucoes if e.get("sucesso")]
    sucessos = [s for s in sucessos if s < ciclo]
    inicio = (max(sucessos) - timedelta(hours=HORAS_FOLGA)) if sucessos else ciclo - timedelta(hours=HORAS_BUSCA)
    inicio = min(inicio, ciclo - timedelta(hours=HORAS_MIN))
    return max(inicio, ciclo - timedelta(hours=HORAS_MAX))


def marcar_encerradas(banco, abertas_por_empresa, agora_utc, plataforma="greenhouse"):
    """Vagas Greenhouse abertas no banco que sumiram do painel da empresa (so empresas que responderam)."""
    no_ar = {f"{plataforma}:{i}" for ids in abertas_por_empresa.values() for i in ids}
    abertas = banco.selecionar("garimpo_vagas", "chave_unica,consulta_local",
                               filtros={"plataforma": f"eq.{plataforma}", "encerrada_na_plataforma": "is.false"})
    sumiram = [v["chave_unica"] for v in abertas
               if v["chave_unica"] not in no_ar and (v.get("consulta_local") or [""])[0] in abertas_por_empresa]
    for i in range(0, len(sumiram), 100):
        banco.atualizar("garimpo_vagas", {"chave_unica": filtro_em(sumiram[i:i + 100])},
                        {"encerrada_na_plataforma": True, "encerrada_detectada_em": agora_utc.isoformat()})
    return len(sumiram)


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
    EMPRESAS = carregar_empresas("greenhouse", EMPRESAS, banco)   # tabela garimpo_empresas (fallback: lista acima)
    execucoes = banco.selecionar("greenhouse_execucoes", "ciclo,sucesso")
    inicio = ciclo - timedelta(hours=op.horas) if op.horas else inicio_periodo(ciclo, execucoes)
    ini_utc, fim_utc = inicio.astimezone(timezone.utc), ciclo.astimezone(timezone.utc) + timedelta(hours=1)

    print("=== COLETA GREENHOUSE - SUPABASE ===", flush=True)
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
                candidatas.setdefault(str(j["id"]), (j, emp, termos))
                n += 1
        print(f"   {emp}: {len(jobs)} abertas, {n} com os termos no periodo", flush=True)
        time.sleep(PAUSA)

    # publicadas no sabado/domingo ENTRAM (a coleta de segunda olha o fim de semana); so contadas no rastreio
    fds = [k for k, (j, _, _) in candidatas.items() if publicado(j).astimezone(BRT).weekday() >= 5]

    chaves = [f"greenhouse:{k}" for k in candidatas]
    ja = set()
    for i in range(0, len(chaves), 150):
        ja |= {x["chave_unica"] for x in banco.selecionar("garimpo_vagas", "chave_unica",
                                                          filtros={"chave_unica": filtro_em(chaves[i:i + 150])})}
    novas = [para_linha(j, emp, termos, agora_utc, ciclo)
             for k, (j, emp, termos) in candidatas.items() if f"greenhouse:{k}" not in ja]
    novas, porta1 = separar_porta1(novas)   # porta 1: cargo fora do perfil / local fora nao sao gravados
    if novas:
        banco.upsert("garimpo_vagas", novas)
        banco.upsert("garimpo_candidaturas", [{"chave_unica": l["chave_unica"], "status": "nova"} for l in novas],
                     ignorar_existentes=True)

    encerradas = 0
    try:
        encerradas = marcar_encerradas(banco, abertas_por_empresa, agora_utc)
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
    banco.upsert("greenhouse_execucoes", [relatorio], conflito="ciclo")

    print("\n" + "=" * 60)
    print(json.dumps({k: v for k, v in relatorio.items() if k not in ("rastreio", "novas_chaves")},
                     ensure_ascii=False, indent=1))
    for l in novas:
        print(f"   {'OK ' if l['passou_filtro'] else 'X  '} {l['empresa']} | {l['titulo']} | "
              f"{l['cidade'] or l['modalidade'] or '-'}", flush=True)
    if falhas:
        print("Falhas:", *falhas[:5], sep="\n  ")
    if sucesso:
        resolver("greenhouse_falhou", "Greenhouse: a coleta voltou a funcionar.")
        if falhas:
            alertar("greenhouse_empresa", "⚠️ Greenhouse: painel sem resposta: " +
                    ", ".join(f.split(":")[0] for f in falhas[:10]), horas=24)
        else:
            resolver("greenhouse_empresa", "Greenhouse: todos os painéis voltaram a responder.")
        return 0
    alertar("greenhouse_falhou", f"⚠️ Greenhouse: {len(falhas)} de {len(EMPRESAS)} painéis falharam.\n{falhas[0][:200]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
