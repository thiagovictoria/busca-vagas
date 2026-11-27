"""Envia um alerta de saude pelo Telegram a partir do workflow: python robo/alertar_cli.py <tipo> <texto>"""
import sys

from alertas import alertar

if __name__ == "__main__":
    alertar(sys.argv[1], sys.argv[2])
