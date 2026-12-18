"""
Coleta de vagas da SOLIDES para o garimpo (mesmas regras da coleta Gupy).

Fonte: MCP publico e oficial da Solides (https://mcp.solides.com.br/ats/candidate), sem login.
- Mesmos termos da Gupy. Por termo: 1 busca nas 3 cidades (Rio, Curitiba, BH) + 1 busca so remotas.
- Periodo: desde a ultima coleta Solides com sucesso - 2 h (min. 3 h, max. 72 h); sem sucesso
  anterior, 48 h. A Solides informa so o DIA da publicacao: entra a vaga cujo dia esta no periodo.
- Vagas publicadas no sabado/domingo sao descartadas. Seg-sex, 09h-21h (o despertador do Supabase dispara).
- Presencial/hibrida fora de Rio/Curitiba/BH: gravada como eliminada por local (igual a Gupy).
- Aprovadas: busca a descricao completa (para a IA). Chave: solides:<id>. Tabelas: garimpo_vagas
  (plataforma='solides'), garimpo_candidaturas e solides_execucoes.
- 21h: confere se as vagas ainda abertas no painel continuam no ar (senao, marca encerrada).

Uso:
  python robo/solides_coletar.py                     coleta normal (o workflow chama assim)
  python robo/solides_coletar.py --dia 2026-11-27    carga de UM dia (so vagas publicadas nesse dia)
  python robo/solides_coletar.py --forcar            roda fora do horario
"""

import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone

import requests

from alertas import alertar, resolver
from banco import Supabase, filtro_em
from coletar_vagas import BRT, CIDADES_ALVO, CIDADES_PERMITIDAS, TERMOS, cargo_fora_do_perfil, separar_porta1, separar_estudo, normalizar
from termos import termos_do_titulo

URL = "https://mcp.solides.com.br/ats/candidate"
CIDADES = [f"{c[0]} - {c[1]}" for c in CIDADES_ALVO]
HORARIOS_DO_DIA = range(9, 22)
HORA_VARREDURA = 21
HORAS_BUSCA, HORAS_FOLGA, HORAS_MIN, HORAS_MAX = 48, 2, 3, 72
POR_PAGINA, MAX_PAGINAS = 50, 6
PAUSA = 1.0
MAX_CONFERIR_ENCERRADAS = 80
MODALIDADE = {"presencial": "on-site", "remoto": "remote", "hibrido": "hybrid"}
CONTRATO = {"clt": "vacancy_type_effective", "pj": "vacancy_legal_entity"}


