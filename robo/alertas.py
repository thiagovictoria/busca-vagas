"""
Alertas de saude no Telegram (coletas, IA, formato das paginas, notebook parado).
- alertar(tipo, texto): envia no maximo uma vez a cada `horas` por tipo (tabela robo_alertas).
  Se o Supabase estiver fora do ar, envia mesmo assim (sem controle de repeticao).
- resolver(tipo, texto): se havia alerta aberto desse tipo, avisa "✅ Resolvido" e fecha o alerta.
"""

import html
import os
from datetime import datetime, timedelta, timezone

from banco import Supabase


def _telegram_ok():
    return bool(os.environ.get("TELEGRAM_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def alertar(tipo, texto, horas=6):
    texto = html.escape(texto, quote=False)
    if not _telegram_ok():
        print(f"ALERTA ({tipo}, sem Telegram configurado): {texto}")
        return
    from avisar import enviar
    try:
        banco = Supabase()
        ult = banco.selecionar("sistema_alertas", "enviado_em", filtros={"tipo": f"eq.{tipo}"})
    except Exception as e:  # Supabase fora do ar: avisa assim mesmo
        try:
            enviar(f"{texto}\n\n(⚠️ Supabase tambem nao respondeu: {str(e)[:150]})")
            print(f"ALERTA ({tipo}) enviado sem controle de repeticao: {texto}")
        except Exception as e2:
            print(f"ALERTA ({tipo}) nao enviado ({e2}): {texto}")
        return
    try:
        if ult:
            enviado = datetime.fromisoformat(ult[0]["enviado_em"].replace("Z", "+00:00"))
            if datetime.now(timezone.utc) - enviado < timedelta(hours=horas):
                print(f"ALERTA ({tipo}) ja avisado ha pouco: {texto}")
                return
        enviar(texto)
        banco.upsert("sistema_alertas", [{"tipo": tipo, "enviado_em": datetime.now(timezone.utc).isoformat(),
                                       "texto": texto[:500]}], conflito="tipo")
        print(f"ALERTA ({tipo}) enviado: {texto}")
    except Exception as e:
        print(f"ALERTA ({tipo}) nao enviado ({e}): {texto}")


def resolver(tipo, texto):
    """Fecha um alerta aberto e avisa que voltou ao normal (nada acontece se nao havia alerta)."""
    texto = html.escape(texto, quote=False)
    try:
        banco = Supabase()
        if not banco.selecionar("sistema_alertas", "tipo", filtros={"tipo": f"eq.{tipo}"}):
            return
        banco.apagar("sistema_alertas", {"tipo": f"eq.{tipo}"})
        if _telegram_ok():
            from avisar import enviar
            enviar(f"✅ Resolvido: {texto}", silencioso=True)
        print(f"ALERTA ({tipo}) resolvido: {texto}")
    except Exception as e:
        print(f"ALERTA ({tipo}) resolucao nao registrada ({e})")
