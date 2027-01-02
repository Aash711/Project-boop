#!/usr/bin/env python3
"""Take the pictures for the docs from the demo race. Needs Playwright with Chromium.

Run from the Project Flash folder:  python3 docs/make_images.py
"""
import pathlib
import re
import signal
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "docs/images"

with tempfile.TemporaryDirectory() as tmp:             # run a copy, so your own laps are left alone
    copy = pathlib.Path(tmp) / "pitwall.py"
    copy.write_text(re.sub(r"def wifi_address\(\):", "def wifi_address():\n    return '192.168.1.20'\n\n\ndef _unused():", (ROOT / "pitwall.py").read_text(), count=1))
    app = subprocess.Popen([sys.executable, str(copy)], stdout=subprocess.DEVNULL)
    try:
        with sync_playwright() as p:
            page = p.chromium.launch().new_page(viewport={"width": 1180, "height": 760})
            page.wait_for_timeout(1500)
            page.goto("http://localhost:8080")
            page.wait_for_timeout(400)
            page.click("#go")
            page.click("nav [data-v=setup]")
            page.wait_for_timeout(300)
            page.evaluate("document.getElementById('vs').textContent=''")
            page.screenshot(path=OUT / "setup.png", full_page=True)
            page.click("#demo")
            page.wait_for_function("document.getElementById('lapn').textContent==='Lap 5' && document.getElementById('best').textContent.length>4", timeout=60000)
            page.wait_for_timeout(34000)
            page.click("#quick button >> nth=0")
            page.wait_for_timeout(400)
            page.screenshot(path=OUT / "live.png")
            page.click("nav [data-v=debrief]")
            page.wait_for_timeout(700)
            page.screenshot(path=OUT / "debrief-full.png", full_page=True)
    finally:
        app.send_signal(signal.SIGINT)
