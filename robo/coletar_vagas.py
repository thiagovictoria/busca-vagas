"""
Coletor de vagas da Gupy (MCP gupy-candidates) - versao Supabase.

Roda no GitHub Actions de hora em hora (seg-sex, 09:00-21:00 de Brasilia) e grava
direto no Supabase. A logica e a mesma da versao local testada de 13 a 23/11/2026:
- Ciclo = hora cheia em Brasilia (ex.: rodou 10:07 -> ciclo 10:00).
- Busca desde a ultima execucao com sucesso - 2 h (min. 3 h, max. 72 h); sem sucesso
  anterior, 48 h (72 h na segunda 09:00). Vagas publicadas sab/dom sao descartadas.
- So vagas publicadas dentro do periodo de busca entram no banco.
- Vagas publicadas depois da hora cheia ficam para o proximo ciclo (adiadas).
- Tabelas: vagas (robo), candidaturas (robo cria com status "nova"; depois so voce
  altera), execucoes (um registro por ciclo). O historico de status e automatico.
- Ciclo das 21:00 (seg-sex): varredura completa, marca vagas encerradas e confere
  os 13 ciclos do dia.
- Protecoes: nao roda fora de seg-sex 09-21 e nao repete um ciclo ja gravado com
  sucesso (a nao ser com --forcar).

Uso:
  python robo/coletar_vagas.py
  python robo/coletar_vagas.py --ciclo "2026-11-24 15:00" --forcar
  python robo/coletar_vagas.py --varredura
"""

import argparse
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import requests

from alertas import resolver
from banco import Supabase, filtro_em, linha_para_execucao, linha_para_vaga, execucao_para_linha, vaga_para_linha

# ==========================================
# CONFIGURACAO
# ==========================================
PASTA_SAIDA = os.environ.get("PASTA_SAIDA") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "saida")

MCP_URL = "https://candidates.mcp.api.gupy.io/mcp"
BRT = timezone(timedelta(hours=-3))  # Brasil sem horario de verao desde 2019



def agora(tz):
    return datetime.now(tz)

HORAS_BUSCA = 48
HORAS_BUSCA_SEGUNDA_9H = 72
HORAS_FOLGA = 2
HORAS_MIN = 3
HORAS_MAX = 72
MAX_DIAS_BUSCA = 7
HORARIOS_DO_DIA = list(range(9, 22))  # 09:00 ... 21:00
HORA_VARREDURA = 21
PAUSA_ENTRE_CHAMADAS = 1.5
PAUSA_APOS_ERRO = 30

# Termos: LISTA UNICA em robo/termos.py (busca = o que se digita na busca; titulo = peneira no titulo)
from termos import TERMOS_BUSCA as TERMOS, termos_do_titulo  # noqa: E402

# Cidades aceitas (TODAS as plataformas usam esta lista). Para incluir outra cidade: 1 linha aqui
# + a linha "Locais e modelo" do perfil/perfil.md. (cidade, UF, estado, nome sem acento/minusculo)
CIDADES_ALVO = [
    ("Rio de Janeiro", "RJ", "Rio de Janeiro", "rio de janeiro"),
    ("Niterói", "RJ", "Rio de Janeiro", "niteroi"),
    ("Curitiba", "PR", "Paraná", "curitiba"),
    ("São José dos Pinhais", "PR", "Paraná", "sao jose dos pinhais"),
    ("Belo Horizonte", "MG", "Minas Gerais", "belo horizonte"),
    ("Contagem", "MG", "Minas Gerais", "contagem"),
    ("Nova Lima", "MG", "Minas Gerais", "nova lima"),
    ("Montes Claros", "MG", "Minas Gerais", "montes claros"),
]
CIDADES_PERMITIDAS = {c[3] for c in CIDADES_ALVO}
NOMES_CIDADES = ", ".join(c[0] for c in CIDADES_ALVO)

_TAG = {"rio de janeiro": "rio", "belo horizonte": "bh"}   # tags antigas mantidas (historico das vagas)
CONSULTAS = [{"tag": _TAG.get(c[3], c[3].replace(" ", "-")), "state": c[2], "city": c[0], "workplaceTypes": None}
             for c in CIDADES_ALVO] + [{"tag": "remoto", "state": None, "city": None, "workplaceTypes": "remote"}]
TIPOS_CONTRATO = "vacancy_type_effective,vacancy_legal_entity"  # CLT + PJ

