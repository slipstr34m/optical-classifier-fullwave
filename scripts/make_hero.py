"""Top image for the README: one digit going through the block, full simulation next to the one-way model.

Run: python scripts/make_hero.py <design dir> <wave3d .field with --volume 1> <digit index> <out.png>
"""
import dataclasses
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from carved_light import oneway as ow
from carved_light.design import load

design, fieldfile, digit, out = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
meta = json.load(open(os.path.join(design, "design.json")))
g = dataclasses.replace(ow.SMALL, n_lo=meta["n_lo"])
solid = np.load(os.path.join(design, "solid.npy"))
x, y = load(g, "test")
amp = ow.embed(g, x[digit:digit + 1])
full = ow.read_field(fieldfile)
_, planes = ow.forward(g, amp, solid, planes=True, background=meta["background"])
one = planes[:, 0]
masks = ow.det_masks(g)

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "text.color": "#e8e4e2", "axes.labelcolor": "#a39b9b",
                     "xtick.color": "#a39b9b", "ytick.color": "#a39b9b", "axes.edgecolor": "#3a3436"})
fig = plt.figure(figsize=(12, 5.6), facecolor="#0d0c0e")
gs = fig.add_gridspec(2, 4, width_ratios=[0.9, 3.2, 1.25, 1.25], hspace=0.28, wspace=0.22, left=0.03, right=0.985, top=0.86, bottom=0.08)
ext = [0, g.m * ow.PITCH, 0, g.n * ow.PITCH]
for row, (name, f) in enumerate((("full simulation (reflections included)", full), ("cheap one-way model used for the design", one))):
    side = (np.abs(f) ** 2).sum(1).T                                # looking from the side: summed along the line of sight
    p = (np.abs(f[-1]) ** 2 * masks).sum((1, 2))
    if row == 0:
        ax = fig.add_subplot(gs[:, 0])
        ax.imshow(amp[0], cmap="gray", extent=[0, 32, 0, 32])
        ax.set_title("input: a handwritten %d\n(stencil in the beam)" % y[digit], fontsize=10)
        ax.set_xticks([]); ax.set_yticks([])
    ax = fig.add_subplot(gs[row, 1])
    ax.imshow(side ** 0.6, cmap="inferno", extent=ext, aspect="auto", origin="upper")
    ax.axvspan(g.gap_in * ow.PITCH, (g.gap_in + g.s) * ow.PITCH, color="#5b8cff", alpha=0.13, lw=0)
    ax.text((g.gap_in + g.s / 2) * ow.PITCH, 1.6, "block of polymer with air pockets", color="#9db7ff", ha="center", fontsize=9)
    ax.set_title(name, fontsize=10, loc="left")
    ax.set_yticks([])
    if row == 1:
        ax.set_xlabel("distance travelled (wavelengths)")
    else:
        ax.set_xticks([])
    ax = fig.add_subplot(gs[row, 2])
    ax.imshow(np.abs(f[-1]) ** 2, cmap="inferno", extent=[0, 32, 32, 0])
    c = 0
    for yy, xs in g.rows:
        for xx in xs:
            win = c == p.argmax()
            ax.add_patch(plt.Rectangle(((xx - g.det / 2) * 0.5, (yy - g.det / 2) * 0.5), g.det * 0.5, g.det * 0.5, fill=False,
                                       ec="#ffffff" if win else "#ffc27a", lw=1.8 if win else 0.6))
            ax.text(xx * 0.5, (yy - g.det / 2) * 0.5 - 0.6, str(c), color="#ffffff" if win else "#ffc27a", ha="center", fontsize=8,
                    fontweight="bold" if win else "normal")
            c += 1
    ax.set_xticks([]); ax.set_yticks([])
    if row == 0:
        ax.set_title("light on the ten detectors", fontsize=10)
    ax = fig.add_subplot(gs[row, 3])
    ax.set_facecolor("#0d0c0e")
    cols = ["#ffc27a" if i == p.argmax() else "#b3261e" for i in range(10)]
    ax.bar(range(10), p / p.sum(), color=cols)
    ax.set_xticks(range(10)); ax.set_yticks([])
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    if row == 0:
        ax.set_title("answer: %d" % p.argmax(), fontsize=10)
    else:
        ax.set_title("answer: %d" % p.argmax(), fontsize=10)
fig.suptitle("A block of plastic reads a handwritten digit with light", fontsize=15, x=0.03, ha="left", y=0.965)
fig.savefig(out, dpi=170, facecolor=fig.get_facecolor())
print("wrote", out)
