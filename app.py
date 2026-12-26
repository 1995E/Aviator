import os
import io
import re
from datetime import datetime

import pandas as pd
import streamlit as st
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

st.set_page_config(
    page_title="Robô Aviator - Bantubet",
    layout="wide"
)

st.title("Extrator de Histórico Aviator → Excel")

ARQUIVO_LOCAL = "historico_aviator.xlsx"
URL_BANTUBET = "https://bantubet.co.ao"

INTERVALO_CAPTURA = 3

COLUNAS = ["Data", "Hora", "Multiplicador"]


# ============================================================
# ESTADO DA APLICAÇÃO
# ============================================================

if "dados" not in st.session_state:

    if os.path.exists(ARQUIVO_LOCAL):
        try:
            df = pd.read_excel(ARQUIVO_LOCAL)
            st.session_state.dados = df.to_dict("records")
        except Exception:
            st.session_state.dados = []
    else:
        st.session_state.dados = []


if "historico_anterior" not in st.session_state:
    st.session_state.historico_anterior = []


if "capturando" not in st.session_state:
    st.session_state.capturando = False


if "status_robo" not in st.session_state:
    st.session_state.status_robo = "Aguardando inicialização."


if "diagnostico" not in st.session_state:
    st.session_state.diagnostico = ""


if "browser_manager" not in st.session_state:
    st.session_state.browser_manager = None


if "browser" not in st.session_state:
    st.session_state.browser = None


if "context" not in st.session_state:
    st.session_state.context = None


if "page" not in st.session_state:
    st.session_state.page = None


# ============================================================
# NORMALIZAÇÃO DOS MULTIPLICADORES
# ============================================================

def converter_multiplicador(texto):

    texto = str(texto).strip().lower()

    texto = texto.replace("×", "x")
    texto = texto.replace(",", ".")

    resultado = re.search(
        r"(\d+(?:\.\d+)?)\s*x?",
        texto
    )

    if not resultado:
        return None

    try:
        valor = float(resultado.group(1))

        if valor <= 0:
            return None

        return valor

    except ValueError:
        return None


# ============================================================
# DETEÇÃO DE NOVAS RONDAS
# ============================================================

def detectar_novos_valores(anterior, atual):

    if not atual:
        return []

    if not anterior:
        return [atual[0]]

    if atual == anterior:
        return []

    # A barra apresenta os valores mais recentes primeiro.
    # Procura a maior sobreposição entre o início do histórico
    # anterior e o fim da sequência de novos valores.

    for novos_count in range(len(atual)):

        sobreposicao = min(
            len(atual) - novos_count,
            len(anterior)
        )

        if sobreposicao <= 0:
            continue

        if (
            atual[novos_count:novos_count + sobreposicao]
            == anterior[:sobreposicao]
        ):
            return list(reversed(atual[:novos_count]))

    # Sem sobreposição, não é possível determinar com
    # segurança quantas rondas ocorreram.
    # Evita inventar registos.

    return []


# ============================================================
# EXCEL
# ============================================================

def gerar_excel_bytes(lista_dados):

    if lista_dados:
        df = pd.DataFrame(lista_dados)
    else:
        df = pd.DataFrame(columns=COLUNAS)

    buffer = io.BytesIO()

    with pd.ExcelWriter(
        buffer,
        engine="openpyxl"
    ) as writer:

        df.to_excel(
            writer,
            index=False,
            sheet_name="Historico"
        )

    return buffer.getvalue()


def guardar_historico():

    df = pd.DataFrame(
        st.session_state.dados,
        columns=COLUNAS
    )

    df.to_excel(
        ARQUIVO_LOCAL,
        index=False
    )


# ============================================================
# FECHAR POPUPS
# ============================================================

def fechar_popups(page):

    seletores = [
        "button[aria-label='Close' i]",
        "button[class*='close' i]",
        ".modal button:has-text('×')",
        ".modal button:has-text('X')"
    ]

    try:
        page.keyboard.press("Escape")
    except Exception:
        pass

    for seletor in seletores:

        try:
            botoes = page.locator(seletor)

            for i in range(min(botoes.count(), 5)):

                botao = botoes.nth(i)

                if botao.is_visible():
                    botao.click(
                        timeout=1000
                    )

        except Exception:
            continue


# ============================================================
# INICIALIZAÇÃO DO NAVEGADOR
# ============================================================

