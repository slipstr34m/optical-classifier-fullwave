"""Open the built page in a real browser and check what a visitor would get.

  python page/check.py <url of the built page> <directory for screenshots>

Checks, at desktop and at phone width: the data loads; the page's own arithmetic gives the full simulation's
answer on every gallery digit; the design replay runs and ends; a test digit gets an answer; a digit drawn on
the pad gets an answer; the buttons for another test digit and for replaying the design work; nothing is logged
as an error; the page does not scroll sideways.  And once more for a visitor who has asked their system for
reduced motion: no replay, the answer at once.
Needs the playwright package and an installed Google Chrome (serve page/dist with `python -m http.server`).
"""
import os
import re
import sys

from playwright.sync_api import sync_playwright

url, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
SEVEN = [(0.25, 0.25), (0.5, 0.25), (0.75, 0.25), (0.65, 0.45), (0.55, 0.65), (0.48, 0.85)]      # a handwritten 7
SAYS = "document.getElementById('verdict').textContent.indexOf('The light says') === 0"
failures = []


def need(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        failures.append(what)


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    for name, width, height, scale in (("desktop", 1100, 900, 2), ("phone", 400, 800, 2)):
        page = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=scale).new_page()
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("response", lambda r: errors.append("%d %s" % (r.status, r.url)) if r.status >= 400 and "favicon" not in r.url else None)
        page.goto(url)
        page.wait_for_function("document.getElementById('check').textContent.length > 0", timeout=90000)
        check = page.text_content("#check")
        m = re.search(r"on (\d+) of (\d+) test digits, and reads (\d+)", check)
        need(bool(m) and m.group(1) == m.group(2), "%s: %s" % (name, check))
        need(page.text_content("#verdict").startswith("Carving"), "%s: the design replay is running" % name)
        page.wait_for_timeout(5000)
        page.screenshot(path=os.path.join(out, "%s_1_replay.png" % name))
        page.wait_for_function(SAYS, timeout=40000)
        need("correct" in page.text_content("#verdict") or "wrong" in page.text_content("#verdict"),
             "%s: first test digit: %s / %s" % (name, page.text_content("#verdict"), page.text_content("#eff")))
        page.screenshot(path=os.path.join(out, "%s_2_answer.png" % name))
        box = page.locator("#pad").bounding_box()
        page.locator("#pad").scroll_into_view_if_needed()
        box = page.locator("#pad").bounding_box()
        page.mouse.move(box["x"] + SEVEN[0][0] * box["width"], box["y"] + SEVEN[0][1] * box["height"])
        page.mouse.down()
        for fx, fy in SEVEN[1:]:
            page.mouse.move(box["x"] + fx * box["width"], box["y"] + fy * box["height"], steps=8)
        page.mouse.up()
        page.click("#run")
        page.wait_for_timeout(2500)
        page.locator("#view").scroll_into_view_if_needed()
        page.screenshot(path=os.path.join(out, "%s_3_light_entering.png" % name))
        page.wait_for_function(SAYS, timeout=20000)
        need(page.text_content("#src").startswith("Your drawing"), "%s: a drawn 7 is read: %s" % (name, page.text_content("#verdict")))
        page.screenshot(path=os.path.join(out, "%s_4_drawn.png" % name), full_page=True)
        page.click("#blockBtn")
        page.wait_for_timeout(400)
        page.locator("#view").screenshot(path=os.path.join(out, "%s_5_block_only.png" % name))
        page.click("#blockBtn")
        page.click("#sample")
        need(page.text_content("#src").startswith("Test digit"), "%s: another test digit is sent in: %s" % (name, page.text_content("#src")))
        page.wait_for_function(SAYS, timeout=20000)
        need("correct" in page.text_content("#verdict") or "wrong" in page.text_content("#verdict"), "%s: and gets an answer: %s" % (name, page.text_content("#verdict")))
        page.click("#buildBtn")
        need(page.text_content("#verdict").startswith("Carving"), "%s: the design replay starts again on request" % name)
        page.wait_for_function(SAYS, timeout=40000)
        need(page.text_content("#src").startswith("Test digit"), "%s: and hands back to the last digit" % name)
        wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        need(wide <= 0, "%s: no sideways scrolling (page is %d px wider than the screen)" % (name, wide))
        need(not errors, "%s: nothing logged as an error %s" % (name, errors[:3]))
    page = browser.new_context(viewport={"width": 1100, "height": 900}, reduced_motion="reduce").new_page()
    page.goto(url)
    page.wait_for_function("document.getElementById('check').textContent.length > 0", timeout=90000)
    need(page.text_content("#verdict").startswith("The light says"), "reduced motion: no replay, the answer at once: %s" % page.text_content("#verdict"))
    page.screenshot(path=os.path.join(out, "reduced_motion.png"))
    browser.close()
if failures:
    raise SystemExit("%d checks failed" % len(failures))
print("all checks passed")
