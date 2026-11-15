"""Exact full-wave scores on all 10,000 test digits from one solve per input pixel.

The solver is linear in the input field, so the detector-plane field of any image is the sum of the
fields of its pixels, weighted by the pixel values.  196 solves (14 x 14 pixels) therefore give the
full-wave answer for every digit.

  python -m carved_light.basis run   <design dir> <r> [ranks] [first pixel] [count]   (resumable)
  python -m carved_light.basis score <design dir> <r> [dir holding pixNNN.field files]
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


def geometry(design: str) -> tuple[ow.Geometry, float]:
    meta = json.load(open(os.path.join(design, "design.json")))
    return dataclasses.replace(ow.SMALL, n_lo=meta["n_lo"]), meta["background"]


def run(design: str, r: int, ranks: int = 8, first: int = 0, count: int | None = None) -> None:
    g, _ = geometry(design)
    work = os.path.join(design, "basis_r%d" % r)
    os.makedirs(work, exist_ok=True)
    npix = g.pixn * g.pixn
    for p in range(first, min(npix, first + (count or npix))):
        pre = os.path.join(work, "pix%03d" % p)
        if os.path.exists(pre + ".json"):
            continue
        subprocess.run(["mpirun", "-np", str(ranks), os.path.join(ROOT, "solver", "wave3d"), "--dev", os.path.join(design, "device.bin"),
                        "--pixel", str(p), "--pixn", str(g.pixn), "--pixsize", str(g.pixsize), "--out", pre + ".part", "--r", str(r),
                        "--volume", "0", "--nlow", str(g.n_lo)], check=True, stdout=subprocess.DEVNULL)
        os.replace(pre + ".part.field", pre + ".field")
        os.replace(pre + ".part.json", pre + ".json")          # the .json appears last: its presence means "done"
        print("pixel %d done" % p, flush=True)


def score(design: str, r: int, work: str | None = None) -> dict:
    g, background = geometry(design)
    work = work or os.path.join(design, "basis_r%d" % r)
    npix = g.pixn * g.pixn
    missing = [p for p in range(npix) if not os.path.exists(os.path.join(work, "pix%03d.json" % p))]
    if missing:
        raise SystemExit("%d pixel solves missing, e.g. %s" % (len(missing), missing[:5]))
    full = np.stack([ow.read_field(os.path.join(work, "pix%03d.field" % p))[-1] for p in range(npix)]).reshape(npix, -1)
    solid = np.load(os.path.join(design, "solid.npy"))
    one = ow.forward(g, ow.embed(g, np.eye(npix)), solid, background=background).reshape(npix, -1)
    masks = ow.det_masks(g).reshape(10, -1)
    x, y = load(g, "test")
    res = {"design": os.path.basename(design.rstrip("/")), "r": r, "digits": int(len(y)), "n_lo": g.n_lo, "background": background}
    preds = {}
    for name, basis in (("full", full), ("oneway", one)):
        p = (np.abs(x.astype(np.complex128) @ basis) ** 2) @ masks.T
        preds[name] = p.argmax(1)
        res["accuracy_" + name] = float((preds[name] == y).mean())
        res["light_on_detectors_" + name] = float((p.sum(1) / (ow.embed(g, x) ** 2).sum((1, 2))).mean())
    res["models_agree"] = float((preds["full"] == preds["oneway"]).mean())
    acc = res["accuracy_full"]
    res["accuracy_full_95ci"] = [round(acc - 1.96 * (acc * (1 - acc) / len(y)) ** 0.5, 4), round(acc + 1.96 * (acc * (1 - acc) / len(y)) ** 0.5, 4)]
    res["pixel_field_overlap_mean"] = float(np.mean([abs(np.vdot(one[p], full[p])) / np.linalg.norm(one[p]) / np.linalg.norm(full[p]) for p in range(npix)]))
    facts = [json.load(open(os.path.join(work, "pix%03d.json" % p))) for p in range(npix)]
    res["core_seconds"] = float(sum(f["wall_s"] * f["ranks"] for f in facts))
    res["worst_window_change"] = float(max(f["window_change"] for f in facts))
    json.dump(res, open(os.path.join(design, "score_r%d.json" % r), "w"), indent=1)
    np.save(os.path.join(design, "pred_full_r%d.npy" % r), preds["full"].astype(np.uint8))
    print(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    a = sys.argv
    if a[1] == "run":
        run(a[2], int(a[3]), *(int(v) for v in a[4:7]))
    else:
        score(a[2], int(a[3]), a[4] if len(a) > 4 else None)
