"""The full-wave field of one test digit on every plane, put together from the one-solve-per-pixel sweep.

The solver is linear in its input, so the field of an image is the sum of the fields of its pixels weighted by
the pixel values.  Needs a sweep that wrote every plane (jobs/wave3d_basis.sbatch with a fourth argument of 1).

Run: python scripts/field_from_pixels.py <design dir> <dir with pixNNN.field> <test digit index> <out.field>
"""
import os
import struct
import sys

import numpy as np

from optical_classifier import oneway as ow
from optical_classifier.design import load, read_design

design, work, digit, out = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
g, _ = read_design(design)
x, y = load(g, "test")
total = np.zeros((g.m + 1, g.n, g.n), dtype=np.complex128)
for p in np.flatnonzero(x[digit]):
    f = ow.read_field(os.path.join(work, "pix%03d.field" % p))
    if f.shape != total.shape:
        raise SystemExit("pix%03d.field holds %d planes, not all %d" % (p, f.shape[0], g.m + 1))
    total += float(x[digit][p]) * f
os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
with open(out, "wb") as fh:
    fh.write(struct.pack("<2i", g.n, g.m + 1))
    fh.write(total.astype(np.complex64).tobytes())
p = ow.powers(g, total[-1:])[0]
print("wrote %s: test digit %d (a %d), brightest detector %d with %.3f of the detected light" % (out, digit, y[digit], p.argmax(), p.max() / p.sum()))
