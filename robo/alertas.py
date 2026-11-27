"""
Alertas de saude no Telegram (coletas, formato das paginas, notebook parado).
Cada tipo de alerta e enviado no maximo uma vez a cada `horas` (tabela robo_alertas),
para nao encher o Telegram quando o problema dura varias horas.
"""

import os
from datetime import datetime, timedelta, timezone

from banco import Supabase


def alertar(tipo, texto, horas=6):
    try:
        if not (os.environ.get("TELEGRAM_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
            print(f"ALERTA ({tipo}, sem Telegram configurado): {texto}")
            return
        banco = Supabase()
        ult = banco.selecionar("robo_alertas", "enviado_em", filtros={"tipo": f"eq.{tipo}"})
        if ult:
            enviado = datetime.fromisoformat(ult[0]["enviado_em"].replace("Z", "+00:00"))
            if datetime.now(timezone.utc) - enviado < timedelta(hours=horas):
                print(f"ALERTA ({tipo}) ja avisado ha pouco: {texto}")
                return
        from avisar import enviar
        enviar(texto)
        banco.upsert("robo_alertas", [{"tipo": tipo, "enviado_em": datetime.now(timezone.utc).isoformat(),
                                       "texto": texto[:500]}], conflito="tipo")
        print(f"ALERTA ({tipo}) enviado: {texto}")
    except Exception as e:
        print(f"ALERTA ({tipo}) nao enviado ({e}): {texto}")
