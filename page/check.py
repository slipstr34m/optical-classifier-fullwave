"""Open the built page in a real browser and check what a visitor would get.

  python page/check.py <url of the built page> <directory for screenshots>

Checks, at desktop and at phone width: the data load, in UTF-8 and in Cal Sans; the page's own arithmetic gives
the full simulation's answer on all 120 test digits it carries (its self-check); a test digit gets an answer and
its light; on every one of the 120 test digits the light the flow lines carry onto the detectors (their brightness
at the detector plane) picks the full simulation's answer wherever its top two detectors differ by at least 3% of
the detected light (a detector's share is carried by the few dozen lines that land on it, so closer calls can
flip; the misses are printed), and is spread over the ten detectors like the simulation's light (total-variation distance
below 0.15); a digit drawn on the pad gets an answer; the slider shows a layer; replaying the design works, also
when pressed while the light is still on its way; nothing is logged as an error or as a WebGL warning; the page
does not scroll sideways; once there is light the mini-player appears, a tap swaps it with the main view (the side
view with the light's wave crests) and back, turning the scene by hand leaves the side view, and the expand button puts
the scene on the whole window and Escape brings it back.  On 1366 x 768 and 1280 x 720 laptop screens the pad, Run, the answer, the mini-player and expand are all on
the first screen.
Once more with reduced motion: no animation, the answer at once.  Once more without WebGL 2: the answer still
comes and can be seen, the 3-D view and the light data are left out.
Needs the playwright package and an installed Google Chrome (serve page/dist with `python -m http.server`).
"""
import os
import sys

from playwright.sync_api import sync_playwright

url, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
SEVEN = [(0.25, 0.25), (0.5, 0.25), (0.75, 0.25), (0.65, 0.45), (0.55, 0.65), (0.48, 0.85)]      # a 7, as mouse strokes
ANSWERED = "!document.getElementById('answer').hidden"
failures = []


