import streamlit as st
import subprocess
import sys
import os
import time
import pandas as pd

st.set_page_config(page_title="Aviator Round History", layout="wide")

CSV_FILE = "historico_aviator.csv"
STATUS_FILE = "status.txt"
LOG_FILE = "scraper_log.txt"

st.title("📊 Extrator Automático de Histórico — Aviator (Bantubet)")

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

            # Limpa logs anteriores e inicia o processo gravando saída e erros
            log_handle = open(LOG_FILE, "w", encoding="utf-8")
            st.session_state.scraper_process = subprocess.Popen(
                [sys.executable, "scraper.py"],
                env=env,
                stdout=log_handle,
                stderr=log_handle
            )
            st.success("Robô iniciado!")

    if parar and st.session_state.scraper_process is not None:
        st.session_state.scraper_process.terminate()
        st.session_state.scraper_process = None
        st.warning("Robô parado.")

    st.divider()
    if st.button("🗑️ Limpar Histórico e Cache", use_container_width=True):
        for f_path in [CSV_FILE, STATUS_FILE, LOG_FILE, "ultima_sequencia.json", "rondas_processadas.json", "debug.png"]:
            if os.path.exists(f_path):
                os.remove(f_path)
        st.rerun()

# Exibição do estado atual
if os.path.exists(STATUS_FILE):
    with open(STATUS_FILE, "r", encoding="utf-8") as f:
        st.info(f"**Estado atual:** {f.read()}")

# Exibição de erros/logs técnicos do subprocesso
if os.path.exists(LOG_FILE):
    with open(LOG_FILE, "r", encoding="utf-8") as f:
        conteudo_log = f.read().strip()
        if conteudo_log:
            with st.expander("🛠️ Ver Log Técnico / Erros do Robô", expanded=True):
                st.code(conteudo_log)

# Área principal dividida em Dados e Diagnóstico Visual
tab_dados, tab_debug = st.tabs(["📈 Histórico Extraído", "🖥️ Ecrã do Navegador (Debug)"])

with tab_dados:
    if os.path.exists(CSV_FILE):
        df = pd.read_csv(CSV_FILE)

        m1, m2, m3 = st.columns(3)
        m1.metric("Total de Rondas Capturadas", len(df))
        if not df.empty:
            m2.metric("Último Multiplicador", f"{df.iloc[0]['Multiplicador']}x")
            m3.metric("Maior Multiplicador", f"{df['Multiplicador'].max()}x")

        st.dataframe(df, use_container_width=True)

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

# Atualização automática da interface a cada 4 segundos enquanto o robô estiver em execução
if st.session_state.scraper_process is not None and st.session_state.scraper_process.poll() is None:
    time.sleep(4)
    st.rerun()
