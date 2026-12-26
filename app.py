import os
import re
import time
import threading
import pandas as pd
import streamlit as st
from datetime import datetime
from playwright.sync_api import sync_playwright

# --- CONFIGURAÇÃO DA PÁGINA ---
st.set_page_config(page_title="Aviator Bantubet Scraper", layout="wide")
st.title("📊 Extrator de Histórico Aviator (Bantubet)")

EXCEL_FILE = "historico_aviator.xlsx"
SCREENSHOT_PATH = "debug_screen.png"
GAME_URL = "https://www.bantubet.co.ao/pt/casino/game-view/806666/aviator"

# --- ESTADO GLOBAL DA THREAD ---
if "bot_state" not in st.session_state:
    st.session_state.bot_state = {
        "running": False,
        "status": "Parado",
        "last_check": "Nunca",
        "current_url": "",
        "frames_count": 0,
        "history": [],
        "error": None,
    }

state = st.session_state.bot_state


def get_secret(key, default=""):
    try:
        return st.secrets.get(key, default)
    except Exception:
        return default


def save_to_excel(multipliers):
    if not multipliers:
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    new_df = pd.DataFrame(
        [{"Data_Hora": now, "Multiplicador": m} for m in multipliers]
    )
    if os.path.exists(EXCEL_FILE):
        try:
            old_df = pd.read_excel(EXCEL_FILE)
            combined = pd.concat([new_df, old_df], ignore_index=True)
            combined.to_excel(EXCEL_FILE, index=False)
            return
        except Exception:
            pass
    new_df.to_excel(EXCEL_FILE, index=False)


def parse_multipliers(texts):
    results = []
    for t in texts:
        matches = re.findall(r"\b\d+\.\d{2}x?\b", t)
        for m in matches:
            val = float(m.replace("x", ""))
            if val >= 1.00:
                results.append(val)
    return results


def dismiss_popups(page):
    selectors = [
        "button:has-text('Fechar')",
        "button:has-text('Aceitar')",
        "button:has-text('OK')",
        ".close-btn",
        "[aria-label='Close']",
    ]
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.is_visible(timeout=500):
                loc.click(timeout=500)
        except Exception:
            pass


def attempt_login(page, username, password):
    if not username or not password:
        return
    try:
        login_btn = page.locator("button:has-text('Entrar'), a:has-text('Entrar')").first
        if login_btn.is_visible(timeout=3000):
            login_btn.click()
            time.sleep(1.5)
            user_input = page.locator("input[type='text'], input[type='tel'], input[name*='user']").first
            pass_input = page.locator("input[type='password']").first
            if user_input.is_visible(timeout=3000):
                user_input.fill(str(username))
                pass_input.fill(str(password))
                page.locator("button[type='submit'], button:has-text('Entrar')").last.click()
                time.sleep(4)
    except Exception:
        pass


