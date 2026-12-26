import struct
import threading
import time
import pandas as pd
import streamlit as st
import websocket

st.set_page_config(page_title="Aviator Live Tracker", layout="wide")
st.title("Aviator Round History (Spribe WebSocket)")

# 1. Replace with the exact WebSocket URL from your Headers tab
WS_URL = "wss://https://spribegaming.com"

# 2. Replace with the exact Headers & Cookies from your browser's Headers/Cookies tab
HEADERS = [
    "Origin: https://spribegaming.com",
    "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15",
]

# 3. Paste the hex/base64 of the first 2-3 outgoing (↑) Binary Frames from your browser
# (In Safari DevTools, click an outgoing ↑ Binary Frame to inspect/copy its raw bytes)
HANDSHAKE_FRAMES_HEX = [
    # Example: "80002b120003..."
]

if "rounds" not in st.session_state:
    st.session_state.rounds = []
if "running" not in st.session_state:
    st.session_state.running = False


def extract_sfs_doubles(binary_data: bytes):
    """Scans SFS2X binary payload for 64-bit IEEE 754 floats (type tag 0x07)
    which Spribe uses for round multipliers (e.g. 2.15, 1.48).
    """
    multipliers = []
    # In SFS2X binary protocol, 0x07 indicates a Double (8 bytes, big-endian)
    for i in range(len(binary_data) - 9):
        if binary_data[i] == 0x07:
            val = struct.unpack(">d", binary_data[i + 1 : i + 9])[0]
            # Filter for valid Aviator multiplier range
            if 1.00 <= val <= 100000.0:
                multipliers.append(round(val, 2))
    return multipliers


def on_open(ws):
    for hex_str in HANDSHAKE_FRAMES_HEX:
        if hex_str.strip():
            ws.send(bytes.fromhex(hex_str), opcode=websocket.ABNF.OPCODE_BINARY)
            time.sleep(0.2)


def on_message(ws, message):
    if isinstance(message, bytes):
        # Look for round end / history keys in the raw ASCII strings inside the binary packet
        if b"maxMultiplier" in message or b"roundId" in message:
            found_doubles = extract_sfs_doubles(message)
            for m in found_doubles:
                st.session_state.rounds.insert(
                    0,
                    {
                        "Time": time.strftime("%H:%M:%S"),
                        "Multiplier": m,
                    },
                )


def start_ws():
    ws = websocket.WebSocketApp(
        WS_URL,
        header=HEADERS,
        on_open=on_open,
        on_message=on_message,
    )
    ws.run_forever()


col1, col2 = st.columns([1, 3])
with col1:
    if st.button("Start Listening") and not st.session_state.running:
        st.session_state.running = True
        threading.Thread(target=start_ws, daemon=True).start()
        st.success("WebSocket listener started in background.")

    if st.button("Refresh Table"):
        st.rerun()

with col2:
    if st.session_state.rounds:
        df = pd.DataFrame(st.session_state.rounds)
        st.dataframe(df, use_container_width=True)
    else:
        st.info(
            "Waiting for round data. Ensure HANDSHAKE_FRAMES_HEX and session tokens are up to date."
        )
