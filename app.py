import os
import subprocess
import sys
import time
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Aviator Round History", layout="wide")
st.title("Aviator Live Round History Tracker")

CSV_FILE = "rounds.csv"
SCRAPER_SCRIPT = "scraper.py"
DEBUG_IMG = "debug.png"
STATUS_FILE = "status.txt"

if "scraper_process" not in st.session_state:
    st.session_state.scraper_process = None

def is_scraper_running():
    proc = st.session_state.scraper_process
    return proc is not None and proc.poll() is None

# --- Sidebar Controls ---
st.sidebar.header("Scraper Controls")

# Verify Secrets are loaded
has_user = "BANTUBET_USER" in st.secrets and bool(str(st.secrets["BANTUBET_USER"]).strip())
has_pass = "BANTUBET_PASS" in st.secrets and bool(str(st.secrets["BANTUBET_PASS"]).strip())

if has_user and has_pass:
    st.sidebar.caption("🔑 Credentials detected in Secrets")
else:
    st.sidebar.error("⚠️ Missing BANTUBET_USER or BANTUBET_PASS in Secrets")

if not is_scraper_running():
    if st.sidebar.button("▶️ Start Scraper", use_container_width=True):
        env = os.environ.copy()
        if has_user:
            env["BANTUBET_USER"] = str(st.secrets["BANTUBET_USER"])
        if has_pass:
            env["BANTUBET_PASS"] = str(st.secrets["BANTUBET_PASS"])

        st.session_state.scraper_process = subprocess.Popen(
            [sys.executable, SCRAPER_SCRIPT], env=env
        )
        time.sleep(1)
        st.rerun()
else:
    st.sidebar.success("🟢 Scraper is running")
    if st.sidebar.button("⏹️ Stop Scraper", use_container_width=True):
        st.session_state.scraper_process.terminate()
        st.session_state.scraper_process = None
        st.rerun()

st.sidebar.divider()
auto_refresh = st.sidebar.checkbox("Auto-refresh every 5 seconds", value=True)

if st.sidebar.button("🔄 Refresh Now", use_container_width=True):
    st.rerun()

if st.sidebar.button("🗑️ Clear History", use_container_width=True):
    for f_path in [CSV_FILE, DEBUG_IMG, STATUS_FILE]:
        if os.path.exists(f_path):
            os.remove(f_path)
    st.rerun()

# --- Scraper Status Banner ---
if os.path.exists(STATUS_FILE):
    with open(STATUS_FILE, encoding="utf-8") as f:
        status_text = f.read()
    if "FATAL CRASH" in status_text or "ERROR" in status_text:
        st.error(status_text)
    else:
        st.info(f"**Scraper Status:** {status_text}")

# --- Main Dashboard ---
if os.path.exists(CSV_FILE):
    try:
        df = pd.read_csv(CSV_FILE)
    except Exception:
        df = pd.DataFrame()

    if not df.empty:
        df = df.drop_duplicates(
            subset=["Round_ID", "Multiplier"], keep="first"
        ).iloc[::-1]

        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Latest Crash", f"{df['Multiplier'].iloc[0]:.2f}x")
        col2.metric("Average (Last 20)", f"{df['Multiplier'].head(20).mean():.2f}x")
        col3.metric("Highest Recorded", f"{df['Multiplier'].max():.2f}x")
        col4.metric("Total Rounds Captured", len(df))

        st.subheader("Multiplier Trend (Last 30 Rounds)")
        chart_data = df.head(30).iloc[::-1]
        st.line_chart(chart_data.set_index("Timestamp")["Multiplier"])

        st.subheader("Full Round Log")
        st.dataframe(df, use_container_width=True)
    else:
        st.warning("CSV initialized. Waiting for the first round to finish...")
else:
    st.warning("Click **Start Scraper** in the sidebar to launch the browser.")

# --- Debug Preview ---
with st.expander("🖥️ Live Headless Browser View (Debug)", expanded=True):
    if os.path.exists(DEBUG_IMG):
        st.image(
            DEBUG_IMG,
            caption="Current headless browser screen",
            use_container_width=True,
        )
    else:
        st.info("Waiting for first browser screenshot...")

if auto_refresh:
    time.sleep(5)
    st.rerun()
