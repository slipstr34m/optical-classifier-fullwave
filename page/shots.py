"""Screenshots of the built page, for the report and the slides.

  python page/shots.py <url of the built page> <directory> [digits to draw ...]

Writes scene.png (the 3-D view after test digit 0 has gone through), side.png (the same in the side view, with the
light's wave crests), page_<digit>.png (the view
and the controls after that digit was drawn on the pad with scripted mouse strokes) and drawn.txt (what the page
read for each digit drawn).  Needs the playwright package and an installed Google Chrome.
"""
import os
import sys

from playwright.sync_api import sync_playwright

url, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
STROKES = {                                                     # pen paths on the pad, as fractions of its side
    "2": [(0.28, 0.32), (0.4, 0.2), (0.6, 0.2), (0.7, 0.34), (0.6, 0.52), (0.42, 0.68), (0.28, 0.82), (0.5, 0.82), (0.74, 0.82)],
    "3": [(0.3, 0.22), (0.5, 0.18), (0.68, 0.28), (0.6, 0.44), (0.45, 0.5), (0.62, 0.56), (0.7, 0.7), (0.52, 0.82), (0.3, 0.78)],
    "7": [(0.25, 0.25), (0.5, 0.25), (0.75, 0.25), (0.65, 0.45), (0.55, 0.65), (0.48, 0.85)],
    "0": [(0.5, 0.18), (0.32, 0.3), (0.28, 0.55), (0.38, 0.78), (0.55, 0.82), (0.7, 0.62), (0.7, 0.38), (0.6, 0.2), (0.5, 0.18)],
}
ANSWERED = "!document.getElementById('answer').hidden"

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1366, "height": 768}, device_scale_factor=2).new_page()
    page.goto(url)
    page.wait_for_function("window.__ocf && window.__ocf.ready", timeout=120000)
    page.wait_for_timeout(5000)                                  # let the design replay finish
    page.evaluate("window.__ocf.runTest(0)")
    page.wait_for_function(ANSWERED, timeout=30000)
    page.wait_for_timeout(1500)
    page.locator("#view").screenshot(path=os.path.join(out, "scene.png"))
    page.click("#side")                                          # the side view, with the light's wave crests
    page.wait_for_timeout(2500)
    page.locator("#view").screenshot(path=os.path.join(out, "side.png"))
    page.click("#side")
    page.wait_for_timeout(2000)
    lines = []
    for want in (sys.argv[3:] or list(STROKES)):
        page.click("#clear")
        page.locator("#pad").scroll_into_view_if_needed()
        box = page.locator("#pad").bounding_box()
        pts = STROKES[want]
        page.mouse.move(box["x"] + pts[0][0] * box["width"], box["y"] + pts[0][1] * box["height"])
        page.mouse.down()
        for fx, fy in pts[1:]:
            page.mouse.move(box["x"] + fx * box["width"], box["y"] + fy * box["height"], steps=10)
        page.mouse.up()
        page.click("#run")
        page.wait_for_timeout(300)
        page.wait_for_function(ANSWERED, timeout=30000)
        page.wait_for_timeout(2500)
        last = page.evaluate("window.__ocf.last")
        lines.append("drew a %s: the light says %d; %.0f%% of the light sent in lands on a detector" % (want, last["answer"], 100 * last["eff"]))
        print(lines[-1], flush=True)
        stage = page.locator(".stage").bounding_box()
        page.screenshot(path=os.path.join(out, "page_%s.png" % want), full_page=True, clip=stage)
    open(os.path.join(out, "drawn.txt"), "w").write("\n".join(lines) + "\n")
    browser.close()
