"""Where in a finished block the pockets are: by depth, by distance from the beam's axis, under the stencil, and
in the absorbing frame at the sides.

Run: python scripts/block_anatomy.py [design names ...]    (writes artifacts/scores/block_anatomy.json)
"""
import json
import os
import sys

import numpy as np

from optical_classifier import oneway as ow

names = sys.argv[1:] or sorted(d for d in os.listdir("runs/design") if os.path.exists(os.path.join("runs/design", d, "solid.npy")))
g = ow.SMALL
c = np.arange(g.n) + 0.5 - g.n / 2                              # distance of each cell centre from the axis, in cells
rad = np.hypot(c[:, None], c[None, :])
o = (g.n - g.pixn * g.pixsize) // 2
under = np.zeros((g.n, g.n), bool)                              # the cells straight behind the 14 x 14 stencil
under[o:o + g.pixn * g.pixsize, o:o + g.pixn * g.pixsize] = True
frame = np.ones((g.n, g.n), bool)                               # the outer 8 cells on each side, where light is absorbed
frame[8:g.n - 8, 8:g.n - 8] = False
rings = [(0, 8), (8, 14), (14, 20), (20, 24), (24, 46)]
rows = []
for name in names:
    pocket = ~np.load(os.path.join("runs", "design", name, "solid.npy")).astype(bool)
    n = int(pocket.sum())
    rows.append({"design": name, "pocket_cells": n, "pocket_share_of_block": round(n / pocket.size, 4),
                 "stencil_share_of_cross_section": round(float(under.mean()), 4),
                 "share_of_pocket_cells_behind_the_stencil": round(float(pocket[:, under].sum() / max(n, 1)), 4),
                 "pocket_cells_in_the_absorbing_frame": int(pocket[:, frame].sum()),
                 "pocket_share_by_distance_from_the_axis_in_cells": {"%d to %d" % b: round(float(pocket[:, (rad >= b[0]) & (rad < b[1])].mean()), 4)
                                                                    for b in rings},
                 "pocket_share_by_layer_from_the_input_side": [round(float(v), 4) for v in pocket.mean((1, 2))]})
    r = rows[-1]
    print(name, n, "pocket cells;", r["share_of_pocket_cells_behind_the_stencil"], "behind the stencil;", r["pocket_cells_in_the_absorbing_frame"],
          "in the frame; by ring", list(r["pocket_share_by_distance_from_the_axis_in_cells"].values()),
          "; first / middle / last layer", r["pocket_share_by_layer_from_the_input_side"][0], r["pocket_share_by_layer_from_the_input_side"][g.s // 2],
          r["pocket_share_by_layer_from_the_input_side"][-1])
json.dump(rows, open("artifacts/scores/block_anatomy.json", "w"), indent=1, allow_nan=False)
