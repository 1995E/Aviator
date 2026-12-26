import os
import io
import time
from datetime import datetime
import pandas as pd
import streamlit as st
from playwright.sync_api import sync_playwright

st.set_page_config(page_title="Robô Aviator - Bantubet", layout="wide")
st.title("Extrator de Histórico Aviator -> Excel")

ARQUIVO_LOCAL = "historico_aviator.xlsx"
HOME_URL = "https://www.bantubet.co.ao/pt/"
AVIATOR_URL = "https://www.bantubet.co.ao/pt/casino/game-view/806666/aviator"

if "dados" not in st.session_state:
    if os.path.exists(ARQUIVO_LOCAL):
        st.session_state.dados = pd.read_excel(ARQUIVO_LOCAL).to_dict("records")
    else:
        st.session_state.dados = []

if "historico_anterior" not in st.session_state:
    st.session_state.historico_anterior = []


def detectar_novos_valores(anterior: list[float], atual: list[float]) -> list[float]:
    if not anterior:
        return [atual[0]] if atual else []
    if atual == anterior:
        return []

    max_k = min(len(atual), len(anterior))
    for k in range(max_k, 0, -1):
        if atual[k:] == anterior[: len(anterior) - k]:
            return list(reversed(atual[:k]))

    return [atual[0]]


def gerar_excel_bytes(lista_dados: list[dict]) -> bytes:
    df = pd.DataFrame(lista_dados) if lista_dados else pd.DataFrame(columns=["Data", "Hora", "Multiplicador"])
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Historico")
    return buffer.getvalue()


def fechar_popups(page):
    """Fecha modais promocionais e banners que bloqueiam a tela da Bantubet."""
    seletores_fechar = [
        "button[aria-label='Close' i]",
        "button[class*='close' i]",
        ".modal button:has-text('×')",
        ".modal button:has-text('X')",
        "[role='dialog'] button",
        "svg[data-icon='xmark']",
    ]
    for _ in range(3):
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass

        for seletor in seletores_fechar:
            try:
                botoes = page.locator(seletor)
                for i in range(botoes.count()):
                    btn = botoes.nth(i)
                    if btn.is_visible():
                        btn.click(force=True, timeout=1000)
                        page.wait_for_timeout(500)
            except Exception:
                continue


