"""Which digits a block reads and which it misses, in the full simulation and according to its own design model.

For every scored block: accuracy per digit class, how often each detector is the answer, and the confusion matrix
of the full simulation (row = the true digit, column = the answer).  The per-digit answers are the files
runs/design/<name>/pred_full_r6.npy (written by `python -m optical_classifier.basis score`) and pred_oneway.npy (written
by the design run); the script stops if they do not reproduce the accuracies in artifacts/scores/<name>_r6.json.

Run: python scripts/per_class.py [design names ...]    (writes artifacts/scores/per_class.json)
"""
import json
import os
import sys

import numpy as np

from optical_classifier.design import ROOT

names = sys.argv[1:] or sorted(f[:-8] for f in os.listdir("artifacts/scores") if f.endswith("_r6.json"))
y = np.fromfile(os.path.join(ROOT, "data", "test_y.u8"), dtype=np.uint8).astype(int)
rows = []
for name in names:
    score = json.load(open(os.path.join("artifacts", "scores", name + "_r6.json")))
    full = np.load(os.path.join("runs", "design", name, "pred_full_r6.npy")).astype(int)
    own = np.load(os.path.join("runs", "design", name, "pred_oneway.npy")).astype(int)
    if abs((full == y).mean() - score["accuracy_full_wave"]) > 1e-12 or abs((own == y).mean() - score["accuracy_design_model"]) > 1e-12:
        raise SystemExit("%s: the saved answers give %.4f / %.4f, the score file says %.4f / %.4f" % (
            name, (full == y).mean(), (own == y).mean(), score["accuracy_full_wave"], score["accuracy_design_model"]))
    confusion = np.zeros((10, 10), int)
    np.add.at(confusion, (y, full), 1)
    rows.append({"design": name, "digits": int(len(y)), "accuracy_full_wave": float((full == y).mean()),
                 "accuracy_design_model": float((own == y).mean()),
                 "digits_per_class": [int((y == c).sum()) for c in range(10)],
                 "accuracy_by_class_full_wave": [round(float((full[y == c] == c).mean()), 4) for c in range(10)],
                 "accuracy_by_class_design_model": [round(float((own[y == c] == c).mean()), 4) for c in range(10)],
                 "times_each_detector_is_the_answer_full_wave": [int((full == c).sum()) for c in range(10)],
                 "times_each_detector_is_the_answer_design_model": [int((own == c).sum()) for c in range(10)],
                 "confusion_full_wave_rows_true_columns_answer": confusion.tolist()})
    r = rows[-1]
    print("%-12s full %.4f by class %s | answers %s" % (name, r["accuracy_full_wave"], " ".join("%.2f" % v for v in r["accuracy_by_class_full_wave"]),
                                                        r["times_each_detector_is_the_answer_full_wave"]))
json.dump(rows, open(os.path.join("artifacts", "scores", "per_class.json"), "w"), indent=1, allow_nan=False)
