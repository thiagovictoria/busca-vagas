"""Coleta oportunidades publicas da Firjan/i-Hunter para o Garimpo.

A listagem e as paginas de detalhe sao HTML publico. A pagina nao informa data
de publicacao; por isso publicado_em fica nulo e o painel usa primeiro_visto_em.
O prazo final de inscricao e armazenado separadamente em prazo_inscricao.
"""

import argparse
import json
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from alertas import alertar, resolver
from banco import Supabase, filtro_em
from coletar_vagas import BRT, cargo_fora_do_perfil, separar_porta1, normalizar
from greenhouse_coletar import HORARIOS_DO_DIA, classificar_local, termos_do_titulo

BASE = "https://jobs.i-hunter.com"
LISTA = f"{BASE}/firjan/oportunidades"
PAUSA = 0.25
TIMEOUT = 30


def get_soup(sessao, url):
    r = sessao.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = r.apparent_encoding or "utf-8"
    return BeautifulSoup(r.text, "html.parser")


def paginas_lista(sessao):
    """Segue links de paginação públicos; não inventa parâmetros de página."""
    fila, vistas, cards = [LISTA], set(), {}
    while fila:
        url = fila.pop(0)
        if url in vistas:
            continue
        vistas.add(url)
        soup = get_soup(sessao, url)
        encontrados = soup.select("section.oportunidade[data-cod]")
        if not encontrados:
            raise RuntimeError(f"A listagem não retornou cartões de vagas: {url}")
        for card in encontrados:
            codigo = (card.get("data-cod") or "").strip()
            if codigo:
                cards[codigo] = card
        for a in soup.select("nav[aria-label*='Page'] a[href], .pagination a[href]"):
            href = urljoin(BASE, a.get("href", ""))
            p = urlparse(href)
            if p.netloc == urlparse(BASE).netloc and p.path.rstrip("/") == "/firjan/oportunidades" and href not in vistas:
                fila.append(href)
        time.sleep(PAUSA)
    return cards


def detalhe(sessao, codigo, card):
    link = next((a.get("href") for a in card.select('a[href*="/oportunidade/"]')
                 if "/participar/" not in a.get("href", "")), None)
    url = urljoin(BASE, link or f"/firjan/oportunidade/{codigo}")
    soup = get_soup(sessao, url)
    titulo = soup.select_one("#NOME_ANUNCIO")
    titulo = titulo.get_text(" ", strip=True) if titulo else _texto(card.select_one("h1.panel-title"))

    empresa_el = soup.select_one("empresa")
    empresa = empresa_el.get_text(" ", strip=True) if empresa_el else None
    if not empresa:
        cabecalho = soup.select_one(".panel-footering")
        empresa = cabecalho.get_text(" ", strip=True).split(",")[0] if cabecalho else "Firjan"

    local_el = card.select_one("localidade") or soup.select_one("localidade")
    local = (local_el.get("data-local") or local_el.get_text(" ", strip=True)) if local_el else ""
    contrato_el = soup.select_one("#TIPO_CONTRATO")
    contrato = contrato_el.get_text(" ", strip=True) if contrato_el else None
    observacoes = soup.select_one("#OBS_CANDIDATO")
    observacoes = observacoes.get_text(" ", strip=True) if observacoes else ""

    partes = []
    for el in soup.select(".mainVagas .descricao"):
        rotulo = el.get("id") or ""
        conteudo = el.get_text("\n", strip=True)
        if rotulo not in {"NOME_ANUNCIO", "ARQUIVOS_DOWNLOAD"} and conteudo:
            partes.append(conteudo)
    descricao = "\n\n".join(dict.fromkeys(partes))
    if not descricao:
        descricao = _texto(card.select_one("summary")) or ""

    datas = re.findall(r"\b(\d{2}/\d{2}/\d{4})\b", observacoes)
    prazo = None
    for valor in reversed(datas):
        try:
            prazo = date.fromisoformat(datetime.strptime(valor, "%d/%m/%Y").strftime("%Y-%m-%d")).isoformat()
            break
        except ValueError:
            continue

    # modalidade pela descricao: so usada quando o local e o titulo nao dizem nada (ver para_linha).
    # Hibrido antes de remoto: "hibrido, remoto as sextas" e hibrido.
    texto_desc = normalizar(descricao)
    modalidade = ("hybrid" if re.search(r"\b(hibrido|hibrida|hybrid)\b", texto_desc)
                  else "remote" if re.search(r"\b(100% remoto|totalmente remot[oa]|home office|homeoffice)\b", texto_desc)
                  else "on-site" if re.search(r"\b(presencial|presencialmente)\b", texto_desc)
                  else None)

    return {"codigo": codigo, "titulo": titulo, "empresa": empresa, "local": local,
            "contrato": contrato, "descricao": descricao, "modalidade": modalidade,
            "prazo_inscricao": prazo, "link": url}


