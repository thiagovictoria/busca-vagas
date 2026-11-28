"""
Monitor geral (roda ao fim de cada workflow deste repositorio):
 1) se o workflow que acabou falhou, avisa no Telegram (com o link da execucao);
    se ele voltou a dar certo, avisa "✅ Resolvido";
 2) confere as ultimas execucoes do repositorio do painel (garimpo, publico);
 3) confere se o Supabase responde.
Cada tipo de alerta: no maximo 1 vez a cada 6 h (robo_alertas).
"""

import os
import re

import requests

from alertas import alertar, resolver
from banco import Supabase

PAINEL = "thiagovictoria/garimpo"


def slug(nome):
    return re.sub(r"[^a-z0-9]+", "_", nome.lower()).strip("_")[:40]


def main():
    nome = os.environ.get("WF_NOME", "")
    conclusao = os.environ.get("WF_CONCLUSAO", "")
    link = os.environ.get("WF_LINK", "")
    if nome:
        tipo = f"wf_{slug(nome)}"
        ruim = ("failure", "timed_out", "startup_failure") + (("cancelled",) if "Coleta de vagas" in nome else ())
        if conclusao in ruim:
            alertar(tipo, f"⚠️ GitHub: o workflow \"{nome}\" falhou ({conclusao}).\n{link}")
        elif conclusao == "success":
            resolver(tipo, f"GitHub: o workflow \"{nome}\" voltou a funcionar.")

    # Painel (outro repositorio): ultima execucao de cada workflow
    try:
        url = f"https://api.github.com/repos/{PAINEL}/actions/runs"
        cab = {"Accept": "application/vnd.github+json"}
        r = requests.get(url, params={"per_page": 20}, timeout=30,
                         headers={**cab, "Authorization": f"Bearer {os.environ.get('GITHUB_TOKEN', '')}"})
        if r.status_code != 200:  # repositorio publico: tenta sem a chave
            r = requests.get(url, params={"per_page": 20}, headers=cab, timeout=30)
        r.raise_for_status()
        vistos = set()
        for run in r.json().get("workflow_runs", []):
            if run["name"] in vistos or run["status"] != "completed":
                continue
            vistos.add(run["name"])
            tipo = f"painel_{slug(run['name'])}"
            if run["conclusion"] in ("failure", "timed_out", "startup_failure"):
                alertar(tipo, f"⚠️ Painel: o workflow \"{run['name']}\" falhou. O site pode nao ter sido "
                              f"atualizado.\n{run['html_url']}")
            elif run["conclusion"] == "success":
                resolver(tipo, f"Painel: o workflow \"{run['name']}\" voltou a funcionar.")
    except Exception as e:
        print("Nao consegui conferir o painel:", e)

    # Supabase responde?
    try:
        Supabase().selecionar("sistema_estado", "chave", filtros={"limit": 1}, passo=1)
        resolver("supabase_fora", "Supabase: voltou a responder.")
    except Exception as e:
        alertar("supabase_fora", f"⚠️ Supabase nao respondeu ao monitor: {str(e)[:200]}")


if __name__ == "__main__":
    main()