def iniciar_navegador():

    usuario = st.secrets.get(
        "BANTUBET_USER",
        ""
    )

    senha = st.secrets.get(
        "BANTUBET_PASS",
        ""
    )

    if not usuario or not senha:

        st.session_state.status_robo = (
            "Configure BANTUBET_USER e "
            "BANTUBET_PASS nos Secrets."
        )

        return False

    try:

        manager = sync_playwright().start()

        caminho_chromium = (
            "/usr/bin/chromium"
            if os.path.exists("/usr/bin/chromium")
            else None
        )

        browser = manager.chromium.launch(
            headless=True,
            executable_path=caminho_chromium,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu"
            ]
        )

        context = browser.new_context(
            viewport={
                "width": 1366,
                "height": 900
            }
        )

        page = context.new_page()

        st.session_state.browser_manager = manager
        st.session_state.browser = browser
        st.session_state.context = context
        st.session_state.page = page

        st.session_state.status_robo = (
            "A abrir Bantubet..."
        )

        page.goto(
            URL_BANTUBET,
            wait_until="domcontentloaded",
            timeout=60000
        )

        fechar_popups(page)

        # LOGIN

        st.session_state.status_robo = (
            "A verificar formulário de login..."
        )

        botao_login = page.locator(
            "button:has-text('Entrar'), "
            "a:has-text('Entrar')"
        ).first

        try:
            if botao_login.is_visible(
                timeout=5000
            ):
                botao_login.click(
                    timeout=5000
                )
        except Exception:
            pass

        campo_usuario = page.locator(
            "input[type='text']:visible, "
            "input[type='tel']:visible"
        ).first

        campo_senha = page.locator(
            "input[type='password']:visible"
        ).first

        try:

            campo_usuario.wait_for(
                state="visible",
                timeout=10000
            )

            campo_senha.wait_for(
                state="visible",
                timeout=10000
            )

            campo_usuario.fill(
                str(usuario)
            )

            campo_senha.fill(
                str(senha)
            )

            campo_senha.press("Enter")

            page.wait_for_timeout(4000)

            fechar_popups(page)

        except PlaywrightTimeoutError:

            st.session_state.status_robo = (
                "Formulário de login não encontrado. "
                "Verifique se a sessão já está autenticada."
            )

        # ABRIR AVIATOR

        st.session_state.status_robo = (
            "A procurar o jogo Aviator..."
        )

        seletores_aviator = [
            "a[href*='aviator' i]",
            "img[alt*='aviator' i]",
            "span:has-text('Aviator')"
        ]

        abriu = False

        for seletor in seletores_aviator:

            try:

                elemento = page.locator(
                    seletor
                ).first

                if elemento.is_visible(
                    timeout=3000
                ):

                    elemento.click(
                        timeout=5000
                    )

                    abriu = True

                    break

            except Exception:
                continue

        if not abriu:

            st.session_state.status_robo = (
                "Não foi possível localizar "
                "automaticamente o jogo Aviator."
            )

            return False

        page.wait_for_timeout(5000)

        st.session_state.status_robo = (
            "A verificar carregamento do Aviator..."
        )

        return True

    except Exception as erro:

        st.session_state.status_robo = (
            f"Erro ao iniciar navegador: {erro}"
        )

        fechar_navegador()

        return False


# ============================================================
# IDENTIFICAR FRAME DO JOGO
# ============================================================

def localizar_frame_aviator(page):

    diagnostico = []

    frame_encontrado = None

    for indice, frame in enumerate(page.frames):

        try:

            url = frame.url

            diagnostico.append(
                f"Frame {indice}: {url}"
            )

            if (
                "aviator" in url.lower()
                or "spribe" in url.lower()
            ):

                quantidade = frame.locator(
                    ".payouts-wrapper .payout"
                ).count()

                if quantidade > 0:

                    frame_encontrado = frame

                    break

        except Exception as erro:

            diagnostico.append(
                f"Frame {indice}: erro {erro}"
            )

    return frame_encontrado, diagnostico


# ============================================================
# DETETAR ERROS DE CARREGAMENTO
# ============================================================

def verificar_erro_jogo(page):

    mensagens = [
        "Retry limit of client config exceeded",
        "Failed to load",
        "Connection error",
        "Network error"
    ]

    for frame in page.frames:

        try:

            texto = frame.locator(
                "body"
            ).inner_text(
                timeout=2000
            )

            for mensagem in mensagens:

                if mensagem.lower() in texto.lower():

                    return mensagem

        except Exception:
            continue

    return None


# ============================================================
# CAPTURA DE MULTIPLICADORES
# ============================================================

