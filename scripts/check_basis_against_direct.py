"""Does the 196-solve pixel basis reproduce full-wave runs of whole digits?

For every digit that was also run directly through the solver (artifacts/honesty/*.jsonl), rebuild its detector
shares from the single-pixel fields and compare.  Agreement shows the solver is linear in the input and that the
scoring in carved_light.basis combines the fields correctly.

Run: python scripts/check_basis_against_direct.py   (writes artifacts/scores/basis_vs_direct.json)
"""
import json
import os

import numpy as np

from carved_light import oneway as ow
from carved_light.basis import geometry
from carved_light.design import load

rows = []
for name, direct in (("a0", "artifacts/honesty/a0_modelA_air_r6.jsonl"), ("b_nlo1.40", "artifacts/honesty/b_nlo1.40_r6.jsonl"),
                     ("b_nlo1.00", "artifacts/honesty/b_nlo1.00_r6.jsonl")):
    g, _ = geometry(os.path.join("runs", "design", name))
    npix = g.pixn * g.pixn
    basis = np.stack([ow.read_field("artifacts/basis/%s_r6/pix%03d.field" % (name, p))[-1] for p in range(npix)]).reshape(npix, -1)
    masks = ow.det_masks(g).reshape(10, -1)
    x, y = load(g, "test")
    for rec in (json.loads(line) for line in open(direct)):
        p = (np.abs(x[rec["digit"]].astype(np.complex128) @ basis) ** 2) @ masks.T
        share = p / p.sum()
        eff = float(p.sum() / (ow.embed(g, x[rec["digit"]:rec["digit"] + 1]) ** 2).sum())
        rows.append({"design": name, "digit": rec["digit"], "label": rec["label"], "pred_direct": rec["pred_full"], "pred_from_basis": int(p.argmax()),
                     "largest_share_difference": round(float(np.abs(share - np.array(rec["share_full"])).max()), 5),
                     "light_on_detectors_direct": rec["eff_full"], "light_on_detectors_from_basis": round(eff, 4)})
os.makedirs("artifacts/scores", exist_ok=True)
json.dump(rows, open("artifacts/scores/basis_vs_direct.json", "w"), indent=1)
for r in rows:
    print(r)
print("worst share difference %.5f ; predictions equal in %d of %d" % (
    max(r["largest_share_difference"] for r in rows), sum(r["pred_direct"] == r["pred_from_basis"] for r in rows), len(rows)))