def _texto(el):
    return el.get_text(" ", strip=True) if el else ""


def para_linha(v, termos, agora, ciclo):
    # local e titulo decidem (mesma regra das outras fontes); a descricao so completa a modalidade.
    # Remoto lido so na descricao nao libera vaga de outra cidade; libera apenas se o local vier vazio.
    cidade, estado, modalidade_local, passou = classificar_local(v["local"], v["titulo"])
    modalidade = modalidade_local or v["modalidade"]
    if not passou and not (v["local"] or "").strip() and modalidade == "remote":
        passou = True
    cargo = cargo_fora_do_perfil(v["titulo"])
    return {
        "chave_unica": f"firjan:{v['codigo']}", "plataforma": "firjan",
        "id_externo": int(v["codigo"]) if v["codigo"].isdigit() else None,
        "titulo": v["titulo"], "empresa": v["empresa"],
        "cidade": cidade, "estado": estado, "pais": "Brasil",
        "modalidade": modalidade, "tipo_contrato": v["contrato"],
        "descricao": v["descricao"], "publicado_em": None,
        "prazo_inscricao": v["prazo_inscricao"], "link": v["link"],
        "passou_filtro": passou and not cargo,
        "motivo_descarte": f"cargo: {cargo}" if cargo else (None if passou else "local"),
        "termos_busca": sorted(termos), "consulta_local": ["firjan"],
        "ciclo_primeiro_visto": ciclo.isoformat(),
        "primeiro_visto_em": agora.isoformat(), "ultimo_visto_em": agora.isoformat(),
        "encerrada_na_plataforma": False,
    }


