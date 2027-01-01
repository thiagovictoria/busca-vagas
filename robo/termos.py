"""
LISTA UNICA de termos do garimpo (vale para TODAS as plataformas).

Cada termo diz para que serve:
  busca  = e digitado na busca das plataformas que tem busca (Gupy, Solides, Indeed; LinkedIn quando ativo)
  titulo = e procurado no TITULO da vaga, em todas as plataformas (peneira)

Como funciona em cada plataforma:
  - Gupy, Solides e Indeed: buscam os termos marcados "busca" e depois so ficam as vagas cujo titulo
    tem algum termo marcado "titulo".
  - Greenhouse, Ashby, Lever e Firjan (sem busca, baixam o painel inteiro): ficam as vagas cujo titulo
    tem algum termo marcado "titulo".
A conferencia no titulo ignora acento e maiuscula e acha o termo em qualquer parte do titulo
(ex.: "economi" pega economia, economista, economico). Espacos no termo contam (" bi " = a palavra BI).

Para incluir/tirar um termo: mexa so aqui.
"""

import re
import unicodedata

#  (termo, busca, titulo)
TERMOS_TODOS = [
    # dados / BI
    ("dados", True, True),
    ("BI", True, False),                     # na busca; no titulo vale " bi " (palavra inteira), abaixo
    (" bi ", False, True),
    ("business intelligence", True, True),
    ("analytics", True, True),
    ("analista de dados", False, True),
    ("data analyst", False, True),
    ("data ", False, True),                  # "Data Analyst", "Data Specialist"... (palavra data)
    ("bi analyst", False, True),
    ("power bi", False, True),
    # financeiro / planejamento
    ("financeiro", True, True),
    ("planejamento", True, True),
    ("FP&A", True, True),
    ("pricing", True, True),
    ("financial analyst", False, True),
    ("financial planning", False, True),
    ("planning", False, True),
    # economia / inteligencia
    ("economista", True, True),
    ("econômico", True, True),
    ("economia", True, True),
    ("economi", False, True),                # economia, economista, economico (titulo)
    ("economist", False, True),
    ("economic", False, True),
    ("inteligência", True, True),
    ("intelligence", False, True),
    # comercial
    ("analista comercial", True, True),
    # estudo (machine learning e IA): so passam na peneira para cair na aba de estudo (ver ESTUDO_TEMAS)
    ("machine learning", True, True),
    ("aprendizado de maquina", False, True),
    ("ml engineer", False, True),
    ("mlops", False, True),
    ("ai engineer", False, True),
    ("engenheiro de ia", False, True),
    ("engenheira de ia", False, True),
    ("inteligencia artificial", False, True),
    ("ia generativa", False, True),
    ("generative ai", False, True),
    ("genai", False, True),
    (" llm ", False, True),
    ("prompt engineer", False, True),
]


def normalizar(texto):
    if not texto:
        return ""
    sem_acento = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in sem_acento if not unicodedata.combining(c)).lower()


TERMOS_BUSCA = [t for t, busca, _ in TERMOS_TODOS if busca]
TERMOS_TITULO = sorted({normalizar(t) for t, _, titulo in TERMOS_TODOS if titulo})


def termos_do_titulo(titulo):
    """Termos (marcados "titulo") encontrados no titulo da vaga; vazio = a vaga nao passa na peneira."""
    # pontuacao vira espaco ("BI/Analytics", "(BI)", "Dados-Sr"), para os termos com espaco funcionarem
    t = " " + re.sub(r"[^a-z0-9&]+", " ", normalizar(titulo)).strip() + " "
    return {x.strip() for x in TERMOS_TITULO if x in t}
