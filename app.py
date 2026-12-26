import os
import io
import time
from datetime import datetime
import pandas as pd
import streamlit as st
from playwright.sync_api import sync_playwright

st.set_page_config(page_title="Robô Aviator - Bantubet", layout="wide")
st.title("Extrator de Histórico Aviator -> Excel")

if "dados" not in st.session_state:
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
    df = pd.DataFrame(lista_dados)
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Historico")
    return buffer.getvalue()


def iniciar_robo(placeholder_tabela, placeholder_status, placeholder_download):
    usuario = st.secrets.get("BANTUBET_USER", "")
    senha = st.secrets.get("BANTUBET_PASS", "")

    if not usuario or not senha:
        st.error("Configure BANTUBET_USER e BANTUBET_PASS nos Secrets do Streamlit.")
        return

    # Localiza o Chromium instalado via packages.txt no Streamlit Cloud
    caminho_chromium = "/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None

    with sync_playwright() as p:
        launch_args = [
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
        ]
        browser = p.chromium.launch(
            headless=True,
            executable_path=caminho_chromium,
            args=launch_args,
        )
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()

        placeholder_status.info("A aceder à Bantubet...")
        page.goto("https://bantubet.co.ao", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)

        # Tenta abrir o modal de login e preencher os campos
        try:
            btn_entrar = page.locator("button:has-text('Entrar'), a:has-text('Entrar')").first
            if btn_entrar.is_visible():
                btn_entrar.click()
                page.wait_for_timeout(1500)

            campo_user = page.locator("input[type='text']:visible, input[type='tel']:visible").first
            campo_pass = page.locator("input[type='password']:visible").first

            if campo_user.is_visible() and campo_pass.is_visible():
                campo_user.fill(usuario)
                campo_pass.fill(senha)
                page.keyboard.press("Enter")
                placeholder_status.info("Login enviado. A aguardar carregamento...")
                page.wait_for_timeout(5000)
        except Exception as e:
            placeholder_status.warning(f"Aviso no login automático: {e}")

        # Tenta abrir o jogo Aviator
        for seletor in ["a[href*='aviator' i]", "img[alt*='Aviator' i]", "text=Aviator"]:
            try:
                el = page.locator(seletor).first
                if el.is_visible():
                    el.click()
                    break
            except Exception:
                continue

        placeholder_status.success("A monitorizar o jogo Aviator em tempo real...")

        while True:
            try:
                frame_jogo = None
                for frame in page.frames:
                    if "spribe" in frame.url.lower() or "aviator" in frame.url.lower():
                        if frame.locator(".payouts-wrapper .payout").count() > 0:
                            frame_jogo = frame
                            break

                if frame_jogo:
                    textos = frame_jogo.locator(".payouts-wrapper .payout").all_inner_texts()
                    valores_atuais = []
                    for t in textos:
                        limpo = t.strip().lower().replace("x", "").replace(",", ".")
                        if limpo:
                            valores_atuais.append(float(limpo))

                    if valores_atuais:
                        novos = detectar_novos_valores(
                            st.session_state.historico_anterior, valores_atuais
                        )
                        if novos:
                            agora = datetime.now()
                            for valor in novos:
                                st.session_state.dados.append({
                                    "Data": agora.strftime("%Y-%m-%d"),
                                    "Hora": agora.strftime("%H:%M:%S"),
                                    "Multiplicador": valor,
                                })
                            st.session_state.historico_anterior = valores_atuais

                            # Atualiza tabela e botão de download no ecrã
                            df_atual = pd.DataFrame(st.session_state.dados)
                            placeholder_tabela.dataframe(df_atual.iloc[::-1], use_container_width=True)
                            placeholder_download.download_button(
                                label="Baixar Ficheiro Excel (.xlsx)",
                                data=gerar_excel_bytes(st.session_state.dados),
                                file_name="historico_aviator.xlsx",
                                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                key=f"dl_{len(st.session_state.dados)}",
                            )

                time.sleep(2)

            except Exception as e:
                placeholder_status.warning(f"A aguardar dados do jogo... ({e})")
                time.sleep(3)


col1, col2 = st.columns([1, 3])
with col1:
    iniciar = st.button("Iniciar Captura", type="primary")
    placeholder_download = st.empty()
with col2:
    placeholder_status = st.empty()

placeholder_tabela = st.empty()

if iniciar:
    iniciar_robo(placeholder_tabela, placeholder_status, placeholder_download)