def marcar_encerradas(banco, codigos_abertos, agora):
    abertas = banco.selecionar("garimpo_vagas", "chave_unica",
                               filtros={"plataforma": "eq.firjan", "encerrada_na_plataforma": "is.false"})
    no_ar = {f"firjan:{c}" for c in codigos_abertos}
    sumiram = [v["chave_unica"] for v in abertas if v["chave_unica"] not in no_ar]
    for i in range(0, len(sumiram), 100):
        banco.atualizar("garimpo_vagas", {"chave_unica": filtro_em(sumiram[i:i + 100])},
                        {"encerrada_na_plataforma": True, "encerrada_detectada_em": agora.isoformat()})
    return len(sumiram)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--forcar", action="store_true")
    ap.add_argument("--previa", action="store_true",
                    help="so le a Firjan e mostra o resultado: nao le nem grava nada no banco, nao avisa")
    op = ap.parse_args()
    agora = datetime.now(timezone.utc)
    ciclo = agora.astimezone(BRT).replace(minute=0, second=0, microsecond=0)
    if not (op.forcar or op.previa) and (ciclo.weekday() >= 5 or ciclo.hour not in HORARIOS_DO_DIA):
        print(f"Ciclo {ciclo:%Y-%m-%d %H:%M} fora do horário do despertador. Nada a fazer.")
        return 0

    banco = None if op.previa else Supabase()
    sessao = requests.Session()
    sessao.headers.update({"User-Agent": "GarimpoJobCollector/1.0 (+https://jobs.i-hunter.com/firjan/oportunidades)"})
    erros, candidatas, termos_por_id, detalhes_falhos = [], {}, {}, []
    listagem_completa = False
    try:
        cards = paginas_lista(sessao)
        listagem_completa = True
    except Exception as e:
        erros.append(f"listagem: {e}")
        cards = {}

    # porta 1, etapa 1: termo no titulo (mesmos termos amplos de Greenhouse/Ashby/Lever)
    com_termo = {}
    for codigo, card in cards.items():
        termos = termos_do_titulo(_texto(card.select_one("h1.panel-title")))
        if termos:
            com_termo[codigo] = termos

    # ja gravadas: so atualiza ultimo_visto_em (nao precisa abrir a pagina de detalhe de novo)
    existentes = set()
    if banco:
        chaves = [f"firjan:{c}" for c in com_termo]
        for i in range(0, len(chaves), 150):
            existentes |= {x["chave_unica"] for x in banco.selecionar(
                "garimpo_vagas", "chave_unica", filtros={"chave_unica": filtro_em(chaves[i:i + 150])})}

    for codigo, termos in com_termo.items():
        if f"firjan:{codigo}" in existentes:
            continue
        try:
            vaga = detalhe(sessao, codigo, cards[codigo])
            if vaga["titulo"]:
                candidatas[codigo] = vaga
                termos_por_id[codigo] = termos
        except Exception as e:
            detalhes_falhos.append(f"{codigo}: {e}")
        time.sleep(PAUSA)

    novas = [para_linha(v, termos_por_id[c], agora, ciclo) for c, v in candidatas.items()]
    novas, porta1 = separar_porta1(novas)

    if op.previa:
        print(f"PRÉVIA (nada gravado): {len(cards)} vagas abertas na Firjan, {len(com_termo)} com termo no título, "
              f"{len(novas)} passariam pela porta 1, {porta1['total']} cortadas (cargo {porta1['cargo']}, local {porta1['local']}).")
        if detalhes_falhos or erros:
            print("Falhas:", erros + detalhes_falhos[:20])
        print("\nPASSARIAM:")
        for v in novas:
            print(f"  - {v['titulo']} | {v['empresa']} | {v['cidade'] or '-'} | {v['modalidade'] or '-'} | "
                  f"{v['tipo_contrato'] or '-'} | prazo {v['prazo_inscricao'] or '-'} | termos {', '.join(v['termos_busca'])}")
        print("\nCORTADAS NA PORTA 1 (exemplos):")
        for ex in porta1.get("exemplos", []):
            print("  -", ex)
        print("\nTÍTULOS SEM TERMO DE BUSCA (ignorados):")
        for codigo, card in cards.items():
            if codigo not in com_termo:
                print("  -", _texto(card.select_one("h1.panel-title")))
        return 0 if listagem_completa else 1

    if novas:
        banco.upsert("garimpo_vagas", novas)
        banco.upsert("garimpo_candidaturas", [{"chave_unica": v["chave_unica"], "status": "nova"} for v in novas],
                     ignorar_existentes=True)
    atualizar = sorted(existentes)
    for i in range(0, len(atualizar), 100):
        banco.atualizar("garimpo_vagas", {"chave_unica": filtro_em(atualizar[i:i + 100])},
                        {"ultimo_visto_em": agora.isoformat(), "encerrada_na_plataforma": False})

    encerradas = 0
    if listagem_completa:
        try:
            encerradas = marcar_encerradas(banco, cards.keys(), agora)
        except Exception as e:
            erros.append(f"encerradas: {e}")

    sucesso = listagem_completa and not erros and not detalhes_falhos
    relatorio = {
        "ciclo": ciclo.isoformat(), "busca_inicio": None,
        "executado_em": agora.isoformat(), "terminado_em": datetime.now(timezone.utc).isoformat(),
        "sucesso": sucesso, "erros": len(erros) + len(detalhes_falhos),
        "vagas_abertas": len(cards), "vagas_com_termos": len(com_termo),
        "vagas_unicas_no_periodo": len(com_termo), "descartadas_fim_de_semana": 0,
        "descartadas_local": porta1["local"], "novas_no_ciclo": len(novas),
        "novas_aprovadas": sum(1 for v in novas if v["passou_filtro"]),
        "encerradas_detectadas": encerradas, "novas_chaves": [v["chave_unica"] for v in novas if v["passou_filtro"]],
        "rastreio": {"porta1_nao_gravadas": porta1, "publicado_em_indisponivel": len(candidatas),
                     "ja_gravadas": len(existentes), "detalhes_falhos": detalhes_falhos[:20], "erros": erros[:20]},
    }
    banco.upsert("firjan_execucoes", [relatorio], conflito="ciclo")
    print(json.dumps(relatorio, ensure_ascii=False, indent=2))
    if sucesso:
        resolver("firjan_falhou", "Firjan: a coleta voltou a funcionar.")
        return 0
    alertar("firjan_falhou", f"⚠️ Firjan: coleta incompleta. {str(erros + detalhes_falhos)[:300]}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
