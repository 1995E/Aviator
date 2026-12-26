import streamlit as st
import subprocess
import sys
import os
import time
import pandas as pd

st.set_page_config(page_title="Aviator Round History", layout="wide")

CSV_FILE = "historico_aviator.csv"
STATUS_FILE = "status.txt"

st.title("📊 Extrator Automático de Histórico — Aviator (Bantubet)")

# Inicializa o estado do subprocesso na sessão
if "scraper_process" not in st.session_state:
    st.session_state.scraper_process = None

# Barra lateral para credenciais e controlo
with st.sidebar:
    st.header("Configurações da Conta")
    user_input = st.text_input("Telefone / Utilizador", value=st.secrets.get("BANTUBET_USER", ""))
    pass_input = st.text_input("Palavra-passe", type="password", value=st.secrets.get("BANTUBET_PASS", ""))

    col1, col2 = st.columns(2)
    iniciar = col1.button("▶️ Iniciar", use_container_width=True)
    parar = col2.button("⏹️ Parar", use_container_width=True)

    if iniciar:
        if not user_input or not pass_input:
            st.error("Insira o telefone e a palavra-passe.")
        elif st.session_state.scraper_process is None or st.session_state.scraper_process.poll() is not None:
            env = os.environ.copy()
            env["BANTUBET_USER"] = user_input
            env["BANTUBET_PASS"] = pass_input
            st.session_state.scraper_process = subprocess.Popen(
                [sys.executable, "scraper.py"],
                env=env
            )
            st.success("Robô iniciado!")

    if parar and st.session_state.scraper_process is not None:
        st.session_state.scraper_process.terminate()
        st.session_state.scraper_process = None
        st.warning("Robô parado.")

# Exibição do estado atual
if os.path.exists(STATUS_FILE):
    with open(STATUS_FILE, "r", encoding="utf-8") as f:
        st.info(f"**Estado atual:** {f.read()}")

# Área principal dividida em Dados e Diagnóstico Visual
tab_dados, tab_debug = st.tabs(["📈 Histórico Extraído", "🖥️ Ecrã do Navegador (Debug)"])

with tab_dados:
    if os.path.exists(CSV_FILE):
        df = pd.read_csv(CSV_FILE)
        
        # Métricas rápidas
        m1, m2, m3 = st.columns(3)
        m1.metric("Total de Rondas Capturadas", len(df))
        if not df.empty:
            m2.metric("Último Multiplicador", f"{df.iloc[0]['Multiplicador']}x")
            m3.metric("Maior Multiplicador", f"{df['Multiplicador'].max()}x")

        st.dataframe(df, use_container_width=True)

        # Botão para descarregar CSV
        csv_bytes = df.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="📥 Descarregar CSV",
            data=csv_bytes,
            file_name="historico_aviator_bantubet.csv",
            mime="text/csv"
        )
    else:
        st.write("Aguardando a captura das primeiras rondas...")

with tab_debug:
    if os.path.exists("debug.png"):
        st.image("debug.png", caption="Última captura do navegador em segundo plano", use_container_width=True)
    else:
        st.write("Nenhuma captura disponível ainda.")

# Atualização automática da página a cada 4 segundos enquanto o robô estiver ativo
if st.session_state.scraper_process is not None and st.session_state.scraper_process.poll() is None:
    time.sleep(4)
    st.rerun()
