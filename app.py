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
                        page.wait_for_timeout(400)
            except Exception:
                continue


def verificar_erro_client_config(page) -> bool:
    """Verifica se o erro 'Retry limit of client config exceeded' apareceu na página ou nos iframes."""
    try:
        if page.locator("text=Retry limit of client config exceeded").count() > 0:
            return True
        for frame in page.frames:
            if frame.locator("text=Retry limit of client config exceeded").count() > 0:
                return True
    except Exception:
        pass
    return False


def iniciar_robo(placeholder_status, placeholder_metrica, placeholder_tabela, placeholder_download, placeholder_debug):
    usuario = st.secrets.get("BANTUBET_USER", "")
    senha = st.secrets.get("BANTUBET_PASS", "")
    proxy_server = st.secrets.get("PROXY_SERVER", "")

    if not usuario or not senha:
        placeholder_status.error("Configure BANTUBET_USER e BANTUBET_PASS nos Secrets do Streamlit.")
        return

    caminho_chromium = "/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None
    proxy_config = {"server": proxy_server} if proxy_server else None

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            executable_path=caminho_chromium,
            proxy=proxy_config,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1366, "height": 900},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            locale="pt-PT",
            timezone_id="Africa/Luanda",
        )
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = context.new_page()

        placeholder_status.info("1/4 - A aceder à Bantubet...")
        page.goto("https://www.bantubet.co.ao", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)

        placeholder_status.info("2/4 - A fechar pop-ups promocionais...")
        fechar_popups(page)
        page.wait_for_timeout(1000)

        placeholder_status.info("3/4 - A preencher dados de login...")
        try:
            btn_entrar = page.locator("button:has-text('Entrar'), a:has-text('Entrar'), [class*='login' i]:visible").first
            if btn_entrar.is_visible():
                btn_entrar.click(force=True)
                page.wait_for_timeout(2000)

            campo_user = page.locator("input[type='text']:visible, input[type='tel']:visible, input[name*='user' i]:visible").first
            campo_pass = page.locator("input[type='password']:visible").first

            if campo_user.is_visible() and campo_pass.is_visible():
                campo_user.fill(str(usuario))
                campo_pass.fill(str(senha))
                page.keyboard.press("Enter")
                page.wait_for_timeout(5000)
                fechar_popups(page)
        except Exception as e:
            placeholder_status.warning(f"Aviso no login: {e}")

        placeholder_status.info("4/4 - A abrir o jogo Aviator...")
        page.goto("https://www.bantubet.co.ao/pt/casino/game-view/806666/aviator", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)
        fechar_popups(page)

        ciclo = 0
        tentativas_recuperacao = 0

        while True:
            ciclo += 1
            try:
                if ciclo <= 3:
                    fechar_popups(page)

                frame_jogo = None
                for frame in page.frames:
                    if "spribe" in frame.url.lower() or "aviator" in frame.url.lower():
                        if frame.locator(".payouts-wrapper .payout").count() > 0:
                            frame_jogo = frame
                            break

                # Deteta e tenta recuperar do erro "Retry limit of client config exceeded!"
                if not frame_jogo and verificar_erro_client_config(page):
                    if tentativas_recuperacao < 3:
                        tentativas_recuperacao += 1
                        placeholder_status.warning(
                            f"Erro 'Retry limit of client config exceeded' detetado. A reiniciar sessão do jogo ({tentativas_recuperacao}/3)..."
                        )
                        # Tenta clicar no card do Aviator na barra lateral ou recarregar o URL do jogo
                        card_lateral = page.locator("img[alt*='Aviator' i], a[href*='aviator' i]").first
                        if card_lateral.is_visible():
                            card_lateral.click(force=True)
                        else:
                            page.goto("https://www.bantubet.co.ao/pt/casino/game-view/806666/aviator", wait_until="domcontentloaded")
                        page.wait_for_timeout(7000)
                        continue
                    else:
                        placeholder_status.error(
                            "Bloqueio de IP da Spribe ('Retry limit of client config exceeded!'): o provedor do jogo bloqueou o IP deste servidor cloud. "
                            "Execute este script localmente no seu computador (com IP de Angola) ou configure um proxy angolano em PROXY_SERVER nos Secrets."
                        )

                if ciclo == 1 or ciclo % 5 == 0:
                    page.screenshot(path="debug.png")
                    with placeholder_debug.container():
                        st.caption(f"Última verificação: {datetime.now().strftime('%H:%M:%S')} | URL: {page.url} | Frames: {len(page.frames)}")
                        st.image("debug.png", caption="Ecrã atual do navegador no servidor", use_container_width=True)

                if frame_jogo:
                    tentativas_recuperacao = 0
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
                                    "Multiplicador": valor,
                                })
                            st.session_state.historico_anterior = valores_atuais

                            df_atual = pd.DataFrame(st.session_state.dados)
                            df_atual.to_excel(ARQUIVO_LOCAL, index=False)

                            placeholder_metrica.metric("Rondas Capturadas", len(st.session_state.dados), f"Última: {novos[-1]}x")
                            placeholder_tabela.dataframe(df_atual.iloc[::-1], use_container_width=True)
                            placeholder_download.download_button(
                                label=f"Baixar Excel ({len(st.session_state.dados)} registos)",
                                data=gerar_excel_bytes(st.session_state.dados),
                                file_name="historico_aviator.xlsx",
                                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            )
                            
                            
