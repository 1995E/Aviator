import os
import time
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Aviator Round History", layout="wide")
st.title("Aviator Live Round History Tracker")

CSV_FILE = "rounds.csv"

# Auto-refresh toggle in sidebar
auto_refresh = st.sidebar.checkbox("Auto-refresh every 5 seconds", value=True)
if st.sidebar.button("Clear History"):
    if os.path.exists(CSV_FILE):
        os.remove(CSV_FILE)
        st.rerun()

if os.path.exists(CSV_FILE):
    df = pd.read_csv(CSV_FILE)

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
            "CSV file created. Waiting for the current Aviator round to finish..."
        )
else:
    st.warning(
        "No data found yet. Make sure `python scraper.py` is running in a separate terminal."
    )

if auto_refresh:
    time.sleep(5)
    st.rerun()

