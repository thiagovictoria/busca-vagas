"""
Match com IA: da uma nota de 0 a 100 para cada vaga. O candidato E as regras (cargos-alvo, locais, salario, pesos, vagas que nao interessam...) vem do cerebro (Supabase, schema cerebro). Se o cerebro cair, usa a ultima copia boa; se nem ela existir, para e avisa no Telegram.

Quais vagas: todas as que AINDA NAO foram avaliadas (match_avaliado_em vazio), abertas ou ja
encerradas. Cada vaga e avaliada UMA unica vez: mudar o perfil ou os criterios vale so para as
vagas novas. A coluna match_perfil_versao mostra qual versao foi usada em cada avaliacao
(ex.: c1-p1-5d870795ed = criterios 1, perfil 1, codigo do conteudo do perfil).

- Vaga fora dos locais aceitos (passou_filtro = false): preenchida sem IA, nota 0, "eliminado".
- Demais: a IA da uma nota por criterio; o codigo soma (0-100). Requisito eliminatorio
  (ou salario maximo informado abaixo do minimo do perfil) limita a nota a 40 e a
  recomendacao vira "eliminado".

Grava na tabela vagas: nota_match, motivo_match, match_avaliado_em, match_criterios,
match_pontos_fortes, match_lacunas, match_recomendacao, match_eliminatorio,
match_perfil_versao, match_modelo.

A IA e chamada pelo formato padrao "OpenAI-compatible" (Gemini, Claude, OpenAI e outros
aceitam). Variaveis:
  IA_API_KEY   chave da API (no GitHub: secret GEMINI_API_KEY)
  IA_BASE_URL  padrao: https://generativelanguage.googleapis.com/v1beta/openai
  IA_MODELO    opcional; se vazio, escolhe automaticamente o modelo "flash" mais recente
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

import requests

from alertas import alertar, resolver
from coletar_vagas import NOMES_CIDADES
from avisar import avisar_novas
from banco import Supabase, filtro_em
import criterios as cerebro_regras

PASTA_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARQUIVO_PERFIL = os.path.join(PASTA_RAIZ, "perfil", "perfil.md")
BASE_URL_PADRAO = "https://generativelanguage.googleapis.com/v1beta/openai"
VERSAO_CRITERIOS = "2"  # aumente ao alterar os criterios/regras abaixo (vale so para vagas novas)

# Os PESOS de cada criterio vem do cerebro (match.pesos); aqui so o que cada um mede.
DESCRICOES = {
    "tecnico": "Ferramentas e competencias tecnicas exigidas x as do candidato",
    "area": "Area e atividades do dia a dia x experiencia e interesses do candidato",
    "senioridade": "Nivel de senioridade e responsabilidades x trajetoria do candidato",
    "requisitos": "Formacao, certificacoes, idiomas e requisitos obrigatorios",
    "local": "Local, modelo de trabalho (presencial/hibrido/remoto) e tipo de contrato",
}
RECOMENDACOES_IA = ("candidatar", "avaliar", "pular")
TIPOS_CONTRATO = {"vacancy_type_effective": "CLT", "vacancy_legal_entity": "PJ"}

INSTRUCOES = """Voce e um recrutador experiente no Brasil. Avalie o quanto a VAGA combina com o
CANDIDATO descrito no PERFIL. Seja criterioso e realista: nota alta so quando ha aderencia
real nas atividades e competencias, nao apenas no titulo.

Criterios (de a pontuacao de cada um entre 0 e o maximo indicado):
{criterios}

Regras:
- Analise as ATIVIDADES descritas na vaga, nao so o titulo.
- Siga a secao "Vagas que NAO interessam" do perfil: se a vaga for desse tipo, de notas
  baixas em "area" e "tecnico" e recomende "pular".
- Idiomas: siga exatamente a regra de ingles descrita no perfil.
- "eliminatorio": preencha (texto curto) SOMENTE se a vaga tiver um requisito obrigatorio
  que o candidato claramente nao atende (ex.: registro profissional obrigatorio que ele nao
  tem, formacao especifica obrigatoria diferente, salario maximo informado abaixo do minimo
  do perfil). Ingles fluente NAO e eliminatorio. Caso contrario, null.
- "financeiro_operacional": true SOMENTE se o dia a dia da vaga for predominantemente rotina
  financeira operacional/transacional (contas a pagar, contas a receber, cobranca, faturamento,
  conciliacao, tesouraria, lancamentos/fechamento contabil, fiscal). Se a vaga tiver parte
  relevante de analise, BI, indicadores, planejamento ou FP&A (mesmo citando essas rotinas), false.
