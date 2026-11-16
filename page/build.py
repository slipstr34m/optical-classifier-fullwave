"""Build the interactive page: draw a digit, and watch the full simulation's light carry it through the block.

  python page/build.py <design dir> <score json> <dir with pixNNN.field> [--same-as <other sweep dir>]
                       [--gallery 120] [--out page/dist]

The fields directory holds one full-wave solve per input pixel that wrote every plane (jobs/wave3d_basis.sbatch
with a fourth argument of 1).  The solver is linear in the input, so the page gets the full-wave field for any
drawing by mixing those 196 results.  --same-as names an earlier sweep of the same block: the build stops unless
its detector planes are identical, bit for bit.

The page carries, for every input pixel:
  det     the detector plane (plane 64), cells 8..55 in both directions, 16-bit: the answer and the bars
  planes  planes 9, 11, ..., 39 (every wavelength inside the block, starting and ending half a wavelength from its
          faces), 41 (just behind it) and 44, 48, ..., 60 (every 2 wavelengths in the air behind it), the same
          cells, 8-bit: the light drawn in the scene (energy-flow lines, the slices)
Plane 0 is computed in the page from the drawing (it is the stencil without the detail too fine to travel, which is
exactly what the solver launches).  Also block (the block at every recorded design step, one bit per cell), 120
test digits, and the block's reflected share of the light from artifacts/scores/energy_budget.json (the page sets
the light's brightness inside the block by that energy budget).

Writes <out>/index.html with det.bin, planes.bin and block.bin (copy the four to any web server), and
optical-classifier-fullwave.html with the same bytes as base64 text in files of at most 12 MB (det.txt,
block.txt, planes.N.txt), for a host that takes a page without its <head> and serves no binary files; and
build.json (what went in, with checksums).  Nothing is written unless every check passes.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess

import numpy as np

from optical_classifier import oneway as ow
from optical_classifier.basis import check_solves
from optical_classifier.design import ROOT, load, read_design, score_from_basis

HERE = os.path.dirname(os.path.abspath(__file__))
W0, WN = 8, 48                 # stored window: cells W0 .. W0+WN-1 in both directions (every detector lies inside;
                               # outside it are the 8 absorbing cells at each side)
TEXT_CHUNK = 12_000_000        # bytes of base64 text per file in the text variant
OLD_FILES = r"(det|vol|block|planes)(\.\d+)?\.(bin|txt)"


def quantise(a: np.ndarray, bits: int):
    """Complex (..., cells) -> integers (..., cells, 2) with one scale per leading index."""
    top = 2 ** (bits - 1) - 1
    scale = np.maximum(np.abs(a.real).max(-1), np.abs(a.imag).max(-1)) / top
    q = np.stack([a.real, a.imag], -1) / np.where(scale > 0, scale, 1)[..., None, None]
    return np.rint(q).astype("<i2" if bits == 16 else np.int8), scale


def stored_planes(g: ow.Geometry) -> list[int]:
    """Every second plane inside the block, kept half a wavelength from its faces (the face planes themselves hold
    light that does not travel), the plane just behind it, then every 4th plane to the last before the detectors."""
    back = g.gap_in + g.s
    return list(range(g.gap_in + 1, back, 2)) + [back + 1] + list(range(back + 4, g.m, 4))


def text_chunks(stem: str, raw: bytes) -> dict[str, bytes]:
    """The base64 text of raw in files of at most TEXT_CHUNK bytes (whole base64 groups, so each decodes alone)."""
    per = TEXT_CHUNK // 4 * 3
    parts = [raw[i:i + per] for i in range(0, len(raw), per)] or [b""]
    if len(parts) == 1:
        return {stem + ".txt": base64.b64encode(raw) + b"\n"}
    return {"%s.%d.txt" % (stem, i): base64.b64encode(p) + b"\n" for i, p in enumerate(parts)}


def medium_words(n_lo: float) -> str:
    if abs(n_lo - 1.0) < 1e-9:
        return "air"
    if abs(n_lo - 1.33) < 0.005:
        return "water-filled"
    return "liquid-filled (n = %.2f)" % n_lo


def fill(template: str, blanks: dict[str, str]) -> str:
    html = template
    for k, v in blanks.items():
        if k not in html:
            raise SystemExit("the template has no %s" % k)
        html = html.replace(k, v)
    left = re.findall(r"__[A-Z]+__", html)
    if left:
        raise SystemExit("blanks left in the page: %s" % left)
    return html


def standalone(page: str) -> str:
    """The page with its own <head>, for any web server (the template's charset and viewport lines move into it)."""
    page = page.replace('<meta charset="utf-8">\n', "", 1)
    page = re.sub(r'<meta name="viewport"[^>]*>\n', "", page, count=1)
    head, body = page.split("</style>", 1)
    return ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
            "<style>body{margin:0;font-size:14px}img{max-width:100%}[hidden]{display:none!important}</style>\n"
            + head + "</style>\n</head>\n<body>" + body + "</body>\n</html>\n")


