"""Top image for the README: one handwritten digit going through a block, as the full-wave solver sees it.

Run: python scripts/make_hero.py <design dir> <wave3d .field written with --volume 1> <digit index> <out.png>
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from optical_classifier import oneway as ow
from optical_classifier.design import load, read_design

design, fieldfile, digit, out = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
g, model = read_design(design)
x, y = load(g, "test")
amp = ow.embed(g, x[digit:digit + 1])
full = ow.read_field(fieldfile)
masks = ow.det_masks(g)
p = (np.abs(full[-1]) ** 2 * masks).sum((1, 2))
win = int(p.argmax())

SURFACE, INK, INK2, MUTED, AXIS, ACCENT, REST = "#1a1a19", "#f0efec", "#c3c2b7", "#898781", "#383835", "#3987e5", "#52514e"
FONT = ["Helvetica Neue", "Arial", "DejaVu Sans"]
plt.rcParams.update({"font.family": FONT, "font.size": 10, "text.color": INK, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
                     "axes.edgecolor": AXIS})
fig = plt.figure(figsize=(12, 3.9), facecolor=SURFACE)
gs = fig.add_gridspec(1, 4, width_ratios=[0.95, 3.3, 1.25, 1.35], wspace=0.16, left=0.02, right=0.985, top=0.76, bottom=0.17)

ax = fig.add_subplot(gs[0])
ax.imshow(amp[0], cmap="gray", extent=[0, g.n * ow.PITCH, g.n * ow.PITCH, 0])
ax.set_title("1 · a handwritten %d,\nas a stencil in the beam" % y[digit], fontsize=10, color=INK2, loc="left")
ax.set_xticks([]); ax.set_yticks([])

ax = fig.add_subplot(gs[1])
side = (np.abs(full) ** 2).sum(1).T                                   # looking from the side: summed along the line of sight
im = ax.imshow(side ** 0.6, cmap="inferno", extent=[0, g.m * ow.PITCH, 0, g.n * ow.PITCH], aspect="auto", origin="upper")
x0, x1 = g.gap_in * ow.PITCH, (g.gap_in + g.s) * ow.PITCH
for xx in (x0, x1):
    ax.axvline(xx, color="#9db7ff", linewidth=0.8, alpha=0.7)
second = "air pockets" if g.n_lo == 1.0 else "water-filled pockets" if abs(g.n_lo - 1.33) < 0.005 else "pockets of n = %.2f" % g.n_lo
ax.text((x0 + x1) / 2, 1.3, "block: polymer with %s" % second, color="#c9d7ff", ha="center", fontsize=9)
ax.set_title("2 · the light crosses the block (seen from the side, full-wave simulation)", fontsize=10, color=INK2, loc="left")
ax.set_yticks([])
ax.set_xlabel("distance travelled, in wavelengths")
cax = ax.inset_axes([0.80, 0.9, 0.17, 0.035])
cb = fig.colorbar(im, cax=cax, orientation="horizontal")
cb.set_ticks([])
cb.outline.set_visible(False)
ax.text(0.795, 0.917, "dim", transform=ax.transAxes, ha="right", va="center", fontsize=7.5, color=INK2)
ax.text(0.975, 0.917, "bright", transform=ax.transAxes, ha="left", va="center", fontsize=7.5, color=INK2, clip_on=False)

ax = fig.add_subplot(gs[2])
ax.imshow(np.abs(full[-1]) ** 2, cmap="inferno", extent=[0, g.n * ow.PITCH, g.n * ow.PITCH, 0])
c = 0
for yy, xs in g.rows:
    for xx in xs:
        w = c == win
        ax.add_patch(plt.Rectangle(((xx - g.det / 2) * ow.PITCH, (yy - g.det / 2) * ow.PITCH), g.det * ow.PITCH, g.det * ow.PITCH, fill=False,
                                   ec="#ffffff" if w else "#c3c2b7", lw=1.8 if w else 0.6))
        ax.text(xx * ow.PITCH, (yy - g.det / 2) * ow.PITCH - 0.6, str(c), color="#ffffff" if w else "#c3c2b7", ha="center", fontsize=8,
                fontweight="bold" if w else "normal")
        c += 1
ax.set_xticks([]); ax.set_yticks([])
ax.set_title("3 · ten detectors", fontsize=10, color=INK2, loc="left")

ax = fig.add_subplot(gs[3])
ax.set_facecolor(SURFACE)
share = p / p.sum()
ax.bar(range(10), 100 * share, color=[ACCENT if i == win else REST for i in range(10)], width=0.62)
ax.set_xticks(range(10))
ax.set_yticks([])
for s in ("top", "right", "left"):
    ax.spines[s].set_visible(False)
ax.annotate("%.0f%%" % (100 * share[win]), (win, 100 * share[win]), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=9, color=INK)
ax.set_title("4 · the brightest one answers: %d" % win, fontsize=10, color=INK2, loc="left")
ax.set_xlabel("detector (share of the detected light)")

fig.text(0.02, 0.955, "A block of plastic reads a handwritten digit with light", fontsize=15, fontweight="bold", color=INK, ha="left", va="top")
os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
fig.savefig(out, dpi=170, facecolor=SURFACE)
print("wrote %s ; answer %d, label %d, share of the detected light on the winner %.3f" % (out, win, y[digit], share[win]))
