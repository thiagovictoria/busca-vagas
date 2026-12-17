"""
Vagas repetidas entre plataformas (a mesma vaga vinda da Gupy, do Indeed, do Lever...).

Camada 1 (automatica, so com muita certeza): titulo igual (sem o que esta entre parenteses) e empresa
  parecida ("Megalabs" = "MEGALABS FARMACEUTICA S.A.", "RBS SC" = "Grupo RBS"), em plataformas diferentes,
  ate 45 dias de diferenca. A copia fica ligada a original (garimpo_candidaturas.repetida_de) e some do
  painel, das contas e do Telegram. A original e a que esta mais adiantada no processo (ou a mais antiga).
Camada 2 (aviso): quando um lado e intermediario que esconde a empresa (Jobgether, Jobbol, Confidencial),
  o titulo-base e igual e a cidade bate: so sugere (possivel_repetida_de). Voce confirma ("É a mesma")
  ou dispensa ("Não é") no painel ou no Telegram.
Camada 3 (manual): botao "É repetida" no painel (nao passa por aqui).

Uso:
  python robo/repetidas.py --tudo --previa   # mostra o que faria em todo o banco, sem gravar
  python robo/repetidas.py --tudo            # aplica em todo o banco
  (match.py chama marcar() antes de avaliar, com a janela de 45 dias)
"""

import re
import sys
from datetime import datetime, timedelta, timezone

from banco import Supabase, filtro_em
from coletar_vagas import normalizar

JANELA_DIAS = 45
DISPENSADA = "-"   # possivel_repetida_de = "-": voce disse "Não é" (nao sugere de novo)
# ordem do processo (igual ao painel): a original e a mais adiantada
ETAPA = {"nova": 0, "descartada": 0, "eliminada": 0, "aprovada": 1, "inscrita": 2, "reprovado": 2, "sem_retorno": 2,
         "em_analise": 3, "case": 4, "entrevista": 4, "proposta": 5, "contratado": 6}
INTERMEDIARIO = re.compile(r"jobgether|jobbol|confidencial|empresa parceira", re.I)
GENERICAS = {"grupo", "ltda", "sa", "s", "a", "brasil", "brazil", "do", "de", "da", "e", "me", "eireli", "group",
             "inc", "ltd", "llc", "the", "consultoria", "servicos", "comercio", "industria", "holding"}
VAZIAS = {"de", "da", "do", "e", "em", "a", "o", "para", "na", "no"}


def palavras(texto, tirar=VAZIAS):
    return {p for p in re.sub(r"[^a-z0-9&]+", " ", normalizar(texto or "")).split() if p and p not in tirar}


def titulo_cheio(t):
    """Titulo sem o que esta entre parenteses/colchetes (cidade, codigo, empresa do intermediario)."""
    return palavras(re.sub(r"[\(\[].*?[\)\]]", " ", t or ""))


def titulo_base(t):
    """So o comeco do titulo, antes de ' - ', ' – ', ' | ' ou parenteses (ex.: 'Analista Financeiro Pleno')."""
    return palavras(re.split(r"\s[-–|]\s|\s\(|\s\[", t or "")[0])


def parecidos(a, b, minimo):
    if not a or not b:
        return False
    return len(a & b) / len(a | b) >= minimo


def mesma_empresa(a, b):
    ea, eb = palavras(a, GENERICAS), palavras(b, GENERICAS)
    if not ea or not eb:
        return False
    return ea <= eb or eb <= ea or len(ea & eb) / len(ea | eb) >= 0.5


def empresa_no_titulo(v):
    """Jobbol poe a empresa de verdade entre parenteses no titulo: 'ANALISTA ... - Batel (Plus Santé)'."""
    m = re.findall(r"\(([^()]+)\)", v.get("titulo") or "")
    return m[-1] if m else ""


def cidade_bate(a, b):
    ca, cb = normalizar(a.get("cidade") or ""), normalizar(b.get("cidade") or "")
    return not ca or not cb or ca == cb


def etapa(v):
    return ETAPA.get(v.get("status") or "nova", 0)


def quando(v):
    return datetime.fromisoformat((v.get("primeiro_visto_em") or "2000-01-01T00:00:00+00:00").replace("Z", "+00:00"))


def comparar(a, b):
    """-> 'auto', 'aviso' ou None."""
    if a["plataforma"] == b["plataforma"]:
        return None
    if abs(quando(a) - quando(b)) > timedelta(days=JANELA_DIAS):
        return None
    inter_a, inter_b = bool(INTERMEDIARIO.search(a.get("empresa") or "")), bool(INTERMEDIARIO.search(b.get("empresa") or ""))
    if not inter_a and not inter_b:
        if parecidos(titulo_cheio(a["titulo"]), titulo_cheio(b["titulo"]), 0.85) and mesma_empresa(a.get("empresa"), b.get("empresa")):
            return "auto"
        return None
    if inter_a and inter_b:
        return None
    inter, outra = (a, b) if inter_a else (b, a)
    # Jobbol: se a empresa de verdade esta no titulo e nao e a mesma, nao e repetida
    real = empresa_no_titulo(inter) if re.search(r"jobbol", inter.get("empresa") or "", re.I) else ""
    if real and not mesma_empresa(real, outra.get("empresa")):
        return None
    if parecidos(titulo_base(a["titulo"]), titulo_base(b["titulo"]), 0.9) and cidade_bate(a, b):
        return "aviso"
    return None