# Filtro "Cargo fora do perfil": palavra inteira no TITULO (sem acento/maiuscula). Vale para todas as
# plataformas; a vaga fica gravada como eliminada (sem IA), com o termo que a barrou.
CARGO_FORA = ["auditor", "auditora", "lead", "tech lead", "qa", "arquiteto", "arquiteta", "arquiteto(a)", "architect", "java",
              "javascript", ".net", "pcd", "pcds", "pessoa com deficiencia", "pessoas com deficiencia",
              # nivel abaixo do perfil
              "assistente", "auxiliar", "estagio", "estagiario", "estagiaria", "aprendiz",
              "atendente", "atendentes", "administrativo", "administrativa",
              "aeronauta", "aeronautas",
              "coordenador", "coordenadora", "coordenadores", "coordenadoras", "coordinator", "coordenacao", "coordenacoes",
              "tecnico", "tecnica", "tecnicos", "tecnicas",
              "controller", "controllers", "controler",
              "director", "directors", "pmo", "gis", "arcgis", "geoespacial", "geoespaciais",
              "analista comercial de retencao", "comercial de retencao", "televendas", "inside sales",
              "relacionamento com o cliente", "relacionamento com cliente", "relacionamento com os clientes", "relacionamento com clientes",
              "banco de talentos", "banco de talento", "cadastro reserva", "banco de curriculos",
              "consultor sap", "consultora sap", "consultor(a) sap",
              "analista de fechamento", "analista de fechamentos", "fechamento contabil", "fechamento financeiro",
              "contas a pagar", "contas a receber", "tesouraria", "cobranca",
              "consultor de vendas", "consultora de vendas", "consultor(a) de vendas", "analista de vendas",
              "analista comercial vendas", "analista comercial de vendas", "analista comercial (vendas)",
              "analista comercial / vendas", "analista comercial - vendas", "analista comercial | vendas",
              "analista de atendimento vendas",
              # financeiro operacional / contabil / fiscal
              "faturamento", "credito e cobranca",
              "contabil", "contabilidade", "fiscal",
              # comercial / gestao
              "executivo", "executiva", "representante", "gerente",
              # banco de dados / DBA (infraestrutura, fora do perfil)
              "banco de dados", "bancos de dados", "dba", "database administrator",
              # infraestrutura / manutencao (so os cargos; "manutencao" sozinho cortaria vagas de dados)
              "data center", "datacenter", "controle de manutencao",
              # supervisao administrativa e coordenacao financeira (so esses cargos; "supervisor de BI",
              # "coordenador de dados" e "analista financeiro" continuam passando)
              "supervisor administrativo", "supervisora administrativa", "supervisor(a) administrativo",
              "supervisor(a) administrativo(a)", "coordenador financeiro", "coordenadora financeira",
              "coordenador(a) financeiro", "coordenador(a) financeiro(a)",
              "tecnico de planejamento", "tecnico planejamento", "tecnico de manutencao",
              # obras / engenharia civil ("planejamento" sozinho continua passando: planejamento financeiro e economico)
              "planejamento de obras", "coordenador de obras", "coordenadora de obras", "engenharia civil",
              # desenvolvimento de software ("software" sozinho continua passando: pode citar dados no titulo)
              "software engineer", "engenheiro de software", "engenheira de software", "engenheiro(a) de software",
              "desenvolvedor de software", "desenvolvedora de software",
              # supervisao de operacoes / logistica / seguranca ("supervisor" sozinho continua passando: supervisor de BI/dados)
              "supervisor de operacoes", "operacoes logisticas", "supervisor de logistica", "supervisor de seguranca",
              # seguranca (qualquer titulo com a palavra: do trabalho, da informacao, cibernetica, patrimonial...)
              "seguranca",
              # areas fora do perfil: saude/pesquisa clinica, suprimentos (palavra inteira) e educacao
              "pesquisa clinica", "comprador", "compradora", "compradores", "academico", "academica", "academicos", "academicas",
              # infraestrutura de TI
              "analista de redes",
              # nivel executivo ("diretoria" fica de fora: Analista de Dados, Diretoria Financeira)
              "chief", "head", "vp", "diretor", "diretora",
              # tributario (combinacao inteira: "Analista de Dados Tributario" continua passando) e docencia
              "analista tributario", "professor", "professora",
              "engenheiro civil", "engenheira civil",
              "coordenador administrativo", "coordenadora administrativa",
              "coordenador de vendas", "coordenadora de vendas",
              "coordenador regional", "coordenadora regional",
              "especialista de planejamento", "especialista em planejamento",
              "planejamento de materiais", "planejamento materiais",
              "suporte tecnico", "suporte ao cliente", "suporte financeiro",
              "help desk", "service desk",
              # manutencao (so combinacoes: "manutencao de dashboards/dados" continua passando) e consultor tecnico
              "planejamento de manutencao", "planejamento e controle de manutencao", "planejamento controle manutencao",
              "manutencao industrial", "manutencao predial",
              "consultor tecnico", "consultora tecnica", "consultor(a) tecnico(a)",
              # vendas de balcao/campo ("analista comercial" e "planejamento comercial" continuam passando)
              "promotor de vendas", "promotora de vendas", "promotor(a) de vendas",
              "vendedor", "vendedora", "vendedor(a)",
              "representante de vendas", "executivo de vendas", "executiva de vendas"]
_CARGO_FORA_RE = [(t, re.compile(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])")) for t in
                  sorted(CARGO_FORA, key=len, reverse=True)]


def cargo_fora_do_perfil(titulo):
    """Devolve o termo excluido encontrado no titulo, ou None."""
    t = normalizar(titulo)
    for termo, rx in _CARGO_FORA_RE:
        if rx.search(t):
            return termo
    return None


def resumo_porta1(cortadas):
    """Porta 1: vagas com cargo fora do perfil ou local fora NAO sao gravadas; fica so este resumo na execucao.
    cortadas = lista de (motivo, titulo, empresa, local) com motivo "cargo: termo" ou "local"."""
    por_motivo = {}
    for m, *_ in cortadas:
        por_motivo[m] = por_motivo.get(m, 0) + 1
    return {"total": len(cortadas),
            "cargo": sum(1 for m, *_ in cortadas if m.startswith("cargo")),
            "local": sum(1 for m, *_ in cortadas if m == "local"),
            "por_motivo": dict(sorted(por_motivo.items(), key=lambda x: -x[1])),
            "exemplos": [f"{m} | {(t or '')[:70]} | {(e or '')[:30]} | {(l or '')[:30]}" for m, t, e, l in cortadas[:25]]}


def separar_porta1(linhas):
    """Tira das linhas novas as reprovadas por cargo ou local (porta 1: nao vao para o banco).
    -> (linhas que ficam, resumo para o rastreio da execucao)."""
    ficam, cortadas = [], []
    for l in linhas:
        m = l.get("motivo_descarte") or ""
        if m.startswith("cargo: ") or m == "local":
            local = ", ".join(x for x in (l.get("cidade"), l.get("estado"), l.get("pais")) if x) or l.get("modalidade")
            cortadas.append((m, l.get("titulo"), l.get("empresa"), local))
        else:
            ficam.append(l)
    return ficam, resumo_porta1(cortadas)


# ---------------------------------------------------------------------------------------------------
# ESTUDO: vagas de engenharia/ciencia de dados, machine learning e IA nao vao para o garimpo (sem IA, sem
# candidatura, sem aviso): ficam na tabela garimpo_estudo, para estudar o que o mercado pede.
# Regra: o titulo tem um termo de estudo E nenhum sinal do seu foco (analista, BI, financeiro...).
# Os termos valem como palavra/frase inteira, sem acento; pontuacao vira espaco ("Engenheiro(a) de Dados").
# ---------------------------------------------------------------------------------------------------
ESTUDO_TEMAS = [
    ("Ciência de dados", ["cientista de dados", "ciencia de dados", "data scientist", "data science"]),
    ("Engenharia de dados", ["engenheiro de dados", "engenheira de dados", "engenheiro a de dados", "engenharia de dados",
                             "data engineer", "data engineering", "data platform engineer", "data platform engineering", "dataops"]),
    ("Machine learning", ["machine learning", "aprendizado de maquina", "ml engineer", "mlops"]),
    ("IA", ["ai engineer", "engenheiro de ia", "engenheira de ia", "engenheiro de inteligencia artificial",
            "inteligencia artificial", "ia generativa", "generative ai", "genai", "llm", "prompt engineer"]),
]
# sinais do foco: se o titulo tem algum, a vaga fica no garimpo (palavras inteiras; raizes por trecho)
SINAIS_FOCO_PALAVRAS = ["analista", "analyst", "bi", "power bi", "business intelligence", "fp&a", "pricing"]
SINAIS_FOCO_RAIZES = ["financeir", "financial", "economi", "planejamento", "planning"]


