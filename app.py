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
MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

if "dados" not in st.session_state:
    st.session_state.dados = pd.read_excel(ARQUIVO_LOCAL).to_dict("records") if os.path.exists(ARQUIVO_LOCAL) else []
if "historico_anterior" not in st.session_state:
    st.session_state.historico_anterior = []


def detectar_novos_valores(anterior: list[float], atual: list[float]) -> list[float]:
    if not anterior:
        return [atual[0]] if atual else []
    if atual == anterior:
        return []
    for k in range(min(len(atual), len(anterior)), 0, -1):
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
    seletores = ["button[aria-label='Close' i]", "button[class*='close' i]", ".modal button:has-text('×')", ".modal button:has-text('X')", "[role='dialog'] button"]
    for _ in range(2):
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        for sel in seletores:
            try:
                botoes = page.locator(sel)
                for i in range(botoes.count()):
                    if botoes.nth(i).is_visible():
                        botoes.nth(i).click(force=True, timeout=800)
                        page.wait_for_timeout(300)
            except Exception:
                continue


def realizar_login_homepage(page, usuario: str, senha: str, placeholder_status) -> bool:
    placeholder_status.info("1/3 - A aceder à página inicial da Bantubet...")
    page.goto(HOME_URL, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(3500)
    fechar_popups(page)

    placeholder_status.info("2/3 - A autenticar conta Bantubet...")
    try:
        btn_entrar = page.locator("button:has-text('Entrar'), a:has-text('Entrar'), [class*='login' i]:visible").first
        if btn_entrar.is_visible(timeout=5000):
            btn_entrar.click(force=True)
            page.wait_for_timeout(1500)
        campo_user = page.locator("input[type='text']:visible, input[type='tel']:visible, input[name*='user' i]:visible").first
        campo_pass = page.locator("input[type='password']:visible").first
        if campo_user.is_visible(timeout=5000) and campo_pass.is_visible(timeout=5000):
            campo_user.fill(str(usuario))
            campo_pass.fill(str(senha))
            page.keyboard.press("Enter")
            for _ in range(15):
                page.wait_for_timeout(1000)
                if page.locator("text=/\\d+\\s*Kz/i").count() > 0 or not btn_entrar.is_visible():
                    break
            page.wait_for_timeout(1500)
            fechar_popups(page)
            return True
    except Exception as e:
        placeholder_status.warning(f"Aviso no login: {e}")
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
        args_leve = [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--disable-software-rasterizer",
            "--disable-extensions",
            "--single-process",
            "--no-zygote",
            "--disable-blink-features=AutomationControlled",
        ]
        launch_kwargs = {"headless": True, "args": args_leve}
        if proxy_server:
            launch_kwargs["proxy"] = {"server": proxy_server}
        if is_cloud:
            launch_kwargs["executable_path"] = caminho_chromium

        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(viewport={"width": 1024, "height": 768}, locale="pt-PT", timezone_id="Africa/Luanda")
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

        # Bloqueia imagens, vídeos e fontes pesadas para poupar memória RAM no Streamlit Cloud
        context.route("**/*", lambda route: route.abort() if route.request.resource_type in ["image", "media", "font"] else route.continue_())

        page = context.new_page()
        realizar_login_homepage(page, usuario, senha, placeholder_status)

        placeholder_status.info("3/3 - A abrir o jogo Aviator...")
        page.goto(AVIATOR_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)
        fechar_popups(page)

        ciclo = 0
        while True:
            ciclo += 1
            try:
                if page.is_closed():
                    placeholder_status.error("A página foi fechada por limite de memória do servidor. Reinicie a captura.")
                    break

                frame_jogo = None
                diagnostico_frames = []
                for idx, f in enumerate(page.frames):
                    diagnostico_frames.append(f"Frame {idx}: {f.url}")
                    try:
                        if ("spribe" in f.url.lower() or "aviator" in f.url.lower()) and f.locator(".payouts-wrapper .payout").count() > 0:
                            frame_jogo = f
                    except Exception as fe:
                        diagnostico_frames.append(f"Frame {idx} aviso: {fe}")

                if ciclo == 1 or ciclo % 5 == 0:
                    with placeholder_debug.container():
                        st.text("\n".join(diagnostico_frames))

                if frame_jogo:
                    placeholder_status.success("Conectado ao Aviator! A registar rondas em tempo real...")
                    textos = frame_jogo.locator(".payouts-wrapper .payout").all_inner_texts()
                    valores_atuais = [float(t.strip().lower().replace("x", "").replace(",", ".")) for t in textos if t.strip()]
                    if valores_atuais:
                        novos = detectar_novos_valores(st.session_state.historico_anterior, valores_atuais)
                        if novos:
                            agora = datetime.now()
                            for valor in novos:
                                st.session_state.dados.append({"Data": agora.strftime("%Y-%m-%d"), "Hora": agora.strftime("%H:%M:%S"), "Multiplicador": valor})
                            st.session_state.historico_anterior = valores_atuais
                            df_atual = pd.DataFrame(st.session_state.dados)
                            df_atual.to_excel(ARQUIVO_LOCAL, index=False)
                            placeholder_metrica.metric("Rondas Capturadas", len(st.session_state.dados), f"Última: {novos[-1]}x")
                            placeholder_tabela.dataframe(df_atual.iloc[::-1], use_container_width=True)
                            placeholder_download.download_button(label=f"Baixar Excel ({len(st.session_state.dados)} registos)", data=gerar_excel_bytes(st.session_state.dados), file_name=ARQUIVO_LOCAL, mime=MIME_XLSX, key=f"dl_{ciclo}_{len(st.session_state.dados)}")
                else:
                    placeholder_status.warning(f"A aguardar barra de histórico do Aviator... (Ciclo {ciclo})")

                time.sleep(2)
            except Exception as e:
                if "closed" in str(e).lower():
                    placeholder_status.error("Conexão do navegador encerrada pelo servidor (limite de memória RAM). Execute localmente no MacBook para estabilidade contínua.")
                    break
                placeholder_status.error(f"Erro durante a leitura: {e}")
                time.sleep(3)


col1, col2, col3 = st.columns([1, 1, 2])
with col1:
    iniciar = st.button("▶ Iniciar Captura", type="primary")
with col2:
    placeholder_download = st.empty()
    placeholder_download.download_button(label=f"Baixar Excel ({len(st.session_state.dados)} registos)", data=gerar_excel_bytes(st.session_state.dados), file_name=ARQUIVO_LOCAL, mime=MIME_XLSX, key="dl_inicial")
with col3:
    placeholder_metrica = st.empty()
    placeholder_metrica.metric("Rondas Capturadas", len(st.session_state.dados))

placeholder_status = st.empty()
placeholder_tabela = st.empty()
if st.session_state.dados:
    placeholder_tabela.dataframe(pd.DataFrame(st.session_state.dados).iloc[::-1], use_container_width=True)

with st.expander("Diagnóstico do Aviator", expanded=True):
    placeholder_debug = st.empty()

if iniciar:
    iniciar_robo(placeholder_status, placeholder_metrica, placeholder_tabela, placeholder_download, placeholder_debug)