def need(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        failures.append(what)


def watch(page):
    errors, fetched = [], []
    page.on("console", lambda m: errors.append(m.text) if (m.type == "error" and "Failed to load resource" not in m.text)
            or (m.type == "warning" and m.text.startswith("WebGL")) else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: errors.append("%d %s" % (r.status, r.url)) if r.status >= 400 and "favicon" not in r.url else None)
    page.on("request", lambda r: fetched.append(r.url))
    return errors, fetched


def draw(page, pts):
    page.click("#clear")
    page.locator("#pad").scroll_into_view_if_needed()
    box = page.locator("#pad").bounding_box()
    page.mouse.move(box["x"] + pts[0][0] * box["width"], box["y"] + pts[0][1] * box["height"])
    page.mouse.down()
    for fx, fy in pts[1:]:
        page.mouse.move(box["x"] + fx * box["width"], box["y"] + fy * box["height"], steps=8)
    page.mouse.up()


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    for name, width, height in (("desktop", 1280, 900), ("phone", 400, 860)):
        page = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2).new_page()
        errors, _ = watch(page)
        page.goto(url)
        page.wait_for_function("window.__ocf && window.__ocf.ready && window.__ocf.selfcheck", timeout=120000)
        sc = page.evaluate("window.__ocf.selfcheck")
        need(sc["agree"] == sc["total"], "%s: self-check: the page gives the full simulation's answer on %d of %d test digits (reads %d correctly)" % (
            name, sc["agree"], sc["total"], sc["right"]))
        cs, font = page.evaluate("[document.characterSet, document.fonts.check('16px \"Cal Sans\"')]")
        need(cs == "UTF-8" and font, "%s: the page is read as %s and Cal Sans is loaded (%s)" % (name, cs, font))
        page.screenshot(path=os.path.join(out, "%s_1_start.png" % name))
        page.evaluate("window.__ocf.runTest(0)")
        page.wait_for_timeout(2500)
        page.screenshot(path=os.path.join(out, "%s_2_running.png" % name))
        page.wait_for_function(ANSWERED, timeout=20000)
        page.wait_for_timeout(1500)
        last = page.evaluate("window.__ocf.last")
        need(last["light"] and last["answer"] == last["label"], "%s: test digit 0 (a %d): the light says %d" % (name, last["label"], last["answer"]))
        page.screenshot(path=os.path.join(out, "%s_3_answer.png" % name))
        flows = page.evaluate("(() => { const r = []; for (let g = 0; g < 120; g++) r.push(window.__ocf.flowCheck(g)); return r })()")
        clear = [f for f in flows if f["margin"] >= 0.03]
        hit = sum(f["lineBest"] == f["best"] for f in clear)
        tv = max(f["tv"] for f in flows)
        misses = ["digit %d: %d for %d, top two %.1f%% apart" % (g, f["lineBest"], f["best"], 100 * f["margin"])
                  for g, f in enumerate(flows) if f["lineBest"] != f["best"]]
        need(hit == len(clear), "%s: the light on the flow lines picks the full simulation's answer on %d of the %d test digits whose top two "
             "detectors differ by at least 3%% (on %d of all %d; %s)" % (name, hit, len(clear), sum(f["lineBest"] == f["best"] for f in flows),
                                                                      len(flows), "; ".join(misses) or "no misses"))
        need(tv < 0.15, "%s: the flow lines spread the light over the detectors like the simulation: total-variation distance at most %.3f "
             "(median %.3f)" % (name, tv, sorted(f["tv"] for f in flows)[len(flows) // 2]))
        b = flows[0]["bundle"]
        print("      %s: light on the flow lines of test digit 0, launched light = 1: %s" % (
            name, ", ".join("plane %s %.2f" % (k, b[k]) for k in sorted(b, key=int))))
        draw(page, SEVEN)
        page.click("#run")
        page.wait_for_timeout(300)
        page.wait_for_function(ANSWERED, timeout=20000)
        last = page.evaluate("window.__ocf.last")
        need(last["answer"] == 7, "%s: a 7 drawn with the mouse: the light says %d" % (name, last["answer"]))
        page.wait_for_timeout(6500)
        page.evaluate("var s=document.getElementById('slice');s.value='16';s.dispatchEvent(new Event('input'))")
        need(page.text_content("#sliceval").strip() == "Layer 16 of 32", "%s: the slider shows a layer: %s" % (name, page.text_content("#sliceval").strip()))
        page.locator("#view").scroll_into_view_if_needed()
        page.wait_for_timeout(800)
        page.screenshot(path=os.path.join(out, "%s_4_slice.png" % name))
        page.click("#replay")
        page.wait_for_timeout(1500)
        mode = page.evaluate("window.__ocf.mode")
        page.screenshot(path=os.path.join(out, "%s_5_replay.png" % name))
        page.click("#replay")                                     # again: the cached block shapes must hold up
        page.wait_for_timeout(5000)
        need(mode == "carve" and page.evaluate("window.__ocf.mode") == "steady" and page.evaluate(ANSWERED),
             "%s: the design replays, twice, and hands back to the digit's light" % name)
        page.evaluate("window.__ocf.runTest(1)")
        page.wait_for_timeout(1500)
        page.click("#replay")                                     # while the light is still on its way
        page.wait_for_timeout(5000)
        need(page.evaluate(ANSWERED) and page.text_content("#ansv").strip() == str(page.evaluate("window.__ocf.last.answer")),
             "%s: a replay pressed while the light travels still ends with the answer" % name)
        page.locator("#view").scroll_into_view_if_needed()
        need(page.is_visible("#pip"), "%s: the mini-player is there once there is light" % name)
        page.click("#pip")
        page.wait_for_timeout(1800)
        st = page.evaluate("[window.__ocf.side, window.__ocf.sideK, document.getElementById('pipl').textContent, window.__ocf.rowsDrawn]")
        page.screenshot(path=os.path.join(out, "%s_7_side.png" % name))
        boxes = [page.locator(sel).bounding_box() for sel in ("#pip", "#answer", "#expand")]
        def apart(a, b):
            return a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"] or a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"]
        clear = apart(boxes[0], boxes[1]) and apart(boxes[0], boxes[2]) and apart(boxes[1], boxes[2])
        need(st[0] is True and st[1] == 1 and st[2] == "3-D view" and clear and st[3] == 3,
             "%s: a tap on the mini-player swaps in the side view with all three rows of detectors labelled (%s); mini-player, answer and "
             "expand button do not overlap" % (name, st))
        page.click("#pip")
        page.wait_for_timeout(1800)
        need(page.evaluate("[window.__ocf.side, window.__ocf.sideK, document.getElementById('pipl').textContent]") == [False, 0, "Side view"],
             "%s: a second tap swaps the 3-D view back" % name)
        page.click("#pip")
        page.wait_for_timeout(1800)
        vb = page.locator("#view").bounding_box()
        page.mouse.move(vb["x"] + vb["width"] * 0.4, vb["y"] + vb["height"] * 0.5)
        page.mouse.down()
        page.mouse.move(vb["x"] + vb["width"] * 0.55, vb["y"] + vb["height"] * 0.5, steps=6)
        page.mouse.up()
        page.wait_for_timeout(1800)
        need(page.evaluate("[window.__ocf.side, window.__ocf.sideK, document.getElementById('pipl').textContent]") == [False, 0, "Side view"],
             "%s: turning the scene by hand leaves the side view" % name)
        page.click("#expand")
        page.wait_for_timeout(700)
        vb = page.locator("#view").bounding_box()
        big = page.evaluate("[window.__ocf.expanded, window.innerWidth, window.innerHeight]")
        page.screenshot(path=os.path.join(out, "%s_8_expanded.png" % name))
        page.keyboard.press("Escape")
        page.wait_for_timeout(700)
        need(big[0] is True and abs(vb["width"] - big[1]) <= 2 and abs(vb["height"] - big[2]) <= 2 and page.evaluate("window.__ocf.expanded") is False,
             "%s: expand fills the window (%dx%d of %dx%d) and Escape brings the page back" % (name, vb["width"], vb["height"], big[1], big[2]))
        wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        need(wide <= 0, "%s: no sideways scrolling (page is %d px wider than the screen)" % (name, wide))
        need(not errors, "%s: nothing logged as an error or WebGL warning %s" % (name, errors[:3]))
        page.screenshot(path=os.path.join(out, "%s_6_full.png" % name), full_page=True)

    for lw, lh in ((1366, 768), (1280, 720)):
        page = browser.new_context(viewport={"width": lw, "height": lh}).new_page()
        page.goto(url)
        page.wait_for_function("window.__ocf && window.__ocf.ready", timeout=120000)
        page.evaluate("window.__ocf.runTest(0)")
        page.wait_for_function(ANSWERED, timeout=20000)
        page.wait_for_timeout(300)
        seen = {sel: page.locator(sel).bounding_box() for sel in ("#pad", "#run", "#answer", "#pip", "#expand")}
        need(page.evaluate("window.scrollY") == 0 and all(b and b["y"] >= 0 and b["y"] + b["height"] <= lh for b in seen.values()),
             "%d x %d: the pad, Run, the answer, the mini-player and expand are on the first screen (%s)" % (lw, lh, ", ".join(
                 "%s %d-%d" % (k, v["y"], v["y"] + v["height"]) for k, v in seen.items() if v)))

    page = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce").new_page()
    errors, _ = watch(page)
    page.goto(url)
    page.wait_for_function("window.__ocf && window.__ocf.ready", timeout=120000)
    page.click("#sample")
    page.wait_for_timeout(400)
    need(page.evaluate(ANSWERED) and page.evaluate("window.__ocf.last.light"), "reduced motion: the answer and the light at once")
    page.click("#pip")
    page.wait_for_timeout(200)
    need(page.evaluate("[window.__ocf.side, window.__ocf.sideK]") == [True, 1], "reduced motion: the mini-player swaps in the side view at once, without a glide")
    need(not errors, "reduced motion: nothing logged as an error %s" % errors[:3])
    page.screenshot(path=os.path.join(out, "reduced_motion.png"))

    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    ctx.add_init_script("HTMLCanvasElement.prototype.getContext=(function(g){return function(t,o){return t==='webgl2'?null:g.call(this,t,o)}})(HTMLCanvasElement.prototype.getContext)")
    page = ctx.new_page()
    errors, fetched = watch(page)
    page.goto(url)
    page.wait_for_function("document.getElementById('sample') && !document.getElementById('sample').disabled", timeout=120000)
    page.click("#sample")
    page.wait_for_timeout(400)
    box = page.locator("#answer").bounding_box()
    need(page.evaluate(ANSWERED) and box and box["width"] > 0 and box["height"] > 0, "without WebGL 2: the answer still comes and can be seen")
    need(page.evaluate("getComputedStyle(document.getElementById('gl')).display") == "none"
         and page.evaluate("document.getElementById('pip').hidden && document.getElementById('expand').hidden")
         and not any("planes" in u for u in fetched), "without WebGL 2: the 3-D view, the mini-player and expand are left out, and so are the light data")
    need(not errors, "without WebGL 2: nothing logged as an error %s" % errors[:3])
    page.screenshot(path=os.path.join(out, "without_webgl.png"))
    browser.close()
if failures:
    raise SystemExit("%d checks failed" % len(failures))
print("all checks passed")
