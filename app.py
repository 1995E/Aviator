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


def iniciar_robo(placeholder_status, placeholder_metrica, placeholder_tabela, placeholder_download, placeholder_debug):
    usuario = st.secrets.get("BANTUBET_USER", "")
    senha = st.secrets.get("BANTUBET_PASS", "")

    if not usuario or not senha:
        placeholder_status.error("Configure BANTUBET_USER e BANTUBET_PASS nos Secrets do Streamlit.")
        return

    caminho_chromium = "/usr/bin/chromium" if os.path.exists("/usr/bin/chromium") else None

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            executable_path=caminho_chromium,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
        )
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()

        placeholder_status.info("1/3 - A aceder à Bantubet...")
        page.goto("https://bantubet.co.ao", wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)

        # 1. Tenta fazer login
        placeholder_status.info("2/3 - A preencher dados de login...")
        try:
            btn_entrar = page.locator("button:has-text('Entrar'), a:has-text('Entrar')").first
            if btn_entrar.is_visible():
                btn_entrar.click()
                page.wait_for_timeout(1500)

            campo_user = page.locator("input[type='text']:visible, input[type='tel']:visible").first
            campo_pass = page.locator("input[type='password']:visible").first

            if campo_user.is_visible() and campo_pass.is_visible():
                campo_user.fill(str(usuario))
                campo_pass.fill(str(senha))
                page.keyboard.press("Enter")
                page.wait_for_timeout(5000)
            else:
                placeholder_status.warning("Campos de login não encontrados no ecrã inicial.")
        except Exception as e:
            placeholder_status.warning(f"Erro ao tentar login: {e}")

        # 2. Tenta abrir o jogo Aviator
        placeholder_status.info("3/3 - A abrir o jogo Aviator...")
        abriu = False
        for seletor in ["a[href*='aviator' i]", "img[alt*='Aviator' i]", "text=Aviator"]:
            try:
                el = page.locator(seletor).first
                if el.is_visible():
                    el.click()
                    abriu = True
                    break
            except Exception:
                continue

        if not abriu:
            page.goto("https://bantubet.co.ao", wait_until="domcontentloaded", timeout=60000)

        page.wait_for_timeout(5000)

        ciclo = 0
        while True:
            ciclo += 1
            try:
                frame_jogo = None
                urls_frames = []

                for frame in page.frames:
                    urls_frames.append(frame.url)
                    if "spribe" in frame.url.lower() or "aviator" in frame.url.lower():
                        if frame.locator(".payouts-wrapper .payout").count() > 0:
                            frame_jogo = frame
                            break

                # Atualiza o painel de diagnóstico visual a cada 5 ciclos (~10 segundos)
                if ciclo == 1 or ciclo % 5 == 0:
                    page.screenshot(path="debug.png")
                    with placeholder_debug.container():
                        st.caption(f"Última verificação: {datetime.now().strftime('%H:%M:%S')} | URL: {page.url}")
                        st.image("debug.png", caption="Ecrã atual do navegador no servidor", use_container_width=True)

                if frame_jogo:
                    placeholder_status.success("Conectado ao Aviator! A aguardar novas rondas...")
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

                            # Guarda cópia local e atualiza ecrã
                            df_atual = pd.DataFrame(st.session_state.dados)
                            df_atual.to_excel(ARQUIVO_LOCAL, index=False)

                            placeholder_metrica.metric("Rondas Capturadas", len(st.session_state.dados), f"Última: {novos[-1]}x")
                            placeholder_tabela.dataframe(df_atual.iloc[::-1], use_container_width=True)
                            placeholder_download.download_button(
                                label=f"Baixar Excel ({len(st.session_state.dados)} registos)",
                                data=gerar_excel_bytes(st.session_state.dados),
                                file_name="historico_aviator.xlsx",
                                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                key=f"dl_{ciclo}_{len(st.session_state.dados)}",
                            )
                else:
                    placeholder_status.warning(
                        f"A aguardar o carregamento da barra de histórico do Aviator... (Ciclo {ciclo}). "
                        "Verifique a imagem de diagnóstico abaixo para confirmar se o login foi concluído."
                    )

                time.sleep(2)

            except Exception as e:
                placeholder_status.error(f"Erro durante a leitura: {e}")
                time.sleep(3)


# Layout da interface
col1, col2, col3 = st.columns([1, 1, 2])
with col1:
    iniciar = st.button("Iniciar Captura", type="primary")
with col2:
    placeholder_download = st.empty()
    placeholder_download.download_button(
        label=f"Baixar Excel ({len(st.session_state.dados)} registos)",
        data=gerar_excel_bytes(st.session_state.dados),
        file_name="historico_aviator.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key="dl_inicial",
    )
with col3:
    placeholder_metrica = st.empty()
    placeholder_metrica.metric("Rondas Capturadas", len(st.session_state.dados))

placeholder_status = st.empty()
placeholder_tabela = st.empty()

if st.session_state.dados:
    placeholder_tabela.dataframe(pd.DataFrame(st.session_state.dados).iloc[::-1], use_container_width=True)

with st.expander("Diagnóstico Visual do Servidor (Ecrã do Navegador)", expanded=True):
    placeholder_debug = st.empty()

if iniciar:
    iniciar_robo(placeholder_status, placeholder_metrica, placeholder_tabela, placeholder_download, placeholder_debug)
