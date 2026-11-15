"""Screenshots of the built page, for the report and the slides.

  python page/shots.py <url of the built page> <directory>

Writes view.png (the 3-D scene while a test digit's light is in it, 1920 px wide), scene.png (its middle),
page_<digit>.png (the scene and the read-out after that digit was drawn on the pad with the mouse) and
drawn.txt (what the page read for each digit drawn).
Needs the playwright package and an installed Google Chrome.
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
SAYS = "document.getElementById('verdict').textContent.indexOf('The light says') === 0"

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1100, "height": 1000}, device_scale_factor=2.14).new_page()
    page.goto(url)
    page.wait_for_function(SAYS, timeout=120000)
    page.click("#orbit")                                        # hold the view still
    page.locator("#view").screenshot(path=os.path.join(out, "view.png"))
    v = page.locator("#view").bounding_box()                    # the same, cut down to the scene itself
    page.screenshot(path=os.path.join(out, "scene.png"),
                    clip={"x": v["x"] + 0.18 * v["width"], "y": v["y"] + 0.04 * v["height"], "width": 0.64 * v["width"], "height": 0.92 * v["height"]})
    lines = []
    for want in (sys.argv[3:] or list(STROKES)):
        page.click("#clear")
        box = page.locator("#pad").bounding_box()
        pts = STROKES[want]
        page.mouse.move(box["x"] + pts[0][0] * box["width"], box["y"] + pts[0][1] * box["height"])
        page.mouse.down()
        for fx, fy in pts[1:]:
            page.mouse.move(box["x"] + fx * box["width"], box["y"] + fy * box["height"], steps=10)
        page.mouse.up()
        page.click("#run")
        page.wait_for_timeout(600)
        page.wait_for_function(SAYS, timeout=30000)
        lines.append("drew a %s: %s (%s)" % (want, page.text_content("#verdict"), page.text_content("#eff")))
        print(lines[-1], flush=True)
        top = page.locator(".stage").bounding_box()
        bottom = page.locator(".panel").bounding_box()
        page.screenshot(path=os.path.join(out, "page_%s.png" % want), full_page=True,
                        clip={"x": top["x"], "y": top["y"], "width": top["width"], "height": bottom["y"] + bottom["height"] - top["y"]})
    open(os.path.join(out, "drawn.txt"), "w").write("\n".join(lines) + "\n")
    browser.close()