# ---------------------------------------------------------------------------------------------------
# FASE 1 x CEREBRO. FASE1_FONTE=codigo (padrao): as listas acima decidem e o cerebro so e conferido (modo sombra:
# avisa no Telegram se forem diferentes). FASE1_FONTE=cerebro: as listas do cerebro SUBSTITUEM as do codigo
# (no lugar, antes de qualquer coletor usa-las); se o cerebro e a ultima copia falharem, a coleta PARA e avisa.
# Desligar so a conferencia: FASE1_SOMBRA=0.
# ---------------------------------------------------------------------------------------------------
def _aplicar_fase1_do_cerebro(c):
    """Troca, NO LUGAR, as listas do codigo pelas do cerebro e refaz o que depende delas."""
    import termos as _t
    global TIPOS_CONTRATO, NOMES_CIDADES
    _t.TERMOS_BUSCA[:] = c["cargos.busca"]
    _t.TERMOS_TITULO[:] = c["cargos.peneira"]
    CARGO_FORA[:] = c["cargos.barrados"]
    _CARGO_FORA_RE[:] = [(x, re.compile(r"(?<![a-z0-9])" + re.escape(x) + r"(?![a-z0-9])"))
                         for x in sorted(CARGO_FORA, key=len, reverse=True)]
    CIDADES_ALVO[:] = [tuple(x) for x in c["local.cidades"]]
    CIDADES_PERMITIDAS.clear()
    CIDADES_PERMITIDAS.update(x[3] for x in CIDADES_ALVO)
    NOMES_CIDADES = ", ".join(x[0] for x in CIDADES_ALVO)
    CONSULTAS[:] = [{"tag": _TAG.get(x[3], x[3].replace(" ", "-")), "state": x[2], "city": x[0], "workplaceTypes": None}
                    for x in CIDADES_ALVO] + [{"tag": "remoto", "state": None, "city": None, "workplaceTypes": "remote"}]
    TIPOS_CONTRATO = ",".join(k for k, _ in c["coleta.tipos_contrato_gupy"])
    ESTUDO_TEMAS[:] = [(nome, list(termos)) for nome, termos in c["estudo.temas"]]
    SINAIS_FOCO_PALAVRAS[:] = c["estudo.sinais_palavras"]
    SINAIS_FOCO_RAIZES[:] = c["estudo.sinais_raizes"]


def _fase1_cerebro():
    fonte = os.environ.get("FASE1_FONTE", "codigo")
    if fonte != "cerebro" and (os.environ.get("FASE1_SOMBRA", "1") == "0" or not os.environ.get("SUPABASE_URL")):
        return
    try:
        import criterios
        from alertas import alertar
        import termos as _t
        banco = Supabase()
        try:
            c, origem = criterios.carregar_fase1(banco)
        except criterios.CriteriosIndisponiveis as e:
            if fonte == "cerebro":
                print(f"PARADO: cerebro e copia indisponiveis ({e}).", flush=True)
                alertar("fase1_fora", "🛑 Garimpo: a coleta PAROU porque nao consegui ler as listas da fase 1 no cerebro "
                        "nem a copia guardada.", horas=1)
                sys.exit(1)
            print(f"SOMBRA: cerebro e copia indisponiveis ({e}); a coleta segue pelas listas do codigo.", flush=True)
            alertar("fase1_sombra_fora", "⚠️ Garimpo (modo sombra): nao consegui ler as listas da fase 1 no cerebro nem a "
                    "copia guardada. A coleta segue normal, pelo codigo.", horas=24)
            return
        if fonte == "cerebro":
            _aplicar_fase1_do_cerebro(c)
            print(f"FASE 1: listas lidas do {'cerebro' if origem == 'cerebro' else 'ultima COPIA guardada (cerebro fora)'}.", flush=True)
            if origem == "copia":
                alertar("fase1_copia", "⚠️ Garimpo: cerebro fora do ar; a fase 1 usou a ultima copia guardada.", horas=24)
            else:
                resolver("fase1_copia", "Garimpo: a fase 1 voltou a ler direto do cerebro.")
            resolver("fase1_fora", "Garimpo: a fase 1 voltou a ler o cerebro.")
            return
        dif = criterios.diferencas_fase1(c, {
            "busca": _t.TERMOS_BUSCA, "peneira": _t.TERMOS_TITULO, "barrados": CARGO_FORA, "cidades": CIDADES_ALVO,
            "temas": ESTUDO_TEMAS, "sinais_palavras": SINAIS_FOCO_PALAVRAS, "sinais_raizes": SINAIS_FOCO_RAIZES,
            "contratos": TIPOS_CONTRATO.split(",")})
        if dif:
            print("SOMBRA: listas do codigo DIFERENTES das do cerebro:\n  " + "\n  ".join(dif), flush=True)
            alertar("fase1_sombra_diferenca", "⚠️ Garimpo (modo sombra): as listas da fase 1 no codigo e no cerebro estao "
                    "diferentes. A coleta segue pelo codigo.\n" + "\n".join(dif)[:600], horas=24)
        else:
            print("SOMBRA: listas da fase 1 iguais as do cerebro.", flush=True)
            resolver("fase1_sombra_diferenca", "Garimpo (modo sombra): as listas da fase 1 voltaram a ficar iguais.")
            resolver("fase1_sombra_fora", "Garimpo (modo sombra): o cerebro voltou a responder.")
    except SystemExit:
        raise
    except Exception as e:
        if fonte == "cerebro":   # com o cerebro como fonte, erro inesperado tambem PARA (nunca roda com lista incerta)
            print(f"PARADO: falha inesperada ao ler a fase 1 do cerebro: {e}", flush=True)
            sys.exit(1)
        print(f"SOMBRA: conferencia falhou (segue sem ela): {e}", flush=True)


_fase1_cerebro()


def _titulo_normalizado(titulo):
    return " " + re.sub(r"[^a-z0-9&]+", " ", normalizar(titulo)).strip() + " "


