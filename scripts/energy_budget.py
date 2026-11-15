"""Where does the light go?  For each block: the share of the incoming light that is reflected back, that reaches
the detector plane, that lands on the ten detectors, and that leaves through the absorbing side walls.

Method: one full-wave run with the block and one with an empty box, same input, every plane written.  In front of
the block the difference of the two fields is exactly the reflected wave (the solver is linear).  Light crossing a
plane in air is counted per plane-wave component, weighted by its wavenumber along z.  "Just behind the block" is
the plane half a wavelength after the block's back face: what has got through the block and is still in the box.

Run: python scripts/energy_budget.py [r=6] [digit=0] [ranks=4] [more design names ...]
     (writes artifacts/scores/energy_budget.json; solves are kept in runs/budget_r<r>/ and reused)
"""
import dataclasses
import json
import os
import subprocess
import sys

import numpy as np

from optical_classifier import oneway as ow
from optical_classifier.design import load, read_design

r = int(sys.argv[1]) if len(sys.argv) > 1 else 6
digit = int(sys.argv[2]) if len(sys.argv) > 2 else 0
ranks = int(sys.argv[3]) if len(sys.argv) > 3 else 4
work = os.path.join("runs", "budget_r%d" % r)
os.makedirs(work, exist_ok=True)
g0 = ow.SMALL
x, y = load(g0, "test")
amp = ow.embed(g0, x[digit:digit + 1])[0]
amp.astype(np.float32).tofile(os.path.join(work, "digit.amp"))
fx = np.fft.fftfreq(g0.n, ow.PITCH)
arg = 1.0 - (fx[:, None] ** 2 + fx[None, :] ** 2)
kz = np.sqrt(np.maximum(arg, 0))                     # in units of the wavenumber in air; 0 for what does not propagate


def flux(field):
    return float((kz * np.abs(np.fft.fft2(field)) ** 2).sum())


def solve(tag, g, solid):
    pre = os.path.join(work, tag)
    if not os.path.exists(pre + ".json"):
        ow.write_device(pre + ".dev", g, solid)
        subprocess.run(["mpirun", "-np", str(ranks), "solver/wave3d", "--dev", pre + ".dev", "--amp", os.path.join(work, "digit.amp"),
                        "--out", pre, "--r", str(r), "--nlow", str(g.n_lo), "--volume", "1"], check=True, stdout=subprocess.DEVNULL)
    return ow.read_field(pre + ".field"), json.load(open(pre + ".json"))


empty, empty_facts = solve("empty", g0, np.zeros((g0.s, g0.n, g0.n), dtype=np.uint8))
incident = flux(empty[0])
front = 2                                            # a plane one wavelength after the input, well before the block
masks = ow.det_masks(g0).sum(0)
rows = []
cases = [("empty box", None), ("solid polymer block", "solid")] + [(n, n) for n in ("b_nlo1.45", "b_nlo1.40", "b_nlo1.30", "b_nlo1.00", "a0")]
cases += [(n, n) for n in sys.argv[4:]]
for label, name in cases:
    if name is None:
        f, facts, g = empty, empty_facts, g0
    elif name == "solid":
        g = g0
        f, facts = solve("solid", g, np.ones((g.s, g.n, g.n), dtype=np.uint8))
    else:
        g, _ = read_design(os.path.join("runs", "design", name))
        f, facts = solve(name, g, np.load(os.path.join("runs", "design", name, "solid.npy")))
    reflected = flux(f[front] - empty[front]) / incident
    through = flux(f[-1]) / incident
    behind = flux(f[g.gap_in + g.s + 1]) / incident
    rows.append({"block": label, "second_material_index": g.n_lo if name not in (None, "solid") else None, "digit": digit, "r": r,
                 "reflected": round(reflected, 4), "just_behind_the_block": round(behind, 4), "reaches_detector_plane": round(through, 4),
                 "lands_on_detectors": round(float((np.abs(f[-1]) ** 2 * masks).sum() / (np.abs(amp) ** 2).sum()), 4),
                 "share_of_detected_light_on_the_winner": round(float(ow.powers(g, f[-1:])[0].max() / ow.powers(g, f[-1:])[0].sum()), 4),
                 "leaves_through_the_sides": round(1 - reflected - through, 4),
                 "settle_periods": facts["settle_periods"], "window_change": facts["window_change"]})
    print(rows[-1], flush=True)
os.makedirs("artifacts/scores", exist_ok=True)
json.dump(rows, open("artifacts/scores/energy_budget.json", "w"), indent=1, allow_nan=False)
