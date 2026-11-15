"""The honesty test: run a block designed with the one-way model through the full-wave solver, digit by digit.

Run: python -m carved_light.honesty <design dir> <r> <first digit> <count> [ranks]
Appends one JSON line per digit to <design dir>/honesty_r<r>.jsonl and keeps the detector-plane fields.
"""
from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys

import numpy as np

from . import oneway as ow
from .design import ROOT, load


def main(design: str, r: int, first: int, count: int, ranks: int = 8, g: ow.Geometry = ow.SMALL) -> None:
    meta = json.load(open(os.path.join(design, "design.json")))
    g, background = dataclasses.replace(g, n_lo=meta["n_lo"]), meta["background"]
    solid = np.load(os.path.join(design, "solid.npy"))
    x, y = load(g, "test")
    work = os.path.join(design, "fullwave_r%d" % r)
    os.makedirs(work, exist_ok=True)
    for i in range(first, first + count):
        amp = ow.embed(g, x[i:i + 1])
        pre = os.path.join(work, "digit%05d" % i)
        amp[0].astype(np.float32).tofile(pre + ".amp")
        subprocess.run(["mpirun", "-np", str(ranks), os.path.join(ROOT, "solver", "wave3d"), "--dev", os.path.join(design, "device.bin"),
                        "--amp", pre + ".amp", "--out", pre, "--r", str(r), "--volume", "0", "--nlow", str(g.n_lo)], check=True, stdout=subprocess.DEVNULL)
        full = ow.read_field(pre + ".field")[-1]
        one = ow.forward(g, amp, solid, background=background)[0]
        pf, po = ow.powers(g, full[None])[0], ow.powers(g, one[None])[0]
        tot = float((amp ** 2).sum())
        facts = json.load(open(pre + ".json"))
        rec = {"digit": i, "label": int(y[i]), "pred_full": int(pf.argmax()), "pred_oneway": int(po.argmax()),
               "share_full": [round(float(v), 4) for v in pf / pf.sum()], "share_oneway": [round(float(v), 4) for v in po / po.sum()],
               "eff_full": round(float(pf.sum() / tot), 4), "eff_oneway": round(float(po.sum() / tot), 4),
               "overlap": round(float(abs(np.vdot(one, full)) / np.linalg.norm(one) / np.linalg.norm(full)), 4),
               "window_change": facts["window_change"], "wall_s": facts["wall_s"], "ranks": ranks}
        with open(os.path.join(design, "honesty_r%d.jsonl" % r), "a") as f:
            f.write(json.dumps(rec) + "\n")
        print(json.dumps(rec), flush=True)


if __name__ == "__main__":
    a = sys.argv
    main(a[1], int(a[2]), int(a[3]), int(a[4]), int(a[5]) if len(a) > 5 else 8)
