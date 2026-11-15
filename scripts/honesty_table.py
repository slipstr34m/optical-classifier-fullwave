"""Summarise the per-digit honesty tests in artifacts/honesty into one table (artifacts/honesty/summary.json)."""
import glob
import json
import os
import re

rows = []
for f in sorted(glob.glob("artifacts/honesty/*_r6.jsonl")):
    name = os.path.basename(f)[:-len("_r6.jsonl")]
    name = name.split("_modelA")[0]
    r = [json.loads(line) for line in open(f)]
    final = [line for line in open("artifacts/honesty/%s_train.log" % name) if line.startswith("FINAL")][-1]
    rows.append({"design": name, "digits_tested": len(r), "full_wave_correct": sum(x["pred_full"] == x["label"] for x in r),
                 "oneway_correct": sum(x["pred_oneway"] == x["label"] for x in r),
                 "oneway_accuracy_10000_digits": float(re.search(r"accuracy (\d\.\d+)", final).group(1)),
                 "mean_field_overlap": round(sum(x.get("overlap", float("nan")) for x in r) / len(r), 3),
                 "light_on_detectors_full": round(sum(x["eff_full"] for x in r) / len(r), 3),
                 "light_on_detectors_oneway": round(sum(x["eff_oneway"] for x in r) / len(r), 3)})
json.dump(rows, open("artifacts/honesty/summary.json", "w"), indent=1)
for x in rows:
    print(x)
