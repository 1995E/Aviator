import io
import os
import re
import time
from datetime import datetime

import pandas as pd
from playwright.sync_api import sync_playwright
import streamlit as st

# --- PAGE CONFIGURATION ---
st.set_page_config(
    page_title="Extrator de Histórico Aviator → Excel",
    page_icon="✈️",
    layout="wide",
)

st.title("Extrator de Histórico Aviator → Excel")

# --- SESSION STATE INITIALIZATION ---
if "running" not in st.session_state:
    st.session_state.running = False
if "history" not in st.session_state:
    st.session_state.history = []  # List of dicts: {"Data/Hora": ..., "Multiplicador": ...}
if "last_snapshot" not in st.session_state:
    st.session_state.last_snapshot = []
if "cycle" not in st.session_state:
    st.session_state.cycle = 0
if "status_msg" not in st.session_state:
    st.session_state.status_msg = "Pronto para iniciar."
if "pw" not in st.session_state:
    st.session_state.pw = None
if "browser" not in st.session_state:
    st.session_state.browser = None
if "page" not in st.session_state:
    st.session_state.page = None


def close_browser():
    """Safely closes Playwright browser and instance."""
    try:
        if st.session_state.browser:
            st.session_state.browser.close()
    except Exception:
        pass
    try:
        if st.session_state.pw:
            st.session_state.pw.stop()
    except Exception:
        pass
    st.session_state.browser = None
    st.session_state.page = None
    st.session_state.pw = None


def to_excel_bytes(records):
    """Converts captured records into an Excel (.xlsx) byte stream."""
    df = pd.DataFrame(records)
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Historico_Aviator")
    return output.getvalue()


def dismiss_popups(page):
    """Closes promotional modals or cookie banners if present."""
    close_selectors = [
        "button[aria-label='Close']",
        ".modal-close",
        ".close-button",
        "button:has-text('Fechar')",
        "button:has-text('Aceitar')",
        "button:has-text('OK')",
        "div[role='dialog'] button",
    ]
    for sel in close_selectors:
        try:
            loc = page.locator(sel).first
            if loc.is_visible(timeout=400):
                loc.click(timeout=500)
        except Exception:
            pass


