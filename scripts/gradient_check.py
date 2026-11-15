"""Check the solver's gradient (backward run) against finite differences.

A small block with air pockets; the loss is the design loss for one input.  The gradient run gives d loss / d rho
for all 9,600 cells at once; for a handful of cells the same derivative is measured by brute force: change that
one cell's polymer fraction by one and by two small steps and rerun the forward solve.  The loss is not linear in
a cell's polymer fraction, so the brute-force value depends on the step; the script reports two step sizes.

Run: python scripts/gradient_check.py [r=4] [ranks=4]     (writes artifacts/verify/gradient_check_r<r>.json)
"""
import json
import os
import subprocess
import sys

import numpy as np

from optical_classifier import oneway as ow

r = int(sys.argv[1]) if len(sys.argv) > 1 else 4
ranks = int(sys.argv[2]) if len(sys.argv) > 2 else 4
work = os.path.join("runs", "gradcheck_r%d" % r)
os.makedirs(work, exist_ok=True)
g = ow.Geometry(n=40, s=6, gap_in=4, gap_out=8, pixn=6, pixsize=2, det=4,
                rows=((14, (12, 20, 28)), (20, (11, 17, 23, 29)), (26, (12, 20, 28))))
rng = np.random.default_rng(0)
solid = (rng.random((g.s, g.n, g.n)) > 0.12).astype(np.float32)
amp = ow.embed(g, (rng.random((1, g.pixn * g.pixn)) > 0.5).astype(float))[0]
label = 3
ow.write_device(os.path.join(work, "block.dev"), g, solid)
amp.astype(np.float32).tofile(os.path.join(work, "input.amp"))
masks = ow.det_masks(g)
detmap = np.full((g.n, g.n), 255, dtype=np.uint8)
for c in range(10):
    detmap[masks[c] > 0] = c
detmap.tofile(os.path.join(work, "det.u8"))


def solve(tag, rho, grad):
    pre = os.path.join(work, tag)
    rho.astype(np.float32).tofile(pre + ".rho")
    cmd = ["mpirun", "-np", str(ranks), "solver/wave3d", "--dev", os.path.join(work, "block.dev"), "--rho", pre + ".rho",
           "--amp", os.path.join(work, "input.amp"), "--out", pre, "--r", str(r), "--volume", "0", "--detmap", os.path.join(work, "det.u8"),
           "--label", str(label)] + (["--grad", "1"] if grad else [])
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    return json.load(open(pre + ".json"))


base = solve("base", solid, True)
grad = np.fromfile(os.path.join(work, "base.grad"), dtype=np.float32).reshape(solid.shape)
# the loss must be what the Python definition gives for the same detector powers
p = np.array(base["detector_powers"])
share = p / p.sum()
z = 20 * share
loss_py = -(z[label] - np.log(np.exp(z).sum())) - 0.2 * np.log(p.sum() / (amp ** 2).sum() + 1e-6)
field = ow.read_field(os.path.join(work, "base.field"))[-1]
p_py = ow.powers(g, field[None])[0]
print("loss %.6f (python from the same powers: %.6f); powers agree with the field file to %.1e" % (base["loss"], loss_py, np.abs(p / p_py - 1).max()))

order = np.argsort(-np.abs(grad).ravel())
picks = list(order[:6]) + list(order[40:44]) + list(rng.choice(order[200:3000], 4, replace=False))
rows = []
for flat in picks:
    idx = np.unravel_index(int(flat), solid.shape)
    sign = -1.0 if solid[idx] > 0.5 else 1.0                    # polymer cells can only lose polymer, air cells only gain
    fds = []
    for h in (10 / 255, 51 / 255):                              # the density is stored in steps of 1/255
        f = [base["loss"]]
        for step in (h, 2 * h):
            rho = solid.copy()
            rho[idx] += sign * step
            f.append(solve("fd", rho, False)["loss"])
        fds.append(sign * (-3 * f[0] + 4 * f[1] - f[2]) / (2 * h))   # one-sided, second order
    fd = fds[0]
    rows.append({"cell": [int(v) for v in idx], "was_polymer": bool(solid[idx] > 0.5), "gradient_from_backward_run": float(grad[idx]),
                 "finite_difference": float(fd), "finite_difference_with_5x_larger_step": float(fds[1]),
                 "ratio": float(grad[idx] / fd) if fd else None})
    print(rows[-1], flush=True)
ratios = np.array([q["ratio"] for q in rows])
big = np.array([abs(q["finite_difference"]) for q in rows]) > 0.1 * max(abs(q["finite_difference"]) for q in rows)
res = {"r": r, "geometry": "40 x 40 x 6 cells, 12% air", "label": label, "loss": base["loss"], "loss_from_python_definition": float(loss_py),
       "cells_checked": len(rows), "ratio_min": float(ratios.min()), "ratio_max": float(ratios.max()),
       "ratio_min_among_largest": float(ratios[big].min()), "ratio_max_among_largest": float(ratios[big].max()),
       "seconds_forward_plus_backward": base["wall_s"], "cells": rows, "solver_git": base["git"]}
os.makedirs("artifacts/verify", exist_ok=True)
json.dump(res, open("artifacts/verify/gradient_check_r%d.json" % r, "w"), indent=1, allow_nan=False)
print("ratio gradient / finite difference: %.4f to %.4f over %d cells (%.4f to %.4f among the largest)" % (
    ratios.min(), ratios.max(), len(rows), ratios[big].min(), ratios[big].max()))
