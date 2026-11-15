"""Copy a design's block into devices/ for the cluster, with a sidecar file the jobs read (materials, hash).

Run: python scripts/export_device.py <design dir> <name>     (writes devices/<name>.bin and devices/<name>.json)
"""
import json
import os
import shutil
import sys

from optical_classifier.basis import device_hash
from optical_classifier.design import read_design

design, name = sys.argv[1], sys.argv[2]
g, model = read_design(design)
os.makedirs("devices", exist_ok=True)
shutil.copy(os.path.join(design, "device.bin"), "devices/%s.bin" % name)
json.dump({"name": name, "n_lo": g.n_lo, "n_hi": g.n_hi, "N": g.n, "S": g.s, "gap_in": g.gap_in, "gap_out": g.gap_out,
           "pixn": g.pixn, "pixsize": g.pixsize, "design_model": model.name, "device_hash": device_hash("devices/%s.bin" % name)},
          open("devices/%s.json" % name, "w"), indent=1)
print(open("devices/%s.json" % name).read())