def capturar_rondas():

    page = st.session_state.page

    if page is None:
        return

    try:

        if page.is_closed():

            st.session_state.status_robo = (
                "O navegador foi encerrado."
            )

            st.session_state.capturando = False

            return

        erro_jogo = verificar_erro_jogo(page)

        if erro_jogo:

            st.session_state.status_robo = (
                "Erro no carregamento do Aviator: "
                f"{erro_jogo}. "
                "Verifique a sessão e a conectividade "
                "do servidor."
            )

            st.session_state.capturando = False

            return

        frame, diagnostico = localizar_frame_aviator(
            page
        )

        st.session_state.diagnostico = "\n".join(
            diagnostico
        )

        if frame is None:

            st.session_state.status_robo = (
                "A aguardar histórico do Aviator. "
                "O iframe ainda não disponibiliza "
                "os multiplicadores."
            )

            return

        textos = frame.locator(
            ".payouts-wrapper .payout"
        ).all_inner_texts()

        valores = []

        for texto in textos:

            valor = converter_multiplicador(
                texto
            )

            if valor is not None:
                valores.append(valor)

        if not valores:

            st.session_state.status_robo = (
                "Frame encontrado, mas sem "
                "multiplicadores disponíveis."
            )

            return

        anterior = (
            st.session_state.historico_anterior
        )

        novos = detectar_novos_valores(
            anterior,
            valores
        )

        # Atualiza a referência mesmo quando
        # não existe sobreposição suficiente.

        st.session_state.historico_anterior = (
            valores.copy()
        )

        if novos:

            agora = datetime.now()

            for valor in novos:

                st.session_state.dados.append({

                    "Data": agora.strftime(
                        "%Y-%m-%d"
                    ),

                    "Hora": agora.strftime(
                        "%H:%M:%S"
                    ),

                    "Multiplicador": valor

                })

            guardar_historico()

            st.session_state.status_robo = (
                f"Captura ativa. "
                f"{len(novos)} nova(s) ronda(s). "
                f"Último multiplicador: "
                f"{novos[-1]}x"
            )

        else:

            st.session_state.status_robo = (
                "Conectado ao histórico. "
                "A aguardar novas rondas..."
            )

    except Exception as erro:

        st.session_state.status_robo = (
            f"Erro na captura: {erro}"
        )


# ============================================================
# FECHAR NAVEGADOR
# ============================================================

def fechar_navegador():

    for nome in [
        "context",
        "browser",
        "browser_manager"
    ]:

        objeto = st.session_state.get(nome)

        if objeto is not None:

            try:
                if nome == "browser_manager":
                    objeto.stop()
                else:
                    objeto.close()
            except Exception:
                pass

            st.session_state[nome] = None

    st.session_state.page = None


# ============================================================
# CONTROLOS
# ============================================================

col1, col2, col3 = st.columns(
    [1, 1, 2]
)

with col1:

    iniciar = st.button(
        "▶ Iniciar Captura",
        type="primary",
        disabled=st.session_state.capturando,
        use_container_width=True
    )

with col2:

    parar = st.button(
        "■ Parar Captura",
        disabled=not st.session_state.capturando,
        use_container_width=True
    )

with col3:

    st.metric(
        "Rondas Capturadas",
        len(st.session_state.dados)
    )


if iniciar:

    sucesso = iniciar_navegador()

    if sucesso:

        st.session_state.capturando = True

    st.rerun()


if parar:

    st.session_state.capturando = False

    fechar_navegador()

    st.session_state.status_robo = (
        "Captura interrompida."
    )

    st.rerun()


# ============================================================
# STATUS
# ============================================================

st.info(
    st.session_state.status_robo
)


# ============================================================
# CAPTURA PERIÓDICA
# ============================================================

@st.fragment(
    run_every=f"{INTERVALO_CAPTURA}s"
)
def monitorar():

    if not st.session_state.capturando:
        return

    capturar_rondas()

    st.caption(
        "Última verificação: "
        + datetime.now().strftime(
            "%H:%M:%S"
        )
    )

    st.write(
        st.session_state.status_robo
    )


monitorar()


# ============================================================
# HISTÓRICO
# ============================================================

st.subheader(
    "Histórico de Multiplicadores"
)

if st.session_state.dados:

    df = pd.DataFrame(
        st.session_state.dados
    )

    st.dataframe(
        df.iloc[::-1],
        use_container_width=True,
        hide_index=True
    )

else:

    st.info(
        "Nenhuma ronda registada."
    )


# ============================================================
# DOWNLOAD EXCEL
# ============================================================

st.download_button(

    label=(
        "📥 Baixar Excel "
        f"({len(st.session_state.dados)} registos)"
    ),

    data=gerar_excel_bytes(
        st.session_state.dados
    ),

    file_name="historico_aviator.xlsx",

    mime=(
        "application/vnd.openxmlformats-officedocument."
        "spreadsheetml.sheet"
    ),

    use_container_width=True
)


# ============================================================
# DIAGNÓSTICO
# ============================================================

with st.expander(
    "Diagnóstico do Aviator",
    expanded=False
):

    st.text(
        st.session_state.diagnostico
        or "Sem diagnóstico disponível."
    )

    page = st.session_state.page

    if page is not None:

        try:

            if not page.is_closed():

                st.write(
                    "URL atual:",
                    page.url
                )

                st.write(
                    "Quantidade de frames:",
                    len(page.frames)
                )

                imagem = page.screenshot(
                    full_page=False
                )

                st.image(
                    imagem,
                    caption="Ecrã do navegador",
                    use_container_width=True
                )

        except Exception as erro:

            st.warning(
                f"Diagnóstico indisponível: {erro}"
            )


# ============================================================
# AVISO
# ============================================================

st.caption(
    "Os dados são recolhidos apenas quando "
    "o histórico do jogo está acessível. "
    "O sistema não prevê resultados futuros."
)
