import time
import os
import re
import json
import shutil
import subprocess
import sys
import pandas as pd
from datetime import datetime
from playwright.sync_api import sync_playwright

CSV_FILE = "historico_aviator.csv"
STATUS_FILE = "status.txt"
IDS_FILE = "rondas_processadas.json"
STATE_FILE = "ultima_sequencia.json"

PHONE = os.getenv("BANTUBET_USER", "")
PASSWORD = os.getenv("BANTUBET_PASS", "")

def atualizar_status(msg):
    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")

def carregar_ids():
    if os.path.exists(IDS_FILE):
        try:
            with open(IDS_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()

def salvar_id(round_id, ids_set):
    ids_set.add(str(round_id))
    lista = list(ids_set)[-500:]
    with open(IDS_FILE, "w", encoding="utf-8") as f:
        json.dump(lista, f)

def gravar_multiplicador(valor, round_id=None):
    if os.path.exists(CSV_FILE):
        df = pd.read_csv(CSV_FILE)
    else:
        df = pd.DataFrame(columns=["Data_Hora", "Multiplicador", "ID_Ronda"])

    novo_registo = pd.DataFrame([{
        "Data_Hora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "Multiplicador": float(valor),
        "ID_Ronda": str(round_id) if round_id else "DOM"
    }])

    df = pd.concat([novo_registo, df], ignore_index=True)
    df.to_csv(CSV_FILE, index=False)
    atualizar_status(f"Capturado: {valor}x (ID: {round_id or 'Visual'})")

def processar_sequencia_dom(barra_atual):
    if not barra_atual:
        return

    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                barra_anterior = json.load(f)
        except Exception:
            barra_anterior = []
    else:
        barra_anterior = []

    if barra_atual == barra_anterior:
        return

    novos_valores = []
    if not barra_anterior:
        novos_valores = list(reversed(barra_atual))
    else:
        deslocamento = 0
        for shift in range(1, len(barra_atual)):
            tamanho_comparacao = len(barra_atual) - shift
            if barra_atual[shift:] == barra_anterior[:tamanho_comparacao]:
                deslocamento = shift
                break

        if deslocamento > 0:
            novos_valores = list(reversed(barra_atual[:deslocamento]))
        else:
            novos_valores = list(reversed(barra_atual))

    for val in novos_valores:
        gravar_multiplicador(val, round_id=None)

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(barra_atual, f)

def obter_caminho_chromium():
    # Procura o executável do Chromium instalado pelo packages.txt no Linux
    for cmd in ["chromium", "chromium-browser", "google-chrome"]:
        caminho = shutil.which(cmd)
        if caminho:
            return caminho
    return None

def run():
    atualizar_status("A verificar navegador Chromium...")
    ids_vistos = carregar_ids()
    ultimo_capture_ws = 0

    caminho_chrome = obter_caminho_chromium()
    if not caminho_chrome:
        atualizar_status("A descarregar Chromium do Playwright (primeira execução)...")
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=False)

    with sync_playwright() as p:
        launch_args = [
            "--no-sandbox",
            "--disable-setuid-sandbox",
            "--disable-dev-shm-usage",
            "--disable-gpu",
            "--disable-blink-features=AutomationControlled"
        ]

        # Se encontrou o Chromium do sistema (/usr/bin/chromium), usa-o diretamente
        if caminho_chrome:
            browser = p.chromium.launch(
                executable_path=caminho_chrome,
                headless=True,
                args=launch_args
            )
        else:
            browser = p.chromium.launch(
                headless=True,
                args=launch_args
            )

        context = browser.new_context(
            viewport={"width": 1366, "height": 768},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        # 1. INTERCETADOR DE WEBSOCKET (Captura exata por roundId)
        def on_websocket(ws):
            if any(k in ws.url.lower() for k in ["spribe", "aviator", "smartfox"]):
                def on_frame(payload):
                    nonlocal ultimo_capture_ws
                    try:
                        texto = payload.decode("utf-8", errors="ignore") if isinstance(payload, bytes) else str(payload)
                        match_mult = re.search(r'"(?:maxMultiplier|crash|multiplier)"\s*:\s*(\d+(?:\.\d+)?)', texto)
                        match_id = re.search(r'"(?:roundId|id)"\s*:\s*(\d{5,})', texto)

                        if match_mult and match_id:
                            mult = float(match_mult.group(1))
                            r_id = match_id.group(1)
                            if r_id not in ids_vistos and mult >= 1.0:
                                salvar_id(r_id, ids_vistos)
                                gravar_multiplicador(mult, r_id)
                                ultimo_capture_ws = time.time()
                    except Exception:
                        pass

                ws.on("framereceived", on_frame)

        page.on("websocket", on_websocket)

        try:
            atualizar_status("A aceder à Bantubet...")
            page.goto("https://bantubet.co.ao", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(5000)
            page.screenshot(path="debug.png")

            page.keyboard.press("Escape")
            page.wait_for_timeout(1000)

            # 2. LOGIN
            atualizar_status("A procurar botão de login...")
            seletores_entrar = [
                "button:has-text('Entrar')",
                "a:has-text('Entrar')",
                ".sign-in",
                "[data-testid='login-button']"
            ]
            for sel in seletores_entrar:
                loc = page.locator(sel).first
                if loc.is_visible():
                    loc.click()
                    break

            page.wait_for_timeout(2000)
            page.screenshot(path="debug.png")

            inputs_visiveis = page.locator("input:visible")
            if inputs_visiveis.count() >= 2:
                atualizar_status("A preencher credenciais...")
                page.locator("input[type='text']:visible, input[type='tel']:visible").first.fill(PHONE)
                page.locator("input[type='password']:visible").first.fill(PASSWORD)
                page.wait_for_timeout(500)
                page.keyboard.press("Enter")
                page.wait_for_timeout(6000)
                page.screenshot(path="debug.png")
            else:
                atualizar_status("Aviso: Campos de login não encontrados.")

                        # 3. ACEDER AO AVIATOR
            atualizar_status("A abrir o Aviator...")
            
            clicou_aviator = False
            seletores_aviator = [
                "a[href*='aviator' i]",
                "img[alt*='Aviator' i]",
                "text=Aviator"
            ]

            for sel in seletores_aviator:
                try:
                    elemento = page.locator(sel).first
                    if elemento.is_visible():
                        elemento.click()
                        clicou_aviator = True
                        break
                except Exception:
                    continue

            if not clicou_aviator:
                page.goto("https://bantubet.co.ao", wait_until="domcontentloaded", timeout=60000)

            page.wait_for_timeout(10000)
            page.screenshot(path="debug.png")
            atualizar_status(f"Frames abertos: {len(page.frames)} | A monitorizar rondas...")


            # 4. LOOP DE MONITORIZAÇÃO CONTÍNUA
            while True:
                page.screenshot(path="debug.png")

                if time.time() - ultimo_capture_ws > 10:
                    for frame in page.frames:
                        if frame != page.main_frame and any(k in frame.url.lower() for k in ["spribe", "aviator"]):
                            try:
                                itens = frame.locator(".payouts-wrapper .payout, .bubble-multiplier").all_inner_texts()
                                if not itens:
                                    todos = frame.locator("div, span").all_inner_texts()
                                    itens = [t.strip() for t in todos if re.match(r"^\d+\.\d{2}x$", t.strip())]

                                if itens:
                                    barra_numeros = [float(x.strip().replace("x", "")) for x in itens[:15]]
                                    processar_sequencia_dom(barra_numeros)
                            except Exception:
                                pass

                time.sleep(2)

        except Exception as e:
            page.screenshot(path="debug.png")
            atualizar_status(f"Erro: {str(e)}")
            raise
        finally:
            browser.close()

if __name__ == "__main__":
    run()