def realizar_login_homepage(page, usuario: str, senha: str, placeholder_status) -> bool:
    """Acede à página inicial da Bantubet, faz login e aguarda a sessão autenticar."""
    placeholder_status.info("1/4 - A aceder à página inicial da Bantubet...")
    page.goto(HOME_URL, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(4000)

    placeholder_status.info("2/4 - A fechar pop-ups iniciais...")
    fechar_popups(page)
    page.wait_for_timeout(1000)

    placeholder_status.info("3/4 - A iniciar sessão na página inicial...")
    try:
        btn_entrar = page.locator(
            "button:has-text('Entrar'), a:has-text('Entrar'), [class*='login' i]:visible"
        ).first
        if btn_entrar.is_visible(timeout=5000):
            btn_entrar.click(force=True)
            page.wait_for_timeout(2000)

        campo_user = page.locator(
            "input[type='text']:visible, input[type='tel']:visible, input[name*='user' i]:visible"
        ).first
        campo_pass = page.locator("input[type='password']:visible").first

        if campo_user.is_visible(timeout=5000) and campo_pass.is_visible(timeout=5000):
            campo_user.fill(str(usuario))
            campo_pass.fill(str(senha))
            page.keyboard.press("Enter")

            # Aguarda até 15s pela confirmação de sessão (saldo em Kz ou desaparecimento do botão Entrar)
            for _ in range(15):
                page.wait_for_timeout(1000)
                if page.locator("text=/\\d+\\s*Kz/i").count() > 0 or not btn_entrar.is_visible():
                    break

            page.wait_for_timeout(2000)
            fechar_popups(page)
            return True
        else:
            placeholder_status.warning("Campos de login não apareceram na página inicial.")
            return False
    except Exception as e:
        placeholder_status.warning(f"Aviso durante o login na página inicial: {e}")
        return False


def iniciar_robo(placeholder_status, placeholder_metrica, placeholder_tabela, placeholder_download, placeholder_debug):
    usuario = st.secrets.get("BANTUBET_USER", "")
    senha = st.secrets.get("BANTUBET_PASS", "")
    proxy_server = st.secrets.get("PROXY_SERVER", "")

    if not usuario or not senha:
        placeholder_status.error("Configure BANTUBET_USER e BANTUBET_PASS nos Secrets do Streamlit.")
        return

    caminho_chromium = "/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None
    is_cloud = caminho_chromium is not None

    with sync_playwright() as p:
        launch_kwargs = {
            "headless": True if is_cloud else False,
            "args": [
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
            ],
        }
        if proxy_server:
            launch_kwargs["proxy"] = {"server": proxy_server}

        if is_cloud:
            launch_kwargs["executable_path"] = caminho_chromium
            browser = p.chromium.launch(**launch_kwargs)
        else:
            # No Mac, usa o Google Chrome real instalado para evitar bloqueio de client-config
            try:
                browser = p.chromium.launch(channel="chrome", **launch_kwargs)
            except Exception:
                browser = p.chromium.launch(**launch_kwargs)

        context = browser.new_context(
            viewport={"width": 1366, "height": 900},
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

        # Passo 1-3: Faz login primeiro na homepage para gerar token de sessão válido
        realizar_login_homepage(page, usuario, senha, placeholder_status)

        # Passo 4: Só agora navega para o Aviator com a sessão já autenticada
        placeholder_status.info("4/4 - Sessão iniciada! A abrir o jogo Aviator...")
        page.goto(AVIATOR_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(5000)
        fechar_popups(page)

        ciclo = 0
        while True:
            ciclo += 1
            try:
                if ciclo <= 3:
                    fechar_popups(page)

                # Verifica se o erro 'Retry limit of client config exceeded!' apareceu
                erro_config = False
                for frame in page.frames:
                    try:
                        if "Retry limit of client config exceeded" in frame.inner_text("body", timeout=800):
                            erro_config = True
                            break
                    except Exception:
                        pass

                if erro_config:
                    placeholder_status.error(
                        "Erro 'Retry limit of client config exceeded!' detectado. A renovar sessão na página inicial..."
                    )
                    page.screenshot(path="debug.png")
                    with placeholder_debug.container():
                        st.caption(f"Última verificação: {datetime.now().strftime('%H:%M:%S')} | URL: {page.url} | Frames: {len(page.frames)}")
                        st.image("debug.png", caption="Ecrã atual do navegador", use_container_width=True)

                    time.sleep(8)
                    realizar_login_homepage(page, usuario, senha, placeholder_status)
                    page.goto(AVIATOR_URL, wait_until="domcontentloaded", timeout=60000)
                    page.wait_for_timeout(5000)
                    continue

                frame_jogo = None
                for frame in page.frames:
                    if "spribe" in frame.url.lower() or "aviator" in frame.url.lower():
                        if frame.locator(".payouts-wrapper .payout").count() > 0:
                            frame_jogo = frame
                            break

                # Atualiza o diagnóstico visual a cada 5 ciclos
                if ciclo == 1 or ciclo % 5 == 0:
                    page.screenshot(path="debug.png")
                    with placeholder_debug.container():
                        st.caption(f"Última verificação: {datetime.now().strftime('%H:%M:%S')} | URL: {page.url} | Frames: {len(page.frames)}")
                        st.image("debug.png", caption="Ecrã atual do navegador", use_container_width=True)

                if frame_jogo:
                    placeholder_status.success("Conectado ao Aviator! A registar rondas em tempo real...")
                    textos = frame_jogo.locator(".payouts-wrapper .payout").all_inner_texts()
                    valores_atuais = []
                    for t in textos:
                        limpo = t.strip().lower().replace("x", "").replace(",", ".")
                        if limpo:
                            valores_atuais.append(float(limpo))

                    if valores_atuais:
                        novos = detectar_novos_valores(st.session_state.historico_anterior, valores_atuais)
                        if novos:
                            agora = datetime.now()
                            for valor in novos:
                                st.session_state.dados.append({
                                    "Data": agora.strftime("%Y-%m-%d"),
                                    "Hora": agora.strftime("%H:%M:%S"),
                                    })
