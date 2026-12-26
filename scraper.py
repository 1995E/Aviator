import json
import os
import re
import time
from datetime import datetime
from playwright.sync_api import sync_playwright

HISTORY_FILE = "history.json"
STATUS_FILE = "status.txt"
DEBUG_IMG = "debug.png"

def update_status(msg):
    with open(STATUS_FILE, "w") as f:
        f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")

def save_rounds(multipliers):
    if not multipliers:
        return

    data = []
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r") as f:
                data = json.load(f)
        except json.JSONDecodeError:
            data = []

    newest_on_screen = float(multipliers[0])
    if not data or data[0]["multiplier"] != newest_on_screen:
        entry = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "multiplier": newest_on_screen,
            "recent_bar": ", ".join([f"{m}x" for m in multipliers[:10]])
        }
        data.insert(0, entry)
        with open(HISTORY_FILE, "w") as f:
            json.dump(data[:500], f, indent=2)

def run_scraper(username, password):
    update_status("Launching Chromium...")
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage"]
        )
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.6 Safari/605.1.15"
        )
        page = context.new_page()

        def on_websocket(ws):
            if "spribegaming.com" in ws.url:
                update_status(f"Connected to Spribe WS: {ws.url}")

        page.on("websocket", on_websocket)

        # 1. Open Bantubet
        update_status("Opening Bantubet...")
        page.goto("https://bantubet.co.ao", timeout=60000, wait_until="domcontentloaded")
        page.wait_for_timeout(4000)

        # 2. Automated Login targeting the modal inputs explicitly
        try:
            # Open modal if not already visible
            pass_input = page.locator("input[type='password']:visible").first
            if not pass_input.is_visible(timeout=2000):
                entrar_header = page.locator("button:has-text('ENTRAR'), a:has-text('ENTRAR')").first
                if entrar_header.is_visible(timeout=3000):
                    entrar_header.click()
                    page.wait_for_timeout(1500)

            pass_input = page.locator("input[type='password']:visible").first
            # Target visible phone/username input inside the login form/modal
            user_input = page.locator(
                "input[placeholder*='telefone' i]:visible, "
                "input[placeholder*='Número' i]:visible, "
                "form:has(input[type='password']) input:not([type='password']):not([type='checkbox']):not([type='hidden']):visible"
            ).first

            if pass_input.is_visible(timeout=4000) and username:
                update_status("Filling phone number and password...")
                user_input.click()
                user_input.fill(str(username).strip())
                page.wait_for_timeout(500)

                pass_input.click()
                pass_input.fill(str(password).strip())
                page.wait_for_timeout(500)

                page.screenshot(path=DEBUG_IMG)

                # Click the green ENTRAR submit button inside the modal
                submit_btn = page.locator("form:has(input[type='password']) button:has-text('ENTRAR'), button[type='submit']:visible").last
                submit_btn.click()
                update_status("Submitted login, waiting for session...")
                page.wait_for_timeout(6000)
                page.screenshot(path=DEBUG_IMG)
        except Exception as e:
            update_status(f"Login error: {str(e)[:80]}")
            page.screenshot(path=DEBUG_IMG)

        # 3. Navigate directly to Aviator or click the AVIATOR nav item
        try:
            update_status("Opening Aviator game...")
            aviator_link = page.locator("a:has-text('AVIATOR'), [href*='aviator' i]").first
            if aviator_link.is_visible(timeout=4000):
                aviator_link.click()
            else:
                page.goto("https://games.bantubet.co.ao", timeout=60000, wait_until="domcontentloaded")
            page.wait_for_timeout(7000)
            page.screenshot(path=DEBUG_IMG)
        except Exception as e:
            update_status(f"Navigation note: {str(e)[:60]}")

        # 4. Poll the Spribe iframe for round multipliers
        update_status("Searching for Spribe Aviator iframe...")
        loop_count = 0
        while True:
            loop_count += 1
            if loop_count % 3 == 0:
                page.screenshot(path=DEBUG_IMG)

            target_frame = None
            for frame in page.frames:
                if "spribegaming.com" in frame.url:
                    target_frame = frame
                    break

            if target_frame:
                try:
                    raw_texts = target_frame.locator(".payouts-block .payout, .result-history .payout, app-payouts-block div").all_inner_texts()

                    if not raw_texts:
                        body_text = target_frame.locator("body").inner_text(timeout=2000)
                        raw_texts = re.findall(r"\b\d+\.\d{2}x\b", body_text)

                    multipliers = []
                    for item in raw_texts:
                        match = re.search(r"(\d+\.\d{2})x?", item.strip())
                        if match:
                            multipliers.append(match.group(1))

                    if multipliers:
                        save_rounds(multipliers)
                        update_status(f"Live! Latest: {multipliers[0]}x | Bar: {', '.join(multipliers[:5])}")
                    else:
                        update_status("In Spribe frame, waiting for history bar...")
                except Exception as e:
                    update_status(f"Reading frame: {str(e)[:60]}")
            else:
                frame_urls = [f.url[:40] for f in page.frames if f.url != "about:blank"]
                update_status(f"Waiting for Spribe iframe... Active frames: {frame_urls}")

            time.sleep(3)

if __name__ == "__main__":
    USER = os.getenv("BANTUBET_USER", "")
    PASS = os.getenv("BANTUBET_PASS", "")
    run_scraper(USER, PASS)
