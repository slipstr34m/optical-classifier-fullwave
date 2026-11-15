"""Print the README's tables as Markdown straight from the committed result files, so no number is typed by hand.

Run: python scripts/report_tables.py [verify|scores|models|budget|pockets|classes|anatomy ...]
"""
import glob
import json
import os
import sys

pct = lambda v, d=1: "%.*f%%" % (d, 100 * v)


def verify():
    cases = [("empty", "empty space"), ("slab", "polymer slab, 3 wavelengths (reflections cancel in transmission)"),
             ("slab5", "polymer slab, 2.5 wavelengths (reflections do not cancel)"), ("slab_low", "slab of the second material, n = 1.3"),
             ("stack", "polymer with three air layers inside"), ("thick", "solid 16-wavelength block, real geometry, patterned input"),
             ("thick_pixel", "solid 16-wavelength block, one input pixel")]
    print("| case (exact answer: transfer matrices) | r = 4 | r = 6 | r = 8 | inside the block, r = 6 | cheap model A | cheap model B |")
    print("|---|---|---|---|---|---|---|")
    for key, label in cases:
        d = {r: json.load(open(f)) for r in (4, 6, 8) for f in ["artifacts/verify/%s.r%d.verify.json" % (key, r)] if os.path.exists(f)}
        if not d:
            continue
        any_r = d[max(d)]
        cell = lambda r: pct(d[r]["error_detector_plane"], 2) if r in d else "not run"
        print("| %s | %s | %s | %s | %s | %s | %s |" % (label, cell(4), cell(6), cell(8), pct(d[6]["error_plane_inside"], 2) if 6 in d else "not run",
                                                    pct(any_r["oneway_model_A_air_error_detector_plane"]), pct(any_r["oneway_model_B_polymer_error_detector_plane"])))


def scores():
    print("| block | designed with | cheap model's own score | full simulation | if every close call went wrong / right | same answer | light on detectors: cheap → full |")
    print("|---|---|---|---|---|---|---|")
    for f in sorted(glob.glob("artifacts/scores/*_r6*.json")):
        d = json.load(open(f))
        if "accuracy_full_wave" not in d:
            continue
        lo, hi = d["accuracy_if_close_calls_all_wrong_or_all_right"]
        second = "air pockets" if d["n_lo"] == 1.0 else "second material n = %.2f" % d["n_lo"]
        print("| %s (%s) | %s | %s | **%s** | %s to %s | %s | %s → %s |" % (d["design"], second, d["design_model"], pct(d["accuracy_design_model"]),
              pct(d["accuracy_full_wave"]), pct(lo), pct(hi), pct(d["same_answer"]), pct(d["light_on_detectors_design_model"]), pct(d["light_on_detectors_full_wave"])))


def models():
    rows = json.load(open("artifacts/scores/model_agreement.json"))
    for dev in ("b_nlo1.00", "b_nlo1.40", "a0"):
        sub = [r for r in rows if r["device"] == dev]
        if not sub:
            continue
        print("\n%s — full simulation: %s, light on detectors %s\n" % (dev, pct(sub[0]["full_wave_accuracy"]), pct(sub[0]["full_wave_light_on_detectors"])))
        print("| cheap model | same answer as the full simulation | accuracy it predicts | light it predicts | field overlap |")
        print("|---|---|---|---|---|")
        for r in sub:
            print("| %s | %s | %s | %s | %.2f |" % (r["model"], pct(r["same_answer_as_full_wave"]), pct(r["predicted_accuracy"]),
                                                  pct(r["predicted_light_on_detectors"]), r["field_overlap_mean_first_2000_digits"]))


def budget():
    print("| block | reflected | still in the box just behind the block | reaches the detector plane | lands on a detector | leaves through the sides |")
    print("|---|---|---|---|---|---|")
    for r in json.load(open("artifacts/scores/energy_budget.json")):
        print("| %s | %s | %s | %s | %s | %s |" % (r["block"], pct(r["reflected"]), pct(r["just_behind_the_block"]), pct(r["reaches_detector_plane"]),
                                              pct(r["lands_on_detectors"]), pct(r["leaves_through_the_sides"])))


def classes():
    print("| block | all digits | " + " | ".join(str(c) for c in range(10)) + " | answers given most and least often |")
    print("|---|---|" + "---|" * 10 + "---|")
    for r in json.load(open("artifacts/scores/per_class.json")):
        t = r["times_each_detector_is_the_answer_full_wave"]
        hi, lo = max(range(10), key=lambda c: t[c]), min(range(10), key=lambda c: t[c])
        print("| %s | **%s** | %s | %d: %d times; %d: %d times |" % (r["design"], pct(r["accuracy_full_wave"]),
              " | ".join(pct(v, 0) for v in r["accuracy_by_class_full_wave"]), hi, t[hi], lo, t[lo]))


def anatomy():
    print("| block | pocket cells | behind the stencil | in the absorbing frame | within 8 cells of the axis | 8 to 14 | 14 to 20 | 20 to 24 | first layer | middle layer | last layer |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in json.load(open("artifacts/scores/block_anatomy.json")):
        ring = list(r["pocket_share_by_distance_from_the_axis_in_cells"].values())
        lay = r["pocket_share_by_layer_from_the_input_side"]
        print("| %s | %s | %s | %d | %s | %s | %s | %s | %s | %s | %s |" % (r["design"], format(r["pocket_cells"], ","), pct(r["share_of_pocket_cells_behind_the_stencil"], 0),
              r["pocket_cells_in_the_absorbing_frame"], pct(ring[0], 0), pct(ring[1], 0), pct(ring[2], 0), pct(ring[3], 0),
              pct(lay[0], 0), pct(lay[len(lay) // 2], 0), pct(lay[-1], 0)))


def pockets():
    print("| block | pockets, share of the block | separate pockets | largest pocket, share of pocket volume | sealed inside the polymer |")
    print("|---|---|---|---|---|")
    for r in json.load(open("artifacts/scores/pocket_connectivity.json")):
        print("| %s | %s | %d | %s | %s |" % (r["design"], pct(r["pocket_share_of_block"]), r["separate_pockets"], pct(r["largest_pocket_share_of_pocket_volume"], 0), pct(r["sealed_share_of_pocket_volume"], 0)))


for name in sys.argv[1:] or ["verify", "scores", "models", "budget", "pockets", "classes", "anatomy"]:
    if name in ("budget", "classes", "anatomy") and not os.path.exists({"budget": "artifacts/scores/energy_budget.json",
                                                                         "classes": "artifacts/scores/per_class.json",
                                                                         "anatomy": "artifacts/scores/block_anatomy.json"}[name]):
        continue
    print("\n### %s\n" % name)
    globals()[name]()