def start_browser_and_login():
    """Launches Chromium, logs into Bantubet, and opens Aviator."""
    close_browser()
    st.session_state.status_msg = "A iniciar o navegador..."

    user = st.secrets.get("BANTUBET_USER", "")
    password = st.secrets.get("BANTUBET_PASS", "")

    if not user or not password:
        st.error(
            "Credenciais não encontradas! Configure BANTUBET_USER e BANTUBET_PASS em .streamlit/secrets.toml"
        )
        st.session_state.running = False
        return False

    # Optional residential proxy (if configured in secrets)
    proxy_config = None
    if st.secrets.get("PROXY_SERVER"):
        proxy_config = {
            "server": st.secrets["PROXY_SERVER"],
            "username": st.secrets.get("PROXY_USER", ""),
            "password": st.secrets.get("PROXY_PASS", ""),
        }

    pw = sync_playwright().start()

    # Use system Chromium on Linux/Cloud if present, otherwise default Playwright Chromium on Mac/Windows
    launch_kwargs = {
        "headless": os.path.exists("/usr/bin/chromium"),
        "args": [
            "--disable-blink-features=AutomationControlled",
            "--no-sandbox",
            "--disable-dev-shm-usage",
        ],
    }
    if os.path.exists("/usr/bin/chromium"):
        launch_kwargs["executable_path"] = "/usr/bin/chromium"

    browser = pw.chromium.launch(**launch_kwargs)
    context = browser.new_context(
        proxy=proxy_config,
        viewport={"width": 1366, "height": 900},
        user_agent=(
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        locale="pt-PT",
        timezone_id="Africa/Luanda",
    )
    page = context.new_page()

    st.session_state.pw = pw
    st.session_state.browser = browser
    st.session_state.page = page

    # 1. Open Bantubet Aviator page
    st.session_state.status_msg = "A aceder à Bantubet..."
    page.goto(
        "https://www.bantubet.co.ao/pt/casino/game-view/806666/aviator",
        wait_until="domcontentloaded",
        timeout=60000,
    )
    page.wait_for_timeout(3000)
    dismiss_popups(page)

    # 2. Check if login is needed
    try:
        login_btn = page.locator(
            "button:has-text('Entrar'), a:has-text('Entrar')"
        ).first
        if login_btn.is_visible(timeout=3000):
            st.session_state.status_msg = "A efetuar login..."
            login_btn.click()
            page.wait_for_timeout(1500)

            # Fill visible username/phone and password fields
            user_input = page.locator(
                "input[type='text']:visible, input[type='tel']:visible, input[name*='user']:visible"
            ).first
            pass_input = page.locator("input[type='password']:visible").first

            user_input.fill(str(user))
            pass_input.fill(str(password))

            submit_btn = page.locator(
                "button[type='submit']:visible, button:has-text('Entrar'):visible"
            ).last
            submit_btn.click()
            page.wait_for_timeout(4000)
            dismiss_popups(page)

            # Re-navigate to Aviator after login to ensure game iframe loads cleanly
            page.goto(
                "https://www.bantubet.co.ao/pt/casino/game-view/806666/aviator",
                wait_until="domcontentloaded",
                timeout=60000,
            )
            page.wait_for_timeout(3000)
    except Exception as e:
        st.session_state.status_msg = f"Aviso no login: {e}"

    return True


def extract_multipliers_from_frames(page):
    """Searches all iframes for the Spribe Aviator payout history bar."""
    for frame in page.frames:
        try:
            # Spribe Aviator history bar items typically contain multipliers like '1.45x'
            items = frame.locator(
                ".payouts-wrapper .payout, .result-history .payout, app-stats-widget .payout"
            ).all_inner_texts()
            cleaned = []
            for item in items:
                match = re.search(r"(\d+\.\d+)\s*x", item.strip(), re.IGNORECASE)
                if match:
                    cleaned.append(f"{match.group(1)}x")
            if len(cleaned) >= 3:
                return cleaned
        except Exception:
            continue
    return []


def merge_new_rounds(current_bar):
    """
    Compares the newest left-to-right history bar with the previous snapshot
    to detect newly finished rounds (including consecutive identical multipliers).
    """
    if not current_bar:
        return

    prev = st.session_state.last_snapshot

    # First time capturing: record existing visible rounds (oldest to newest)
    if not prev:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for mult in reversed(current_bar):
            st.session_state.history.append(
                {"Data/Hora": now_str, "Multiplicador": mult}
            )
        st.session_state.last_snapshot = current_bar
        return

    if current_bar == prev:
        return

    # Find how many new items appeared at index 0 (left side of bar)
    new_items = []
    max_shift = min(len(current_bar), 10)
    matched = False
    for shift in range(1, max_shift + 1):
        overlap_len = len(current_bar) - shift
        if overlap_len > 0 and current_bar[shift:] == prev[:overlap_len]:
            new_items = current_bar[:shift]
            matched = True
            break

    if not matched:
        # Fallback if multiple rounds elapsed during a delay
        new_items = [current_bar[0]]

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for mult in reversed(new_items):
        st.session_state.history.append(
            {"Data/Hora": now_str, "Multiplicador": mult}
        )

    st.session_state.last_snapshot = current_bar


# --- TOP CONTROLS ---
col1, col2, col3 = st.columns([1.2, 1.5, 1.3])

with col1:
    if not st.session_state.running:
        if st.button("Iniciar Captura", type="primary", use_container_width=True):
            st.session_state.running = True
            st.session_state.cycle = 0
            if start_browser_and_login():
                st.rerun()
    else:
        if st.button("Parar Captura", type="secondary", use_container_width=True):
            st.session_state.running = False
            st.session_state.status_msg = "Captura interrompida pelo utilizador."
            close_browser()
            st.rerun()

with col2:
    total = len(st.session_state.history)
    if total > 0:
        excel_data = to_excel_bytes(st.session_state.history)
        st.download_button(
            label=f"Baixar Excel ({total} registos)",
            data=excel_data,
            file_name=f"historico_aviator_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
    else:
        st.button("Baixar Excel (0 registos)", disabled=True, use_container_width=True)

with col3:
    st.metric("Rondas Capturadas", len(st.session_state.history))

# --- STATUS BANNER ---
if st.session_state.running:
    st.warning(
        f"{st.session_state.status_msg} (Ciclo {st.session_state.cycle})"
    )
else:
    st.info(st.session_state.status_msg)

# --- VISUAL DIAGNOSTIC EXPANDER ---
with st.expander("Diagnóstico Visual do Servidor (Ecrã do Navegador)", expanded=True):
    diag_placeholder = st.empty()

# --- LIVE CAPTURED TABLE ---
if st.session_state.history:
    st.subheader("Últimas Rondas Capturadas")
