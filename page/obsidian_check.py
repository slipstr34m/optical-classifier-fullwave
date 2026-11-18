"""Drive the page as Obsidian Publish would serve it, in Chrome, at desktop and phone width.

  python page/obsidian_check.py <built page directory, e.g. page/dist>

Packs the page with page/obsidian.py into a temporary folder laid out like the site's file host
(/access/<site>/assets/...), serves it with a mock of a Publish page (sheet, text column, a note with
<div class="sr-ocf"></div>) whose publish.js is only page/obsidian_loader.js, and checks: the page loads from the
PNG attachments, its own self-check agrees with the simulation on every example digit, a test digit is read,
the frame is wider than the text column on a desktop and fits the screen on a phone, and the page's full-screen
button covers the window and gives the page back on exit. Prints one line per check; exits 1 if any fails.
Needs the playwright package and an installed Google Chrome.
"""
import functools
import http.server
import importlib.util
import os
import sys
import tempfile
import threading

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("obsidian", os.path.join(HERE, "obsidian.py"))
ob = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ob)

MOCK = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,">
<style>
body{margin:0;background:#26241e;font:17px/1.68 system-ui;color:#29271f}
.site-body{display:flex}.site-body-left-column{width:260px;flex:none}
.site-body-center-column{flex:1;min-width:0;background:#f3e7b8;border:14px solid #26241e}
.markdown-preview-view{padding:32px 40px}.markdown-preview-sizer{max-width:700px;margin:0 auto}
@media (max-width:750px){.site-body-left-column{display:none}.markdown-preview-view{padding:20px 16px}}
</style>
<script>window.siteInfo={uid:'site',host:location.host};</script><script src="publish.js"></script></head><body>
<div class="site-body"><div class="site-body-left-column"></div><div class="site-body-center-column">
<div class="markdown-preview-view markdown-rendered"><div class="markdown-preview-sizer">
<h1>a note</h1><p>Text before.</p><div class="sr-ocf"><p>The simulation loads here.</p></div><p>Text after.</p>
</div></div></div></div></body></html>
"""


def main():
    dist = sys.argv[1]
    root = tempfile.mkdtemp(prefix="obsidian-check-")
    assets = os.path.join(root, "access", "site", "assets")
    os.makedirs(assets)
    for name, blob in ob.pack(dist).items():
        open(os.path.join(assets, name), "wb").write(blob)
    loader = open(ob.LOADER, encoding="utf-8").read()
    open(os.path.join(root, "publish.js"), "w").write("(function () {\n  " + loader.strip() + "\n  setupOcf();\n})();\n")
    open(os.path.join(root, "index.html"), "w").write(MOCK)
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    handler = functools.partial(Quiet, directory=root)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = "http://127.0.0.1:%d/index.html" % server.server_address[1]
    fails = 0

    def check(ok, what):
        nonlocal fails
        fails += not ok
        print(("PASS " if ok else "FAIL ") + what, flush=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        for name, vp in (("desktop 1440 x 900", {"width": 1440, "height": 900}), ("phone 390 x 844", {"width": 390, "height": 844})):
            ctx = browser.new_context(viewport=vp)
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(url)
            page.wait_for_selector(".sr-ocf iframe", timeout=30000)
            frame = page.frame_locator(".sr-ocf iframe")
            app = next(f for f in page.frames if f != page.main_frame)
            app.wait_for_function("window.__ocf && window.__ocf.ready && window.__ocf.selfcheck", timeout=180000)
            sc = app.evaluate("window.__ocf.selfcheck")
            check(sc["agree"] == sc["total"] and sc["total"] > 0,
                  "%s: loaded from the PNG attachments; on %d of %d example digits the page gives the simulation's answer (%d right)"
                  % (name, sc["agree"], sc["total"], sc["right"]))
            app.evaluate("window.__ocf.runTest(0)")
            app.wait_for_function("!document.getElementById('answer').hidden", timeout=30000)
            last = app.evaluate("[window.__ocf.last.answer, window.__ocf.last.label]")
            check(last[0] == last[1], "%s: test digit 0 is read as %s (label %s)" % (name, last[0], last[1]))
            box = page.locator(".sr-ocf iframe").bounding_box()
            col = page.locator(".markdown-preview-sizer").bounding_box()
            wide = box["width"] > col["width"] + 50 if vp["width"] >= 1024 else box["x"] >= 0 and box["x"] + box["width"] <= vp["width"]
            check(wide and page.evaluate("document.documentElement.scrollWidth") <= vp["width"],
                  "%s: frame %d px wide (text column %d px), no sideways scroll" % (name, box["width"], col["width"]))
            check(box["height"] > 500, "%s: frame grew to fit the page, %d px tall" % (name, box["height"]))
            frame.locator("#expand").click()
            page.wait_for_timeout(800)
            pos = page.locator(".sr-ocf iframe").evaluate("e => getComputedStyle(e).position")
            check(pos == "fixed", "%s: full screen covers the window (frame position %s)" % (name, pos))
            frame.locator("#expand").click()
            page.wait_for_timeout(800)
            after = page.locator(".sr-ocf iframe").bounding_box()
            check(abs(after["height"] - box["height"]) < 2 and page.evaluate("document.documentElement.style.overflow") == "",
                  "%s: leaving full screen gives the page back (frame %d px tall)" % (name, after["height"]))
            check(not errors, "%s: no script errors%s" % (name, "" if not errors else ": " + "; ".join(errors[:3])))
            ctx.close()
        browser.close()
    server.shutdown()
    print("%d checks failed" % fails if fails else "all checks passed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
