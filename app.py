import os
import re
import time
from datetime import datetime
import mss
import pandas as pd
from PIL import Image
import pytesseract

OUTPUT_FILE = "aviator_history.xlsx"
STATUS_FILE = "status.txt"

# Adjust these 4 coordinates to match the red rectangle on your screen
HISTORY_BAR_REGION = {"top": 275, "left": 430, "width": 580, "height": 45}


def read_bar_ocr() -> list[str]:
    with mss.mss() as sct:
        screenshot = sct.grab(HISTORY_BAR_REGION)
        img = Image.frombytes("RGB", screenshot.size, screenshot.bgra, "raw", "BGRX")
        # Upscale 3x and convert to grayscale for accurate OCR on small colored text
        img = img.convert("L").resize((img.width * 3, img.height * 3))
        text = pytesseract.image_to_string(img, config="--psm 6")
        return re.findall(r"\d+\.\d{2}x", text)


def run_ocr_scraper():
    previous = []
    with open(STATUS_FILE, "w") as f:
        f.write("OCR Screen Reader active. Keep Aviator visible on screen.")

    while True:
        current = read_bar_ocr()
        if current and current != previous:
            newest = current[0]
            now = datetime.now()
            row = pd.DataFrame([{
                "Date": now.strftime("%Y-%m-%d"),
                "Time": now.strftime("%H:%M:%S"),
                "Multiplier": newest,
                "Numeric_Value": float(newest.replace("x", "")),
            }])
            df = pd.concat([pd.read_excel(OUTPUT_FILE), row], ignore_index=True) if os.path.exists(OUTPUT_FILE) else row
            df.to_excel(OUTPUT_FILE, index=False)
            print(f"[{now.strftime('%H:%M:%S')}] OCR Read: {newest} | Full bar: {current}")
            previous = current
        time.sleep(2)


if __name__ == "__main__":
    run_ocr_scraper()

