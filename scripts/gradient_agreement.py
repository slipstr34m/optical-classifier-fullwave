"""Does a cheap model point in the same direction as the full-wave solver?

For one block and a few digits, compare the gradient of the design loss with respect to every block cell as given by
(a) the solver's backward run (exact for the full-wave equations) and (b) back-propagation through each cheap model.
The comparison is the cosine between the two gradient fields; it is made on the polymer cells (where both
gradients are in the same units) and separately on the pocket cells.

Run: python scripts/gradient_agreement.py <design name> [r=6] [digits=0,1,2] [ranks=4] [settle=90]
Writes artifacts/scores/gradient_agreement_<design>.json
"""
import json
import os
import subprocess
import sys

import numpy as np
import torch

from optical_classifier import oneway as ow
from optical_classifier.design import constants, detector_powers, load, read_design

name = sys.argv[1]
r = int(sys.argv[2]) if len(sys.argv) > 2 else 6
digits = [int(v) for v in sys.argv[3].split(",")] if len(sys.argv) > 3 else [0, 1, 2]
ranks = int(sys.argv[4]) if len(sys.argv) > 4 else 4
settle = int(sys.argv[5]) if len(sys.argv) > 5 else 90
design = os.path.join("runs", "design", name)
g, _ = read_design(design)
solid = np.load(os.path.join(design, "solid.npy"))
x, y = load(g, "test")
work = os.path.join(design, "grad_r%d" % r)
os.makedirs(work, exist_ok=True)
masks = ow.det_masks(g)
detmap = np.full((g.n, g.n), 255, dtype=np.uint8)
for c in range(10):
    detmap[masks[c] > 0] = c
detmap.tofile(os.path.join(work, "det.u8"))
models = [("B: polymer", ow.POLYMER), ("C: 3 x 3 samples, 2 sub-steps", ow.Model(1.5, True, 3, 2)), ("C: 3 x 3 samples, 4 sub-steps", ow.POLYMER_FINE)]
cos = lambda a, b: float((a * b).sum() / np.sqrt((a * a).sum() * (b * b).sum()))
rows = []
for d in digits:
    amp = ow.embed(g, x[d:d + 1])
    pre = os.path.join(work, "digit%05d" % d)
    if not os.path.exists(pre + ".grad"):
        amp[0].astype(np.float32).tofile(pre + ".amp")
        subprocess.run(["mpirun", "-np", str(ranks), "solver/wave3d", "--dev", os.path.join(design, "device.bin"), "--amp", pre + ".amp", "--out", pre,
                        "--r", str(r), "--volume", "0", "--nlow", str(g.n_lo), "--settle", str(settle), "--detmap", os.path.join(work, "det.u8"),
                        "--label", str(int(y[d])), "--grad", "1"], check=True, stdout=subprocess.DEVNULL)
    full = np.fromfile(pre + ".grad", dtype=np.float32).reshape(solid.shape).astype(np.float64)
    facts = json.load(open(pre + ".json"))
    row = {"digit": d, "label": int(y[d]), "full_wave_loss": facts["loss"], "full_wave_answer": int(np.argmax(facts["detector_powers"])),
           "seconds_forward_plus_backward": facts["wall_s"], "ranks": ranks, "r": r, "settle_periods": facts["settle_periods"], "models": {}}
    for label, model in models:
        rho = torch.tensor(solid.astype(np.float32), requires_grad=True)
        p = detector_powers(g, model, constants(g, model), torch.tensor(amp.astype(np.float32)), rho, save_memory=model.up > 1)
        tot = float((amp ** 2).sum())
        share = p / p.sum(1, keepdim=True)
        loss = torch.nn.functional.cross_entropy(20 * share, torch.tensor([int(y[d])])) - 0.2 * torch.log(p.sum(1) / tot + 1e-6).mean()
        loss.backward()
        cheap = rho.grad.numpy().astype(np.float64)
        row["models"][label] = {"loss": float(loss), "answer": int(p.argmax()), "cosine_on_polymer_cells": round(cos(full[solid > 0], cheap[solid > 0]), 4),
                                "cosine_on_pocket_cells": round(cos(full[solid == 0], cheap[solid == 0]), 4),
                                "same_sign_among_the_1000_largest": round(float((np.sign(full) == np.sign(cheap))[np.argsort(-np.abs(full).ravel())[:1000] // 1 ].mean()) if False else
                                                                    float((np.sign(full.ravel()) == np.sign(cheap.ravel()))[np.argsort(-np.abs(full).ravel())[:1000]].mean()), 4)}
    rows.append(row)
    print(json.dumps(row), flush=True)
json.dump(rows, open("artifacts/scores/gradient_agreement_%s.json" % name, "w"), indent=1, allow_nan=False)