def scraper_worker(username, password, proxy_server, headless_mode):
    state["status"] = "Iniciando navegador..."
    state["error"] = None
    last_captured_sequence = []

    try:
        with sync_playwright() as p:
            launch_args = [
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
            ]
            launch_kwargs = {
                "headless": headless_mode,
                "args": launch_args,
            }
            if proxy_server:
                launch_kwargs["proxy"] = {"server": proxy_server}

            browser = p.chromium.launch(**launch_kwargs)
            context = browser.new_context(
                viewport={"width": 1280, "height": 800},
                locale="pt-PT",
                timezone_id="Africa/Luanda",
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
            )
            context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
            )
            page = context.new_page()

            state["status"] = "Abrindo Bantubet..."
            page.goto(GAME_URL, wait_until="domcontentloaded", timeout=60000)
            time.sleep(4)
            dismiss_popups(page)
            attempt_login(page, username, password)

            if "aviator" not in page.url.lower():
                page.goto(GAME_URL, wait_until="domcontentloaded", timeout=60000)
                time.sleep(4)

            retry_count = 0

            while state["running"]:
                try:
                    dismiss_popups(page)
                    state["last_check"] = datetime.now().strftime("%H:%M:%S")
                    state["current_url"] = page.url
                    state["frames_count"] = len(page.frames)
                    page.screenshot(path=SCREENSHOT_PATH)

                    # Verifica bloqueio de client config da Spribe
                    blocked = False
                    for frame in page.frames:
                        try:
                            body_text = frame.inner_text("body", timeout=1000)
                            if "Retry limit of client config exceeded" in body_text:
                                blocked = True
                                break
                        except Exception:
                            pass

                    if blocked:
                        retry_count += 1
                        state["status"] = (
                            f"⚠️ Bloqueio Spribe ('Retry limit of client config exceeded!'). "
                            f"Tentando recarregar ({retry_count})... Se persistir na Cloud, rode no Mac ou use Proxy."
                        )
                        time.sleep(10)
                        page.reload(wait_until="domcontentloaded", timeout=60000)
                        time.sleep(5)
                        continue

                    # Extrai multiplicadores dos frames do Aviator
                    found_multipliers = []
                    for frame in page.frames:
                        try:
                            # Seletores comuns da barra de histórico do Aviator Spribe
                            elements = frame.locator(
                                ".payouts-wrapper .payout, .result-history .bubble-multiplier, app-stats-widget div"
                            ).all_inner_texts()
                            parsed = parse_multipliers(elements)
                            if len(parsed) >= 3:
                                found_multipliers = parsed
                                break
                        except Exception:
                            pass

                    if found_multipliers:
                        retry_count = 0
                        state["status"] = f"✅ Capturando ao vivo ({len(found_multipliers)} rodadas visíveis)"
                        if found_multipliers != last_captured_sequence:
                            # Detecta novas rodadas no topo da lista
                            if not last_captured_sequence:
                                new_items = found_multipliers[:1]
                            else:
                                new_items = []
                                for idx, val in enumerate(found_multipliers):
                                    if found_multipliers[idx:] == last_captured_sequence[: len(found_multipliers) - idx]:
                                        new_items = found_multipliers[:idx]
                                        break
                                if not new_items and found_multipliers[0] != last_captured_sequence[0]:
                                    new_items = [found_multipliers[0]]

                            if new_items:
                                for item in reversed(new_items):
                                    state["history"].insert(
                                        0,
                                        {
                                            "Data_Hora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                            "Multiplicador": item,
                                        },
                                    )
                                save_to_excel(list(reversed(new_items)))

                            last_captured_sequence = found_multipliers
                    else:
                        state["status"] = "⏳ Aguardando carregamento da barra de histórico do Aviator..."

                except Exception as loop_err:
                    state["status"] = f"Erro no ciclo: {loop_err}"

                time.sleep(3)

            browser.close()
    except Exception as e:
        state["error"] = str(e)
        state["status"] = "Erro fatal no navegador"
    finally:
        state["running"] = False


# --- INTERFACE STREAMLIT ---
with st.sidebar:
    st.header("⚙️ Configurações")
    username_input = st.text_input("Usuário / Telefone Bantubet", value=get_secret("BANTUBET_USER"))
    password_input = st.text_input("Senha Bantubet", value=get_secret("BANTUBET_PASS"), type="password")
    proxy_input = st.text_input(
        "Proxy HTTP (Opcional / Necessário na Cloud)",
        value=get_secret("PROXY_SERVER"),
        placeholder="http://usuario:senha@ip:porta",
    )
    headless_input = st.checkbox("Modo Headless (Ocultar navegador)", value=True)

    col1, col2 = st.columns(2)
    with col1:
        if st.button("▶️ Iniciar", use_container_width=True, disabled=state["running"]):
            state["running"] = True
            t = threading.Thread(
                target=scraper_worker,
                args=(username_input, password_input, proxy_input.strip(), headless_input),
                daemon=True,
            )
