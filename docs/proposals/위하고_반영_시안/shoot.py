"""시안을 실제 kafa 화면 안에 그려 찍는다(가짜 자료 — tools/make_demo.py)."""
import runpy
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

from kafa.screen.server import make_server

here = Path(__file__).resolve().parent
base = Path(sys.argv[1])
out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
if not base.exists():
    runpy.run_path(str(Path.cwd() / "tools" / "make_demo.py"))["make_demo"](base)
srv = make_server(base, port=0, opener=lambda p: None)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_address[1]}"
js = (here / "mock.js").read_text(encoding="utf-8")
with sync_playwright() as pw:
    b = pw.chromium.launch()
    p = b.new_page(viewport={"width": 1280, "height": 820}, device_scale_factor=int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    errs = []
    p.on("pageerror", lambda e: errs.append(str(e)))
    p.goto(url + "#home")
    p.wait_for_function("() => !document.querySelector('#view > .loading')")
    p.wait_for_timeout(800)
    p.evaluate(js)
    for i, name in enumerate(["queue", "before", "running", "after", "work", "stopped", "confirmSend", "areaLoading", "compare", "compareSplit", "beforeAfter"], 1):
        p.evaluate("document.querySelectorAll('.veil').forEach(x => x.remove())")
        p.evaluate(f"MOCK.{name}()")
        p.wait_for_timeout(300)
        p.screenshot(path=str(out / f"{i}_{name}.png"))
    print("errors:", errs)
    b.close()
srv.shutdown()
