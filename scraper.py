import json
import os
import time
from datetime import datetime
from playwright.sync_api import sync_playwright

HISTORY_FILE = "history.json"
STATUS_FILE = "status.txt"

def update_status(msg):
    with open(STATUS_FILE, "w") as f:
        f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")

def save_round(multiplier):
    data = []
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, "r") as f:
                data = json.load(f)
        except json.JSONDecodeError:
            data = []

    # Avoid duplicate consecutive entries
    if not data or data[0]["multiplier"] != multiplier:
        entry = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "multiplier": float(multiplier)
        }
        data.insert(0, entry)
        with open(HISTORY_FILE, "w") as f:
            json.dump(data[:500], f, indent=2)

def run_scraper(username, password):
    update_status("Starting browser...")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.6 Safari/605.1.15"
        )
        page = context.new_page()

        # 1. Open Bantubet Aviator page
        update_status("Navigating to Bantubet...")
        page.goto("https://games.bantubet.co.ao", timeout=60000)
        page.wait_for_timeout(3000)

        # 2. Automated Login (Update selectors if Bantubet updates its login modal)
        try:
            login_btn = page.locator("button:has-text('Entrar'), a:has-text('Entrar')").first
            if login_btn.is_visible():
                login_btn.click()
                page.wait_for_timeout(1500)
                page.fill("input[type='text'], input[name='username']", username)
                page.fill("input[type='password']", password)
                page.click("button[type='submit']")
                update_status("Submitted login credentials...")
                page.wait_for_timeout(5000)
        except Exception as e:
            update_status(f"Login step skipped or failed: {e}")

        # 3. Monitor WebSockets for Spribe game traffic
        def on_websocket(ws):
            if "spribegaming" in ws.url:
                update_status("Connected to Aviator WebSocket!")
                ws.on("framereceived", lambda payload: parse_ws_frame(payload))

        def parse_ws_frame(payload):
            # Spribe sends binary/text frames containing crash coefficient updates
            text = str(payload)
            if "x" in text or "crash" in text.lower():
                # Custom parsing logic can be refined by logging raw frames first
                pass

        page.on("websocket", on_websocket)

        # 4. Fallback/Primary DOM Scraping inside the Spribe iframe
        update_status("Waiting for Aviator game frame...")
        while True:
            try:
                for frame in page.frames:
                    if "spribegaming.com" in frame.url:
                        # Target the top payouts/history bar items inside the Aviator UI
                        payout_elements = frame.locator(".payouts-block .payout").all_inner_texts()
                        if payout_elements:
                            latest = payout_elements[0].replace("x", "").strip()
                            save_round(latest)
                            update_status(f"Captured latest round: {latest}x")
            except Exception as e:
                update_status(f"Polling frame: {e}")

            time.sleep(3)

if __name__ == "__main__":
    # Load credentials from environment variables
    USER = os.getenv("BANTUBET_USER", "")
    PASS = os.getenv("BANTUBET_PASS", "")
    run_scraper(USER, PASS)