def tema_estudo(titulo):
    """Tema de estudo do titulo ("Engenharia de dados"...) ou None (vai para o garimpo)."""
    t = _titulo_normalizado(titulo or "")
    tema = next((nome for nome, termos in ESTUDO_TEMAS if any(f" {x} " in t for x in termos)), None)
    if not tema:
        return None
    if any(f" {x} " in t for x in SINAIS_FOCO_PALAVRAS) or any(x in t for x in SINAIS_FOCO_RAIZES):
        return None
    return tema


ESTUDO_CAMPOS = ["chave_unica", "plataforma", "id_externo", "titulo", "empresa", "cidade", "estado", "pais", "modalidade",
                 "tipo_contrato", "salario_label", "salario_min", "salario_max", "descricao", "publicado_em", "link",
                 "senioridade_titulo"]


# etiquetas por descricao (uma vaga pode ter varias; o tema continua sendo o do titulo)
ESTUDO_ETIQUETAS = [
    ("Machine learning", re.compile(r"machine learning|aprendizado de maquina|\bmlops\b|\bml engineer|\bml\b")),
]


def etiquetas_estudo(titulo, descricao):
    t = normalizar(f"{titulo or ''} {descricao or ''}")
    return [nome for nome, rx in ESTUDO_ETIQUETAS if rx.search(t)]


def linha_estudo(linha, tema, agora):
    """Linha (formato do banco, como as das coletas) -> linha da tabela garimpo_estudo."""
    out = {c: linha.get(c) for c in ESTUDO_CAMPOS}
    out["tema"] = tema
    out["tags"] = etiquetas_estudo(linha.get("titulo"), linha.get("descricao"))
    out["ultimo_visto_em"] = agora
    return out


def gravar_estudo(banco, linhas):
    """Grava (ou atualiza) as linhas na tabela de estudo. Levanta erro se falhar."""
    if linhas:
        banco.upsert("garimpo_estudo", linhas)


def temas_no_estudo(banco):
    """{chave_unica: tema} do que ja esta em garimpo_estudo (inclui as que voce mandou para la pelo painel)."""
    try:
        return {x["chave_unica"]: x.get("tema") for x in banco.selecionar("garimpo_estudo", "chave_unica,tema")}
    except Exception as e:
        print(f"Estudo: nao consegui ler a tabela ({e}).", flush=True)
        return {}


def separar_estudo(banco, linhas):
    """Tira das linhas novas as de estudo e as grava em garimpo_estudo. -> linhas que seguem para o garimpo.
    Vaga que ja esta no estudo (regra do titulo ou mandada pelo painel) fica la, mesmo sem termo no titulo.
    Se a gravacao falhar, nada e desviado (as vagas seguem para o garimpo como antes)."""
    agora = datetime.now(timezone.utc).isoformat()
    no_estudo = temas_no_estudo(banco)
    estudo, ficam = [], []
    for l in linhas:
        tema = no_estudo.get(l.get("chave_unica")) or tema_estudo(l.get("titulo"))
        if not tema and l.get("chave_unica") in no_estudo:
            tema = "IA"
        if tema:
            estudo.append(linha_estudo(l, tema, agora))
        else:
            ficam.append(l)
    if not estudo:
        return linhas
    try:
        gravar_estudo(banco, estudo)
    except Exception as e:
        print(f"Estudo: falhou ao gravar {len(estudo)} vagas ({e}); seguem para o garimpo.", flush=True)
        return linhas
    print(f"Estudo: {len(estudo)} vagas de estudo gravadas fora do garimpo.", flush=True)
    return ficam


SENIOR = re.compile(r"\b(senior|sr\.?|iii)\b", re.IGNORECASE)
PLENO = re.compile(r"\b(pleno|pl\.?|ii|mid)\b", re.IGNORECASE)


# ==========================================
# UTILITARIOS
# ==========================================
def normalizar(texto):
    if not texto:
        return ""
    sem_acento = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in sem_acento if not unicodedata.combining(c)).lower().strip()


def para_utc(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc)


def brt(dt, segundos=False):
    if dt is None:
        return None
    formato = "%Y-%m-%d %H:%M:%S" if segundos else "%Y-%m-%d %H:%M"
    return dt.astimezone(BRT).strftime(formato)


def classificar_senioridade(titulo):
    t = normalizar(titulo)
    if SENIOR.search(t):
        return "senior"
    if PLENO.search(t):
        return "pleno"
    return "nao_informado"


# ==========================================
# CLIENTE MCP
# ==========================================
class ClienteMCP:
    def __init__(self):
        self.sessao = requests.Session()
        self.rpc_id = 1
        self.chamadas = 0
        self.erros = 0
        self.consultas_falhas = 0

    def buscar(self, argumentos):
        """Retorna a lista de vagas ou None se a consulta falhou."""
        corpo = {
            "jsonrpc": "2.0",
            "id": self.rpc_id,
            "method": "tools/call",
            "params": {"name": "search_jobs", "arguments": argumentos},
        }
        self.rpc_id += 1
        cabecalhos = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}

        for tentativa in range(2):
            self.chamadas += 1
            try:
                resp = self.sessao.post(MCP_URL, json=corpo, headers=cabecalhos, timeout=30)
                if resp.status_code != 200:
                    raise RuntimeError(f"HTTP {resp.status_code}")
                resp.encoding = "utf-8"
                for linha in resp.text.splitlines():
                    if linha.startswith("data: "):
                        rpc = json.loads(linha[6:])
                        if "error" in rpc:
                            raise RuntimeError(f"Erro RPC: {rpc['error']}")
                        dados = json.loads(rpc["result"]["content"][0]["text"])
                        return dados["data"]["data"]
                raise RuntimeError("Resposta sem dados")
            except Exception as e:
                self.erros += 1
                print(f"  [Erro] {e}. Aguardando {PAUSA_APOS_ERRO}s...", flush=True)
                if tentativa == 0:
                    time.sleep(PAUSA_APOS_ERRO)
        self.consultas_falhas += 1
        print("  [Falha] Consulta sem resposta apos 2 tentativas.", flush=True)
        return None


