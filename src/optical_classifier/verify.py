"""Checks of the full-wave solver against cases with exact answers.

Every case is a block that is uniform sideways (so the exact answer is a textbook transfer-matrix
calculation per plane wave, reflections included), lit by an input that is not uniform:

  empty      no block: free-space propagation.
  slab       3 wavelengths of polymer.  Its optical thickness is exactly 9 half-waves, so at normal incidence the
             reflections from its two faces cancel in transmission: a weak test of reflections.
  slab5      2.5 wavelengths of polymer: off resonance, the reflections do not cancel.
  slab_low   3 wavelengths of the second material (n = 1.3): exercises --nlow.
  stack      polymer with three air layers inside: strong reflections between flat interfaces.
  thick      the real device geometry with a solid 16-wavelength polymer block (direction-dependent phase error
             grows with thickness; the thin cases above hide it).
  thick_pixel  the same block lit by a single one-wavelength input pixel, as in the 196-solve sweeps.

For each case the solver is compared with the exact field on the detector plane, on a plane in front of the
block and on a plane inside it, and the cheap one-way models (A, B and the fine one) are scored against the same exact answer.

Run: python -m optical_classifier.verify <case> [r] [ranks]     (writes into runs/verify/)
"""
from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys

import numpy as np

from . import oneway as ow

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PAD = 32      # exact answers are computed on a grid PAD times wider, so nothing wraps around the edges
              # (8 is not enough: the hard-edged input makes the PAD = 8 answer 0.18% off, the size of the r = 8 error)
THIN = ow.Geometry(n=64, s=6, gap_in=8, gap_out=12, pixn=14, pixsize=2, det=8, rows=ow.SMALL.rows)

CASES = {   # name: (geometry, block layers as 0/1 (uniform sideways), index of the 0-cells, input)
    "empty": (THIN, [0] * 6, 1.0, "pattern"),
    "slab": (THIN, [1] * 6, 1.0, "pattern"),
    "slab5": (dataclasses.replace(THIN, s=5), [1] * 5, 1.0, "pattern"),
    "slab_low": (THIN, [0] * 6, 1.3, "pattern"),
    "stack": (dataclasses.replace(THIN, s=8), [1, 1, 0, 1, 1, 0, 0, 1], 1.0, "pattern"),
    "thick": (ow.SMALL, [1] * ow.SMALL.s, 1.0, "pattern"),
    "thick_pixel": (ow.SMALL, [1] * ow.SMALL.s, 1.0, "pixel"),
}
PIXEL = 97    # the single input pixel used by thick_pixel (row 6, column 13 of 14 x 14: off-centre)


def test_input(n: int) -> np.ndarray:
    """Two hard-edged squares and a soft spot: sharp edges, off-centre, not symmetric."""
    y, x = np.mgrid[0:n, 0:n]
    a = np.exp(-((x - 36.0) ** 2 + (y - 30.0) ** 2) / (2 * 2.5 ** 2))
    a[26:30, 24:28] = 1.0
    a[33:36, 29:35] = 0.7
    return a


def exact_planes(g: ow.Geometry, amp: np.ndarray, layers, pad: int = PAD):
    """Exact field on every coarse plane 0..m for a block whose layer s is uniform with index n_hi (1) or n_lo (0).
    Also returns the launched field on plane 0 (the incident wave alone, without what the block reflects).

    Transfer matrices per plane-wave component: the field and its z-derivative are continuous at every interface;
    behind the block only a forward wave exists.  Only components that propagate in air are launched."""
    n, big_n = g.n, pad * g.n
    # What the solver and the one-way models launch is the input with its non-propagating part removed on the
    # coarse grid; the exact answer starts from that same field, placed in a much wider empty plane.
    fc = np.fft.fftfreq(n, ow.PITCH)
    launched = np.fft.ifft2(np.fft.fft2(amp) * ((fc[:, None] ** 2 + fc[None, :] ** 2) < 1.0)).real
    big = np.zeros((big_n, big_n))
    o = (pad - 1) * n // 2
    big[o:o + n, o:o + n] = launched
    spec = np.fft.fft2(big)
    fx = np.fft.fftfreq(big_n, ow.PITCH)
    kt2 = (2 * np.pi) ** 2 * (fx[:, None] ** 2 + fx[None, :] ** 2)
    k0 = 2 * np.pi
    prop = kt2 < k0 ** 2
    kt2 = kt2[prop]
    ka = np.sqrt(k0 ** 2 - kt2)                                 # kz in air
    d = ow.PITCH
    idx = [g.n_hi if b else g.n_lo for b in layers]
    # backward recursion from the exit face with transmitted amplitude 1: (U, U') at the front face of each layer
    u, du = np.ones_like(ka, dtype=complex), 1j * ka
    faces = [u]                                                  # field on plane gap_in + s, filled from the back
    for nj in reversed(idx):
        q = np.sqrt((nj * k0) ** 2 - kt2)
        c, s = np.cos(q * d), np.sin(q * d)
        u, du = c * u - s / q * du, q * s * u + c * du
        faces.append(u)
    faces = faces[::-1]                                          # faces[s] = plane gap_in + s, s = 0 .. S
    za = g.gap_in * d
    a = (u + du / (1j * ka)) / 2                                 # forward and backward amplitudes at the front face
    b = (u - du / (1j * ka)) / 2
    inc = a * np.exp(-1j * ka * za)                              # incident amplitude referred to plane 0
    scale = spec[prop] / inc
    out = np.zeros((g.m + 1, n, n), dtype=complex)
    work = np.zeros((big_n, big_n), dtype=complex)
    for m in range(g.m + 1):
        z = m * d
        if m < g.gap_in:
            comp = a * np.exp(1j * ka * (z - za)) + b * np.exp(-1j * ka * (z - za))
        elif m <= g.gap_in + g.s:
            comp = faces[m - g.gap_in]
        else:
            comp = np.exp(1j * ka * (z - za - g.s * d))
        work[prop] = comp * scale
        out[m] = np.fft.ifft2(work)[o:o + n, o:o + n]
    work[prop] = spec[prop]
    return out, np.fft.ifft2(work)[o:o + n, o:o + n]


