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
for t in tools.get("result", {}).get("tools", []):
    print("\n=== FERRAMENTA:", t["name"])
    print((t.get("description") or "")[:600])
    print(json.dumps(t.get("inputSchema"), ensure_ascii=False, indent=1)[:2500])

# busca de exemplo com a primeira ferramenta que parecer de busca
busca = next((t for t in tools.get("result", {}).get("tools", []) if "search" in t["name"] or "busca" in t["name"]), None)
if busca:
    props = (busca.get("inputSchema") or {}).get("properties", {})
    args = {}
    for k in props:
        kl = k.lower()
        if any(x in kl for x in ("query", "keyword", "termo", "cargo", "title", "search", "q")) and not args:
            args[k] = "analista de dados"
    for k in props:
        if any(x in k.lower() for x in ("city", "cidade")):
            args[k] = "Rio de Janeiro"
    print("\n--- chamando", busca["name"], args)
    res = rpc("tools/call", {"name": busca["name"], "arguments": args}, id_=3)
    print(json.dumps(res, ensure_ascii=False)[:6000])
sys.exit(0)
