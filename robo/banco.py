"""
Acesso ao Supabase (API REST) e conversao entre o formato do robo e as tabelas.

O robo trabalha internamente com o mesmo formato que usava nos JSONs locais
(datas de Brasilia em texto, ex.: "2026-11-23 09:00"). Este modulo converte
esse formato para as colunas do banco (data e hora com fuso, gravadas em UTC)
e vice-versa.

Variaveis de ambiente:
  SUPABASE_URL         ex.: https://xxxx.supabase.co
  SUPABASE_SECRET_KEY  chave secreta (sb_secret_...) - fica nos Secrets do GitHub
"""

import os
import time
from datetime import datetime, timedelta, timezone

import requests

BRT = timezone(timedelta(hours=-3))


# ==========================================
# DATAS
# ==========================================
def brt_para_iso(texto):
    """'2026-11-23 09:00' ou '2026-11-23 09:00:10' (Brasilia) -> ISO em UTC."""
    if not texto:
        return None
    formato = "%Y-%m-%d %H:%M:%S" if len(texto) > 16 else "%Y-%m-%d %H:%M"
    return datetime.strptime(texto, formato).replace(tzinfo=BRT).astimezone(timezone.utc).isoformat()


def iso_para_brt(iso, segundos=False):
    """ISO (qualquer fuso) -> '2026-11-23 09:00' (Brasilia)."""
    if not iso:
        return None
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return dt.astimezone(BRT).strftime("%Y-%m-%d %H:%M:%S" if segundos else "%Y-%m-%d %H:%M")


def iso_utc(iso):
    """Normaliza um ISO qualquer para ISO em UTC (formato do robo: ...+00:00)."""
    if not iso:
        return None
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()


# ==========================================
# VAGAS
# ==========================================
# Campos que passam iguais (mesmo nome no robo e no banco)
VAGA_DIRETOS = [
    "chave_unica", "plataforma", "id_externo", "titulo", "empresa", "empresa_id", "descricao",
    "cidade", "estado", "pais", "modalidade", "tipo_contrato", "salario_status", "salario_label",
    "salario_min", "salario_max", "link", "senioridade_titulo", "passou_filtro", "motivo_descarte",
    "termos_busca", "consulta_local", "vezes_vista", "atraso_minutos", "encontrada_tarde",
    "encontrada_na_varredura", "encerrada_na_plataforma", "nota_match", "motivo_match",
]
# Campos de data: nome no robo (texto de Brasilia) -> coluna no banco
VAGA_DATAS_BRT = {
    "janela_publicacao_brt": "janela_publicacao",
    "ciclo_primeiro_visto_brt": "ciclo_primeiro_visto",
    "primeiro_visto_em_brt": "primeiro_visto_em",
    "ultimo_visto_ciclo_brt": "ultimo_visto_ciclo",
    "ultimo_visto_em_brt": "ultimo_visto_em",
    "encerrada_detectada_em_brt": "encerrada_detectada_em",
}
# Campos com segundos no formato do robo
COM_SEGUNDOS = {"primeiro_visto_em_brt", "ultimo_visto_em_brt", "encerrada_detectada_em_brt"}


def vaga_para_linha(v, incluir_match=False):
    """Formato do robo -> linha da tabela vagas. So converte as chaves presentes em v."""
    linha = {}
    for campo in VAGA_DIRETOS:
        if campo in v and (incluir_match or campo not in ("nota_match", "motivo_match")):
            linha[campo] = v[campo]
    for campo_robo, coluna in VAGA_DATAS_BRT.items():
        if campo_robo in v:
            linha[coluna] = brt_para_iso(v[campo_robo])
    if "publicado_em_utc" in v:
        linha["publicado_em"] = v["publicado_em_utc"]
    if "prazo_inscricao" in v:
        linha["prazo_inscricao"] = (v["prazo_inscricao"] or "")[:10] or None
    return linha


def linha_para_vaga(linha):
    """Linha da tabela vagas -> formato do robo (so as colunas que vieram)."""
    v = {}
    for campo in VAGA_DIRETOS:
        if campo in linha:
            v[campo] = linha[campo]
    for campo_robo, coluna in VAGA_DATAS_BRT.items():
        if coluna in linha:
            v[campo_robo] = iso_para_brt(linha[coluna], segundos=campo_robo in COM_SEGUNDOS)
    if "publicado_em" in linha:
        v["publicado_em_utc"] = linha["publicado_em"]
        v["publicado_em_brt"] = iso_para_brt(linha["publicado_em"])
    for lista in ("termos_busca", "consulta_local"):
        if lista in v and v[lista] is None:
            v[lista] = []
    return v


# ==========================================
# EXECUCOES
# ==========================================
EXEC_NUMEROS = [
    "varredura_completa", "sucesso", "chamadas_feitas", "erros", "consultas_falhas", "vagas_brutas",
    "vagas_unicas_no_periodo", "adiadas_para_proximo_ciclo", "ignoradas_fora_do_periodo",
    "descartadas_local", "aprovadas", "novas_no_ciclo", "novas_aprovadas",
    "aprovadas_dentro_janela_do_ciclo", "encontradas_tarde", "encontradas_na_varredura",
    "encerradas_detectadas", "aprovadas_por_consulta", "aprovadas_por_termo", "ciclos_do_dia",
    "rastreio",
]


