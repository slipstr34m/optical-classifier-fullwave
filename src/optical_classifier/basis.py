"""Full-wave scores on all 10,000 test digits from one solve per input pixel.

The solver is linear in the input field, so the detector-plane field of any image is the sum of the fields
of its pixels, weighted by the pixel values.  196 solves (14 x 14 pixels) therefore give the full-wave answer
for every digit, with no sampling error.  (The solves themselves still carry the solver's own error: finite
resolution and finite settling time.  score() reports how many digits are close calls.)

  python -m optical_classifier.basis run   <design dir> <r> [ranks] [first pixel] [count] [settle]   (laptop, resumable)
  python -m optical_classifier.basis score <design dir> <r> [dir with pixNNN.field files] [output json]
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import numpy as np

from . import oneway as ow
from .design import ROOT, load, pixel_basis, read_design, score_from_basis

CLOSE_CALL = 0.006      # share of detector light by which the top two detectors differ; below this a digit is a
                        # close call (0.006 is how far detector shares moved between r = 6 and r = 8, artifacts/convergence)


def device_hash(path: str) -> str:
    """The 64-bit hash wave3d prints as device_hash: header then packed bits.  It is the FNV-1a recipe with this
    code's own start value, so standard FNV-1a tools give a different number."""
    raw = open(path, "rb").read()
    h = 1469598103934665603
    for b in raw:
        h = ((h ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return "%016x" % h


def run(design: str, r: int, ranks: int = 4, first: int = 0, count: int | None = None, settle: int = 0) -> None:
    g, _ = read_design(design)
    work = os.path.join(design, "basis_r%d" % r)
    os.makedirs(work, exist_ok=True)
    npix = g.pixn * g.pixn
    for p in range(first, min(npix, first + (count or npix))):
        pre = os.path.join(work, "pix%03d" % p)
        if os.path.exists(pre + ".json"):
            continue
        cmd = ["mpirun", "-np", str(ranks), os.path.join(ROOT, "solver", "wave3d"), "--dev", os.path.join(design, "device.bin"),
               "--pixel", str(p), "--pixn", str(g.pixn), "--pixsize", str(g.pixsize), "--out", pre + ".part", "--r", str(r),
               "--volume", "0", "--nlow", str(g.n_lo)] + (["--settle", str(settle)] if settle else [])
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        os.replace(pre + ".part.field", pre + ".field")
        os.replace(pre + ".part.json", pre + ".json")          # the .json appears last: its presence means "done"
        print("pixel %d done" % p, flush=True)


def check_solves(g: ow.Geometry, design: str, work: str, r: int) -> list:
    """Every pixel file must be the solve it claims to be: right pixel, resolution, materials, geometry, device."""
    npix = g.pixn * g.pixn
    missing = [p for p in range(npix) if not os.path.exists(os.path.join(work, "pix%03d.json" % p))]
    if missing:
        raise SystemExit("%d pixel solves missing, e.g. %s" % (len(missing), missing[:5]))
    facts = [json.load(open(os.path.join(work, "pix%03d.json" % p))) for p in range(npix)]
    want_hash = device_hash(os.path.join(design, "device.bin"))
    for p, f in enumerate(facts):
        bad = []
        if f["pixel"] != p:
            bad.append("pixel %s" % f["pixel"])
        if f["r"] != r:
            bad.append("r %s" % f["r"])
        if abs(f["n_low"] - g.n_lo) > 1e-6 or abs(f["n_poly"] - g.n_hi) > 1e-6:
            bad.append("indices %s / %s" % (f["n_low"], f["n_poly"]))
        if (f["N"], f["S"], f["gap_in"], f["gap_out"]) != (g.n, g.s, g.gap_in, g.gap_out):
            bad.append("geometry")
        if "device_hash" in f and f["device_hash"] != want_hash:
            bad.append("another device (hash %s, expected %s)" % (f["device_hash"], want_hash))
        if f["settle_periods"] != facts[0]["settle_periods"] or f.get("solver_version", 1) != facts[0].get("solver_version", 1):
            bad.append("mixed settling or solver versions")
        if bad:
            raise SystemExit("pix%03d.json does not belong to this sweep: %s" % (p, "; ".join(bad)))
    return facts


def score(design: str, r: int, work: str | None = None, out: str | None = None) -> dict:
    g, model = read_design(design)
    name = os.path.basename(design.rstrip("/"))
    work = work or os.path.join(design, "basis_r%d" % r)
    facts = check_solves(g, design, work, r)
    npix = g.pixn * g.pixn
    full = np.stack([ow.read_field(os.path.join(work, "pix%03d.field" % p))[-1] for p in range(npix)]).reshape(npix, -1)
    if not np.isfinite(full).all() or not np.abs(full).max() > 0:
        raise SystemExit("the pixel fields are empty or not finite")
    solid = np.load(os.path.join(design, "solid.npy"))
    one = pixel_basis(g, solid, model)
    x, y = load(g, "test")
    f, o = score_from_basis(g, full, x, y), score_from_basis(g, one, x, y)
    n = len(y)
    acc = f["accuracy"]
    half = 1.96 * (acc * (1 - acc) / n) ** 0.5
    close = f["margin"] < CLOSE_CALL
    right = f["pred"] == y
    res = {"design": name, "r": r, "digits": n, "n_lo": g.n_lo, "design_model": model.name,
           "accuracy_full_wave": acc,
           "accuracy_full_wave_sampling_interval_95": [round(acc - half, 4), round(acc + half, 4)],
           "close_calls": float(close.mean()),
           "accuracy_if_close_calls_all_wrong_or_all_right": [float((right & ~close).mean()), float((right | close).mean())],
           "light_on_detectors_full_wave": f["light_on_detectors"],
           "accuracy_design_model": o["accuracy"], "light_on_detectors_design_model": o["light_on_detectors"],
           "same_answer": float((f["pred"] == o["pred"]).mean()),
           "both_right": int((right & (o["pred"] == y)).sum()), "only_full_wave_right": int((right & (o["pred"] != y)).sum()),
           "only_design_model_right": int((~right & (o["pred"] == y)).sum()), "both_wrong": int((~right & (o["pred"] != y)).sum()),
           "pixel_field_overlap_mean": float(np.mean([abs(np.vdot(one[p], full[p])) / np.linalg.norm(one[p]) / np.linalg.norm(full[p]) for p in range(npix)])),
           "solver": {"version": facts[0].get("solver_version", 1), "git": facts[0].get("git", "before version stamps"),
                      "settle_periods": facts[0]["settle_periods"], "worst_window_change": float(max(q["window_change"] for q in facts)),
                      "ranks_per_solve": facts[0]["ranks"], "core_seconds": float(sum(q["wall_s"] * q["ranks"] for q in facts)),
                      "mean_wall_s": float(np.mean([q["wall_s"] for q in facts]))}}
    out = out or os.path.join(ROOT, "artifacts", "scores", "%s_r%d.json" % (name, r))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(res, open(out, "w"), indent=1, allow_nan=False)
    np.save(os.path.join(design, "pred_full_r%d.npy" % r), f["pred"].astype(np.uint8))
    print(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    a = sys.argv
    if a[1] == "run":
        run(a[2], int(a[3]), *(int(v) for v in a[4:8]))
    else:
        score(a[2], int(a[3]), a[4] if len(a) > 4 else None, a[5] if len(a) > 5 else None)
