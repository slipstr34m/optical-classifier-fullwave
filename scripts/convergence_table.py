"""Is the full-wave answer converged?  Compare detector-plane fields of the same case at two resolutions and
two settling times.  Run: python scripts/convergence_table.py  (reads runs/conv and runs/design/a0)"""
import json

import numpy as np

from optical_classifier import oneway as ow

g = ow.SMALL
runs = {"r=6, default settling": "runs/design/a0/fullwave_r6/digit00000", "r=6, settle 200 periods": "runs/conv/a0_d0_r6_s200",
        "r=8, default settling": "runs/conv/a0_d0_r8_s0", "r=8, settle 200 periods": "runs/conv/a0_d0_r8_s200"}
ref = ow.read_field(runs["r=8, settle 200 periods"] + ".field")[-1]
rows = []
for name, pre in runs.items():
    f = ow.read_field(pre + ".field")[-1]
    p = ow.powers(g, f[None])[0]
    rows.append({"run": name, "overlap_with_reference": round(float(abs(np.vdot(f, ref)) / np.linalg.norm(f) / np.linalg.norm(ref)), 4),
                 "relative_field_difference": round(float(np.linalg.norm(f - ref) / np.linalg.norm(ref)), 4),
                 "largest_change_in_detector_share": round(float(np.abs(p / p.sum() - ow.powers(g, ref[None])[0] / ow.powers(g, ref[None])[0].sum()).max()), 4),
                 "wall_s_8_ranks_laptop": json.load(open(pre + ".json"))["wall_s"]})
json.dump(rows, open("artifacts/convergence/a0_digit0.json", "w"), indent=1)
print(json.dumps(rows, indent=1))