# ==========================================
# DEFINICAO DO CICLO
# ==========================================
def definir_ciclo(texto_ciclo):
    if texto_ciclo:
        local = datetime.strptime(texto_ciclo, "%Y-%m-%d %H:%M").replace(tzinfo=BRT)
    else:
        local = agora(BRT)
    return local.replace(minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def definir_inicio_busca(ciclo_utc, execucoes):
    """Regra unica (Gupy e LinkedIn): desde a ultima coleta com sucesso - 2 h de folga,
    limitado a 3 h (min.) e 72 h (max.). Sem sucesso anterior: 48 h (72 h na segunda 9h).
    Vagas publicadas no sabado/domingo sao descartadas depois, no filtro."""
    ciclo_brt = ciclo_utc.astimezone(BRT)
    sucessos = [para_utc(e["ciclo_utc"]) for e in execucoes if e.get("sucesso") and para_utc(e["ciclo_utc"]) < ciclo_utc]
    if sucessos:
        inicio = max(sucessos) - timedelta(hours=HORAS_FOLGA)
    else:
        horas = HORAS_BUSCA_SEGUNDA_9H if (ciclo_brt.weekday() == 0 and ciclo_brt.hour == 9) else HORAS_BUSCA
        inicio = ciclo_utc - timedelta(hours=horas)
    inicio = min(inicio, ciclo_utc - timedelta(hours=HORAS_MIN))
    inicio = max(inicio, ciclo_utc - timedelta(hours=HORAS_MAX))
    return inicio


# ==========================================
# COLETA
# ==========================================
def coletar(cliente, inicio_busca, varredura, ciclo):
    """Retorna (vagas_por_id, total_bruto, ids_vistos, ignoradas, rastreio, todas).
    vagas_por_id: so vagas dentro do periodo de busca.
    ids_vistos: todos os ids devolvidos (usado na varredura para detectar encerradas)."""
    vagas_por_id = {}
    todas = {}  # todas as vagas devolvidas pela Gupy (para os arquivos de saida)
    rastreio = {}
    ids_vistos = set()
    ignoradas = set()
    total_bruto = 0
    total_consultas = len(TERMOS) * len(CONSULTAS)
    n = 0
    for termo in TERMOS:
        for c in CONSULTAS:
            n += 1
            print(f"[{n}/{total_consultas}] '{termo}' | {c['tag']}", flush=True)
            offset = 0
            r = rastreio[f"{termo} | {c['tag']}"] = {
                "retornadas": 0, "no_periodo": 0, "posteriores_ao_ciclo": 0, "fora_do_periodo": 0,
                "falhou": False, "mais_recente_ate_ciclo": None}
            mais_recente_pub = None
            while offset <= 9900:
                args = {
                    "term": termo,
                    "sortBy": "publishedDate",
                    "sortOrder": "desc",
                    "limit": 100,
                    "offset": offset,
                    "jobTypes": TIPOS_CONTRATO,
                }
                for campo in ("state", "city", "workplaceTypes"):
                    if c[campo]:
                        args[campo] = c[campo]

                pagina = cliente.buscar(args)
                time.sleep(PAUSA_ENTRE_CHAMADAS)
                if pagina is None:
                    r["falhou"] = True
                if not pagina:
                    break
                total_bruto += len(pagina)
                r["retornadas"] += len(pagina)

                passou_do_periodo = False
                for vaga in pagina:
                    ids_vistos.add(vaga["id"])
                    t = todas.setdefault(vaga["id"], {"bruta": vaga, "termos": [], "locais": []})
                    if termo not in t["termos"]:
                        t["termos"].append(termo)
                    if c["tag"] not in t["locais"]:
                        t["locais"].append(c["tag"])
                    publicada = para_utc(vaga["publishedDate"]) if vaga.get("publishedDate") else None
                    if publicada is not None and publicada < ciclo and (mais_recente_pub is None or publicada > mais_recente_pub):
                        mais_recente_pub = publicada
                        r["mais_recente_ate_ciclo"] = (f"{brt(publicada)} | {(vaga.get('name') or '')[:60]} | "
                                                       f"{vaga.get('city') or vaga.get('workplaceType') or ''}")
                    if publicada is None or publicada < inicio_busca:
                        passou_do_periodo = True
                        ignoradas.add(vaga["id"])
                        r["fora_do_periodo"] += 1
                        continue  # fora do periodo: nao entra no caderno
                    if publicada >= ciclo:
                        r["posteriores_ao_ciclo"] += 1
                    else:
                        r["no_periodo"] += 1
                    item = vagas_por_id.setdefault(vaga["id"], {"bruta": vaga, "termos": [], "locais": []})
                    if termo not in item["termos"]:
                        item["termos"].append(termo)
                    if c["tag"] not in item["locais"]:
                        item["locais"].append(c["tag"])

                if len(pagina) < 100 or (passou_do_periodo and not varredura):
                    break
                offset += 100
    return vagas_por_id, total_bruto, ids_vistos, len(ignoradas - set(vagas_por_id)), rastreio, todas


# ==========================================
# PROGRAMA PRINCIPAL
# ==========================================
COLUNAS_LEITURA_VAGAS = ("chave_unica,termos_busca,consulta_local,ultimo_visto_ciclo,vezes_vista,"
                         "encerrada_na_plataforma,encerrada_detectada_em")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ciclo", help='Hora do ciclo em Brasilia, formato "AAAA-MM-DD HH:00"')
    parser.add_argument("--varredura", action="store_true", help="Forca a varredura completa")
    parser.add_argument("--forcar", action="store_true",
                        help="Roda mesmo fora do horario ou se o ciclo ja foi gravado")
    opcoes = parser.parse_args()

    inicio_relogio = time.time()
    executado_em = agora(timezone.utc)
    ciclo = definir_ciclo(opcoes.ciclo)
    ciclo_local = ciclo.astimezone(BRT)

    # --- Protecao 1: so seg-sex, 09:00-21:00 ---
    if not opcoes.forcar and (ciclo_local.weekday() >= 5 or ciclo_local.hour not in HORARIOS_DO_DIA):
        print(f"Ciclo {brt(ciclo)} fora do horario de coleta (seg-sex 09-21). Nada a fazer.")
        return 0

    banco = Supabase()
    execucoes = [linha_para_execucao(x) for x in banco.selecionar("gupy_execucoes", "ciclo,busca_inicio,sucesso")]

    # --- Protecao 2: nao repete ciclo ja gravado com sucesso ---
    if not opcoes.forcar and any(e["sucesso"] and para_utc(e["ciclo_utc"]) == ciclo for e in execucoes):
        print(f"Ciclo {brt(ciclo)} ja foi executado com sucesso. Nada a fazer.")
        return 0

    banco_vagas = {x["chave_unica"]: linha_para_vaga(x) for x in banco.selecionar("garimpo_vagas", COLUNAS_LEITURA_VAGAS,
                                                                          filtros={"plataforma": "eq.gupy"})}

    janela_ciclo_inicio = ciclo - timedelta(hours=1)
    inicio_busca = definir_inicio_busca(ciclo, execucoes)
    varredura = opcoes.varredura or (ciclo_local.weekday() < 5 and ciclo_local.hour == HORA_VARREDURA)

    print("=== COLETA GUPY - SUPABASE ===", flush=True)
    print(f"Ciclo: {brt(ciclo)} | Executado em: {brt(executado_em, True)} (Brasilia)", flush=True)
    print(f"Janela do ciclo: {brt(janela_ciclo_inicio)} -> {brt(ciclo)}", flush=True)
    print(f"Periodo de busca: {brt(inicio_busca)} -> {brt(ciclo)} | Varredura completa: {varredura}", flush=True)
    print(f"Vagas ja no banco: {len(banco_vagas)}", flush=True)

    cliente = ClienteMCP()
    vagas_por_id, total_bruto, ids_vistos, ignoradas_periodo, rastreio, todas = coletar(cliente, inicio_busca, varredura, ciclo)
    total_consultas = len(TERMOS) * len(CONSULTAS)
    sucesso = cliente.consultas_falhas < total_consultas

    # Periodos de busca dos ciclos anteriores que deram certo (para marcar "encontrada_tarde")
    periodos_anteriores = [
        (para_utc(e["busca_inicio_utc"]), para_utc(e["ciclo_utc"]))
        for e in execucoes
        if e.get("sucesso") and e.get("busca_inicio_utc") and para_utc(e["ciclo_utc"]) < ciclo
    ]

    cont = {"posterior": 0, "local": 0, "aprovadas": 0, "novas": 0, "novas_aprovadas": 0,
            "tarde": 0, "varredura_novas": 0, "encerradas": 0, "fim_de_semana": 0, "sem_termo_no_titulo": 0}
    aprov_consulta = {c["tag"]: 0 for c in CONSULTAS}
    aprov_termo = {t: 0 for t in TERMOS}
    novas_vagas = []        # registros completos (inserir)
    vistas_de_novo = []     # registros parciais (atualizar so colunas do robo)
    saida_vagas = []
    estudo_gupy = []        # vagas de estudo (garimpo_estudo)
    temas_estudo = temas_no_estudo(banco)   # vagas ja no estudo ficam la (inclui as mandadas pelo painel)
    cortadas_porta1 = []    # porta 1: (motivo, titulo, empresa, local) das que nao foram gravadas

    for jid, item in vagas_por_id.items():
        v = item["bruta"]
        chave = f"gupy:{jid}"
        publicado = para_utc(v["publishedDate"]) if v.get("publishedDate") else None
        salario = v.get("salary") or {}
        modalidade = v.get("workplaceType") or ""
        cidade = v.get("city") or ""

        # --- Filtros ---
        passou, motivo = True, None
        if publicado is not None and publicado >= ciclo:
            cont["posterior"] += 1  # publicada depois da hora cheia: fica para o proximo ciclo
            continue
        if publicado is not None and publicado.astimezone(BRT).weekday() >= 5:
            cont["fim_de_semana"] += 1  # publicada no sabado/domingo: ENTRA (so contada no rastreio)
        # peneira da lista unica (robo/termos.py): a vaga nova so entra se o titulo tiver um termo de interesse
        if chave not in banco_vagas and not termos_do_titulo(v.get("name") or ""):
            cont["sem_termo_no_titulo"] += 1
            continue
        cargo = cargo_fora_do_perfil(v.get("name") or "")
        local_fora = modalidade != "remote" and normalizar(cidade) not in CIDADES_PERMITIDAS
        if (cargo or local_fora) and chave not in banco_vagas:
            # porta 1: cargo fora do perfil ou local fora nao sao gravados (fica so a contagem no rastreio)
            cortadas_porta1.append((f"cargo: {cargo}" if cargo else "local", v.get("name"), v.get("careerPageName"),
                                    ", ".join(x for x in (cidade, v.get("state")) if x) or modalidade))
            if not cargo:
                cont["local"] += 1
            continue
        if cargo:
            passou, motivo = False, f"cargo: {cargo}"
        elif modalidade != "remote" and normalizar(cidade) not in CIDADES_PERMITIDAS:
            passou, motivo = False, "local"
            cont["local"] += 1

        dados_robo = {
            "chave_unica": chave,
            "plataforma": "gupy",
            "id_externo": jid,
            "titulo": v.get("name") or "",
            "empresa": v.get("careerPageName") or "",
            "empresa_id": v.get("companyId"),
            "descricao": v.get("description") or "",
            "cidade": cidade,
            "estado": v.get("state") or "",
            "pais": v.get("country") or "",
            "modalidade": modalidade,
            "tipo_contrato": v.get("type") or "",
            "salario_status": salario.get("status"),
            "salario_label": salario.get("label"),
            "salario_min": salario.get("min"),
            "salario_max": salario.get("max"),
            "publicado_em_utc": v.get("publishedDate"),
            "publicado_em_brt": brt(publicado),
            "janela_publicacao_brt": brt(publicado.replace(minute=0, second=0, microsecond=0)) if publicado else None,
            "prazo_inscricao": v.get("applicationDeadline"),
            "link": v.get("jobUrl") or "",
            "senioridade_titulo": classificar_senioridade(v.get("name") or ""),
            "passou_filtro": passou,
            "motivo_descarte": motivo,
        }

        existente = banco_vagas.get(chave)
        nova = existente is None
        tema_e = temas_estudo.get(chave) or tema_estudo(v.get("name") or "")
        if nova and passou and tema_e:
            # estudo: grava fora do garimpo (sem IA, sem candidatura, sem aviso)
            estudo_gupy.append(linha_estudo(vaga_para_linha(dados_robo), tema_e,
                                            executado_em.astimezone(timezone.utc).isoformat()))
            continue
        if nova:
            tarde = publicado is not None and any(ini <= publicado < fim for ini, fim in periodos_anteriores)
            registro = {
                **dados_robo,
                "termos_busca": list(item["termos"]),
                "consulta_local": list(item["locais"]),
                "ciclo_primeiro_visto_brt": brt(ciclo),
                "primeiro_visto_em_brt": brt(executado_em, True),
                "ultimo_visto_ciclo_brt": brt(ciclo),
                "ultimo_visto_em_brt": brt(executado_em, True),
                "vezes_vista": 1,
                "atraso_minutos": int((executado_em - publicado).total_seconds() // 60) if publicado else None,
                "encontrada_tarde": tarde,
                "encontrada_na_varredura": varredura,
                "encerrada_na_plataforma": False,
                "encerrada_detectada_em_brt": None,
            }
            banco_vagas[chave] = registro
            novas_vagas.append(registro)
            cont["novas"] += 1
            if passou:
                cont["novas_aprovadas"] += 1
            if tarde:
                cont["tarde"] += 1
            if varredura:
                cont["varredura_novas"] += 1
        else:
            # Atualiza so as colunas do robo; nota de match e candidatura ficam intactas
            registro = existente
            registro.update(dados_robo)
            for t in item["termos"]:
                if t not in registro["termos_busca"]:
                    registro["termos_busca"].append(t)
            for l in item["locais"]:
                if l not in registro["consulta_local"]:
                    registro["consulta_local"].append(l)
            if registro.get("ultimo_visto_ciclo_brt") != brt(ciclo):  # nao conta 2x o mesmo ciclo
                registro["vezes_vista"] = (registro.get("vezes_vista") or 0) + 1
            registro["ultimo_visto_ciclo_brt"] = brt(ciclo)
            registro["ultimo_visto_em_brt"] = brt(executado_em, True)
            registro["encerrada_na_plataforma"] = False
            registro["encerrada_detectada_em_brt"] = None
            vistas_de_novo.append(registro)

        if passou:
            cont["aprovadas"] += 1
            for l in item["locais"]:
                aprov_consulta[l] += 1
            for t in item["termos"]:
                aprov_termo[t] += 1

        saida_vagas.append({
            **registro,
            "nova_no_ciclo": nova,
            "dentro_janela_do_ciclo": publicado is not None and janela_ciclo_inicio <= publicado < ciclo,
        })

    # --- Varredura: marcar encerradas (so se nenhuma consulta falhou) ---
    encerradas = []
    if varredura and cliente.consultas_falhas == 0:
        vistas = {f"gupy:{jid}" for jid in ids_vistos}
        for chave, reg in banco_vagas.items():
            if chave not in vistas and not reg.get("encerrada_na_plataforma"):
                reg["encerrada_na_plataforma"] = True
                reg["encerrada_detectada_em_brt"] = brt(executado_em, True)
                encerradas.append(chave)
                cont["encerradas"] += 1

    # --- Gravacao no Supabase (vagas -> candidaturas -> execucao) ---
    if estudo_gupy:
        try:
            gravar_estudo(banco, estudo_gupy)
            print(f"Estudo: {len(estudo_gupy)} vagas de estudo gravadas fora do garimpo.", flush=True)
        except Exception as e:
            print(f"Estudo: falhou ao gravar {len(estudo_gupy)} vagas ({e}).", flush=True)
    banco.upsert("garimpo_vagas", [vaga_para_linha(r) for r in novas_vagas])
    campos_atualizacao = list(dados_robo_campos()) + [
        "termos_busca", "consulta_local", "vezes_vista", "ultimo_visto_ciclo_brt", "ultimo_visto_em_brt",
        "encerrada_na_plataforma", "encerrada_detectada_em_brt"]
    banco.upsert("garimpo_vagas", [vaga_para_linha({k: r.get(k) for k in campos_atualizacao}) for r in vistas_de_novo])
    if encerradas:
        for i in range(0, len(encerradas), 100):
            banco.atualizar("garimpo_vagas", {"chave_unica": filtro_em(encerradas[i:i + 100])},
                            vaga_para_linha({"encerrada_na_plataforma": True,
                                             "encerrada_detectada_em_brt": brt(executado_em, True)}))
    # Candidatura: criada uma unica vez com status "nova"; se ja existir, nao mexe
    banco.upsert("garimpo_candidaturas", [{"chave_unica": r["chave_unica"], "status": "nova"} for r in novas_vagas],
                 ignorar_existentes=True)

    # --- Conferencia dos ciclos do dia (no ciclo da varredura) ---
    ciclos_do_dia = None
    if varredura:
        dia = ciclo_local.strftime("%Y-%m-%d")
        por_hora = {e["ciclo_brt"]: e for e in execucoes if e["ciclo_brt"].startswith(dia)}
        por_hora[brt(ciclo)] = {"sucesso": sucesso}
        ciclos_do_dia = {}
        for h in HORARIOS_DO_DIA:
            chave_h = f"{dia} {h:02d}:00"
            e = por_hora.get(chave_h)
            ciclos_do_dia[chave_h] = "ok" if (e and e["sucesso"]) else ("falhou" if e else "nao_rodou")

    novas = sorted([x for x in saida_vagas if x["nova_no_ciclo"]],
                   key=lambda x: x.get("publicado_em_utc") or "", reverse=True)
    aprovadas = [x for x in saida_vagas if x["passou_filtro"]]

    relatorio = {
        "ciclo_brt": brt(ciclo),
        "executado_em_brt": brt(executado_em, True),
        "janela_ciclo_brt": f"{brt(janela_ciclo_inicio)} -> {brt(ciclo)}",
        "periodo_busca_brt": f"{brt(inicio_busca)} -> {brt(ciclo)}",
        "varredura_completa": varredura,
        "sucesso": sucesso,
        "chamadas_feitas": cliente.chamadas,
        "erros": cliente.erros,
        "consultas_falhas": cliente.consultas_falhas,
        "vagas_brutas": total_bruto,
        "vagas_unicas_no_periodo": len(vagas_por_id) - cont["posterior"],
        "descartadas_fim_de_semana": 0,
        "adiadas_para_proximo_ciclo": cont["posterior"],
        "ignoradas_fora_do_periodo": ignoradas_periodo,
        "descartadas_local": cont["local"],
        "porta1_nao_gravadas": len(cortadas_porta1),
        "aprovadas": cont["aprovadas"],
        "novas_no_ciclo": cont["novas"],
        "novas_aprovadas": cont["novas_aprovadas"],
        "aprovadas_dentro_janela_do_ciclo": sum(1 for x in aprovadas if x["dentro_janela_do_ciclo"]),
        "encontradas_tarde": cont["tarde"],
        "encontradas_na_varredura": cont["varredura_novas"],
        "encerradas_detectadas": cont["encerradas"],
        "aprovadas_por_consulta": aprov_consulta,
        "aprovadas_por_termo": aprov_termo,
        "total_no_banco": len(banco_vagas),
        "ciclos_do_dia": ciclos_do_dia,
    }
    rastreio["porta1_nao_gravadas"] = resumo_porta1(cortadas_porta1)
    rastreio["publicadas_fim_de_semana"] = cont["fim_de_semana"]
    rastreio["sem_termo_no_titulo"] = cont["sem_termo_no_titulo"]
    registro_execucao = {
        "ciclo_utc": ciclo.isoformat(),
        "busca_inicio_utc": inicio_busca.isoformat(),
        **relatorio,
        "terminado_em_brt": brt(agora(timezone.utc), True),
        "novas_aprovadas_chaves": [x["chave_unica"] for x in novas if x["passou_filtro"]],
        "rastreio": rastreio,
    }
    banco.upsert("gupy_execucoes", [execucao_para_linha(registro_execucao)], conflito="ciclo")

    # --- Arquivos de saida do ciclo (guardados pelo GitHub como anexo da execucao) ---
    status_cand = {x["chave_unica"]: x["status"] for x in banco.selecionar("garimpo_candidaturas", "chave_unica,status")}
    gravar_saida(ciclo, executado_em, janela_ciclo_inicio, inicio_busca, varredura,
                 saida_vagas, todas, relatorio, rastreio, status_cand)

    # --- Relatorio no log do GitHub ---
    print("\n" + "=" * 60)
    print("RELATORIO DO CICLO")
    print("=" * 60)
    print(json.dumps(relatorio, ensure_ascii=False, indent=2))
    print("\n" + "=" * 60)
    print(f"VAGAS NOVAS APROVADAS NESTE CICLO ({cont['novas_aprovadas']})")
    print("=" * 60)
    for x in novas:
        if x["passou_filtro"]:
            print(f"{x['publicado_em_brt']} | {x['titulo'][:45]} | {x['empresa'][:20]} | "
                  f"{x['cidade'] or '-'} | {x['modalidade']} | {x['senioridade_titulo']} | {x['link']}")
    print(f"\nGravado no Supabase em {time.time() - inicio_relogio:.0f}s.")

    if sucesso:
        resolver("gupy_falhou", "Gupy: a coleta voltou a funcionar.")
    return 0 if sucesso else 1


def gravar_saida(ciclo, executado_em, janela_ciclo_inicio, inicio_busca, varredura,
                 saida_vagas, todas, relatorio, rastreio, status_cand):
    """Grava 4 arquivos por ciclo em saida/: todas, aprovadas, novas e relatorio."""
    os.makedirs(PASTA_SAIDA, exist_ok=True)
    extras = {
        "ciclo_brt": brt(ciclo),
        "executado_em_brt": brt(executado_em, True),
        "janela_ciclo_inicio_brt": brt(janela_ciclo_inicio),
        "janela_ciclo_fim_brt": brt(ciclo),
        "busca_inicio_brt": brt(inicio_busca),
        "varredura": varredura,
    }
    linhas_ciclo = {x["chave_unica"]: x for x in saida_vagas}
    todas_saida = []
    for jid, t in todas.items():
        v = t["bruta"]
        chave = f"gupy:{jid}"
        publicado = para_utc(v["publishedDate"]) if v.get("publishedDate") else None
        if chave in linhas_ciclo:
            linha = {**linhas_ciclo[chave], **extras, "situacao": "no_periodo"}
            linha["termos_busca"] = list(t["termos"])
            linha["consulta_local"] = list(t["locais"])
        else:
            salario = v.get("salary") or {}
            linha = {
                "chave_unica": chave, "plataforma": "gupy", "id_externo": jid,
                "titulo": v.get("name") or "", "empresa": v.get("careerPageName") or "",
                "empresa_id": v.get("companyId"), "descricao": v.get("description") or "",
                "cidade": v.get("city") or "", "estado": v.get("state") or "", "pais": v.get("country") or "",
                "modalidade": v.get("workplaceType") or "", "tipo_contrato": v.get("type") or "",
                "salario_status": salario.get("status"), "salario_label": salario.get("label"),
                "salario_min": salario.get("min"), "salario_max": salario.get("max"),
                "publicado_em_utc": v.get("publishedDate"), "publicado_em_brt": brt(publicado),
                "prazo_inscricao": v.get("applicationDeadline"), "link": v.get("jobUrl") or "",
                "senioridade_titulo": classificar_senioridade(v.get("name") or ""),
                "termos_busca": list(t["termos"]), "consulta_local": list(t["locais"]),
                "passou_filtro": False, "nova_no_ciclo": False,
                "situacao": "posterior_ao_ciclo" if (publicado and publicado >= ciclo) else "fora_do_periodo",
                **extras,
            }
        linha["status"] = status_cand.get(chave)
        todas_saida.append(linha)
    todas_saida.sort(key=lambda x: x.get("publicado_em_utc") or "", reverse=True)

    rotulo = ciclo.astimezone(BRT).strftime("%Y%m%d_%H%M")
    arquivos = {
        "todas": todas_saida,
        "aprovadas": [x for x in todas_saida if x["passou_filtro"]],
        "novas": [x for x in todas_saida if x["nova_no_ciclo"]],
        "relatorio": {**relatorio, "rastreio": rastreio},
    }
    for nome, conteudo in arquivos.items():
        with open(os.path.join(PASTA_SAIDA, f"gupy_{rotulo}_{nome}.json"), "w", encoding="utf-8") as f:
            json.dump(conteudo, f, ensure_ascii=False, indent=2)

    # Informa ao GitHub o nome do anexo (ex.: saida_20261124_1100)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"rotulo={rotulo}\n")
    print(f"Arquivos de saida: {PASTA_SAIDA}/gupy_{rotulo}_*.json", flush=True)


def dados_robo_campos():
    return ("chave_unica", "plataforma", "id_externo", "titulo", "empresa", "empresa_id", "descricao",
            "cidade", "estado", "pais", "modalidade", "tipo_contrato", "salario_status", "salario_label",
            "salario_min", "salario_max", "publicado_em_utc", "janela_publicacao_brt", "prazo_inscricao",
            "link", "senioridade_titulo", "passou_filtro", "motivo_descarte")


if __name__ == "__main__":
    sys.exit(main())
