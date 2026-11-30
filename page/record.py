"""The README's animated top image: the built page reading two test digits, recorded frame by frame, with the
project's finding in three numbers under it.

  python page/record.py <url of the built page> <out.webp> [first digit] [second digit]

Run from the repository's root. The digits are indices into the 120 test digits the page carries (default 0 and
82: a 7 and a 2). The loop opens on the second digit already read, runs the first, then the second, and closes
where it opened.

The recording is the page as a visitor sees it in a window 1100 pixels wide, with three things done so that the
file is the same on every machine and loops without a jump.
- The page's clock is replaced by one this script steps (Playwright's clock), so each frame is the page at an exact
  time however long the screenshot takes. CSS transitions run on the browser's own clock, so they are paused and
  stepped by the same amount.
- The loop's length is a whole number of the light's pulse periods (2 s), and it is placed on the camera's slow sway
  (sin(now / 6.5 s)) so that the sway is the same at both ends; the last frames are blended into the frames recorded
  just before the first one.
- The narration is cut instead of faded out: the page fades it over a third of a second while the scene's "Your digit"
  label is already drawn under it.

The line of numbers under the recording is not part of the page. It is added here, in the page's own type, from
the result files: what the first design's model promised and what the full-wave solver measured for it
(artifacts/scores/a0_r6.json), and what the solver measured for the block on the page (the score file named in
page/dist/build.json).

Needs the playwright and pillow packages and an installed Google Chrome (serve page/dist with `python -m http.server`).
"""
import io
import json
import math
import os
import sys

from PIL import Image
from playwright.sync_api import sync_playwright

url, out = sys.argv[1], sys.argv[2]
first = int(sys.argv[3]) if len(sys.argv) > 3 else 0
second = int(sys.argv[4]) if len(sys.argv) > 4 else 82

STEP = 80            # page milliseconds between frames
FRAME = 60           # milliseconds each frame is shown: the recording plays 1.33 times faster than the page
DIGIT = 8000         # page milliseconds per digit: the light arrives after 5.6 s, the answer stays for the rest
OPEN = 480           # page milliseconds of the second digit's answer before the first digit starts
BLEND = 6            # frames at the end that are blended into the ones before the first frame
WIDTH = 960          # width of the file in pixels (recorded at 2176 and reduced)
QUALITY = 80
VIEW, PAD = (1100, 900), 10
SWAY, PULSE = 6500.0, 2000
assert DIGIT % STEP == 0 and OPEN % STEP == 0 and (2 * DIGIT) % PULSE == 0

first_block = json.load(open("artifacts/scores/a0_r6.json"))
shown_block = json.load(open(json.load(open("page/dist/build.json"))["score"]))      # the score file the page was built with
pct = lambda v: "%.1f%%" % (100 * v)
NUMBERS = """<div id="rec">
 <div><div class="rh">First design: digits read correctly, of 10,000 unseen ones</div>
  <div class="rr"><span class="rn">%s</span><span class="rl">promised by<br>the cheap model</span><span class="ra">&rarr;</span>
   <span class="rn">%s</span><span class="rl">measured by the<br>full-wave solver</span></div></div>
 <div class="rs"><div class="rh">With the cheap model repaired</div>
  <div class="rr"><span class="rn">%s</span><span class="rl">measured for<br>the block shown</span></div></div>
</div>
<style>.view{min-height:0!important}.cap:not(.on){transition:none!important}
#rec{display:flex;gap:44px;padding:4px 14px 0;font-family:var(--sans)}#rec .rs{border-left:1px solid var(--line2);padding-left:44px}
#rec .rh{font-size:15px;color:var(--dim);margin-bottom:6px}#rec .rr{display:flex;align-items:center;gap:12px}
#rec .rn{font-size:50px;line-height:1;color:var(--fg)}#rec .rl{font-size:16px;line-height:1.25;color:var(--soft)}
#rec .ra{font-size:34px;color:var(--dim);margin:0 6px}</style>""" % (
    pct(first_block["accuracy_design_model"]), pct(first_block["accuracy_full_wave"]), pct(shown_block["accuracy_full_wave"]))

STEP_CSS = """window.__step = (dt) => { for (const a of document.getAnimations()) {
  if (a.__t === undefined) { a.pause(); a.__t = 0 }
  a.__t += dt; if (a.__t >= a.effect.getComputedTiming().endTime) a.finish(); else a.currentTime = a.__t } }"""

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": VIEW[0], "height": VIEW[1]}, device_scale_factor=2).new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.clock.install()
    page.goto(url)
    page.wait_for_function("window.__ocf && window.__ocf.ready && window.__ocf.selfcheck", timeout=120000)
    page.wait_for_function("window.__ocf.mode === 'idle'", timeout=60000)          # the design replay has finished
    page.evaluate("(h) => document.querySelector('.stage').insertAdjacentHTML('afterend', h)", NUMBERS)
    page.evaluate(STEP_CSS)
    page.clock.pause_at(page.evaluate("Date.now()") / 1000 + 0.1)
    now = page.evaluate("performance.now()")
    n = 2 * DIGIT // STEP                                                           # frames in the loop
    start = SWAY * math.pi / 2 - DIGIT - STEP - (DIGIT - OPEN)                      # the warm-up run of the second digit
    while start < now + 200:
        start += 2 * math.pi * SWAY
    page.clock.run_for(round(start - now))
    box, num = page.locator(".stage").bounding_box(), page.locator("#rec").bounding_box()
    clip = {"x": box["x"] - PAD, "y": box["y"] - PAD, "width": box["width"] + 2 * PAD, "height": num["y"] + num["height"] - box["y"] + 2 * PAD}
    assert clip["y"] + clip["height"] <= VIEW[1], "the window is too short for the recording"

    def small(png):
        im = Image.open(io.BytesIO(png)).convert("RGB")
        return im.resize((WIDTH, round(im.height * WIDTH / im.width)), Image.LANCZOS)

    read, frames, before = [], [], []
    page.evaluate("window.__ocf.runTest(%d)" % second)
    for k in range((DIGIT - OPEN) // STEP + n):
        t = k * STEP
        if t in (DIGIT, 2 * DIGIT):
            read.append(page.evaluate("window.__ocf.last"))
            page.evaluate("window.__ocf.runTest(%d)" % (first if t == DIGIT else second))
        page.clock.run_for(STEP)
        page.evaluate("window.__step(%d)" % STEP)
        if t >= DIGIT - OPEN:
            frames.append(small(page.screenshot(clip=clip)))
        elif t >= DIGIT - OPEN - BLEND * STEP:
            before.append(small(page.screenshot(clip=clip)))
    read.append(page.evaluate("window.__ocf.last"))
    browser.close()

assert len(frames) == n and len(before) == BLEND and not errors, (len(frames), len(before), errors)
for i in range(BLEND):
    frames[n - BLEND + i] = Image.blend(frames[n - BLEND + i], before[i], (i + 1) / (BLEND + 1))
os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
frames[0].save(out, save_all=True, append_images=frames[1:], duration=FRAME, loop=0, quality=QUALITY, method=6)
for g, r in zip((second, first, second), read):
    print("test digit %d, a %d: the light says %d, with %.0f%% of the detected light" % (g, r["label"], r["answer"], 100 * max(r["shares"])))
    assert r["answer"] == r["label"] and r["light"]
print("wrote %s: %d frames of %d x %d, %.1f s, %.2f MB" % (out, n, frames[0].width, frames[0].height, n * FRAME / 1000, os.path.getsize(out) / 1e6))
