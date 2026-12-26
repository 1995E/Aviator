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

    # The top bar shows newest rounds from left to right.
    # Check if the newest multiplier on screen differs from our latest saved entry.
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

        # Monitor WebSockets specifically for the af-south-1 Spribe server
        def on_websocket(ws):
            if "spribegaming.com" in ws.url:
                update_status(f"Connected to Spribe WS: {ws.url}")

        page.on("websocket", on_websocket)

        # 1. Go to Bantubet Games / Aviator URL
        update_status("Opening Bantubet...")
        page.goto("https://bantubet.co.ao", timeout=60000, wait_until="domcontentloaded")
        page.wait_for_timeout(4000)
        page.screenshot(path=DEBUG_IMG)

        # 2. Attempt Login if login fields/button appear
        try:
            # Look for 'Entrar' button if modal isn't already open
            entrar_btn = page.locator("button:has-text('Entrar'), a:has-text('Entrar'), .login-btn").first
            if entrar_btn.is_visible(timeout=3000):
                entrar_btn.click()
                page.wait_for_timeout(1500)

            # Fill username/phone and password if visible
            user_input = page.locator("input[name='username'], input[name='login'], input[type='tel'], input[type='text']").first
            pass_input = page.locator("input[type='password']").first

            if user_input.is_visible(timeout=3000) and username:
                update_status("Entering credentials...")
                user_input.fill(username)
                pass_input.fill(password)
                page.locator("button[type='submit'], button:has-text('Entrar')").last.click()
                page.wait_for_timeout(5000)
                page.screenshot(path=DEBUG_IMG)
        except Exception as e:
            update_status(f"Login check note: {str(e)[:60]}")

        # 3. Click Aviator game tile if we are still on the lobby page
        try:
            aviator_card = page.locator("text=Aviator, img[alt*='Aviator' i], [href*='aviator' i]").first
            if aviator_card.is_visible(timeout=4000):
                update_status("Clicking Aviator game...")
                aviator_card.click()
                page.wait_for_timeout(6000)
                page.screenshot(path=DEBUG_IMG)
        except Exception:
            pass

        # 4. Main polling loop for the Spribe iframe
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
                    # Extract multipliers from the top history bar (e.g. '6.82x', '1.00x')
                    raw_texts = target_frame.locator(".payouts-block .payout, .result-history .payout, app-payouts-block div").all_inner_texts()
                    
                    # Fallback: regex scan on the top bar text if class names are obfuscated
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
                        update_status("In Spribe frame, waiting for history bar to render...")
                except Exception as e:
                    update_status(f"Reading frame: {str(e)[:60]}")
            else:
                # List active frame URLs in status to help diagnose redirects/geo-blocks
                frame_urls = [f.url[:35] for f in page.frames if f.url != "about:blank"]
                update_status(f"Waiting for Spribe iframe... Active frames: {frame_urls}")

            time.sleep(3)

if __name__ == "__main__":
    USER = os.getenv("BANTUBET_USER", "")
    PASS = os.getenv("BANTUBET_PASS", "")
    run_scraper(USER, PASS)
