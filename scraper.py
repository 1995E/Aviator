import csv
from datetime import datetime
import os
import struct
import time
from playwright.sync_api import sync_playwright

CSV_FILE = "rounds.csv"
GAME_URL = "https://bantubet.co.ao"  # Update if you launch from a specific Aviator URL


def init_csv():
    if not os.path.exists(CSV_FILE):
        with open(CSV_FILE, mode="w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["Timestamp", "Round_ID", "Multiplier"])


def parse_sfs2x_packet(payload: bytes):
    """Extracts round IDs and final crash multipliers from Spribe's SFS2X binary frames."""
    # Spribe sends 'maxMultiplier' or 'roundId' keys inside the binary SFSObject when a round ends
    if b"maxMultiplier" not in payload and b"changeState" not in payload:
        return None

    multipliers = []
    # Scan for SFS2X Double type tag (0x07) followed by 8-byte big-endian float
    for i in range(len(payload) - 9):
        if payload[i] == 0x07:
            val = struct.unpack(">d", payload[i + 1 : i + 9])[0]
            if 1.00 <= val <= 100000.0:
                multipliers.append(round(val, 2))

    # Extract ASCII digits if roundId is present
    round_id = "N/A"
    if b"roundId" in payload:
        idx = payload.find(b"roundId")
        snippet = payload[idx : idx + 30]
        digits = "".join(chr(b) for b in snippet if 48 <= b <= 57)
        if digits:
            round_id = digits

    return (round_id, multipliers[-1]) if multipliers else None


def on_websocket(ws):
    # Filter specifically for Spribe's BlueBox WebSocket
    if "spribegaming.com" in ws.url:
        print(f"[+] Connected to Spribe WebSocket: {ws.url}")

        def handle_frame(payload):
            # Playwright passes binary WebSocket frames as bytes
            if isinstance(payload, bytes):
                result = parse_sfs2x_packet(payload)
                if result:
                    round_id, mult = result
                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    print(
                        f"[{timestamp}] Round {round_id} Crashed at: {mult}x"
                    )

                    with open(CSV_FILE, mode="a", newline="") as f:
                        writer = csv.writer(f)
                        writer.writerow([timestamp, round_id, mult])

        ws.on("framereceived", handle_frame)


def run_scraper():
    init_csv()
    with sync_playwright() as p:
        # launch_persistent_context saves your login cookies in ./user_data
        browser = p.chromium.launch_persistent_context(
            user_data_dir="./bantubet_session",
            headless=False,
            viewport={"width": 1280, "height": 800},
        )
        page = browser.pages[0]

        # Attach WebSocket listener BEFORE navigating
        page.on("websocket", on_websocket)

        print(
            "Opening Bantubet... Please log in and open Aviator if not already loaded."
        )
        page.goto("https://bantubet.co.ao", timeout=60000)

        # Keep script running indefinitely to capture live rounds
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("Stopping scraper...")
            browser.close()


if __name__ == "__main__":
    run_scraper()