- "recomendacao": "candidatar" (boa aderencia), "avaliar" (aderencia parcial) ou "pular".
- "pontos_fortes" e "lacunas": ate 4 itens curtos cada, em portugues.
- "motivo": 1 ou 2 frases em portugues resumindo a avaliacao.

Responda APENAS com um JSON valido, sem texto fora dele, neste formato:
{{"criterios": {{{chaves}}}, "eliminatorio": null, "financeiro_operacional": false, "pontos_fortes": [], "lacunas": [],
  "recomendacao": "avaliar", "motivo": ""}}

PERFIL DO CANDIDATO:
{perfil}
"""


# ==========================================
# CLIENTE DA IA (formato OpenAI-compatible)
# ==========================================
class ClienteIA:
    def __init__(self):
        self.chave = os.environ.get("IA_API_KEY") or os.environ.get("GEMINI_API_KEY")
        if not self.chave:
            raise SystemExit("Falta a variavel IA_API_KEY (ou GEMINI_API_KEY).")
        self.base = (os.environ.get("IA_BASE_URL") or BASE_URL_PADRAO).rstrip("/")
        self.sessao = requests.Session()
        self.sessao.headers.update({"Authorization": f"Bearer {self.chave}",
                                    "Content-Type": "application/json"})
        self.modelo = os.environ.get("IA_MODELO") or self._escolher_modelo()

    def _escolher_modelo(self):
        """Escolhe o modelo 'flash' estavel mais recente disponivel na conta."""
        resp = self.sessao.get(f"{self.base}/models", timeout=30)
        if resp.status_code != 200:
            raise RuntimeError(f"Nao consegui listar os modelos: HTTP {resp.status_code} {resp.text[:300]}")
        ids = [m.get("id", "").replace("models/", "") for m in resp.json().get("data", [])]
        candidatos = [i for i in ids if "flash" in i and not re.search(
            r"lite|image|audio|tts|live|embedding|exp|thinking|preview", i)]
        if not candidatos:
            candidatos = [i for i in ids if "flash" in i and not re.search(r"image|audio|tts|live|embedding", i)]
        if not candidatos:
            raise RuntimeError(f"Nenhum modelo 'flash' encontrado. Disponiveis: {ids[:30]}")

        def versao(i):
            nums = re.findall(r"\d+(?:\.\d+)?", i)
            return float(nums[0]) if nums else 0.0
        candidatos.sort(key=lambda i: (versao(i), "latest" not in i, -len(i)), reverse=True)
        return candidatos[0]

    def avaliar(self, mensagens):
        corpo = {"model": self.modelo, "messages": mensagens, "temperature": 0,
                 "response_format": {"type": "json_object"}}
        ultimo_erro = None
        for tentativa in range(3):
            try:
                resp = self.sessao.post(f"{self.base}/chat/completions", json=corpo, timeout=120)
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
                if resp.status_code != 200:
                    raise PermissionError(f"HTTP {resp.status_code}: {resp.text[:300]}")
                texto = resp.json()["choices"][0]["message"]["content"]
                return extrair_json(texto)
            except PermissionError:
                raise
            except Exception as e:  # erro temporario ou JSON mal formado: tenta de novo
                ultimo_erro = e
                time.sleep(10 * (tentativa + 1))
        raise RuntimeError(f"Falhou apos 3 tentativas: {ultimo_erro}")


def extrair_json(texto):
    texto = texto.strip()
    if texto.startswith("```"):
        texto = re.sub(r"^```(?:json)?|```$", "", texto, flags=re.M).strip()
    inicio, fim = texto.find("{"), texto.rfind("}")
    return json.loads(texto[inicio:fim + 1])


# ==========================================
# MONTAGEM E CALCULO
# ==========================================
def ler_perfil():
    """Retorna (texto do perfil sem a linha de versao, numero da versao)."""
    with open(ARQUIVO_PERFIL, encoding="utf-8") as f:
        bruto = f.read()
    achou = re.search(r"Versao do perfil:\s*(\d+)", bruto)
    numero = achou.group(1) if achou else "0"
    texto = re.sub(r"\nVersao do perfil:.*\n(?:<!--.*?-->\n)?", "", bruto, count=1)
    return texto, numero


def versao_perfil(texto, numero, origem="md"):
    codigo = hashlib.sha256(texto.encode("utf-8")).hexdigest()[:10]
    marca = "cb" if origem == "cerebro" else ""
    return f"c{VERSAO_CRITERIOS}-p{numero}-{marca}{codigo}"


# Partes do perfil.md que sao REGRAS do garimpo (ficam no arquivo). O resto (quem voce e: habilidades com nivel,
# experiencia, formacao, premios, projetos) vem do cerebro no Supabase, que o Muse e voce mantem atualizado.
SECOES_REGRAS = ("Preferências", "Idiomas", "Vagas que NÃO interessam")


def regras_do_perfil_md(texto):
    """So as secoes de regras do perfil.md (mais o titulo)."""
    texto = re.sub(r"<!--.*?-->\n?", "", texto, flags=re.S)
    partes = re.split(r"(?m)^(?=## )", texto)
    manter = [partes[0]] + [p for p in partes[1:]
                            if any(p[3:].split("\n", 1)[0].strip().startswith(x) for x in SECOES_REGRAS)]
    return "".join(manter).strip() + "\n"


def perfil_para_match(banco, regras):
    """-> (texto, numero, origem, fonte). Regras e candidato vem do cerebro (ou da ultima copia boa).
    Para forcar o perfil.md inteiro (so para comparacao): variavel PERFIL_FONTE=md."""
    if os.environ.get("PERFIL_FONTE", "cerebro").lower() == "md":
        md, numero = ler_perfil()
        return md, numero, "md", "md"
    candidato, fonte = cerebro_regras.perfil_do_cerebro(banco)
    return regras.texto() + "\n" + candidato + "\n", "0", "cerebro", fonte


def resultado_sem_ia_local(v, regras):
    motivo = v.get("motivo_descarte") or ""
    if motivo.startswith("cargo"):
        termo = motivo.split(":", 1)[-1].strip()
        return {
            "nota_match": 0,
            "motivo_match": f"Cargo fora do perfil: o titulo tem o termo excluido \"{termo}\".",
            "match_criterios": {k: 0 for k in regras.criterios},
            "match_pontos_fortes": [],
            "match_lacunas": [],
            "match_recomendacao": "eliminado",
            "match_eliminatorio": f"Cargo fora do perfil ({termo})",
        }
    local = ", ".join(x for x in (v.get("cidade"), v.get("estado")) if x) or "local nao informado"
    return {
        "nota_match": 0,
        "motivo_match": f"Vaga fora dos locais aceitos ({NOMES_CIDADES} ou remoto): {local}.",
        "match_criterios": {k: 0 for k in regras.criterios},
        "match_pontos_fortes": [],
        "match_lacunas": [],
        "match_recomendacao": "eliminado",
        "match_eliminatorio": f"Local fora das preferencias ({local})",
    }


def montar_instrucoes(perfil, regras):
    linhas = "\n".join(f"- {k} (0 a {m}): {d}" for k, (m, d) in regras.criterios.items())
    chaves = ", ".join(f'"{k}": 0' for k in regras.criterios)
    return INSTRUCOES.format(criterios=linhas, chaves=chaves, perfil=perfil)


def texto_vaga(v):
    salario = v.get("salario_label") or "nao informado"
    if v.get("salario_min") or v.get("salario_max"):
        salario += f" (min: {v.get('salario_min')}, max: {v.get('salario_max')})"
    local = ", ".join(x for x in (v.get("cidade"), v.get("estado")) if x) or "nao informado"
    return (
        f"TITULO: {v.get('titulo')}\n"
        f"EMPRESA: {v.get('empresa')}\n"
        f"LOCAL: {local}\n"
        f"MODELO DE TRABALHO: {v.get('modalidade') or 'nao informado'}\n"
        f"CONTRATO: {TIPOS_CONTRATO.get(v.get('tipo_contrato'), v.get('tipo_contrato') or 'nao informado')}\n"
        f"SALARIO: {salario}\n"
        f"SENIORIDADE NO TITULO: {v.get('senioridade_titulo') or 'nao informado'}\n\n"
        f"DESCRICAO:\n{(v.get('descricao') or '')[:12000]}"
    )


MOTIVO_FIN_OP = "Rotina financeira operacional (contas a pagar/receber, cobrança, conciliação, tesouraria)"


def calcular(resposta, vaga, regras):
    """Valida a resposta da IA e calcula a nota final."""
    brutos = resposta.get("criterios") or {}
    criterios = {}
    for k, (maximo, _) in regras.criterios.items():
        try:
            criterios[k] = max(0, min(maximo, int(round(float(brutos.get(k, 0))))))
        except (TypeError, ValueError):
            criterios[k] = 0
    nota = sum(criterios.values())

    eliminatorio = resposta.get("eliminatorio") or None
    if isinstance(eliminatorio, str) and eliminatorio.strip().lower() in ("", "null", "none", "nenhum"):
        eliminatorio = None
    salario_max = vaga.get("salario_max")
    if salario_max and float(salario_max) < regras.salario_minimo:
        eliminatorio = (eliminatorio + "; " if eliminatorio else "") + \
            f"salario maximo informado (R$ {int(float(salario_max)):,}) abaixo do minimo de R$ {int(regras.salario_minimo):,}".replace(",", ".")
    if eliminatorio:
        nota = min(nota, regras.teto_eliminatorio)

    # Rotina financeira operacional (contas a pagar/receber, cobranca...): o perfil nao quer.
    # So elimina com a IA marcando E nota baixa em "area" (vagas mistas, com BI de verdade, seguem).
    fin_op = resposta.get("financeiro_operacional")
    fin_op = fin_op is True or str(fin_op).strip().lower() in ("true", "sim", "1")
    if fin_op and criterios.get("area", 99) <= regras.area_max_fin_op and not eliminatorio:
        eliminatorio = MOTIVO_FIN_OP

    recomendacao = resposta.get("recomendacao")
    if recomendacao not in RECOMENDACOES_IA:
        recomendacao = "candidatar" if nota >= regras.faixa_candidatar else ("avaliar" if nota >= regras.faixa_avaliar else "pular")
    if eliminatorio:
        recomendacao = "eliminado"

    def lista(x):
        return [str(i)[:200] for i in (x or [])][:4] if isinstance(x, list) else []

    return {
        "nota_match": nota,
        "motivo_match": str(resposta.get("motivo") or "")[:600],
        "match_criterios": criterios,
        "match_pontos_fortes": lista(resposta.get("pontos_fortes")),
        "match_lacunas": lista(resposta.get("lacunas")),
        "match_recomendacao": recomendacao,
        "match_eliminatorio": eliminatorio[:300] if eliminatorio else None,
    }


# ==========================================
# PROGRAMA PRINCIPAL
# ==========================================
COLUNAS = ("chave_unica,plataforma,titulo,empresa,descricao,cidade,estado,modalidade,tipo_contrato,"
           "salario_label,salario_min,salario_max,senioridade_titulo,passou_filtro,link,encerrada_na_plataforma,"
           "publicado_em,primeiro_visto_em")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limite", type=int, default=None, help="padrao: o limite do cerebro (match.limites)")
    parser.add_argument("--plataforma", default="gupy", help="avalia so as vagas desta plataforma (gupy, solides, greenhouse, ashby, lever, indeed, firjan)")
    opcoes = parser.parse_args()

    banco = Supabase()
    try:
        c, fonte_regras = cerebro_regras.carregar(banco)
        regras = cerebro_regras.Regras(c, DESCRICOES)
        perfil, numero, origem_perfil, fonte_perfil = perfil_para_match(banco, regras)
    except cerebro_regras.CriteriosIndisponiveis as e:
        print(f"PARADO: nao consegui ler as regras nem a ultima copia guardada: {e}", flush=True)
        alertar("cerebro_fora", "🛑 Garimpo parado na fase 2: nao consegui ler as regras no cerebro nem a ultima copia "
                                f"guardada. Nenhuma vaga e avaliada ate isso voltar.\n{str(e)[:250]}", horas=3)
        return 1
    if "copia" in (fonte_regras, fonte_perfil):
        alertar("cerebro_copia", "⚠️ Garimpo: o cerebro nao respondeu; a fase 2 usou a ultima copia boa das regras.", horas=24)
    else:
        resolver("cerebro_fora", "Garimpo: o cerebro voltou a responder.")
        resolver("cerebro_copia", "Garimpo: o cerebro voltou a responder.")
    if opcoes.limite is None:
        opcoes.limite = regras.max_vagas
    max_minutos_ia = float(os.environ.get("MATCH_MAX_MINUTOS") or regras.max_minutos_ia)
    versao = versao_perfil(perfil, numero, origem_perfil)

    # Antes de gastar IA: junta as repetidas entre plataformas (a copia herda a nota da original)
    try:
        from repetidas import marcar
        marcar(banco)
    except Exception as e:
        print(f"Conferencia de repetidas falhou (segue sem ela): {e}", flush=True)

    # So vagas nunca avaliadas (cada vaga e avaliada uma unica vez)
    vagas = banco.selecionar("garimpo_vagas", COLUNAS, filtros={"match_avaliado_em": "is.null",
                                                         "plataforma": f"eq.{opcoes.plataforma}"},
                             ordem="publicado_em.desc")
    total_pendentes = len(vagas)
    # Reprovadas nos filtros (local/cargo) nao gastam IA: entram TODAS primeiro, sem limite, para nunca
    # ficarem em "Para avaliar". Depois, as aprovadas, ate o limite de quantidade e de tempo.
    reprovadas = [v for v in vagas if not v.get("passou_filtro")]
    aprovadas_ia = [v for v in vagas if v.get("passou_filtro")]
    vagas = reprovadas + aprovadas_ia[:opcoes.limite]

    print(f"=== MATCH COM IA ({opcoes.plataforma}) === perfil {versao} | pendentes: {total_pendentes} | nesta execucao: "
          f"{len(vagas)} ({len(reprovadas)} reprovadas nos filtros, sem IA)")
    if not vagas:
        print("Nenhuma vaga para avaliar.")
        return 0

    ia = None
    if any(v.get("passou_filtro") for v in vagas):
        ia = ClienteIA()
        print(f"Modelo: {ia.modelo}\n")
    sistema = montar_instrucoes(perfil, regras)

    ok, falhas = 0, 0
    avaliadas = []
    inicio_ia = time.monotonic()
    for i, v in enumerate(vagas, start=1):
        if v.get("passou_filtro") and (time.monotonic() - inicio_ia) / 60 > max_minutos_ia:
            print(f"Limite de {max_minutos_ia:g} min da IA atingido: {len(vagas) - i + 1} vaga(s) ficam para a proxima execucao.")
            break
        try:
            if not v.get("passou_filtro"):
                resultado, modelo = resultado_sem_ia_local(v, regras), "regra-local"
            else:
                resposta = ia.avaliar([{"role": "system", "content": sistema},
                                       {"role": "user", "content": texto_vaga(v)}])
                resultado, modelo = calcular(resposta, v, regras), ia.modelo
            resultado.update({
                "match_avaliado_em": datetime.now(timezone.utc).isoformat(),
                "match_perfil_versao": versao,
                "match_modelo": modelo,
            })
            banco.atualizar("garimpo_vagas", {"chave_unica": filtro_em([v["chave_unica"]])}, resultado)
            ok += 1
            avaliadas.append({**v, **resultado})
            el = f" | ELIMINATORIO: {resultado['match_eliminatorio']}" if resultado["match_eliminatorio"] else ""
            print(f"[{i}/{len(vagas)}] {resultado['nota_match']:>3} {resultado['match_recomendacao']:<10} "
                  f"{(v.get('titulo') or '')[:50]} | {(v.get('empresa') or '')[:25]}{el}", flush=True)
        except PermissionError as e:
            print(f"ERRO de acesso a IA (chave ou permissao): {e}")
            alertar("ia_chave", f"⚠️ IA (Gemini): acesso negado - chave invalida, sem permissao ou sem cota.\n{str(e)[:200]}")
            avisar_novas(avaliadas)
            return 1
        except Exception as e:
            falhas += 1
            print(f"[{i}/{len(vagas)}] FALHA em {v['chave_unica']}: {e}", flush=True)
        if v.get("passou_filtro"):
            time.sleep(1)

    print(f"\nAvaliadas: {ok} | falhas: {falhas} | restantes para proximas execucoes: {total_pendentes - ok}")
    avisar_novas(avaliadas)
    if falhas >= 3 and falhas >= (ok + falhas) * 0.3:
        alertar("ia_falhas", f"⚠️ IA (Gemini): {falhas} de {ok + falhas} vagas nao receberam nota nesta execucao. "
                             "Elas ficam para a proxima, mas a IA pode estar fora do ar ou sem cota.")
    elif total_pendentes - ok > 3 * opcoes.limite:
        alertar("ia_atraso", f"⚠️ IA (Gemini): {total_pendentes - ok} vagas ainda sem nota (fila acumulando).", horas=12)
    elif ok and not falhas:
        resolver("ia_chave", "IA (Gemini): voltou a avaliar as vagas.")
        resolver("ia_falhas", "IA (Gemini): voltou a avaliar as vagas.")
    return 1 if (falhas and not ok) else 0


if __name__ == "__main__":
    sys.exit(main())
