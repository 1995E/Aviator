import os
import subprocess
import sys
import time
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Aviator Round History", layout="wide")
st.title("Aviator Live Round History Tracker")

# Define file paths at the top
CSV_FILE = "rounds.csv"
SCRAPER_SCRIPT = "scraper.py"
DEBUG_IMG = "debug.png"

# Initialize process state so it survives Streamlit reruns
if "scraper_process" not in st.session_state:
    st.session_state.scraper_process = None


def is_scraper_running():
    proc = st.session_state.scraper_process
    return proc is not None and proc.poll() is None


# --- Sidebar Controls ---
st.sidebar.header("Scraper Controls")

if not is_scraper_running():
    if st.sidebar.button("▶️ Start Scraper", use_container_width=True):
        env = os.environ.copy()
        if "BANTUBET_USER" in st.secrets:
            env["BANTUBET_USER"] = str(st.secrets["BANTUBET_USER"])
            env["BANTUBET_PASS"] = str(st.secrets["BANTUBET_PASS"])

        st.session_state.scraper_process = subprocess.Popen(
            [sys.executable, SCRAPER_SCRIPT], env=env
        )
        st.rerun()
else:
    st.sidebar.success("🟢 Scraper is running")
    if st.sidebar.button("⏹️ Stop Scraper", use_container_width=True):
        st.session_state.scraper_process.terminate()
        st.session_state.scraper_process = None
        st.rerun()

st.sidebar.divider()
auto_refresh = st.sidebar.checkbox("Auto-refresh every 5 seconds", value=True)

if st.sidebar.button("🗑️ Clear History", use_container_width=True):
    if os.path.exists(CSV_FILE):
        os.remove(CSV_FILE)
        st.rerun()

# --- Main Dashboard ---
if os.path.exists(CSV_FILE):
    try:
        df = pd.read_csv(CSV_FILE)
    except pd.errors.EmptyDataError:
        df = pd.DataFrame()

    if not df.empty:
        df = df.drop_duplicates(
            subset=["Round_ID", "Multiplier"], keep="first"
        ).iloc[::-1]

        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Latest Crash", f"{df['Multiplier'].iloc[0]:.2f}x")
        col2.metric(
            "Average (Last 20)", f"{df['Multiplier'].head(20).mean():.2f}x"
        )
        col3.metric("Highest Recorded", f"{df['Multiplier'].max():.2f}x")
        col4.metric("Total Rounds Captured", len(df))

        st.subheader("Multiplier Trend (Last 30 Rounds)")
        chart_data = df.head(30).iloc[::-1]
        st.line_chart(chart_data.set_index("Timestamp")["Multiplier"])

        st.subheader("Full Round Log")
        st.dataframe(df, use_container_width=True)
    else:
        st.info(
            "CSV file initialized. Waiting for a round to finish..."
        )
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

# Auto-refresh loop
if auto_refresh:
    time.sleep(5)
    st.rerun()
