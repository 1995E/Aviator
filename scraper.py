import csv
from datetime import datetime
import os
import re
import struct
import subprocess
import sys
import time
import traceback
from playwright.sync_api import sync_playwright

CSV_FILE = "rounds.csv"
DEBUG_IMG = "debug.png"
STATUS_FILE = "status.txt"

def log_status(msg: str):
    timestamp = datetime.now().strftime("%H:%M:%S")
    text = f"[{timestamp}] {msg}"
    print(text, flush=True)
    with open(STATUS_FILE, "w", encoding="utf-8") as f:
        f.write(text)

def init_csv():
    if not os.path.exists(CSV_FILE):
        with open(CSV_FILE, mode="w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(["Timestamp", "Round_ID", "Multiplier"])

def parse_sfs2x_packet(payload: bytes):
    """Extracts round IDs and final crash multipliers from Spribe's SFS2X binary frames."""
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
        log_status("Connected to Spribe Aviator WebSocket! Waiting for rounds...")

        def handle_frame(payload):
            if isinstance(payload, bytes):
                result = parse_sfs2x_packet(payload)
                if result:
                    round_id, mult = result
                    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    with open(CSV_FILE, mode="a", newline="", encoding="utf-8") as f:
                        writer = csv.writer(f)
                        writer.writerow([ts, round_id, mult])
                    log_status(f"Captured Round {round_id}: {mult}x")

        ws.on("framereceived", handle_frame)

def run_scraper():
    try:
        init_csv()
        log_status("Checking Chromium installation...")
        subprocess.run(
            [sys.executable, "-m", "playwright", "install", "chromium"],
            check=False,
        )

        username = os.environ.get("BANTUBET_USER", "").strip()
        password = os.environ.get("BANTUBET_PASS", "").strip()

        log_status("Launching headless browser...")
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
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                ),
            )
            page = context.new_page()
            page.on("websocket", on_websocket)

            log_status("Opening bantubet.co.ao...")
            page.goto("https://bantubet.co.ao", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(5000)
            page.screenshot(path=DEBUG_IMG)

            # 1. Automated Login
            if username and password:
                try:
                    log_status("Opening login modal...")
                    page.get_by_text("Entrar", exact=False).first.click(timeout=8000)
                    page.wait_for_timeout(2000)
                    page.screenshot(path=DEBUG_IMG)

                    log_status("Filling phone number and password...")
                    pass_input = page.locator("input[type='password']").first
                    pass_input.wait_for(state="visible", timeout=8000)

                    # Locate the visible text/number input inside the same form/modal before password
                    visible_inputs = page.locator(
                        "input:visible:not([type='hidden']):not([type='checkbox']):not([type='password'])"
                    )
                    phone_input = visible_inputs.first

                    phone_input.click()
                    phone_input.fill("")
                    page.keyboard.type(username, delay=60)

                    pass_input.click()
                    pass_input.fill("")
                    page.keyboard.type(password, delay=60)

                    page.wait_for_timeout(800)
                    page.screenshot(path=DEBUG_IMG)

                    log_status("Submitting login...")
                    # Click the submit button inside the modal (last 'Entrar' button)
                    page.locator("button").filter(
                        has_text=re.compile(r"entrar", re.I)
                    ).last.click(timeout=5000)

                    page.wait_for_timeout(7000)
                    page.screenshot(path=DEBUG_IMG)
                except Exception as login_err:
                    log_status(f"Login warning: {login_err}")
            else:
                log_status("WARNING: BANTUBET_USER or BANTUBET_PASS missing in Secrets!")

            # 2. Navigate to Aviator
            try:
                log_status("Opening Aviator game...")
                aviator_link = page.locator("a, button, div").filter(
                    has_text=re.compile(r"aviator", re.I)
                )
                if aviator_link.count() > 0:
                    aviator_link.first.click(timeout=8000)
                else:
                    # Click the Aviator icon in the left vertical menu (x ~ 22, y ~ 530)
                    page.mouse.click(22, 530)

                page.wait_for_timeout(8000)
                page.screenshot(path=DEBUG_IMG)
                log_status("Waiting for live Aviator rounds...")
            except Exception as nav_err:
                log_status(f"Navigation warning: {nav_err}")

            # Keep alive and refresh debug screenshot every 10s
            while True:
                time.sleep(10)
                try:
                    page.screenshot(path=DEBUG_IMG)
                except Exception:
                    pass

    except Exception:
        err_trace = traceback.format_exc()
        log_status(f"FATAL CRASH:\n{err_trace}")

if __name__ == "__main__":
    run_scraper()
