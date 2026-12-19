"""Generate one QR code PNG per table.

Usage:  python make_qr.py https://your-domain.com
(For testing on your Wi-Fi: python make_qr.py http://192.168.1.20:5000)
"""
import os
import sys

import qrcode
from PIL import Image, ImageDraw

from app import TABLE_COUNT, RESTAURANT_NAME, table_token

if len(sys.argv) < 2:
    sys.exit("Give your website address, e.g.  python make_qr.py https://your-domain.com")

base = sys.argv[1].rstrip("/")
os.makedirs("qr_codes", exist_ok=True)
for n in range(1, TABLE_COUNT + 1):
    url = f"{base}/t/{n}?k={table_token(n)}"
    qr = qrcode.make(url).convert("RGB").resize((520, 520))
    card = Image.new("RGB", (620, 760), "white")
    card.paste(qr, (50, 130))
    d = ImageDraw.Draw(card)
    d.text((50, 40), RESTAURANT_NAME, fill="black")
    d.text((50, 80), f"TABLE {n}  -  scan to order", fill="black")
    d.text((50, 690), url, fill="gray")
    card.save(f"qr_codes/table_{n}.png")
    print("saved", f"qr_codes/table_{n}.png")
