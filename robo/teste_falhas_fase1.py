"""Teste E (offline, nao toca em nada real): o que a fase 1 faz quando o cerebro falha."""
import copy, json, sys
import criterios as cr

class Resp:
    def __init__(s, code, dado): s.status_code, s._d, s.text = code, dado, str(dado)[:100]
    def json(s): return s._d

class Banco:
    base = "x"
    def __init__(s, cerebro, copia, copia_ok=True):
        s.cerebro, s.copia, s.copia_ok, s.gravou = cerebro, copia, copia_ok, None
        s.sessao = s
    def post(s, url, json=None, timeout=0):
        if isinstance(s.cerebro, Exception): raise s.cerebro
        if isinstance(s.cerebro, int): return Resp(s.cerebro, "erro")
        return Resp(200, [{"chave": k, "valor": v} for k, v in s.cerebro.items()])
    def selecionar(s, t, c, filtros=None):
        if not s.copia_ok: raise RuntimeError("banco fora")
        return [{"valor": json.dumps(s.copia)}] if s.copia is not None else []
    def upsert(s, *a, **k): s.gravou = True

bom = {k: ["a"] for k in cr.EXIGIDAS_FASE1}
bom["local.cidades"] = [["Rio", "RJ", "RJ", "rio"]]
bom["estudo.temas"] = [["IA", ["ia"]]]
bom["repetidas.janela_dias"] = 45
bom["coleta.janela_horas"] = {"busca": 72}
bom["coleta.tipos_contrato_gupy"] = [["a", "CLT"]]

def variante(**mud):
    c = copy.deepcopy(bom); c.update(mud); return c
def sem(k):
    c = copy.deepcopy(bom); c.pop(k); return c

casos = [  # nome, cerebro, copia, copia_ok, esperado
 ("normal", bom, None, True, "cerebro"),
 ("cerebro fora + copia boa", ConnectionError("fora"), bom, True, "copia"),
 ("cerebro HTTP 500 + copia boa", 500, bom, True, "copia"),
 ("lista barrados vazia + copia boa", variante(**{"cargos.barrados": []}), bom, True, "copia"),
 ("lista com termo vazio + copia boa", variante(**{"cargos.peneira": ["ok", " "]}), bom, True, "copia"),
 ("cidade corrompida + copia boa", variante(**{"local.cidades": [["Rio"]]}), bom, True, "copia"),
 ("tema corrompido + copia boa", variante(**{"estudo.temas": [["IA", []]]}), bom, True, "copia"),
 ("falta criterio + copia boa", sem("estudo.sinais_raizes"), bom, True, "copia"),
 ("cerebro fora, sem copia", ConnectionError("fora"), None, True, "PARA"),
 ("cerebro fora, copia tambem fora", ConnectionError("fora"), bom, False, "PARA"),
 ("lista vazia + copia vazia", variante(**{"cargos.barrados": []}), variante(**{"cargos.barrados": []}), True, "PARA"),
]
falhou = 0
for nome, cb, cp, ok, esperado in casos:
    try:
        _, origem = cr.carregar_fase1(Banco(cb, cp, ok))
    except cr.CriteriosIndisponiveis:
        origem = "PARA"
    bate = origem == esperado
    falhou += not bate
    print(("OK   " if bate else "ERRO ") + f"{nome}: {origem} (esperado {esperado})")
print("RESULTADO:", "PASSOU" if not falhou else f"{falhou} FALHAS")
sys.exit(1 if falhou else 0)
