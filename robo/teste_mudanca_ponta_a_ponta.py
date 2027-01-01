"""Teste G: um termo posto so no cerebro (zzteste) passa a barrar a vaga com FASE1_FONTE=cerebro e NAO com =codigo."""
import os, subprocess, sys
COD = 'import coletar_vagas as cv; print("R:", cv.cargo_fora_do_perfil("Analista de Dados ZZTESTE"))'
def rodar(f):
    r = subprocess.run([sys.executable, "-c", COD], capture_output=True, text=True,
                       env=dict(os.environ, FASE1_FONTE=f, FASE1_SOMBRA="0"), cwd=os.path.dirname(__file__) or ".")
    print(r.stderr[-300:]); return next(l for l in r.stdout.splitlines() if l.startswith("R:"))[3:]
cod, cb = rodar("codigo"), rodar("cerebro")
print("codigo ->", cod, "| cerebro ->", cb)
ok = cod in ("None", "") and "zzteste" in cb
print("RESULTADO:", "PASSOU" if ok else "FALHOU"); sys.exit(0 if ok else 1)
