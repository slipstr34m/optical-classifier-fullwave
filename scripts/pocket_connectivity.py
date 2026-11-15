"""Could the pockets be emptied or filled?  Two-photon printing leaves liquid resin in every pocket; it can only be
washed out (and replaced by air or another liquid) if the pocket connects to the outside of the block.

For each design: the share of the pocket volume with no face-to-face path to any outer face of the block, the
number of separate pockets, and whether the polymer is one piece.

Run: python scripts/pocket_connectivity.py [design names...]    (writes artifacts/scores/pocket_connectivity.json)
"""
import json
import os
import sys

import numpy as np
from scipy import ndimage

names = sys.argv[1:] or sorted(d for d in os.listdir("runs/design") if os.path.exists(os.path.join("runs/design", d, "solid.npy")))
rows = []
for name in names:
    solid = np.load(os.path.join("runs/design", name, "solid.npy")).astype(bool)
    pockets, n = ndimage.label(~solid)                       # face connectivity
    edge = np.zeros_like(solid)
    edge[0], edge[-1], edge[:, 0], edge[:, -1], edge[:, :, 0], edge[:, :, -1] = (True,) * 6
    open_labels = np.unique(pockets[edge & ~solid])
    sealed = (~solid) & ~np.isin(pockets, open_labels)
    sizes = np.bincount(pockets[~solid].ravel())[1:]
    rows.append({"design": name, "pocket_share_of_block": round(float((~solid).mean()), 4), "separate_pockets": int(n),
                 "largest_pocket_share_of_pocket_volume": round(float(sizes.max() / sizes.sum()), 4) if n else 0.0,
                 "sealed_share_of_pocket_volume": round(float(sealed.sum() / max((~solid).sum(), 1)), 4),
                 "polymer_pieces": int(ndimage.label(solid)[1])})
    print(rows[-1])
json.dump(rows, open("artifacts/scores/pocket_connectivity.json", "w"), indent=1, allow_nan=False)
