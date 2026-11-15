"""Build the interactive page: the block being designed, then light going through it, from the full simulation.

  python page/build.py <design dir> <score json> <dir with pixNNN.field> [--same-as <other sweep dir>]
                       [--gallery 120] [--out page/dist]

The fields directory holds one full-wave solve per input pixel (jobs/wave3d_basis.sbatch).  The solver is
linear in the input, so the page gets the full-wave answer for any drawing by mixing those 196 results.
If the files hold every plane (the job's fourth argument), the glowing cloud is drawn from them as well;
if they hold the detector plane only, the cloud is drawn from the design's own fast model and the page says so.
--same-as names an earlier sweep of the same block: the build stops unless its detector planes are identical,
bit for bit.

Writes <out>/det.bin (detector-plane field of every pixel, int16), vol.bin (field on a coarse set of points in
the whole scene, int8), block.bin (the block at every recorded design step, one bit per cell) and index.html,
a complete document that fetches those three files: copy the four to any web server.  Also optical-classifier-fullwave.html
with det.txt, vol.txt and block.txt, the same page and the same bytes as base64 text, for a host that takes a
page without its <head> and serves no binary files; and build.json (what went in).
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re

import numpy as np

from optical_classifier import oneway as ow
from optical_classifier.basis import check_solves
from optical_classifier.design import ROOT, load, read_design, score_from_basis

HERE = os.path.dirname(os.path.abspath(__file__))
W0, WN = 8, 48                 # detector-plane window: cells W0 .. W0+WN-1 (every detector lies inside)
PLANE_STEP = 3                 # the cloud uses every third plane, and the detector plane
L0, LSTEP, LN = 8, 2, 24       # and, across each plane, cells 8, 10, ..., 54


def quantise(a: np.ndarray, bits: int):
    """Complex (..., cells) -> integers (..., cells, 2) with one scale per leading index."""
    top = 2 ** (bits - 1) - 1
    scale = np.maximum(np.abs(a.real).max(-1), np.abs(a.imag).max(-1)) / top
    q = np.stack([a.real, a.imag], -1) / np.where(scale > 0, scale, 1)[..., None, None]
    return np.rint(q).astype("<i2" if bits == 16 else np.int8), scale


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("design")
    ap.add_argument("score")
    ap.add_argument("fields")
    ap.add_argument("--same-as")
    ap.add_argument("--gallery", type=int, default=120)
    ap.add_argument("--out", default=os.path.join(HERE, "dist"))
    a = ap.parse_args()

    g, model = read_design(a.design)
    name = os.path.basename(a.design.rstrip("/"))
    score = json.load(open(a.score))
    if score["design"] != name:
        raise SystemExit("%s is the score of %s, not of %s" % (a.score, score["design"], name))
    facts = check_solves(g, a.design, a.fields, score["r"])
    npix = g.pixn * g.pixn
    solid = np.load(os.path.join(a.design, "solid.npy"))
    snaps = np.load(os.path.join(a.design, "snaps.npy"))
    info = json.load(open(os.path.join(a.design, "snaps.json")))
    meta = json.load(open(os.path.join(a.design, "design.json")))
    if not np.array_equal(snaps[-1], np.packbits(solid.reshape(-1))) or len(info) != len(snaps):
        raise SystemExit("the last recorded design step is not the finished block")

    # ---- the full simulation's field for every input pixel ----
    fields = [ow.read_field(os.path.join(a.fields, "pix%03d.field" % p)) for p in range(npix)]
    full = np.stack([f[-1] for f in fields])                                  # detector plane, (npix, n, n)
    whole = fields[0].shape[0] == g.m + 1
    if a.same_as:
        other = np.stack([ow.read_field(os.path.join(a.same_as, "pix%03d.field" % p))[-1] for p in range(npix)])
        if other.tobytes() != full.tobytes():
            raise SystemExit("the detector planes in %s and %s differ" % (a.fields, a.same_as))
        print("detector planes identical, bit for bit, to those in %s" % a.same_as)
    inside = np.zeros((g.n, g.n), bool)
    inside[W0:W0 + WN, W0:W0 + WN] = True
    if (ow.det_masks(g).sum(0) * ~inside).any():
        raise SystemExit("a detector lies outside the stored window")
    det, det_scale = quantise(full[:, W0:W0 + WN, W0:W0 + WN].reshape(npix, -1), 16)

    # ---- test digits for the gallery, with the full simulation's answer for each ----
    x, y = load(g, "test")
    ng = a.gallery
    res = score_from_basis(g, full.reshape(npix, -1), x, y)
    if abs(res["accuracy"] - score["accuracy_full_wave"]) > 1e-12:
        raise SystemExit("these fields give %.4f, the score file says %.4f" % (res["accuracy"], score["accuracy_full_wave"]))
    stored = np.zeros((npix, g.n, g.n), complex)                              # what the page computes with
    stored[:, W0:W0 + WN, W0:W0 + WN] = ((det[..., 0] + 1j * det[..., 1]) * det_scale[:, None]).reshape(npix, WN, WN)
    page = score_from_basis(g, stored.reshape(npix, -1), x, y)
    agree = int((page["pred"] == res["pred"]).sum())
    print("the stored fields give the same answer as the full simulation on %d of %d test digits (%d of the %d in the gallery); "
          "gallery digits read correctly: %d" % (agree, len(y), int((page["pred"][:ng] == res["pred"][:ng]).sum()), ng,
                                                 int((res["pred"][:ng] == y[:ng]).sum())))
    raw = np.fromfile(os.path.join(ROOT, "data", "test_x28.u8"), dtype=np.uint8, count=ng * 784)

    # ---- the field on a coarse set of points in the whole scene, for the glowing cloud ----
    planes = sorted(set(range(0, g.m, PLANE_STEP)) | {g.m})
    if whole:
        vol = np.stack([f[planes] for f in fields])                            # (npix, planes, n, n)
        source = "full simulation"
    else:
        eye = np.eye(npix)
        vol = np.concatenate([ow.forward(g, ow.embed(g, eye[i:i + 28]), solid, model, planes=True)[1][planes].transpose(1, 0, 2, 3)
                              for i in range(0, npix, 28)])
        source = "design model %s" % model.name
    vol = vol[:, :, L0:L0 + LSTEP * LN:LSTEP, L0:L0 + LSTEP * LN:LSTEP].reshape(npix, len(planes), -1)
    volq, vol_scale = quantise(vol, 8)

    os.makedirs(a.out, exist_ok=True)
    size = {".bin": 0, ".txt": 0}
    for stem, data in (("det", det), ("vol", volq), ("block", snaps)):
        raw_bytes = data.tobytes()
        open(os.path.join(a.out, stem + ".bin"), "wb").write(raw_bytes)
        open(os.path.join(a.out, stem + ".txt"), "wb").write(base64.b64encode(raw_bytes) + b"\n")
        size[".bin"] += len(raw_bytes)
        size[".txt"] += os.path.getsize(os.path.join(a.out, stem + ".txt"))

    pockets = {r["design"]: r for r in json.load(open(os.path.join(ROOT, "artifacts", "scores", "pocket_connectivity.json")))}
    if name not in pockets:
        raise SystemExit("run scripts/pocket_connectivity.py for %s first" % name)
    cfg = {"n": g.n, "s": g.s, "gap_in": g.gap_in, "m": g.m, "pixn": g.pixn, "pixsize": g.pixsize, "det": g.det,
           "rows": [[r, list(xs)] for r, xs in g.rows], "win0": W0, "winn": WN, "planes": planes, "lat0": L0, "latstep": LSTEP, "latn": LN,
           "det_scale": [float("%.10g" % v) for v in det_scale], "vol_scale": [float("%.5g" % v) for v in vol_scale.reshape(-1)],
           "gallery": base64.b64encode(raw.tobytes()).decode(), "labels": [int(v) for v in y[:ng]], "ng": ng,
           "pred": [int(v) for v in res["pred"][:ng]], "snaps": info, "steps": meta["steps"]}
    if abs(g.n_lo - 1.0) < 1e-9:
        medium = "air"
    elif abs(g.n_lo - 1.33) < 0.005:
        medium = "a clear liquid that bends light as much as water does"
    else:
        medium = "a clear liquid of refractive index %.2f" % g.n_lo
    if whole:
        volnote = "The glowing cloud is drawn the same way, from the full simulation's light on %d slices through the scene." % len(planes)
    else:
        volnote = ("In this build the glowing cloud is drawn from the fast design simulator; the detector readings and the answer "
                   "come from the full simulation.")
    fill = {"__CFG__": "", "__MB__": "",
            "__ACC__": "%.1f" % (100 * score["accuracy_full_wave"]),
            "__PROMISED__": "%.1f" % (100 * score["accuracy_design_model"]),
            "__EFF__": "%.0f" % (100 * score["light_on_detectors_full_wave"]),
            "__CELLS__": "%.0f million" % (facts[0]["cells"] / 1e6),
            "__WALL__": "%.0f seconds" % (round(score["solver"]["mean_wall_s"] / 10) * 10),
            "__RANKS__": {8: "eight", 4: "four", 16: "sixteen"}.get(score["solver"]["ranks_per_solve"], str(score["solver"]["ranks_per_solve"])),
            "__VOLNOTE__": volnote, "__MEDIUM__": medium,
            "__SEALED__": "%.0f" % (100 * pockets[name]["sealed_share_of_pocket_volume"])}
    template = open(os.path.join(HERE, "template.html")).read()
    pages = {}
    for ext in (".bin", ".txt"):
        cfg["files"] = {k: k + ext for k in ("det", "vol", "block")}
        fill["__CFG__"] = json.dumps(cfg, separators=(",", ":"), allow_nan=False)
        fill["__MB__"] = "%.0f" % (size[ext] / 1e6)
        html = template
        for k, v in fill.items():
            if k not in html:
                raise SystemExit("the template has no %s" % k)
            html = html.replace(k, v)
        left = re.findall(r"__[A-Z]+__", html)
        if left:
            raise SystemExit("blanks left in the page: %s" % left)
        pages[ext] = html
    open(os.path.join(a.out, "optical-classifier-fullwave.html"), "w").write(pages[".txt"])
    head, body = pages[".bin"].split("</style>", 1)
    open(os.path.join(a.out, "index.html"), "w").write(
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
        "<style>body{margin:0;font-size:14px}img{max-width:100%}[hidden]{display:none!important}</style>\n"
        + head + "</style>\n</head>\n<body>" + body + "</body>\n</html>\n")
    json.dump({"design": name, "score": a.score, "fields": a.fields, "detector_planes_identical_to": a.same_as,
               "cloud_from": source, "planes": planes,
               "solver_git": facts[0].get("git"), "settle_periods": facts[0]["settle_periods"], "r": score["r"],
               "stored_fields_same_answer": agree, "digits": len(y), "gallery_digits": ng,
               "gallery_read_correctly": int((res["pred"][:ng] == y[:ng]).sum()), "bytes": size[".bin"]},
              open(os.path.join(a.out, "build.json"), "w"), indent=1)
    print("wrote %s: page %.0f KB, data %.1f MB (%.1f MB as text), cloud from the %s" % (
        a.out, len(html) / 1e3, size[".bin"] / 1e6, size[".txt"] / 1e6, source))


if __name__ == "__main__":
    main()
