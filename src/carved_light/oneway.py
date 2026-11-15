"""The cheap one-way models of the block (multi-slice / beam-propagation method), in numpy double precision.

Light is carried forward one half-wavelength layer at a time: inside the block each cell first advances or
delays it according to its own refractive index, and the result is then propagated as if the block were uniform.
Nothing ever travels backwards, so reflections are left out.  These are the models blocks are designed with;
solver/wave3d.c is the full simulation they are checked against.  Units: wavelength in air = 1; coarse cells
are half a wavelength.

A Model fixes the choices that turned out to matter (see README, "Which cheap model can be trusted"):
  background   the refractive index the light is assumed to travel in inside the block (1.0 = air, the
               thin-mask picture of diffractive networks; 1.5 = polymer, right for a mostly solid block)
  gap_window   absorb light that reaches the side walls in the two air gaps as well as in the block, as the
               solver does (False reproduces the first implementation, where that light wrapped around)
  up           lateral samples per coarse cell (1 or an odd number; 3 resolves the sharp edges of the cells)
  sub          propagation sub-steps per half-wavelength layer
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

import numpy as np

PITCH = 0.5
N_POLY = 1.5


@dataclass(frozen=True)
class Geometry:
    n: int          # coarse cells across
    s: int          # block layers
    gap_in: int     # coarse cells between the input plane and the block
    gap_out: int    # coarse cells between the block and the detector plane
    pixn: int       # input image is pixn x pixn
    pixsize: int    # coarse cells per input pixel
    det: int        # detector side in coarse cells
    rows: tuple     # ((y, (x, x, ...)), ...) one (y, x) per detector, digits in reading order; a detector
                    # covers cells y-det/2 .. y+det/2-1, so its true centre is (y - 0.5, x - 0.5)
    n_hi: float = N_POLY   # refractive index of a block cell marked 1
    n_lo: float = 1.0      # refractive index of a block cell marked 0 (1.0 = an air pocket)

    @property
    def m(self) -> int:
        return self.gap_in + self.s + self.gap_out


@dataclass(frozen=True)
class Model:
    background: float = N_POLY
    gap_window: bool = True
    up: int = 1
    sub: int = 1

    def __post_init__(self):
        if self.up < 1 or self.up % 2 == 0:
            raise ValueError("up must be odd, so that a fine sample sits on every coarse cell centre")

    @property
    def name(self) -> str:
        return "bg%.2f%s_up%d_sub%d" % (self.background, "" if self.gap_window else "_wrap", self.up, self.sub)


SMALL = Geometry(n=64, s=32, gap_in=8, gap_out=24, pixn=14, pixsize=2, det=8,
                 rows=((16, (16, 32, 48)), (32, (13, 26, 38, 51)), (48, (16, 32, 48))))
THIN_MASK_AIR = Model(background=1.0)        # "model A": free space between thin masks, as in diffractive networks
POLYMER = Model(background=N_POLY)           # "model B": the block is treated as polymer with pockets in it
POLYMER_FINE = Model(background=N_POLY, up=3, sub=4)   # the same with the cell edges resolved (the designs the
                                                        # README calls "model C" use up=3, sub=2)


def transfer(n: int, z: float, index: float = 1.0, pitch: float = PITCH) -> np.ndarray:
    """Exact propagation over distance z in a uniform medium of the given refractive index (n x n samples)."""
    fx = np.fft.fftfreq(n, pitch)
    arg = index ** 2 - (fx[:, None] ** 2 + fx[None, :] ** 2)
    return np.where(arg > 0, np.exp(2j * np.pi * np.sqrt(np.maximum(arg, 0)) * z), 0)


def window(n: int, up: int = 1) -> np.ndarray:
    """Absorbing side walls: fully open in the middle, closing smoothly over the outer 8 coarse cells."""
    c = (np.arange(n * up) + 0.5) / up - 0.5                    # position in coarse-cell units
    w = 0.5 - 0.5 * np.cos(np.pi * np.clip(np.minimum(c, n - 1 - c) / 8.0, 0, 1))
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


def upsample_spectrum_phase(n: int, up: int) -> np.ndarray:
    """Phase factors that move the band-limited interpolant from coarse centres to the fine sample positions."""
    k = np.fft.fftfreq(n, 1.0 / n)                               # integer frequencies
    shift = np.exp(2j * np.pi * k * (0.5 / up - 0.5) / n)
    shift[n // 2] = 0                                            # the Nyquist component does not propagate
    return shift[:, None] * shift[None, :]


def upsample(amp: np.ndarray, up: int) -> np.ndarray:
    """Band-limited interpolation of (k, n, n) fields onto a grid `up` times finer.  Fine sample f of an axis
    sits at coarse position (f + 0.5) / up - 0.5, so sample up*i + up//2 is the centre of coarse cell i."""
    k, n = amp.shape[0], amp.shape[-1]
    spec = np.fft.fft2(amp) * upsample_spectrum_phase(n, up)
    big = np.zeros((k, n * up, n * up), dtype=complex)
    h = n // 2
    big[:, :h, :h] = spec[:, :h, :h]
    big[:, :h, -h:] = spec[:, :h, -h:]
    big[:, -h:, :h] = spec[:, -h:, :h]
    big[:, -h:, -h:] = spec[:, -h:, -h:]
    return np.fft.ifft2(big) * up * up


def forward(g: Geometry, amp: np.ndarray, solid: np.ndarray, model: Model = POLYMER, planes: bool = False):
    """Detector-plane complex field (k, n, n) for amplitudes (k, n, n) and a block solid (s, n, n) of 0/1.
    With planes=True also returns the field on every coarse plane 0..m, shape (m + 1, k, n, n)."""
    up, sub = model.up, model.sub
    nf, pf = g.n * up, PITCH / up
    hair = transfer(nf, PITCH, 1.0, pf)
    hblk = transfer(nf, PITCH / sub, model.background, pf)
    w = window(g.n, up)
    wg = w if model.gap_window else 1.0
    kick = np.exp(2j * np.pi * (PITCH / sub) * (np.where(solid > 0, g.n_hi, g.n_lo) - model.background))

    def pick(f):
        return f[..., up // 2::up, up // 2::up]

    e = upsample(amp, up) if up > 1 else amp.astype(np.complex128)
    out = [pick(e)] if planes else None
    for i in range(g.gap_in):
        e = np.fft.ifft2(np.fft.fft2(e) * hair) * wg
        if not model.gap_window and i == g.gap_in - 1:
            e = e * w                                             # first implementation: one window at the block face
        if planes:
            out.append(pick(e))
    for s in range(g.s):
        k = np.repeat(np.repeat(kick[s], up, 0), up, 1) if up > 1 else kick[s]
        for _ in range(sub):
            e = np.fft.ifft2(np.fft.fft2(e * k) * hblk)
        e = e * w
        if planes:
            out.append(pick(e))
    for _ in range(g.gap_out):
        e = np.fft.ifft2(np.fft.fft2(e) * hair) * wg
        if planes:
            out.append(pick(e))
    return (pick(e), np.stack(out)) if planes else pick(e)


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
