"""
Match com IA: da uma nota de 0 a 100 para cada vaga. O candidato vem do cerebro (Supabase, schema cerebro); as regras (preferencias, ingles, vagas que nao interessam) vem de perfil/perfil.md.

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

PASTA_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARQUIVO_PERFIL = os.path.join(PASTA_RAIZ, "perfil", "perfil.md")
BASE_URL_PADRAO = "https://generativelanguage.googleapis.com/v1beta/openai"
SALARIO_MINIMO = 6000
TETO_ELIMINATORIO = 40
MAX_VAGAS_POR_EXECUCAO = 40
# Tempo maximo dando notas numa execucao (a IA leva ~10-40 s por vaga). Passou disso, para, avisa no
# Telegram o que ja tem nota e deixa o resto para a proxima coleta (o workflow tem limite de 20 min).
MAX_MINUTOS_IA = float(os.environ.get("MATCH_MAX_MINUTOS", "10"))
VERSAO_CRITERIOS = "1"  # aumente ao alterar os criterios/regras abaixo (vale so para vagas novas)

CRITERIOS = {
    "tecnico": (35, "Ferramentas e competencias tecnicas exigidas x as do candidato"),
    "area": (25, "Area e atividades do dia a dia x experiencia e interesses do candidato"),
    "senioridade": (15, "Nivel de senioridade e responsabilidades x trajetoria do candidato"),
    "requisitos": (15, "Formacao, certificacoes, idiomas e requisitos obrigatorios"),
    "local": (10, "Local, modelo de trabalho (presencial/hibrido/remoto) e tipo de contrato"),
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


def perfil_do_cerebro(banco):
    """Texto do candidato montado pelo cerebro (funcao cerebro_perfil_match); None se nao der."""
    try:
        resp = banco.sessao.post(f"{banco.base}/rpc/cerebro_perfil_match", json={}, timeout=60)
        if resp.status_code != 200:
            raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
        texto = resp.json()
        if not isinstance(texto, str) or len(texto) < 500:
            raise RuntimeError("texto do cerebro vazio ou curto demais")
        return texto.strip()
    except Exception as e:
        print(f"Cerebro indisponivel para o perfil ({e}); usando o perfil.md inteiro.", flush=True)
        return None


def perfil_para_match(banco):
    """-> (texto, numero, origem). origem 'cerebro' (regras do md + cerebro) ou 'md' (arquivo inteiro).
    Padrao: cerebro (regras do md + cerebro; se falhar, md inteiro). Para forcar o arquivo inteiro: variavel PERFIL_FONTE=md."""
    md, numero = ler_perfil()
    if os.environ.get("PERFIL_FONTE", "cerebro").lower() != "md":
        cb = perfil_do_cerebro(banco)
        if cb:
            return regras_do_perfil_md(md) + "\n" + cb + "\n", numero, "cerebro"
    return md, numero, "md"


def resultado_sem_ia_local(v):
    motivo = v.get("motivo_descarte") or ""
    if motivo.startswith("cargo"):
        termo = motivo.split(":", 1)[-1].strip()
        return {
            "nota_match": 0,
            "motivo_match": f"Cargo fora do perfil: o titulo tem o termo excluido \"{termo}\".",
            "match_criterios": {k: 0 for k in CRITERIOS},
            "match_pontos_fortes": [],
            "match_lacunas": [],
            "match_recomendacao": "eliminado",
            "match_eliminatorio": f"Cargo fora do perfil ({termo})",
        }
    local = ", ".join(x for x in (v.get("cidade"), v.get("estado")) if x) or "local nao informado"
    return {
        "nota_match": 0,
        "motivo_match": f"Vaga fora dos locais aceitos ({NOMES_CIDADES} ou remoto): {local}.",
        "match_criterios": {k: 0 for k in CRITERIOS},
        "match_pontos_fortes": [],
        "match_lacunas": [],
        "match_recomendacao": "eliminado",
        "match_eliminatorio": f"Local fora das preferencias ({local})",
    }


def montar_instrucoes(perfil):
    linhas = "\n".join(f"- {k} (0 a {m}): {d}" for k, (m, d) in CRITERIOS.items())
    chaves = ", ".join(f'"{k}": 0' for k in CRITERIOS)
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


AREA_MAX_FIN_OP = 10   # de 25
MOTIVO_FIN_OP = "Rotina financeira operacional (contas a pagar/receber, cobrança, conciliação, tesouraria)"


def calcular(resposta, vaga):
    """Valida a resposta da IA e calcula a nota final."""
    brutos = resposta.get("criterios") or {}
    criterios = {}
    for k, (maximo, _) in CRITERIOS.items():
        try:
            criterios[k] = max(0, min(maximo, int(round(float(brutos.get(k, 0))))))
        except (TypeError, ValueError):
            criterios[k] = 0
    nota = sum(criterios.values())

    eliminatorio = resposta.get("eliminatorio") or None
    if isinstance(eliminatorio, str) and eliminatorio.strip().lower() in ("", "null", "none", "nenhum"):
        eliminatorio = None
    salario_max = vaga.get("salario_max")
    if salario_max and float(salario_max) < SALARIO_MINIMO:
        eliminatorio = (eliminatorio + "; " if eliminatorio else "") + \
            f"salario maximo informado (R$ {int(float(salario_max)):,}) abaixo do minimo de R$ {SALARIO_MINIMO:,}".replace(",", ".")
    if eliminatorio:
        nota = min(nota, TETO_ELIMINATORIO)

    # Rotina financeira operacional (contas a pagar/receber, cobranca...): o perfil nao quer.
    # So elimina com a IA marcando E nota baixa em "area" (vagas mistas, com BI de verdade, seguem).
    fin_op = resposta.get("financeiro_operacional")
    fin_op = fin_op is True or str(fin_op).strip().lower() in ("true", "sim", "1")
    if fin_op and criterios.get("area", 99) <= AREA_MAX_FIN_OP and not eliminatorio:
        eliminatorio = MOTIVO_FIN_OP

    recomendacao = resposta.get("recomendacao")
    if recomendacao not in RECOMENDACOES_IA:
        recomendacao = "candidatar" if nota >= 70 else ("avaliar" if nota >= 50 else "pular")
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
    parser.add_argument("--limite", type=int, default=MAX_VAGAS_POR_EXECUCAO)
    parser.add_argument("--plataforma", default="gupy", help="avalia so as vagas desta plataforma (gupy, solides, greenhouse, ashby, lever, indeed, firjan)")
    opcoes = parser.parse_args()

    banco = Supabase()
    perfil, numero, origem_perfil = perfil_para_match(banco)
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
    sistema = montar_instrucoes(perfil)

    ok, falhas = 0, 0
    avaliadas = []
    inicio_ia = time.monotonic()
    for i, v in enumerate(vagas, start=1):
        if v.get("passou_filtro") and (time.monotonic() - inicio_ia) / 60 > MAX_MINUTOS_IA:
            print(f"Limite de {MAX_MINUTOS_IA:g} min da IA atingido: {len(vagas) - i + 1} vaga(s) ficam para a proxima execucao.")
            break
        try:
            if not v.get("passou_filtro"):
                resultado, modelo = resultado_sem_ia_local(v), "regra-local"
            else:
                resposta = ia.avaliar([{"role": "system", "content": sistema},
                                       {"role": "user", "content": texto_vaga(v)}])
                resultado, modelo = calcular(resposta, v), ia.modelo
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
