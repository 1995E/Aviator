import json
import os
import subprocess
import sys
import time
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Aviator Round History", layout="wide")
st.title("✈️ Bantubet Aviator Round History")

HISTORY_FILE = "history.json"
STATUS_FILE = "status.txt"

# Store credentials securely via Streamlit Secrets or sidebar inputs
with st.sidebar:
    st.header("Account & Controls")
    username = st.text_input("Bantubet Phone / Username", value=st.secrets.get("BANTUBET_USER", ""))
    password = st.text_input("Password", type="password", value=st.secrets.get("BANTUBET_PASS", ""))

    if "scraper_proc" not in st.session_state:
        st.session_state.scraper_proc = None

    col1, col2 = st.columns(2)
    if col1.button("▶️ Start"):
        if st.session_state.scraper_proc is None or st.session_state.scraper_proc.poll() is not None:
            env = os.environ.copy()
            env["BANTUBET_USER"] = username
            env["BANTUBET_PASS"] = password
            st.session_state.scraper_proc = subprocess.Popen(
                [sys.executable, "scraper.py"], env=env
            )
            st.success("Scraper started!")

    if col2.button("⏹️ Stop"):
        if st.session_state.scraper_proc is not None:
            st.session_state.scraper_proc.terminate()
            st.session_state.scraper_proc = None
            st.warning("Scraper stopped.")

# Display Scraper Status
if os.path.exists(STATUS_FILE):
    with open(STATUS_FILE, "r") as f:
        st.info(f"**Scraper Status:** {f.read()}")

# Load and Display Round History
if os.path.exists(HISTORY_FILE):
    with open(HISTORY_FILE, "r") as f:
        data = json.load(f)

    if data:
        df = pd.DataFrame(data)
        
        m1, m2, m3 = st.columns(3)
        m1.metric("Latest Multiplier", f"{df.iloc[0]['multiplier']}x")
        m2.metric("Average (Last 50)", f"{df.head(50)['multiplier'].mean():.2f}x")
        m3.metric("Total Rounds Captured", len(df))

        st.line_chart(df.head(50).iloc[::-1].set_index("timestamp")["multiplier"])
        st.dataframe(df, use_container_width=True)
    else:
        st.write("Waiting for first round data...")
else:
    st.write("Click **Start** in the sidebar to begin capturing rounds.")

# Auto-refresh dashboard every 5 seconds while running
if st.session_state.scraper_proc is not None and st.session_state.scraper_proc.poll() is None:
    time.sleep(5)
    st.rerun()
