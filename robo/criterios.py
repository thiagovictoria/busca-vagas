"""Regras de decisao do garimpo, lidas do cerebro (Supabase, tabela cerebro.criterios).

No cerebro ficam as REGRAS (listas, pesos, limites, textos). No codigo ficam so as mecanicas.

Ordem de leitura, uma vez por execucao:
  1. cerebro (funcao cerebro_criterios);
  2. se falhar: a ultima copia boa, guardada na tabela sistema_estado a cada leitura bem-sucedida;
  3. se tambem falhar: CriteriosIndisponiveis. Quem chama PARA e avisa no Telegram. Nao existe copia no codigo.
"""

import json
from datetime import datetime, timezone

CACHE_CRITERIOS = "criterios_cache"
CACHE_PERFIL = "perfil_match_cache"

# Chaves que o match (fase 2) precisa. Se faltar alguma, o cerebro conta como "com problema".
EXIGIDAS_MATCH = (
    "cargos.alvo", "cargos.senioridade", "local.cidades", "local.remoto", "contrato.aceitos", "contrato.regra_ia",
    "match.pesos", "match.faixas", "match.teto_eliminatorio", "match.salario_minimo",
    "match.area_max_financeiro_operacional", "match.limites", "match.nao_interessa",
)


class CriteriosIndisponiveis(RuntimeError):
    """Nem o cerebro nem a ultima copia guardada responderam."""


def _rpc(banco, nome):
    resp = banco.sessao.post(f"{banco.base}/rpc/{nome}", json={}, timeout=60)
    if resp.status_code != 200:
        raise RuntimeError(f"{nome}: HTTP {resp.status_code} {resp.text[:200]}")
    return resp.json()


def _ler_copia(banco, chave):
    linhas = banco.selecionar("sistema_estado", "valor", filtros={"chave": f"eq.{chave}"})
    return json.loads(linhas[0]["valor"]) if linhas else None


def _gravar_copia(banco, chave, dado):
    banco.upsert("sistema_estado", [{"chave": chave, "valor": json.dumps(dado, ensure_ascii=False),
                                     "atualizado_em": datetime.now(timezone.utc).isoformat()}], conflito="chave")


def _com_copia(banco, chave, buscar, validar):
    """-> (dado, origem) com origem 'cerebro' ou 'copia'. Levanta CriteriosIndisponiveis se nada serve."""
    try:
        dado = buscar()
        validar(dado)
    except Exception as e_cerebro:
        try:
            dado = _ler_copia(banco, chave)
            if dado is None:
                raise RuntimeError("ainda nao existe copia guardada")
            validar(dado)
        except Exception as e_copia:
            raise CriteriosIndisponiveis(f"cerebro: {e_cerebro} | copia guardada: {e_copia}") from e_copia
        print(f"Cerebro indisponivel ({e_cerebro}); usando a ultima copia boa de '{chave}'.", flush=True)
        return dado, "copia"
    try:
        _gravar_copia(banco, chave, dado)
    except Exception as e:  # nao conseguir guardar a copia nao derruba a execucao
        print(f"Aviso: nao consegui guardar a copia de '{chave}': {e}", flush=True)
    return dado, "cerebro"


def _validar_criterios(c, exigidas):
    faltando = [k for k in exigidas if k not in c]
    if faltando:
        raise ValueError(f"faltam criterios: {', '.join(faltando)}")
    if "match.pesos" in exigidas and sum(c["match.pesos"].values()) != 100:
        raise ValueError("os pesos de match.pesos nao somam 100")


def carregar(banco, exigidas=EXIGIDAS_MATCH):
    """-> (dict chave -> valor, origem)."""
    def buscar():
        return {r["chave"]: r["valor"] for r in _rpc(banco, "cerebro_criterios")}
    return _com_copia(banco, CACHE_CRITERIOS, buscar, lambda c: _validar_criterios(c, exigidas))


def perfil_do_cerebro(banco):
    """-> (texto de quem e o candidato, origem). Montado pela funcao cerebro_perfil_match."""
    def buscar():
        return _rpc(banco, "cerebro_perfil_match")

    def validar(t):
        if not isinstance(t, str) or len(t) < 500:
            raise ValueError("texto do perfil vazio ou curto demais")
    texto, origem = _com_copia(banco, CACHE_PERFIL, buscar, validar)
    return texto.strip(), origem


class Regras:
    """Regras da fase 2 (match) ja prontas para usar."""

    def __init__(self, c, descricoes):
        self.c = c
        pesos = c["match.pesos"]
        if set(pesos) != set(descricoes):
            raise ValueError(f"criterios de match.pesos ({sorted(pesos)}) diferentes dos do codigo ({sorted(descricoes)})")
        self.criterios = {k: (pesos[k], descricoes[k]) for k in descricoes}  # ordem fixa do codigo
        self.faixa_candidatar = c["match.faixas"]["candidatar"]
        self.faixa_avaliar = c["match.faixas"]["avaliar"]
        self.teto_eliminatorio = c["match.teto_eliminatorio"]
        self.salario_minimo = c["match.salario_minimo"]
        self.area_max_fin_op = c["match.area_max_financeiro_operacional"]
        self.max_vagas = c["match.limites"]["max_vagas_por_execucao"]
        self.max_minutos_ia = c["match.limites"]["max_minutos_ia"]

    def texto(self):
        """Secoes de regras que a IA le (o que antes vinha do perfil.md)."""
        c = self.c
        cidades = ", ".join(x[0] for x in c["local.cidades"])
        salario = f"{int(self.salario_minimo):,}".replace(",", ".")
        return (
            "## Preferências\n"
            f"- Cargos-alvo: {', '.join(c['cargos.alvo'])}\n"
            f"- Senioridade aceita: {', '.join(c['cargos.senioridade'])}\n"
            f"- Contrato: {' ou '.join(c['contrato.aceitos'])}. {c['contrato.regra_ia']}\n"
            f"- Locais e modelo: {cidades} (presencial, híbrido ou remoto). {c['local.remoto']}\n"
            f"- Salário mínimo: R$ {salario} por mês (se a vaga informar faixa salarial cujo máximo seja menor, "
            "tratar como requisito eliminatório)\n\n"
            "## Vagas que NÃO interessam\n"
            f"{c['match.nao_interessa']}\n"
        )
