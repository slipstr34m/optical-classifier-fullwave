"""Spot check: run individual test digits of a designed block through the full-wave solver.

A handful of digits is a smoke test, not a score (six digits cannot tell 69% from 100%); the score comes from
optical_classifier.basis.  This is for looking at single cases and for cross-checking the pixel basis.

Run: python -m optical_classifier.honesty <design dir> <r> <first digit> <count> [ranks] [settle periods]
Rewrites <design dir>/honesty_r<r>.jsonl (one JSON line per digit, a digit is never listed twice) and keeps
the detector-plane fields in <design dir>/fullwave_r<r>/.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import numpy as np

from . import oneway as ow
from .design import ROOT, load, read_design


def main(design: str, r: int, first: int, count: int, ranks: int = 4, settle: int = 0) -> None:
    g, model = read_design(design)
    solid = np.load(os.path.join(design, "solid.npy"))
    x, y = load(g, "test")
    work = os.path.join(design, "fullwave_r%d" % r)
    os.makedirs(work, exist_ok=True)
    log = os.path.join(design, "honesty_r%d.jsonl" % r)
    records = {}
    if os.path.exists(log):
        records = {q["digit"]: q for q in (json.loads(line) for line in open(log))}
    det = ow.det_masks(g).sum(0) > 0
    for i in range(first, first + count):
        amp = ow.embed(g, x[i:i + 1])
        pre = os.path.join(work, "digit%05d" % i)
        amp[0].astype(np.float32).tofile(pre + ".amp")
        cmd = ["mpirun", "-np", str(ranks), os.path.join(ROOT, "solver", "wave3d"), "--dev", os.path.join(design, "device.bin"),
               "--amp", pre + ".amp", "--out", pre, "--r", str(r), "--volume", "0", "--nlow", str(g.n_lo)] + (["--settle", str(settle)] if settle else [])
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        full = ow.read_field(pre + ".field")[-1]
        one = ow.forward(g, amp, solid, model)[0]
        pf, po = ow.powers(g, full[None])[0], ow.powers(g, one[None])[0]
        tot = float((amp ** 2).sum())
        facts = json.load(open(pre + ".json"))
        records[i] = {"digit": i, "label": int(y[i]), "pred_full": int(pf.argmax()), "pred_oneway": int(po.argmax()),
                      "share_full": [round(float(v), 4) for v in pf / pf.sum()], "share_oneway": [round(float(v), 4) for v in po / po.sum()],
                      "eff_full": round(float(pf.sum() / tot), 4), "eff_oneway": round(float(po.sum() / tot), 4),
                      "overlap": round(float(abs(np.vdot(one, full)) / np.linalg.norm(one) / np.linalg.norm(full)), 4),
                      "overlap_on_detector_cells": round(float(abs(np.vdot(one[det], full[det])) / np.linalg.norm(one[det]) / np.linalg.norm(full[det])), 4),
                      "design_model": model.name, "solver_version": facts.get("solver_version", 1), "settle_periods": facts["settle_periods"],
                      "window_change": facts["window_change"], "wall_s": facts["wall_s"], "ranks": ranks}
        with open(log, "w") as f:
            for k in sorted(records):
                f.write(json.dumps(records[k], allow_nan=False) + "\n")
        print(json.dumps(records[i]), flush=True)


if __name__ == "__main__":
    a = sys.argv
    main(a[1], int(a[2]), int(a[3]), int(a[4]), int(a[5]) if len(a) > 5 else 4, int(a[6]) if len(a) > 6 else 0)
