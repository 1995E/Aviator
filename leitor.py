"""Abre a Bantubet, lê o histórico do Aviator e grava em aviator.db."""
import os
import re
import time

from playwright.sync_api import sync_playwright

from dados import novas_rondas

URL_ALVO = "https://www.bantubet.co.ao/pt/?openGames=806666-real&gameNames=Aviator"
# Credenciais por variáveis de ambiente (nunca escritas no código).
TELEFONE = os.getenv("BANTUBET_TEL", "")
SENHA = os.getenv("BANTUBET_SENHA", "")

SELETORES = [".payouts-wrapper .payouts-block .payout", ".payouts-block .payout", ".payout"]
FORMATO = re.compile(r"^\d[\d,\s]*\.\d+x$", re.IGNORECASE)


def ler_barra(context):
    for pagina in reversed(context.pages):
        for frame in pagina.frames:
            for seletor in SELETORES:
                try:
                    textos = [t.strip() for t in frame.locator(seletor).all_inner_texts()]
                except Exception:
                    continue
                valores = [float(re.sub(r"[,\sxX]", "", t)) for t in textos if FORMATO.match(t)]
                if len(valores) >= 3:
                    return valores
    return []


def entrar(page):
    if not (TELEFONE and SENHA):
        print("Sem credenciais definidas: faça o login no navegador e abra o Aviator.")
        return
    try:
        page.keyboard.press("Escape")
        botao = page.locator("button:has-text('Entrar'), a:has-text('Entrar'), .login-btn").first
        botao.click(timeout=5000)
        page.locator("input[type='text']:visible, input[type='tel']:visible").first.fill(TELEFONE)
        campo = page.locator("input[type='password']:visible").first
        campo.fill(SENHA)
        campo.press("Enter")
        time.sleep(6)
        page.goto(URL_ALVO, wait_until="domcontentloaded")
    except Exception:
        print("Login automático falhou: conclua-o manualmente no navegador.")


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(viewport={"width": 1366, "height": 800})
        page = context.new_page()
        page.goto(URL_ALVO, wait_until="domcontentloaded")
        time.sleep(5)
        entrar(page)
        print("Monitorização ativa. Ctrl+C para parar.")
        try:
            while True:
                try:
                    barra = ler_barra(context)
                    if barra:
                        n = novas_rondas(barra)
                        if n:
                            print(f"{n} ronda(s) nova(s). Última: {barra[0]:.2f}x")
                except Exception as erro:
                    print(f"[Erro] {erro}")
                time.sleep(1)
        except KeyboardInterrupt:
            print("Leitor encerrado.")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
