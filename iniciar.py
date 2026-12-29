"""Arranca o leitor e a aplicação com um só comando."""
import os
import subprocess
import sys

pasta = os.path.dirname(os.path.abspath(__file__))
leitor = subprocess.Popen([sys.executable, "leitor.py"], cwd=pasta)
try:
    subprocess.run([sys.executable, "-m", "streamlit", "run", "app.py"], cwd=pasta)
finally:
    leitor.terminate()
