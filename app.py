import io
import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="Aviator Round History", layout="wide")
st.title("Aviator Round History — Live Monitor")

BIN_ID = st.secrets["BIN_ID"]
API_KEY = st.secrets["API_KEY"]
URL = f"https://jsonbin.io{6b2ffab820bef432c746aca8}"
HEADERS = {"X-Master-Key": $2a$10$N5S523yzrzwjBeFXJT9PzOHftvGyN.BTNnMpFRbsZbsR2Ahk0f3Xy}


def load_rounds() -> pd.DataFrame:
    resp = requests.get(f"{URL}/latest", headers=HEADERS, timeout=10)
    resp.raise_for_status()
    records = resp.json().get("record", {}).get("rounds", [])
    return pd.DataFrame(records)


def to_excel_bytes(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False)
    return buf.getvalue()


@st.fragment(run_every=3)
def live_dashboard():
    try:
        df = load_rounds()
    except Exception as e:
        st.error(f"Could not fetch data: {e}")
        return

    if df.empty:
        st.info("Waiting for data from your Mac collector...")
        return

    m1, m2, m3 = st.columns(3)
    m1.metric("Total Rounds", len(df))
    m2.metric("Latest Multiplier", df.iloc[-1]["Multiplier"])
    m3.metric("Highest Multiplier", f"{df['Numeric_Value'].max():.2f}x")

    st.download_button(
        label="Download Excel (.xlsx)",
        data=to_excel_bytes(df),
        file_name="aviator_history.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    st.dataframe(df.iloc[::-1], use_container_width=True)


live_dashboard()