class ClienteSolides:
    """Cliente MCP (HTTP) minimo: initialize + tools/call."""

    def __init__(self):
        self.cab = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
        self.n, self.chamadas, self.erros = 0, 0, 0
        r = self._post("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                      "clientInfo": {"name": "garimpo", "version": "1"}})
        if "result" not in r:
            raise RuntimeError(f"MCP Solides nao iniciou: {str(r)[:200]}")
        requests.post(URL, headers=self.cab, timeout=30,
                      json={"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _post(self, metodo, params):
        self.n += 1
        r = requests.post(URL, headers=self.cab, timeout=90,
                          json={"jsonrpc": "2.0", "id": self.n, "method": metodo, "params": params})
        r.raise_for_status()
        if r.headers.get("mcp-session-id"):
            self.cab["mcp-session-id"] = r.headers["mcp-session-id"]
        if "text/event-stream" in r.headers.get("content-type", ""):
            dados = [l[5:].strip() for l in r.text.splitlines() if l.startswith("data:")]
            return json.loads(dados[-1]) if dados else {}
        return r.json() if r.text.strip() else {}

    def ferramenta(self, nome, args):
        """Devolve o texto da resposta da ferramenta (JSON em texto, ou mensagem de erro)."""
        for tentativa in range(3):
            try:
                self.chamadas += 1
                r = self._post("tools/call", {"name": nome, "arguments": args})
                txt = r["result"]["content"][0]["text"]
                time.sleep(PAUSA)
                return txt
            except Exception as e:
                self.erros += 1
                print(f"   erro em {nome} ({e}); tentativa {tentativa + 1}/3", flush=True)
                time.sleep(10 * (tentativa + 1))
        raise RuntimeError(f"{nome} falhou 3 vezes")


def dia_vaga(v):
    try:
        return date.fromisoformat(str(v.get("publicado_em"))[:10])
    except ValueError:
        return None


def cidade_estado(local):
    """'Belo Horizonte/MG' -> ('Belo Horizonte', 'MG')."""
    if not local:
        return None, None
    partes = [p.strip() for p in str(local).rsplit("/", 1)]
    return (partes[0] or None, partes[1] if len(partes) > 1 else None)


def buscar(cliente, termo, extra, dia_ini, dia_fim):
    """Pagina a busca (mais recentes primeiro) ate passar do inicio do periodo."""
    achadas = []
    for pag in range(1, MAX_PAGINAS + 1):
        txt = cliente.ferramenta("buscar_vagas", {"title": termo, "take": POR_PAGINA, "page": pag, **extra})
        dados = json.loads(txt)
        lote = dados.get("vagas") or []
        achadas += [v for v in lote if dia_vaga(v) and dia_ini <= dia_vaga(v) <= dia_fim]
        dias = [dia_vaga(v) for v in lote if dia_vaga(v)]
        if len(lote) < POR_PAGINA or (dias and min(dias) < dia_ini) or pag >= (dados.get("total_paginas") or 0):
            break
    return achadas


def inicio_periodo(ciclo, execucoes):
    sucessos = [datetime.fromisoformat(e["ciclo"]) for e in execucoes if e.get("sucesso")]
    sucessos = [s for s in sucessos if s < ciclo]
    inicio = (max(sucessos) - timedelta(hours=HORAS_FOLGA)) if sucessos else ciclo - timedelta(hours=HORAS_BUSCA)
    inicio = min(inicio, ciclo - timedelta(hours=HORAS_MIN))
    return max(inicio, ciclo - timedelta(hours=HORAS_MAX))


def link_vaga(v):
    """Link da vaga. Nas de "Empresa confidencial" a Solides devolve solides.jobs/vacancies/{id}, que cai na
    pagina inicial; o endereco geral vagas.solides.com.br/vaga/{id} abre qualquer vaga so pelo numero."""
    link = (v.get("link_candidatura") or "").strip()
    if (not link or "solides.jobs/vacancies" in link) and str(v.get("id", "")).isdigit():
        return f"https://vagas.solides.com.br/vaga/{v['id']}"
    return link or None


def para_linha(v, termos, consultas, agora_utc, ciclo):
    cidade, estado = cidade_estado(v.get("local"))
    modalidade = MODALIDADE.get(v.get("modalidade") or "", v.get("modalidade"))
    passou = modalidade == "remote" or normalizar(cidade) in CIDADES_PERMITIDAS
    cargo = cargo_fora_do_perfil(v.get("titulo") or "")
    salario = v.get("salario")
    dia = dia_vaga(v)
    return {
        "chave_unica": f"solides:{v['id']}",
        "plataforma": "solides",
        "id_externo": int(v["id"]) if str(v.get("id", "")).isdigit() else None,
        "titulo": v.get("titulo"),
        "empresa": v.get("empresa"),
        "cidade": cidade,
        "estado": estado,
        "pais": "Brasil",
        "modalidade": modalidade,
        "tipo_contrato": CONTRATO.get(normalizar(v.get("contrato")), v.get("contrato")),
        "salario_label": None if not salario or "informado" in normalizar(salario) else salario,
        "descricao": v.get("descricao"),
        # a Solides informa so o dia: guardado como meia-noite de Brasilia
        "publicado_em": datetime(dia.year, dia.month, dia.day, tzinfo=BRT).isoformat() if dia else None,
        "link": link_vaga(v),
        "senioridade_titulo": v.get("senioridade"),
        "passou_filtro": passou and not cargo,
        "motivo_descarte": f"cargo: {cargo}" if cargo else (None if passou else "local"),
        "termos_busca": sorted(termos),
        "consulta_local": sorted(consultas),
        "ciclo_primeiro_visto": ciclo.isoformat(),
        "primeiro_visto_em": agora_utc.isoformat(),
        "ultimo_visto_em": agora_utc.isoformat(),
        "encerrada_na_plataforma": False,
    }


def conferir_encerradas(cliente, banco, agora_utc):
    """Vagas Solides ainda 'para avaliar' no painel: se sumiram do portal, marca encerrada."""
    limite = (agora_utc - timedelta(days=30)).isoformat()
    abertas = banco.selecionar("garimpo_vagas", "chave_unica,id_externo,publicado_em",
                               filtros={"plataforma": "eq.solides", "encerrada_na_plataforma": "is.false",
                                        "publicado_em": f"gte.{limite}"}, ordem="publicado_em.desc")
    status = {c["chave_unica"]: c["status"] for c in banco.selecionar(
        "garimpo_candidaturas", "chave_unica,status", filtros={"chave_unica": "like.solides:*"})}
    abertas = [v for v in abertas if status.get(v["chave_unica"]) in ("nova", "aprovada")][:MAX_CONFERIR_ENCERRADAS]
    encerradas = []
    for v in abertas:
        txt = cliente.ferramenta("detalhar_vaga", {"id": str(v["id_externo"])})
        if "não encontrada" in txt.lower() or "nao encontrada" in normalizar(txt):
            encerradas.append(v["chave_unica"])
    for i in range(0, len(encerradas), 100):
        banco.atualizar("garimpo_vagas", {"chave_unica": filtro_em(encerradas[i:i + 100])},
                        {"encerrada_na_plataforma": True, "encerrada_detectada_em": agora_utc.isoformat()})
    print(f"Conferencia 21h: {len(abertas)} vagas abertas conferidas, {len(encerradas)} encerradas.", flush=True)
    return len(encerradas)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dia", help="carga de um dia (AAAA-MM-DD): so vagas publicadas nesse dia")
    ap.add_argument("--forcar", action="store_true")
    op = ap.parse_args()

    agora_utc = datetime.now(timezone.utc)
    ciclo = agora_utc.astimezone(BRT).replace(minute=0, second=0, microsecond=0)
    if not op.dia and not op.forcar and (ciclo.weekday() >= 5 or ciclo.hour not in HORARIOS_DO_DIA):
        print(f"Ciclo {ciclo:%Y-%m-%d %H:%M} fora do horario de coleta (seg-sex 09-21). Nada a fazer.")
        return 0

    banco = Supabase()
    execucoes = banco.selecionar("solides_execucoes", "ciclo,sucesso")
    if op.dia:
        dia_ini = dia_fim = date.fromisoformat(op.dia)
        inicio = datetime(dia_ini.year, dia_ini.month, dia_ini.day, tzinfo=BRT)
    else:
        inicio = inicio_periodo(ciclo, execucoes)
        dia_ini, dia_fim = inicio.astimezone(BRT).date(), ciclo.date()

    print("=== COLETA SOLIDES - SUPABASE ===", flush=True)
    print(f"Ciclo: {ciclo:%Y-%m-%d %H:%M} | dias de publicacao: {dia_ini} -> {dia_fim}", flush=True)

    cliente = ClienteSolides()
    vagas, termos_de, consultas_de, falhas, brutas = {}, {}, {}, [], 0
    for termo in TERMOS:
        for tag, extra in (("cidades", {"locations": CIDADES}), ("remoto", {"jobsType": ["remoto"]})):
            try:
                achadas = buscar(cliente, termo, extra, dia_ini, dia_fim)
            except Exception as e:
                falhas.append(f"{termo} | {tag}: {e}")
                continue
            brutas += len(achadas)
            for v in achadas:
                vid = str(v["id"])
                vagas.setdefault(vid, v)
                termos_de.setdefault(vid, set()).add(termo)
                consultas_de.setdefault(vid, set()).add(tag)
            print(f"   {termo} | {tag}: {len(achadas)} vagas no periodo", flush=True)

    # publicadas no sabado/domingo ENTRAM (a coleta de segunda olha o fim de semana); so contadas no rastreio
    fds = [k for k, v in vagas.items() if dia_vaga(v).weekday() >= 5]

    chaves = [f"solides:{k}" for k in vagas]
    ja = set()
    for i in range(0, len(chaves), 150):
        ja |= {x["chave_unica"] for x in banco.selecionar("garimpo_vagas", "chave_unica",
                                                          filtros={"chave_unica": filtro_em(chaves[i:i + 150])})}
    # peneira da lista unica (robo/termos.py): a vaga nova so entra se o titulo tiver um termo de interesse
    sem_termo = [k for k, v in vagas.items() if f"solides:{k}" not in ja and not termos_do_titulo(v.get("titulo") or "")]
    novas = [para_linha(v, termos_de[k], consultas_de[k], agora_utc, ciclo)
             for k, v in vagas.items() if f"solides:{k}" not in ja and k not in sem_termo]
    novas, porta1 = separar_porta1(novas)   # porta 1: cargo fora do perfil / local fora nao sao gravados

    for linha in novas:   # descricao completa so para as aprovadas (a IA precisa dela)
        if linha["passou_filtro"]:
            try:
                d = json.loads(cliente.ferramenta("detalhar_vaga", {"id": str(linha["id_externo"])}))
                linha["descricao"] = d.get("descricao") or linha["descricao"]
                if d.get("salario") and "informado" not in normalizar(d["salario"]):
                    linha["salario_label"] = d["salario"]
            except Exception as e:
                print(f"   sem descricao completa de {linha['chave_unica']} ({e})", flush=True)

    novas = separar_estudo(banco, novas)   # estudo: vagas de dados/ML/IA vao para garimpo_estudo
    if novas:
        banco.upsert("garimpo_vagas", novas)
        banco.upsert("garimpo_candidaturas", [{"chave_unica": l["chave_unica"], "status": "nova"} for l in novas],
                     ignorar_existentes=True)

    encerradas = 0
    if not op.dia and ciclo.hour == HORA_VARREDURA:
        try:
            encerradas = conferir_encerradas(cliente, banco, agora_utc)
        except Exception as e:
            print(f"Conferencia de encerradas falhou: {e}", flush=True)

    total_buscas = len(TERMOS) * 2
    sucesso = len(falhas) < total_buscas
    aprovadas = [l for l in novas if l["passou_filtro"]]
    relatorio = {
        "ciclo": ciclo.isoformat(),
        "busca_inicio": inicio.isoformat(),
        "executado_em": agora_utc.isoformat(),
        "terminado_em": datetime.now(timezone.utc).isoformat(),
        "sucesso": sucesso,
        "chamadas_feitas": cliente.chamadas,
        "erros": cliente.erros,
        "consultas_falhas": len(falhas),
        "vagas_brutas": brutas,
        "vagas_unicas_no_periodo": len(vagas),
        "descartadas_fim_de_semana": 0,
        "descartadas_local": porta1["local"],
        "aprovadas": sum(1 for v in vagas.values()
                         if not cargo_fora_do_perfil(v.get("titulo") or "")
                         and (MODALIDADE.get(v.get("modalidade")) == "remote"
                              or normalizar(cidade_estado(v.get("local"))[0]) in CIDADES_PERMITIDAS)),
        "novas_no_ciclo": len(novas),
        "novas_aprovadas": len(aprovadas),
        "encerradas_detectadas": encerradas,
        "novas_chaves": [l["chave_unica"] for l in aprovadas],
        "rastreio": {"porta1_nao_gravadas": porta1, "publicadas_fim_de_semana": len(fds), "sem_termo_no_titulo": len(sem_termo), "falhas": falhas[:20], "carga_do_dia": op.dia},
    }
    banco.upsert("solides_execucoes", [relatorio], conflito="ciclo")

    print("\n" + "=" * 60)
    print(json.dumps({k: v for k, v in relatorio.items() if k not in ("rastreio", "novas_chaves")},
                     ensure_ascii=False, indent=1))
    if falhas:
        print("Falhas:", *falhas[:5], sep="\n  ")
    if sucesso:
        resolver("solides_falhou", "Sólides: a coleta voltou a funcionar.")
        return 0
    alertar("solides_falhou", f"⚠️ Sólides: todas as {total_buscas} buscas falharam.\n{falhas[0][:200]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