def carregar(banco, desde=None):
    filtros = {"primeiro_visto_em": f"gte.{desde}"} if desde else None
    vagas = banco.selecionar("garimpo_vagas", "chave_unica,plataforma,titulo,empresa,cidade,primeiro_visto_em,"
                             "nota_match,motivo_match,match_criterios,match_pontos_fortes,match_lacunas,"
                             "match_recomendacao,match_eliminatorio,match_avaliado_em,match_perfil_versao,match_modelo",
                             filtros=filtros)
    cand = {}
    chaves = [v["chave_unica"] for v in vagas]
    for i in range(0, len(chaves), 100):
        for c in banco.selecionar("garimpo_candidaturas", "chave_unica,status,repetida_de,possivel_repetida_de,repetida_origem",
                                  filtros={"chave_unica": filtro_em(chaves[i:i + 100])}):
            cand[c["chave_unica"]] = c
    for v in vagas:
        v.update({k: cand.get(v["chave_unica"], {}).get(k) for k in ("status", "repetida_de", "possivel_repetida_de", "repetida_origem")})
    return vagas


def marcar(banco=None, tudo=False, previa=False):
    """Liga as repetidas (camada 1) e sugere as possiveis (camada 2). Devolve (ligadas, avisos)."""
    banco = banco or Supabase()
    desde = None if tudo else (datetime.now(timezone.utc) - timedelta(days=JANELA_DIAS * 2)).isoformat()
    vagas = sorted(carregar(banco, desde), key=quando)
    por_chave = {v["chave_unica"]: v for v in vagas}
    raiz = lambda v: por_chave.get(v.get("repetida_de")) or v
    ligadas, avisos = [], []
    sugestao = {}   # chave da vaga do intermediario -> (pontos, vaga original sugerida)
    eh_inter = lambda v: bool(INTERMEDIARIO.search(v.get("empresa") or ""))
    for i, b in enumerate(vagas):
        if b.get("repetida_de"):
            continue
        for a in vagas[:i]:
            if a.get("repetida_de") or a is b:
                continue
            if "desfeita" in (a.get("repetida_origem"), b.get("repetida_origem")):
                continue   # voce separou essa vaga no painel: o robo nao junta de novo
            tipo = comparar(a, b)
            if tipo == "auto":
                # a original e a mais adiantada; empate: a mais antiga (a)
                orig, copia = (b, a) if etapa(b) > etapa(a) else (a, b)
                copia["repetida_de"] = orig["chave_unica"]
                for outra in vagas:   # quem apontava para a copia passa a apontar para a original
                    if outra.get("repetida_de") == copia["chave_unica"]:
                        outra["repetida_de"] = orig["chave_unica"]
                ligadas.append((copia, orig))
                if copia is b:
                    break
            elif tipo == "aviso":
                # o aviso fica so na vaga do intermediario (Jobgether/Jobbol/Confidencial), apontando para a
                # vaga com a empresa de verdade; se houver varias, a de titulo mais parecido (depois, a mais adiantada)
                inter, real = (a, b) if eh_inter(a) else (b, a)
                if inter.get("possivel_repetida_de"):
                    continue
                t_i, t_r = titulo_cheio(inter["titulo"]), titulo_cheio(real["titulo"])
                pontos = (len(t_i & t_r) / (len(t_i | t_r) or 1), etapa(real))
                atual = sugestao.get(inter["chave_unica"])
                if atual is None or pontos > atual[0]:
                    sugestao[inter["chave_unica"]] = (pontos, real)
    for chave, (_, real) in sugestao.items():
        v = por_chave[chave]
        if not v.get("repetida_de") and not real.get("repetida_de"):
            v["possivel_repetida_de"] = real["chave_unica"]
            avisos.append((v, real))

    for copia, orig in ligadas:
        print(f"[repetida] {copia['plataforma']}: {copia['titulo']} ({copia.get('empresa')}) -> "
              f"{orig['plataforma']}: {orig['titulo']} ({orig.get('empresa')}) [{orig.get('status')}]")
    for v, a in avisos:
        print(f"[possivel] {v['plataforma']}: {v['titulo']} ({v.get('empresa')}) ~ "
              f"{a['plataforma']}: {a['titulo']} ({a.get('empresa')}) [{a.get('status')}]")
    print(f"Repetidas: {len(ligadas)} ligadas, {len(avisos)} possiveis.")
    if previa:
        return ligadas, avisos

    campos_match = ("nota_match", "motivo_match", "match_criterios", "match_pontos_fortes", "match_lacunas",
                    "match_recomendacao", "match_eliminatorio", "match_avaliado_em", "match_perfil_versao", "match_modelo")
    for copia, _ in ligadas:
        orig = raiz(copia)
        banco.atualizar("garimpo_candidaturas", {"chave_unica": f"eq.{copia['chave_unica']}"},
                        {"repetida_de": orig["chave_unica"], "repetida_origem": "auto", "possivel_repetida_de": None})
        # quem apontava para a copia (de rodadas anteriores) passa a apontar para a original
        banco.atualizar("garimpo_candidaturas", {"repetida_de": f"eq.{copia['chave_unica']}"},
                        {"repetida_de": orig["chave_unica"]})
        # a copia ainda sem nota herda a avaliacao da original (nao gasta IA)
        if not copia.get("match_avaliado_em") and orig.get("match_avaliado_em"):
            banco.atualizar("garimpo_vagas", {"chave_unica": f"eq.{copia['chave_unica']}"},
                            {k: orig.get(k) for k in campos_match})
    for v, a in avisos:
        banco.atualizar("garimpo_candidaturas", {"chave_unica": f"eq.{v['chave_unica']}"},
                        {"possivel_repetida_de": a["chave_unica"]})
    return ligadas, avisos


if __name__ == "__main__":
    marcar(tudo="--tudo" in sys.argv, previa="--previa" in sys.argv)
