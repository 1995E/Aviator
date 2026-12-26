import csv
from datetime import datetime
import os
import struct
import subprocess
import sys
import time
from playwright.sync_api import sync_playwright

CSV_FILE = "rounds.csv"

# Ensure Playwright Chromium binary is installed on Streamlit Cloud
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
        # Must be headless=True on Streamlit Cloud
        browser = p.chromium.launch(
            headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"]
        )
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()
        page.on("websocket", on_websocket)

        page.goto("https://bantubet.co.ao", timeout=60000)

        # Automated login if credentials are set in Streamlit Secrets
        if username and password:
            # Adjust selectors below to match Bantubet's login form
            page.get_by_text("Entrar").first.click()
            page.locator("input[type='text'], input[type='tel']").first.fill(
                username
            )
            page.locator("input[type='password']").first.fill(password)
            page.locator("button[type='submit']").first.click()
            page.wait_for_timeout(5000)

        # Navigate directly to Aviator
        page.goto("https://bantubet.co.ao", timeout=60000)

        while True:
            time.sleep(1)


if __name__ == "__main__":
    run_scraper()
