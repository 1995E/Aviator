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

seen_rounds = set()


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
            writer.writerow(["Timestamp", "Round_ID", "Multiplier", "Source"])


def save_round(round_id: str, mult: float, source: str):
    key = f"{round_id}_{mult:.2f}"
    if key in seen_rounds:
        return
    seen_rounds.add(key)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(CSV_FILE, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([ts, round_id, f"{mult:.2f}", source])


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

    round_id = "LIVE"
    if b"roundId" in payload:
        idx = payload.find(b"roundId")
        snippet = payload[idx : idx + 30]
        digits = "".join(chr(b) for b in snippet if 48 <= b <= 57)
        if digits:
            round_id = digits

    return (round_id, multipliers[-1]) if multipliers else None


def on_websocket(ws):
    if "spribegaming.com" in ws.url:
        log_status("Connected to Spribe Aviator WebSocket! Capturing live rounds...")

        def handle_frame(payload):
            if isinstance(payload, bytes):
                result = parse_sfs2x_packet(payload)
                if result:
                    round_id, mult = result
                    save_round(round_id, mult, "WebSocket")
                    log_status(f"Captured Live Round {round_id}: {mult:.2f}x")

        ws.on("framereceived", handle_frame)


def attach_page_listeners(page):
    """Attaches WebSocket listeners to any page or newly opened game tab."""
    page.on("websocket", on_websocket)


def fill_and_submit_login(page, username: str, password: str):
    """Finds the active login modal containing the password field and fills both inputs."""
    pass_input = page.locator("input[type='password']:visible").first
    pass_input.wait_for(state="visible", timeout=8000)

    form_container = pass_input.locator("xpath=ancestor::form[1]")
    if form_container.count() == 0:
        form_container = pass_input.locator("xpath=ancestor::div[3]")

    phone_input = form_container.locator(
        "input:not([type='password']):not([type='checkbox']):not([type='hidden'])"
    ).first

    phone_input.click(force=True)
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type(username, delay=60)

    pass_input.click(force=True)
    page.keyboard.press("Control+A")
    page.keyboard.press("Backspace")
    page.keyboard.type(password, delay=60)

    page.wait_for_timeout(800)
    page.screenshot(path=DEBUG_IMG)

    submit_btn = form_container.locator("button").filter(
        has_text=re.compile(r"entrar", re.I)
    )
    if submit_btn.count() > 0:
        submit_btn.last.click(force=True)
    else:
        page.keyboard.press("Enter")


def launch_aviator_spribe(context, page):
    """Finds and launches the exact 'Aviator SPRIBE' tile and returns the active game page."""
    log_status("Locating Aviator SPRIBE tile...")

    # Scroll down slightly so the 'Jogos' row is clearly visible
    page.evaluate("window.scrollBy(0, 350)")
    page.wait_for_timeout(1500)

    # Match exact 'Aviator' image/tile (excluding AviaBET)
    candidates = page.locator(
        "img[alt='Aviator' i], img[src*='aviator' i], [title='Aviator' i]"
    )
    clicked = False

    if candidates.count() > 0:
        target = candidates.first
        target.scroll_into_view_if_needed()
        box = target.bounding_box()
        if box:
            cx = box["x"] + box["width"] / 2
            cy = box["y"] + box["height"] / 2
            page.mouse.move(cx, cy)
            page.wait_for_timeout(700)
            page.mouse.click(cx, cy)
            page.wait_for_timeout(1000)

            # Click 'Jogar' / 'Play' hover button if Bantubet shows one
            play_btn = page.locator("button:visible, a:visible").filter(
                has_text=re.compile(r"^(jogar|play)$", re.I)
            )
            if play_btn.count() > 0:
                play_btn.first.click(force=True)
            clicked = True

    if not clicked:
        # Fallback: click the first game card directly beneath the 'Jogos' header
        jogos_header = page.get_by_text("Jogos", exact=True).first
        if jogos_header.count() > 0:
            jogos_header.scroll_into_view_if_needed()
            box = jogos_header.bounding_box()
            if box:
                cx = box["x"] + 90
                cy = box["y"] + 110
                page.mouse.move(cx, cy)
                page.wait_for_timeout(600)
                page.mouse.click(cx, cy)

    page.wait_for_timeout(6000)

    # If Bantubet opened Aviator in a new tab (games.bantubet.co.ao), switch to that tab
    if len(context.pages) > 1:
        game_page = context.pages[-1]
        game_page.bring_to_front()
        return game_page

    return page


def scrape_history_bar(active_page):
    """Reads the top round history strip from Spribe's iframe or main game container."""
    targets = list(active_page.frames) + [active_page]
    for target in targets:
        try:
            url = target.url.lower()
            if "spribegaming" in url or "aviator" in url or "games.bantubet" in url:
                texts = target.locator("div, span").all_inner_texts()
                found = []
                for t in texts:
                    t_clean = t.strip()
                    if re.fullmatch(r"\d+\.\d{2}x", t_clean):
                        val = float(t_clean.replace("x", ""))
                        if 1.00 <= val <= 100000.0:
                            found.append(val)

                unique_vals = []
                for v in found:
                    if not unique_vals or unique_vals[-1] != v:
                        unique_vals.append(v)

                if unique_vals:
                    for idx, val in enumerate(reversed(unique_vals[:20])):
                        save_round(f"HIST_{idx}", val, "HistoryBar")
                    return len(unique_vals[:20])
        except Exception:
            pass
    return 0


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

        if not username or not password:
            log_status("ERROR: BANTUBET_USER or BANTUBET_PASS is empty in Streamlit Secrets!")
            return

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
            # Attach listeners to any new tab/popup opened by the site
            context.on("page", attach_page_listeners)

            page = context.new_page()
            attach_page_listeners(page)

            log_status("Opening bantubet.co.ao...")
            page.goto("https://bantubet.co.ao", wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(5000)

            # 1. Log in if 'Entrar' button is visible
            if page.get_by_text("Entrar", exact=False).count() > 0:
                log_status("Opening login modal...")
                page.get_by_text("Entrar", exact=False).first.click(timeout=8000)
                page.wait_for_timeout(2000)
                fill_and_submit_login(page, username, password)
                page.wait_for_timeout(7000)
                page.screenshot(path=DEBUG_IMG)

            # 2. Launch Aviator SPRIBE and capture active game page
            active_page = launch_aviator_spribe(context, page)
            active_page.wait_for_timeout(5000)
            active_page.screenshot(path=DEBUG_IMG)

            # Retry once if still on main lobby without Spribe iframe
            is_game_open = (
                "games.bantubet" in active_page.url
                or "spribegaming" in active_page.url
                or any("spribegaming" in f.url or "aviator" in f.url for f in active_page.frames)
            )
            if not is_game_open:
                log_status("Retrying Aviator SPRIBE launch...")
                active_page = launch_aviator_spribe(context, active_page)
                active_page.wait_for_timeout(6000)
