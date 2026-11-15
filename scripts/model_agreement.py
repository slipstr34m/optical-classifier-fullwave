"""How well does each cheap one-way model predict what the full-wave solver says about the same block?

For every device with a 196-solve full-wave sweep in artifacts/basis, build the same 196 single-pixel fields with
each cheap-model variant and compare, over all 10,000 test digits: the fields, the detector that wins, the
predicted accuracy and the predicted light on the detectors.

Run: python scripts/model_agreement.py [device ...]      (writes artifacts/scores/model_agreement.json)
"""
import json
import os
import sys
import time

import numpy as np

from optical_classifier import oneway as ow
from optical_classifier.design import load, pixel_basis, read_design, score_from_basis

VARIANTS = [("A: air between thin masks, first implementation", ow.Model(1.0, False, 1, 1)),
            ("A: air between thin masks", ow.Model(1.0, True, 1, 1)),
            ("B: polymer, first implementation", ow.Model(1.5, False, 1, 1)),
            ("B: polymer", ow.Model(1.5, True, 1, 1)),
            ("B with 4 sub-steps per layer", ow.Model(1.5, True, 1, 4)),
            ("B with 3 x 3 samples per cell", ow.Model(1.5, True, 3, 1)),
            ("C: polymer, 3 x 3 samples per cell, 2 sub-steps", ow.Model(1.5, True, 3, 2)),
            ("C: polymer, 3 x 3 samples per cell, 4 sub-steps", ow.Model(1.5, True, 3, 4)),
            ("C: polymer, 3 x 3 samples per cell, 8 sub-steps", ow.Model(1.5, True, 3, 8))]

names = sys.argv[1:] or ["a0", "b_nlo1.40", "b_nlo1.00"]
out_path = "artifacts/scores/model_agreement.json"
rows = json.load(open(out_path)) if os.path.exists(out_path) else []
for name in names:
    design = os.path.join("runs", "design", name)
    g, _ = read_design(design)
    solid = np.load(os.path.join(design, "solid.npy"))
    x, y = load(g, "test")
    npix = g.pixn * g.pixn
    full = np.stack([ow.read_field("artifacts/basis/%s_r6/pix%03d.field" % (name, p))[-1] for p in range(npix)]).reshape(npix, -1)
    facts = json.load(open("artifacts/basis/%s_r6/pix000.json" % name))
    ref = score_from_basis(g, full, x, y)
    for label, model in VARIANTS:
        t0 = time.time()
        basis = pixel_basis(g, solid, model)
        res = score_from_basis(g, basis, x, y)
        od = x[:2000].astype(np.complex128) @ basis
        fd = x[:2000].astype(np.complex128) @ full
        overlap = np.abs((od.conj() * fd).sum(1)) / np.linalg.norm(od, axis=1) / np.linalg.norm(fd, axis=1)
        row = {"device": name, "n_lo": g.n_lo, "model": label, "model_key": model.name,
               "full_wave_accuracy": ref["accuracy"], "predicted_accuracy": res["accuracy"],
               "same_answer_as_full_wave": float((res["pred"] == ref["pred"]).mean()),
               "full_wave_light_on_detectors": ref["light_on_detectors"], "predicted_light_on_detectors": res["light_on_detectors"],
               "field_overlap_mean_first_2000_digits": float(overlap.mean()),
               "full_wave": {"solver_version": facts.get("solver_version", 1), "r": facts["r"], "settle_periods": facts["settle_periods"]}}
        rows = [r for r in rows if not (r["device"] == name and r["model_key"] == model.name)] + [row]
        json.dump(rows, open(out_path, "w"), indent=1)
        print("%-10s %-52s predicted %.4f (full wave %.4f) same answer %.4f light %.3f (full %.3f) overlap %.3f  [%.0f s]" % (
            name, label, res["accuracy"], ref["accuracy"], row["same_answer_as_full_wave"], res["light_on_detectors"],
            ref["light_on_detectors"], row["field_overlap_mean_first_2000_digits"], time.time() - t0), flush=True)
