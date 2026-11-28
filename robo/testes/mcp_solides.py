"""Teste do MCP publico da Solides (vagas): lista as ferramentas e faz uma busca de exemplo."""
import json
import sys

import requests

URL = "https://mcp.solides.com.br/ats/candidate"
CAB = {"content-type": "application/json", "accept": "application/json, text/event-stream"}


def ler(r):
    t = r.text
    if "text/event-stream" in r.headers.get("content-type", ""):
        dados = [l[5:].strip() for l in t.splitlines() if l.startswith("data:")]
        return json.loads(dados[-1]) if dados else {}
    return r.json() if t.strip() else {}


def rpc(metodo, params=None, id_=1):
    r = requests.post(URL, headers=CAB, timeout=60,
                      json={"jsonrpc": "2.0", "id": id_, "method": metodo, "params": params or {}})
    print(f"--- {metodo}: HTTP {r.status_code}")
    if r.headers.get("mcp-session-id"):
        CAB["mcp-session-id"] = r.headers["mcp-session-id"]
    return ler(r)


ini = rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                         "clientInfo": {"name": "garimpo-teste", "version": "0"}})
print(json.dumps(ini, ensure_ascii=False)[:800])
requests.post(URL, headers=CAB, json={"jsonrpc": "2.0", "method": "notifications/initialized"}, timeout=30)
tools = rpc("tools/list", id_=2)
lista = tools.get("result", {}).get("tools", [])
bv = next(t for t in lista if t["name"] == "buscar_vagas")
print(json.dumps(bv["inputSchema"], ensure_ascii=False)[-2500:])


def chamar(nome, args, n):
    res = rpc("tools/call", {"name": nome, "arguments": args}, id_=n)
    try:
        txt = res["result"]["content"][0]["text"]
    except Exception:
        return print(json.dumps(res, ensure_ascii=False)[:1500])
    print(f"### {nome} {json.dumps(args, ensure_ascii=False)}\n{txt[:2500]}")
    return txt


t = chamar("buscar_vagas", {"title": "inteligência econômica", "locations": ["Rio de Janeiro - RJ", "Curitiba - PR", "Belo Horizonte - MG"]}, 3)
chamar("buscar_vagas", {"title": "analista de dados", "jobsType": ["remoto"], "page": 2}, 4)
chamar("buscar_vagas", {"title": "FP&A"}, 5)
try:
    vid = json.loads(t)["vagas"][0]["id"]
except Exception:
    vid = "959312"
chamar("detalhar_vaga", {"id": str(vid)}, 6)
chamar("detalhar_vaga", {"id": "1"}, 7)