def execucao_para_linha(e):
    """Registro de execucao no formato do robo -> linha da tabela execucoes."""
    linha = {
        "ciclo": iso_utc(e["ciclo_utc"]),
        "busca_inicio": iso_utc(e.get("busca_inicio_utc")),
        "executado_em": brt_para_iso(e.get("executado_em_brt")),
        "terminado_em": brt_para_iso(e.get("terminado_em_brt")),
        "total_no_banco": e.get("total_no_banco", e.get("total_no_banco_local")),
        "novas_chaves": e.get("novas_aprovadas_chaves") or [],
    }
    for campo in EXEC_NUMEROS:
        linha[campo] = e.get(campo)
    return linha


def linha_para_execucao(linha):
    """Linha da tabela execucoes -> o minimo que o robo precisa das execucoes anteriores."""
    return {
        "ciclo_utc": iso_utc(linha["ciclo"]),
        "busca_inicio_utc": iso_utc(linha.get("busca_inicio")),
        "ciclo_brt": iso_para_brt(linha["ciclo"]),
        "sucesso": linha.get("sucesso"),
    }


# ==========================================
# CLIENTE SUPABASE (PostgREST)
# ==========================================
class SessaoComRetentativa(requests.Session):
    """requests.Session que tenta de novo quando o Supabase demora ou cai por um instante
    (timeout, conexao cortada, HTTP 429/502/503/504). 3 tentativas, esperando 5 s e 20 s.
    Seguro para as chamadas do robo: gravacoes sao upsert (mesma chave), apagar/atualizar repetem o mesmo filtro."""
    TENTATIVAS, ESPERAS, STATUS = 3, (5, 20), (429, 502, 503, 504)

    def request(self, method, url, **kw):
        for n in range(1, self.TENTATIVAS + 1):
            try:
                resp = super().request(method, url, **kw)
                if resp.status_code not in self.STATUS or n == self.TENTATIVAS:
                    return resp
                motivo = f"HTTP {resp.status_code}"
            except (requests.Timeout, requests.ConnectionError) as e:
                if n == self.TENTATIVAS:
                    raise
                motivo = type(e).__name__
            espera = self.ESPERAS[n - 1]
            print(f"Aviso Supabase: {method} {url.split('?')[0].rsplit('/', 1)[-1]} falhou ({motivo}); "
                  f"tentativa {n + 1} de {self.TENTATIVAS} em {espera} s", flush=True)
            time.sleep(espera)


class Supabase:
    def __init__(self, url=None, chave=None):
        url = url or os.environ.get("SUPABASE_URL")
        chave = chave or os.environ.get("SUPABASE_SECRET_KEY")
        if not url or not chave:
            raise SystemExit("Faltam as variaveis SUPABASE_URL e/ou SUPABASE_SECRET_KEY.")
        self.base = url.rstrip("/") + "/rest/v1"
        self.sessao = SessaoComRetentativa()
        self.sessao.headers.update({"apikey": chave, "Content-Type": "application/json"})
        if chave.startswith("eyJ"):  # chave antiga (service_role em formato JWT)
            self.sessao.headers["Authorization"] = f"Bearer {chave}"

    @staticmethod
    def _checar(resp):
        if resp.status_code >= 300:
            raise RuntimeError(
                f"Supabase {resp.request.method} {resp.url.split('?')[0]} -> HTTP {resp.status_code}: {resp.text[:500]}")

    def selecionar(self, tabela, colunas="*", filtros=None, ordem=None, passo=1000):
        """Le todas as linhas (paginando de 1000 em 1000)."""
        linhas, inicio = [], 0
        while True:
            params = {"select": colunas, "limit": passo, "offset": inicio}
            if filtros:
                params.update(filtros)
            if ordem:
                params["order"] = ordem
            resp = self.sessao.get(f"{self.base}/{tabela}", params=params, timeout=60)
            self._checar(resp)
            lote = resp.json()
            linhas.extend(lote)
            if len(lote) < passo:
                return linhas
            inicio += passo

    def upsert(self, tabela, linhas, conflito="chave_unica", ignorar_existentes=False, lote=200):
        """Insere; se a chave ja existe, atualiza (ou ignora, se ignorar_existentes).
        Todas as linhas de uma chamada devem ter as mesmas chaves."""
        if not linhas:
            return
        resolucao = "resolution=ignore-duplicates" if ignorar_existentes else "resolution=merge-duplicates"
        for i in range(0, len(linhas), lote):
            resp = self.sessao.post(
                f"{self.base}/{tabela}",
                params={"on_conflict": conflito},
                json=linhas[i:i + lote],
                headers={"Prefer": f"{resolucao},return=minimal"},
                timeout=60,
            )
            self._checar(resp)

    def atualizar(self, tabela, filtros, valores):
        resp = self.sessao.patch(f"{self.base}/{tabela}", params=filtros, json=valores,
                                 headers={"Prefer": "return=minimal"}, timeout=60)
        self._checar(resp)

    def apagar(self, tabela, filtros):
        resp = self.sessao.delete(f"{self.base}/{tabela}", params=filtros,
                                  headers={"Prefer": "return=minimal"}, timeout=60)
        self._checar(resp)


def filtro_em(lista):
    """Monta o filtro PostgREST 'in.(...)' com aspas."""
    return "in.(" + ",".join('"' + x.replace('"', '\\"') + '"' for x in lista) + ")"
