"""Base SQLite partilhada entre o leitor (escreve) e a app (lê)."""
import os
import sqlite3
from datetime import datetime

import pandas as pd

BD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aviator.db")


def ligar():
    con = sqlite3.connect(BD, timeout=10)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE IF NOT EXISTS rondas (id INTEGER PRIMARY KEY, "
                "data_hora TEXT, valor REAL, sessao INTEGER)")
    return con


def novas_rondas(barra):
    """Recebe a barra do jogo (mais recente primeiro) e grava só o que é novo."""
    con = ligar()
    try:
        antigas = [r[0] for r in con.execute("SELECT valor FROM rondas ORDER BY id DESC LIMIT 60")]
        sessao = con.execute("SELECT COALESCE(MAX(sessao), 0) FROM rondas").fetchone()[0]
        k = None
        for i in range(len(barra)):
            n = min(len(barra) - i, len(antigas))
            if n >= 3 and barra[i:i + n] == antigas[:n]:
                k = i
                break
        if k is None:  # sem sobreposição: houve uma falha, começa nova sessão
            k, sessao = len(barra), sessao + 1
        agora = datetime.now().isoformat(sep=" ", timespec="seconds")
        with con:
            con.executemany("INSERT INTO rondas (data_hora, valor, sessao) VALUES (?, ?, ?)",
                            [(agora, v, sessao) for v in reversed(barra[:k])])
        return k
    finally:
        con.close()


def carregar():
    con = ligar()
    try:
        return pd.read_sql("SELECT data_hora, valor, sessao FROM rondas ORDER BY id", con)
    finally:
        con.close()