def rel(path: str) -> str:
    p = os.path.abspath(path)
    return os.path.relpath(p, ROOT) if p.startswith(ROOT + os.sep) else p


def git_state() -> dict:
    try:
        head = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", ROOT, "status", "--porcelain"], capture_output=True, text=True, check=True).stdout
        return {"commit": head, "uncommitted_changes": bool(dirty.strip())}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "uncommitted_changes": None}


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
    budget = {r["block"]: r for r in json.load(open(os.path.join(ROOT, "artifacts", "scores", "energy_budget.json")))}
    if name not in budget:
        raise SystemExit("run scripts/energy_budget.py for %s first" % name)
    pockets = {r["design"]: r for r in json.load(open(os.path.join(ROOT, "artifacts", "scores", "pocket_connectivity.json")))}
    if name not in pockets:
        raise SystemExit("run scripts/pocket_connectivity.py for %s first" % name)

    # ---- the full simulation's field for every input pixel ----
    fields = [ow.read_field(os.path.join(a.fields, "pix%03d.field" % p)) for p in range(npix)]
    if fields[0].shape[0] != g.m + 1:
        raise SystemExit("%s holds the detector plane only; the page needs a sweep that wrote every plane" % a.fields)
    full = np.stack([f[-1] for f in fields])                                  # detector plane, (npix, n, n)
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
    planes = stored_planes(g)
    vol = np.stack([f[planes][:, W0:W0 + WN, W0:W0 + WN] for f in fields]).reshape(npix, len(planes), -1)
    volq, vol_scale = quantise(vol, 8)
    back = (volq[..., 0] + 1j * volq[..., 1]) * vol_scale[..., None]
    err = np.linalg.norm(back - vol, axis=-1) / np.maximum(np.linalg.norm(vol, axis=-1), 1e-30)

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
    if agree != len(y):
        raise SystemExit("the 16-bit detector fields change the answer on %d test digits" % (len(y) - agree))
    print("the stored fields give the same answer as the full simulation on %d of %d test digits; "
          "gallery digits read correctly: %d of %d" % (agree, len(y), int((res["pred"][:ng] == y[:ng]).sum()), ng))
    print("planes %s stored in 8 bits: field error per pixel and plane median %.4f, largest %.4f" % (planes, np.median(err), err.max()))
    raw = np.fromfile(os.path.join(ROOT, "data", "test_x28.u8"), dtype=np.uint8, count=ng * 784)

    # ---- everything the two variants hold, in memory first ----
    data = {"det": det.tobytes(), "block": snaps.tobytes(), "planes": volq.tobytes()}
    out_files: dict[str, bytes] = {}
    lists = {".bin": {}, ".txt": {}}
    for stem, b in data.items():
        out_files[stem + ".bin"] = b
        lists[".bin"][stem] = [stem + ".bin"]
        chunks = text_chunks(stem, b)
        out_files.update(chunks)
        lists[".txt"][stem] = list(chunks)
    row = budget[name]
    cfg = {"n": g.n, "s": g.s, "gap_in": g.gap_in, "m": g.m, "pixn": g.pixn, "pixsize": g.pixsize, "det": g.det,
           "rows": [[r, list(xs)] for r, xs in g.rows], "win0": W0, "winn": WN, "planes": planes, "n_hi": g.n_hi, "n_lo": g.n_lo,
           "det_scale": [float("%.10g" % v) for v in det_scale], "plane_scale": [float("%.6g" % v) for v in vol_scale.reshape(-1)],
           "gallery": base64.b64encode(raw.tobytes()).decode(), "labels": [int(v) for v in y[:ng]], "ng": ng,
           "pred": [int(v) for v in res["pred"][:ng]], "snaps": info, "steps": meta["steps"],
           "sims": npix, "cells_millions": int(round(facts[0]["cells"] / 1e6)), "reflected": row["reflected"]}
    blanks = {"__CFG__": "",
              "__ACC__": "%.1f" % (100 * score["accuracy_full_wave"]),
              "__CELLS__": "%.0f million" % (facts[0]["cells"] / 1e6),
              "__SIMS__": str(npix),
              "__MEDIUM__": medium_words(g.n_lo),
              "__LOST__": "%.0f" % (100 * (1 - row["reflected"] - row["just_behind_the_block"])),
              "__SEALED__": "%.0f" % (100 * pockets[name]["sealed_share_of_pocket_volume"])}
    template = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
    pages = {}
    for ext in (".bin", ".txt"):
        cfg["files"] = lists[ext]
        sizes = {stem: sum(len(out_files[f]) for f in names) for stem, names in lists[ext].items()}
        cfg["text_bytes"] = sum(sizes.values())
        cfg["text_bytes_without_planes"] = cfg["text_bytes"] - sizes["planes"]
        blanks["__CFG__"] = json.dumps(cfg, separators=(",", ":"), allow_nan=False)
        pages[ext] = fill(template, blanks)
    out_files["optical-classifier-fullwave.html"] = pages[".txt"].encode("utf-8")
    out_files["index.html"] = standalone(pages[".bin"]).encode("utf-8")

    # ---- write ----
    os.makedirs(a.out, exist_ok=True)
    for f in os.listdir(a.out):                                               # data files of an earlier build
        if re.fullmatch(OLD_FILES, f):
            os.remove(os.path.join(a.out, f))
    for f, b in out_files.items():
        with open(os.path.join(a.out, f), "wb") as fh:
            fh.write(b)
    record = {"design": rel(a.design), "device_sha256": hashlib.sha256(solid.astype(np.uint8).tobytes()).hexdigest(),
              "score": rel(a.score), "fields": rel(a.fields), "detector_planes_identical_to": a.same_as and rel(a.same_as),
              "built_from": git_state(), "planes_stored": planes, "window_cells": [W0, W0 + WN - 1],
              "plane_field_error_8bit_median": round(float(np.median(err)), 5), "plane_field_error_8bit_largest": round(float(err.max()), 5),
              "solver_git": facts[0].get("git"), "settle_periods": facts[0]["settle_periods"], "r": score["r"],
              "stored_fields_same_answer": agree, "digits": len(y), "gallery_digits": ng,
              "gallery_read_correctly": int((res["pred"][:ng] == y[:ng]).sum()),
              "energy_budget": {"source": "artifacts/scores/energy_budget.json", "reflected": row["reflected"],
                                "just_behind_the_block": row["just_behind_the_block"]},
              "bytes": sum(len(out_files[f]) for names in lists[".bin"].values() for f in names),
              "text_bytes": sum(len(out_files[f]) for names in lists[".txt"].values() for f in names),
              "files": {f: hashlib.sha256(b).hexdigest() for f, b in sorted(out_files.items())}}
    with open(os.path.join(a.out, "build.json"), "w") as fh:
        json.dump(record, fh, indent=1)
    print("wrote %s: page %.0f KB, data %.1f MB (%.1f MB as text in %d files)" % (
        a.out, len(pages[".bin"]) / 1e3, record["bytes"] / 1e6, record["text_bytes"] / 1e6,
        sum(len(v) for v in lists[".txt"].values())))


if __name__ == "__main__":
    main()
