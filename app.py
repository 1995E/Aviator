import os
import subprocess
import sys
import time
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Aviator Round History", layout="wide")
st.title("Aviator Live Round History Tracker")

# Inside app.py where you launch subprocess.Popen:
env = os.environ.copy()
if "BANTUBET_USER" in st.secrets:
    env["BANTUBET_USER"] = st.secrets["BANTUBET_USER"]
    env["BANTUBET_PASS"] = st.secrets["BANTUBET_PASS"]

st.session_state.scraper_process = subprocess.Popen(
    [sys.executable, SCRAPER_SCRIPT], env=env
)

with st.expander("🖥️ Live Headless Browser View (Debug)", expanded=True):
    if os.path.exists("debug.png"):
        st.image(
            "debug.png",
            caption="Current headless browser screen",
            use_container_width=True,
        )
    else:
        st.info("Waiting for first browser screenshot...")

CSV_FILE = "rounds.csv"
SCRAPER_SCRIPT = "scraper.py"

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
        # Launches scraper.py using the exact same Python environment
        st.session_state.scraper_process = subprocess.Popen(
            [sys.executable, SCRAPER_SCRIPT]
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
        # Remove duplicate consecutive captures of the same round
        df = df.drop_duplicates(
            subset=["Round_ID", "Multiplier"], keep="first"
        ).iloc[::-1]

        # Top Metrics
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Latest Crash", f"{df['Multiplier'].iloc[0]:.2f}x")
        col2.metric(
            "Average (Last 20)", f"{df['Multiplier'].head(20).mean():.2f}x"
        )
        col3.metric("Highest Recorded", f"{df['Multiplier'].max():.2f}x")
        col4.metric("Total Rounds Captured", len(df))

        # Visual Chart & Data Table
        st.subheader("Multiplier Trend (Last 30 Rounds)")
        chart_data = df.head(30).iloc[::-1]
        st.line_chart(chart_data.set_index("Timestamp")["Multiplier"])

        st.subheader("Full Round Log")
        st.dataframe(df, use_container_width=True)
    else:
        st.info(
            "CSV file initialized. Log into Bantubet in the popup browser and wait for a round to finish..."
        )
else:
    st.warning("Click **Start Scraper** in the sidebar to launch the browser.")

# Auto-refresh loop
if auto_refresh:
    time.sleep(5)
    st.rerun()