def _rel(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.linalg.norm(a - b) / np.linalg.norm(b))


def run(case: str, r: int = 4, ranks: int = 4, extra=(), pad: int = PAD) -> dict:
    g, layers, n_lo, kind = CASES[case]
    g = dataclasses.replace(g, n_lo=n_lo)
    out = os.path.join(ROOT, "runs", "verify")
    os.makedirs(out, exist_ok=True)
    solid = np.broadcast_to(np.array(layers, dtype=np.uint8)[:, None, None], (g.s, g.n, g.n)).copy()
    if kind == "pixel":
        amp = ow.embed(g, np.eye(g.pixn * g.pixn)[PIXEL:PIXEL + 1])[0]
        src = ["--pixel", str(PIXEL), "--pixn", str(g.pixn), "--pixsize", str(g.pixsize)]
    else:
        amp = test_input(g.n)
        src = ["--amp", os.path.join(out, case + ".amp")]
        amp.astype(np.float32).tofile(src[1])
    dev, pre = os.path.join(out, case + ".dev"), os.path.join(out, "%s.r%d" % (case, r))
    ow.write_device(dev, g, solid)
    cmd = ["mpirun", "-np", str(ranks), os.path.join(ROOT, "solver", "wave3d"), "--dev", dev, *src, "--out", pre, "--r", str(r),
           "--nlow", str(n_lo), *extra]
    subprocess.run(cmd, check=True)
    field = ow.read_field(pre + ".field")
    facts = json.load(open(pre + ".json"))
    ref, launched = exact_planes(g, amp, layers, pad)
    c = slice(12, g.n - 12)                                       # compare away from the absorbing edges
    det = ow.det_masks(g).sum(0) > 0
    front, inside = g.gap_in - 2, g.gap_in + g.s // 2
    res = {"case": case, "r": r, "ranks": ranks,
           "error_detector_plane": _rel(field[-1][c, c], ref[-1][c, c]),
           "error_on_detector_cells": _rel(field[-1][det], ref[-1][det]),
           "error_plane_in_front": _rel(field[front][c, c], ref[front][c, c]),
           "error_plane_inside": _rel(field[inside][c, c], ref[inside][c, c]),
           "error_worst_plane_1_to_m": max(_rel(field[m][c, c], ref[m][c, c]) for m in range(1, g.m + 1)),
           "error_plane_0_vs_launched_field": _rel(field[0][c, c], launched[c, c])}
    for name, model in (("model_A_air", ow.THIN_MASK_AIR), ("model_B_polymer", ow.POLYMER), ("model_C_polymer_fine", ow.POLYMER_FINE)):
        one = ow.forward(g, amp[None], solid, model)[0]
        res["oneway_%s_error_detector_plane" % name] = _rel(one[c, c], ref[-1][c, c])
    res.update(settle_periods=facts["settle_periods"], window_change=facts["window_change"],
               remaining_change_estimate=facts["remaining_change_estimate"], wall_s=facts["wall_s"],
               cell_updates_per_s=facts["cell_updates_per_s"], solver_version=facts["solver_version"], git=facts["git"])
    json.dump(res, open(pre + ".verify.json", "w"), indent=1)
    print(json.dumps(res))
    return res


if __name__ == "__main__":
    run(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 4, int(sys.argv[3]) if len(sys.argv) > 3 else 4)
