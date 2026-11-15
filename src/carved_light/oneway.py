"""The cheap one-way model of the block (multi-slice / beam-propagation method), in numpy double precision.

Light is carried forward one half-wavelength layer at a time; a polymer cell delays it by a quarter cycle.
Reflections are ignored.  This is the model the block is designed with; solver/wave3d.c is the full
simulation it is checked against.  Units: wavelength in air = 1; coarse cells are half a wavelength.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

import numpy as np

PITCH = 0.5
N_POLY = 1.5
PHI = 2 * np.pi * (N_POLY - 1) * PITCH


@dataclass(frozen=True)
class Geometry:
    n: int          # coarse cells across
    s: int          # block layers
    gap_in: int     # coarse cells between the input plane and the block
    gap_out: int    # coarse cells between the block and the detector plane
    pixn: int       # input image is pixn x pixn
    pixsize: int    # coarse cells per input pixel
    det: int        # detector side in coarse cells
    rows: tuple     # ((y, (x, x, ...)), ...) detector centres, digits in reading order
    n_hi: float = N_POLY   # refractive index of a block cell marked 1
    n_lo: float = 1.0      # refractive index of a block cell marked 0 (1.0 = an air pocket)

    @property
    def m(self) -> int:
        return self.gap_in + self.s + self.gap_out


SMALL = Geometry(n=64, s=32, gap_in=8, gap_out=24, pixn=14, pixsize=2, det=8,
                 rows=((16, (16, 32, 48)), (32, (13, 26, 38, 51)), (48, (16, 32, 48))))


def transfer(n: int, z: float, index: float = 1.0) -> np.ndarray:
    """Exact propagation over distance z in a uniform medium of the given refractive index."""
    fx = np.fft.fftfreq(n, PITCH)
    arg = index ** 2 - (fx[:, None] ** 2 + fx[None, :] ** 2)
    return np.where(arg > 0, np.exp(2j * np.pi * np.sqrt(np.maximum(arg, 0)) * z), 0)


def window(n: int) -> np.ndarray:
    r = np.minimum(np.arange(n), n - 1 - np.arange(n)) / 8.0
    w = 0.5 - 0.5 * np.cos(np.pi * np.clip(r, 0, 1))
    return w[:, None] * w[None, :]


def det_masks(g: Geometry) -> np.ndarray:
    m = np.zeros((10, g.n, g.n))
    c = 0
    for y, xs in g.rows:
        for x in xs:
            m[c, y - g.det // 2:y + g.det // 2, x - g.det // 2:x + g.det // 2] = 1
            c += 1
    return m


def embed(g: Geometry, img: np.ndarray) -> np.ndarray:
    """(k, pixn*pixn) values in [0, 1] -> (k, n, n) amplitudes."""
    a = img.reshape(-1, g.pixn, g.pixn).astype(np.float64)
    a = np.repeat(np.repeat(a, g.pixsize, 1), g.pixsize, 2)
    out = np.zeros((a.shape[0], g.n, g.n))
    o = (g.n - g.pixn * g.pixsize) // 2
    out[:, o:o + g.pixn * g.pixsize, o:o + g.pixn * g.pixsize] = a
    return out


def forward(g: Geometry, amp: np.ndarray, solid: np.ndarray, planes: bool = False, background: float = 1.0):
    """Detector-plane complex field for amplitudes (k, n, n) and a block solid (s, n, n) of 0/1.

    background is the refractive index the light is assumed to travel in between the phase kicks inside the
    block: 1.0 is model A (air, polymer cells delay the light), g.n_hi is model B (polymer, the other cells
    advance it).  The two agree for light travelling straight ahead and differ for light travelling at an angle.
    With planes=True also returns the field on every coarse plane 0..m, shape (m + 1, k, n, n)."""
    hair, hblk, w = transfer(g.n, PITCH), transfer(g.n, PITCH, background), window(g.n)
    kick = np.exp(2j * np.pi * PITCH * (np.where(solid > 0, g.n_hi, g.n_lo) - background))
    e = amp.astype(np.complex128)
    out = [e] if planes else None
    for _ in range(g.gap_in):
        e = np.fft.ifft2(np.fft.fft2(e) * hair)
        if planes:
            out.append(e)
    e = e * w
    for s in range(g.s):
        e = np.fft.ifft2(np.fft.fft2(e * kick[s]) * hblk) * w
        if planes:
            out.append(e)
    for _ in range(g.gap_out):
        e = np.fft.ifft2(np.fft.fft2(e) * hair)
        if planes:
            out.append(e)
    return (e, np.stack(out)) if planes else e


def powers(g: Geometry, field: np.ndarray) -> np.ndarray:
    """Detector powers (k, 10) from detector-plane fields (k, n, n)."""
    return np.einsum("kij,cij->kc", np.abs(field) ** 2, det_masks(g))


def write_device(path: str, g: Geometry, solid: np.ndarray) -> None:
    with open(path, "wb") as f:
        f.write(struct.pack("<4i", g.n, g.s, g.gap_in, g.gap_out))
        f.write(np.packbits(solid.astype(np.uint8).reshape(-1)).tobytes())


def read_field(path: str) -> np.ndarray:
    """Output of solver/wave3d: complex array (planes, n, n)."""
    with open(path, "rb") as f:
        n, planes = struct.unpack("<2i", f.read(8))
        a = np.frombuffer(f.read(), dtype=np.complex64)
    return a.reshape(planes, n, n)
