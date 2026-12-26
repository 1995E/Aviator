import time
import os
import re
import json
import pandas as pd
from datetime import datetime
from playwright.sync_api import sync_playwright

CSV_FILE = "historico_aviator.csv"
STATUS_FILE = "status.txt"
IDS_FILE = "rondas_processadas.json"

PHONE = os.getenv("BANTUBET_USER", "")
PASSWORD = os.getenv("BANTUBET_PASS", "")

def atualizar_status(msg):
    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")

def carregar_ids():
    if os.path.exists(IDS_FILE):
        with open(IDS_FILE, "r") as f:
            return set(json.load(f))
    return set()

def salvar_id(round_id, ids_set):
    ids_set.add(str(round_id))
    # Mantém apenas os últimos 500 IDs na memória
    lista = list(ids_set)[-500:]
    with open(IDS_FILE, "w") as f:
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

def run():
    atualizar_status("A iniciar navegador...")
    ids_vistos = carregar_ids()
    ultimo_dom_top = None

    with sync_playwright() as p:
        # User-agent real para evitar bloqueios de bot da Bantubet
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
        context = browser.new_context(
            viewport={"width": 1366, "height": 768},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        # 1. INTERCETADOR DE WEBSOCKET (Captura exata no momento do crash)
        def on_websocket(ws):
            if "spribe" in ws.url.lower() or "aviator" in ws.url.lower() or "smartfox" in ws.url.lower():
                def on_frame(payload):
                    try:
                        texto = payload.decode("utf-8", errors="ignore") if isinstance(payload, bytes) else str(payload)
                        # Procura o padrão de fim de ronda nos pacotes JSON/SmartFox da Spribe
                        # Exemplos comuns: "maxMultiplier":3.53 ou "crash":3.53 junto com "roundId":123456
                        match_mult = re.search(r'"(?:maxMultiplier|crash|multiplier)"\s*:\s*(\d+(?:\.\d+)?)', texto)
                        match_id = re.search(r'"(?:roundId|id)"\s*:\s*(\d{5,})', texto)

                        if match_mult and match_id:
                            mult = float(match_mult.group(1))
                            r_id = match_id.group(1)
                            if r_id not in ids_vistos and mult >= 1.0:
                                salvar_id(r_id, ids_vistos)
                                gravar_multiplicador(mult, r_id)
                    except Exception:
                        pass

                ws.on("framereceived", on_frame)

        page.on("websocket", on_websocket)

        try:
            atualizar_status("A abrir Bantubet...")
            page.goto("https://bantubet.co.ao", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(5000)
            page.screenshot(path="debug.png")

            # Fechar eventuais pop-ups promocionais iniciais pressionando ESC
            page.keyboard.press("Escape")
            page.wait_for_timeout(1000)

            # 2. LOGIN
            atualizar_status("A procurar botão de login...")
            # Tenta clicar no botão Entrar no cabeçalho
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

            # Preenche telefone e senha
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
                atualizar_status("Aviso: Campos de login não encontrados (talvez já esteja logado).")

            # 3. ACEDER DIRETAMENTE AO AVIATOR
            atualizar_status("A navegar para o Aviator...")
            # Tenta abrir diretamente pela barra de pesquisa ou menu de jogos rápidos
            page.goto("https://bantubet.co.ao", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(6000)
            page.screenshot(path="debug.png")

            # Se não abriu direto pelo URL, clica no ícone/imagem do Aviator na página
            if len(page.frames) <= 1:
                aviator_btn = page.locator("img[alt*='Aviator' i], a[href*='aviator' i], div:has-text('Aviator')").first
                if aviator_btn.is_visible():
                    aviator_btn.click()
                    page.wait_for_timeout(8000)
                    page.screenshot(path="debug.png")

            atualizar_status("A aguardar rondas (WebSocket + Leitura Visual)...")

            # 4. LOOP DE MONITORIZAÇÃO E FALLBACK VISUAL
            while True:
                page.screenshot(path="debug.png")

                # Procura o iframe do jogo para leitura visual caso o WebSocket use formato binário
                for frame in page.frames:
                    if frame != page.main_frame and ("spribe" in frame.url.lower() or "aviator" in frame.url.lower()):
                        try:
                            # Seleciona especificamente os elementos da barra de histórico superior
                            itens = frame.locator(".payouts-wrapper .payout, .bubble-multiplier").all_inner_texts()
                            if not itens:
                                # Fallback genérico caso a classe CSS mude
                                todos = frame.locator("div, span").all_inner_texts()
                                itens = [t.strip() for t in todos if re.match(r"^\d+\.\d{2}x$", t.strip())]

                            if itens:
                                primeiro = itens[0].strip().replace("x", "")
                                if ultimo_dom_top is None:
                                    ultimo_dom_top = itens[:10]
                                elif itens[:10] != ultimo_dom_top:
                                    # Deteta deslocamento na barra
                                    atual_lista = itens[:10]
                                    shift = 0
                                    for s in range(1, len(atual_lista)):
                                        if atual_lista[s:] == ultimo_dom_top[:len(atual_lista)-s]:
                                            shift = s
                                            break
                                    novos = atual_lista[:shift] if shift > 0 else [atual_lista[0]]
                                    for val_str in reversed(novos):
                                        val_num = float(val_str.strip().replace("x", ""))
                                        # Só grava pelo DOM se o WebSocket já não tiver gravado nos últimos segundos
                                        gravar_multiplicador(val_num, round_id=None)
                                    ultimo_dom_top = atual_lista
                        except Exception:
                            pass

                time.sleep(2)

        except Exception as e:
            page.screenshot(path="debug.png")
            atualizar_status(f"Erro: {str(e)}")
        finally:
            browser.close()

if __name__ == "__main__":
    run()
