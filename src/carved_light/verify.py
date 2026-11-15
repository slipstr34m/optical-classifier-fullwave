"""Checks of the full-wave solver against cases with known answers.

  empty  — no block: the field on every plane must match exact free-space propagation.
  slab   — a uniform polymer slab: must match the textbook slab formula, which includes the reflections
           between its two faces (the part the one-way model leaves out).

Run: python -m carved_light.verify <case> [r] [ranks]     (writes into runs/verify/)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import numpy as np

from . import oneway as ow

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
G = ow.Geometry(n=64, s=6, gap_in=8, gap_out=12, pixn=14, pixsize=2, det=8, rows=ow.SMALL.rows)


def test_input(n: int) -> np.ndarray:
    """Two hard-edged squares and a soft spot: sharp edges, off-centre, not symmetric."""
    y, x = np.mgrid[0:n, 0:n]
    a = np.exp(-((x - 36.0) ** 2 + (y - 30.0) ** 2) / (2 * 2.5 ** 2))
    a[26:30, 24:28] = 1.0
    a[33:36, 29:35] = 0.7
    return a


PAD = 8      # references are computed on a grid PAD times wider, so nothing wraps around the edges


def padded(amp: np.ndarray) -> np.ndarray:
    n = amp.shape[0]
    big = np.zeros((PAD * n, PAD * n))
    o = (PAD - 1) * n // 2
    big[o:o + n, o:o + n] = amp
    return big


def crop(big: np.ndarray, n: int) -> np.ndarray:
    o = (PAD - 1) * n // 2
    return big[o:o + n, o:o + n]


def free_space(amp: np.ndarray, z: float) -> np.ndarray:
    n = amp.shape[0]
    return crop(np.fft.ifft2(np.fft.fft2(padded(amp)) * ow.transfer(PAD * n, z)), n)


def slab_reference(g: ow.Geometry, amp: np.ndarray) -> np.ndarray:
    """Detector-plane field behind a uniform slab of thickness s/2 wavelengths, all reflections included."""
    big = padded(amp)
    fx = np.fft.fftfreq(big.shape[0], ow.PITCH)
    kt2 = (2 * np.pi) ** 2 * (fx[:, None] ** 2 + fx[None, :] ** 2)
    k0 = 2 * np.pi
    prop = kt2 < k0 ** 2
    kz1 = np.sqrt(np.where(prop, k0 ** 2 - kt2, 1.0))
    kz2 = np.sqrt((ow.N_POLY * k0) ** 2 - np.where(prop, kt2, 0.0))
    d = g.s * ow.PITCH
    t = 4 * kz1 * kz2 * np.exp(1j * kz2 * d) / ((kz1 + kz2) ** 2 - (kz1 - kz2) ** 2 * np.exp(2j * kz2 * d))
    h = np.where(prop, np.exp(1j * kz1 * (g.gap_in + g.gap_out) * ow.PITCH) * t, 0)
    return crop(np.fft.ifft2(np.fft.fft2(big) * h), g.n)


def run(case: str, r: int = 4, ranks: int = 4, extra=()) -> dict:
    out = os.path.join(ROOT, "runs", "verify")
    os.makedirs(out, exist_ok=True)
    amp = test_input(G.n)
    solid = np.zeros((G.s, G.n, G.n), dtype=np.uint8) if case == "empty" else np.ones((G.s, G.n, G.n), dtype=np.uint8)
    dev, ampf, pre = (os.path.join(out, "%s.%s" % (case, e)) for e in ("dev", "amp", "r%d" % r))
    ow.write_device(dev, G, solid)
    amp.astype(np.float32).tofile(ampf)
    cmd = ["mpirun", "-np", str(ranks), os.path.join(ROOT, "solver", "wave3d"), "--dev", dev, "--amp", ampf, "--out", pre, "--r", str(r), *extra]
    subprocess.run(cmd, check=True)
    field = ow.read_field(pre + ".field")
    facts = json.load(open(pre + ".json"))
    c = slice(12, G.n - 12)                                   # compare away from the absorbing edges
    if case == "empty":
        ref = np.stack([free_space(amp, m * ow.PITCH) for m in range(G.m + 1)])
        errs = [float(np.linalg.norm(field[m][c, c] - ref[m][c, c]) / np.linalg.norm(ref[m][c, c])) for m in range(G.m + 1)]
        res = {"error_detector_plane": errs[-1], "error_worst_plane_beyond_1_wavelength": max(errs[2:])}
    else:
        ref = slab_reference(G, amp)
        ow_field = ow.forward(G, amp[None], solid)[0]
        res = {"error_detector_plane": float(np.linalg.norm(field[-1][c, c] - ref[c, c]) / np.linalg.norm(ref[c, c])),
               "oneway_model_error_same_case": float(np.linalg.norm(ow_field[c, c] - ref[c, c]) / np.linalg.norm(ref[c, c])),
               "oneway_model_power_error": float(abs((np.abs(ow_field[c, c]) ** 2).sum() / (np.abs(ref[c, c]) ** 2).sum() - 1))}
    res.update(case=case, r=r, ranks=ranks, window_change=facts["window_change"], wall_s=facts["wall_s"],
               cell_updates_per_s=facts["cell_updates_per_s"])
    json.dump(res, open(pre + ".verify.json", "w"), indent=1)
    print(json.dumps(res))
    return res


if __name__ == "__main__":
    run(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 4, int(sys.argv[3]) if len(sys.argv) > 3 else 4)
