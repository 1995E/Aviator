import time
import os
import re
import pandas as pd
from datetime import datetime
from playwright.sync_api import sync_playwright

CSV_FILE = "historico_aviator.csv"
STATUS_FILE = "status.txt"

# Credenciais via variáveis de ambiente ou Streamlit Secrets
PHONE = os.getenv("BANTUBET_USER", "SEU_TELEFONE_AQUI")
PASSWORD = os.getenv("BANTUBET_PASS", "SUA_SENHA_AQUI")

def atualizar_status(msg):
    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")

def salvar_novos_multiplicadores(lista_atual):
    if not lista_atual:
        return

    # O primeiro elemento da barra à esquerda é sempre a última ronda que acabou de encerrar
    ultimo_valor = lista_atual[0]

    if os.path.exists(CSV_FILE):
        df = pd.read_csv(CSV_FILE)
        # Evita gravar duplicados seguidos caso não tenha havido nova ronda
        if not df.empty and df.iloc[0]["Multiplicador"] == ultimo_valor:
            return
    else:
        df = pd.DataFrame(columns=["Data_Hora", "Multiplicador"])

    novo_registo = pd.DataFrame([{
        "Data_Hora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "Multiplicador": ultimo_valor
    }])

    df = pd.concat([novo_registo, df], ignore_index=True)
    df.to_csv(CSV_FILE, index=False)

def run():
    atualizar_status("A iniciar navegador...")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(viewport={"width": 1366, "height": 768})
        page = context.new_page()

        try:
            atualizar_status("A aceder à Bantubet...")
            page.goto("https://bantubet.co.ao", timeout=60000)
            page.wait_for_timeout(4000)

            # 1. Realizar Login
            atualizar_status("A efetuar login...")
            btn_entrar = page.locator("button:has-text('Entrar'), a:has-text('Entrar')").first
            if btn_entrar.is_visible():
                btn_entrar.click()
                page.wait_for_timeout(2000)

            # Preenche os campos visíveis do modal de login
            campo_user = page.locator("input[type='text']:visible, input[type='tel']:visible").first
            campo_pass = page.locator("input[type='password']:visible").first

            campo_user.fill(PHONE)
            campo_pass.fill(PASSWORD)
            campo_pass.press("Enter")
            page.wait_for_timeout(5000)

            # 2. Abrir o jogo Aviator
            atualizar_status("A abrir o jogo Aviator...")
            page.goto("https://bantubet.co.ao", timeout=60000)
            page.wait_for_timeout(8000)

            # 3. Localizar o iframe da Spribe
            aviator_frame = None
            for tentativa in range(15):
                for frame in page.frames:
                    if "spribe" in frame.url.lower() or "aviator" in frame.url.lower():
                        if frame != page.main_frame:
                            aviator_frame = frame
                            break
                if aviator_frame:
                    break
                page.wait_for_timeout(2000)

            if not aviator_frame:
                page.screenshot(path="debug.png")
                atualizar_status("Erro: Iframe do Aviator não encontrado. Veja debug.png.")
                return

            atualizar_status("Conectado ao Aviator! A monitorizar rondas...")

            # 4. Loop contínuo de extração da barra de histórico
            while True:
                page.screenshot(path="debug.png")
                # Extrai todos os textos que seguem o padrão de multiplicador (ex: 3.53x, 22.07x)
                textos = aviator_frame.locator("div, span").all_inner_texts()
                multiplicadores = []

                for t in textos:
                    t_limpo = t.strip()
                    if re.match(r"^\d+\.\d{2}x$", t_limpo):
                        valor_num = float(t_limpo.replace("x", ""))
                        multiplicadores.append(valor_num)

                # Filtra os primeiros 15 valores correspondentes à barra superior
                barra_topo = multiplicadores[:15]
                if barra_topo:
                    salvar_novos_multiplicadores(barra_topo)
                    atualizar_status(f"Ativo | Último multiplicador capturado: {barra_topo[0]}x")

                time.sleep(3)

        except Exception as e:
            page.screenshot(path="debug.png")
            atualizar_status(f"Erro durante execução: {str(e)}")
        finally:
            browser.close()

if __name__ == "__main__":
    run()
