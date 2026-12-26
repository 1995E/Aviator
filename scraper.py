import csv
from datetime import datetime
import os
import struct
import subprocess
import sys
import time
from playwright.sync_api import sync_playwright

CSV_FILE = "rounds.csv"
DEBUG_IMG = "debug.png"

subprocess.run(
    [sys.executable, "-m", "playwright", "install", "chromium"], check=False
)


def init_csv():
    if not os.path.exists(CSV_FILE):
        with open(CSV_FILE, mode="w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["Timestamp", "Round_ID", "Multiplier"])


def parse_sfs2x_packet(payload: bytes):
    if b"maxMultiplier" not in payload and b"changeState" not in payload:
        return None

    multipliers = []
    for i in range(len(payload) - 9):
        if payload[i] == 0x07:
            val = struct.unpack(">d", payload[i + 1 : i + 9])[0]
            if 1.00 <= val <= 100000.0:
                multipliers.append(round(val, 2))

    round_id = "N/A"
    if b"roundId" in payload:
        idx = payload.find(b"roundId")
        snippet = payload[idx : idx + 30]
        digits = "".join(chr(b) for b in snippet if 48 <= b <= 57)
        if digits:
            round_id = digits

    return (round_id, multipliers[-1]) if multipliers else None


def on_websocket(ws):
    if "spribegaming.com" in ws.url:

        def handle_frame(payload):
            if isinstance(payload, bytes):
                result = parse_sfs2x_packet(payload)
                if result:
                    round_id, mult = result
                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    with open(CSV_FILE, mode="a", newline="") as f:
                        writer = csv.writer(f)
                        writer.writerow([timestamp, round_id, mult])

        ws.on("framereceived", handle_frame)


def run_scraper():
    init_csv()
    username = os.environ.get("BANTUBET_USER", "")
    password = os.environ.get("BANTUBET_PASS", "")

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
            ],
        )
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        )
        page = context.new_page()
        page.on("websocket", on_websocket)

        page.goto(
            "https://bantubet.co.ao",
            wait_until="domcontentloaded",
            timeout=60000,
        )
        page.wait_for_timeout(5000)
        page.screenshot(path=DEBUG_IMG)

        # 1. Automated Login
        if username and password:
            try:
                # Open login modal
                page.get_by_text("ENTRAR", exact=True).first.click(
                    timeout=5000
                )
                page.wait_for_timeout(1500)

                # Fill phone number using its visible placeholder
                phone_input = page.get_by_placeholder(
                    "Número de telefone", exact=False
                ).first
                phone_input.click()
                phone_input.fill(username)

                # Fill password
                pass_input = page.locator("input[type='password']").first
                pass_input.click()
                pass_input.fill(password)
                page.wait_for_timeout(500)

                # Click the green submit button inside the modal
                page.locator("button:has-text('ENTRAR')").last.click()
                page.wait_for_timeout(6000)
                page.screenshot(path=DEBUG_IMG)
            except Exception as e:
                print(f"Login step error: {e}")

        # 2. Navigate directly to Aviator
        try:
            # Click Aviator in the top/lobby menu
            page.get_by_text("Aviator", exact=False).first.click(timeout=10000)
            page.wait_for_timeout(8000)
            page.screenshot(path=DEBUG_IMG)
        except Exception as e:
            print(f"Aviator navigation error: {e}")


        # 2. Click on Aviator in the menu/lobby
        try:
            page.get_by_text("Aviator", exact=False).first.click(timeout=10000)
            page.wait_for_timeout(8000)
            page.screenshot(path=DEBUG_IMG)
        except Exception as e:
            print(f"Aviator navigation error: {e}")

        # Keep running and update debug screenshot periodically
        while True:
            time.sleep(10)
            try:
                page.screenshot(path=DEBUG_IMG)
            except Exception:
                pass


if __name__ == "__main__":
    run_scraper()
