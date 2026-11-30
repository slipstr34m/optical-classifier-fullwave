"""The README's and the report's plots, drawn from the committed result files with matplotlib's defaults.

  python scripts/figures.py verification       docs/figures/verification.png   solver error against exact solutions, by resolution
  python scripts/figures.py speedup            docs/figures/scaling.png        strong-scaling speedup and weak-scaling efficiency, one node
  python scripts/figures.py verdict            docs/figures/verdict.png        six designs: cheap model's score and the full-wave solver's
  python scripts/figures.py finding            docs/figures/finding.png        the same for all nine designs (the report)
  python scripts/figures.py budget             docs/figures/budget.png         where the light goes, per block (the report)
  python scripts/figures.py scaling <job id> [<job id>]   docs/scaling/{strong,weak,time}_<job id>.png and scaling_<job id>.csv/.json

Plain plots on purpose: default colours, a legend, labelled axes, a short title, and no text inside the plot.
"""
import csv
import glob
import json
import os
import statistics
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker

plt.rcParams.update({"font.size": 12, "axes.grid": True, "grid.alpha": 0.3, "lines.linewidth": 2, "lines.markersize": 7})
SUMMARY = "docs/scaling/scaling_14255346.json"                 # the one-node scaling study, made by scaling() below


def save(fig, name, folder="docs/figures"):
    os.makedirs(folder, exist_ok=True)
    fig.tight_layout()
    fig.savefig(os.path.join(folder, name), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print("wrote", os.path.join(folder, name))


def log2_axis(axis, ticks):
    axis.set_ticks(ticks)
    axis.set_ticklabels([str(v) for v in ticks])
    axis.set_minor_locator(matplotlib.ticker.NullLocator())


# ---------- the cheap model's score against the full-wave solver's ----------
REPORT = {"a0": "A\nair", "b_nlo1.00": "B\nair", "b2_air": "B, walls\nair", "c32_air": "C\nair", "c32_air_s1": "C, seed 2\nair",
          "c34_air": "C, 4 steps\nair", "c32_air_ft1": "C, corrected\nair", "b_nlo1.40": "B\nn = 1.40", "c32_water": "C\nwater"}
SHORT = {"a0": "1\nthin masks\nin air", "b_nlo1.00": "2\n+ polymer\nmedium", "b2_air": "3\n+ absorbing\nsides", "c32_air": "4\n+ 3 × 3\nsamples",
         "c32_air_ft1": "5\n+ solver\ncorrection", "c32_water": "6\nmodel 4,\nwater"}


def finding(blocks=REPORT, name="finding.png", xlabel="design model (A, B, C) and what fills the pockets", promised=None, width=11):
    """Two bars per block: the score its design model promised and the score the full-wave solver measured, on the
    10,000 test digits. `blocks` names the blocks, in order, with their tick labels; `promised` replaces a
    block's promised score."""
    rows = {}
    for f in sorted(glob.glob("artifacts/scores/*_r6*.json")):
        d = json.load(open(f))
        if "accuracy_full_wave" in d and d["design"] in blocks:
            rows[d["design"]] = d
    keys = [k for k in blocks if k in rows]
    cheap = [100 * (promised or {}).get(k, rows[k]["accuracy_design_model"]) for k in keys]
    full = [100 * rows[k]["accuracy_full_wave"] for k in keys]
    x = range(len(keys))
    fig, ax = plt.subplots(figsize=(width, 4.6))
    a = ax.bar([i - 0.2 for i in x], cheap, 0.4, label="cheap model (promised)")
    b = ax.bar([i + 0.2 for i in x], full, 0.4, label="full-wave solver (measured)")
    ax.bar_label(a, fmt="%.1f", fontsize=9, padding=2)
    ax.bar_label(b, fmt="%.1f", fontsize=9, padding=2)
    ax.axhline(10, color="gray", linestyle=":", label="guessing")
    ax.set_xticks(list(x))
    ax.set_xticklabels([blocks[k] for k in keys])
    ax.set_xlabel(xlabel)
    ax.set_ylabel("digits read correctly (%)")
    ax.set_ylim(0, 126)
    ax.set_yticks([0, 20, 40, 60, 80, 100])
    ax.set_title("10,000 unseen test digits")
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper center", ncol=3)
    save(fig, name)


def verdict():
    """The README's six designs. Design 5's promise is what the corrected model predicted for the block it produced
    (the training log), not the uncorrected model's score of that block, which the score file holds."""
    log = open("artifacts/designs/c32_air_ft1_train.log").read()
    corrected = float(log.split("CORRECTED model")[1].split("->")[1].split("predicted now")[0])
    finding(SHORT, "verdict.png", "design (1 to 5: air pockets, each adds one fix to the cheap model; 6: water-filled pockets)", {"c32_air_ft1": corrected}, 9)


# ---------- the solver against exact solutions ----------
def verification():
    """Error of the solver's field on the detector plane against the exact (transfer-matrix) solution, at 4, 6 and
    8 grid cells per half wavelength, for three of the seven cases in artifacts/verify: the easiest, the
    device-sized one and the hardest."""
    cases = [("empty", "empty space", "o"), ("thick", "solid block", "s"), ("thick_pixel", "solid block, one lit pixel", "^")]
    res = [4, 6, 8]
    fig, ax = plt.subplots(figsize=(6.4, 4.6))
    for key, label, marker in cases:
        err = [100 * json.load(open("artifacts/verify/%s.r%d.verify.json" % (key, r)))["error_detector_plane"] for r in res]
        ax.loglog(res, err, marker + "-", label=label)
    ax.loglog(res, [20 * (4 / r) ** 4 for r in res], "k--", label="4th order")
    log2_axis(ax.xaxis, res)
    ax.set_yticks([0.3, 1, 3, 10, 30])
    ax.set_yticklabels(["0.3", "1", "3", "10", "30"])
    ax.yaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    ax.set_xlabel("grid cells per half wavelength")
    ax.set_ylabel("error (%)")
    ax.set_title("Solver against exact solutions")
    ax.legend()
    save(fig, "verification.png")


# ---------- strong and weak scaling on one node ----------
def speedup():
    """Strong scaling: speedup over one process for the 69-million-cell problem. Weak scaling: efficiency, the
    cell updates per second per process over those of one process, at 20.5 million cells per process. The dotted
    line is the node's measured memory-bandwidth limit: what each core delivers when all 64 run a copy of the
    solver at once, with no communication (the `alone` runs)."""
    sc = json.load(open(SUMMARY))
    limit = sc["alone"]["mean_per_core"]
    strong = [(d["processes"], d["cell_updates_per_s"]) for d in sc["strong"]["r6"] if d["processes"] <= 64]
    weak = [(d["processes"], d["cell_updates_per_s_per_process"]) for d in sc["weak"] if d["processes"] <= 64]
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(11, 4.4))
    p = [n for n, _ in strong]
    ax.loglog(p, [v / strong[0][1] for _, v in strong], "o-", base=2, label="measured")
    ax.loglog(p, p, "k--", base=2, label="ideal")
    full = [n for n in p if n >= 8]                                # 8 processes fill one memory domain
    ax.loglog(full, [n * limit / strong[0][1] for n in full], ":", color="gray", base=2, label="memory-bandwidth limit")
    log2_axis(ax.xaxis, p)
    log2_axis(ax.yaxis, p)
    ax.set_xlabel("number of processes")
    ax.set_ylabel("speedup")
    ax.set_title("Strong scaling (69 million cells)")
    ax.legend()
    p = [n for n, _ in weak]
    bx.semilogx(p, [v / weak[0][1] for _, v in weak], "o-", base=2, label="measured")
    bx.semilogx(p, [1] * len(p), "k--", base=2, label="ideal")
    full = [n for n in p if n >= 8]
    bx.semilogx(full, [limit / weak[0][1]] * len(full), ":", color="gray", base=2, label="memory-bandwidth limit")
    log2_axis(bx.xaxis, p)
    bx.set_ylim(0, 1.1)
    bx.set_xlabel("number of processes")
    bx.set_ylabel("parallel efficiency")
    bx.set_title("Weak scaling (20.5 million cells per process)")
    bx.legend()
    save(fig, "scaling.png")


# ---------- where the light goes ----------
def budget():
    rows = json.load(open("artifacts/scores/energy_budget.json"))
    names = {"empty box": "empty box", "solid polymer block": "solid polymer", "b_nlo1.45": "liquid, n = 1.45", "b_nlo1.40": "liquid, n = 1.40",
             "b_nlo1.30": "liquid, n = 1.30", "b_nlo1.00": "air (model B)", "a0": "air (model A)", "c32_air": "air (model C)",
             "c32_air_ft1": "air (model C, corrected)", "c32_water": "water (model C)"}
    parts = [("reaches_detector_plane", "reaches the detector plane"), ("leaves_through_the_sides", "leaves through the sides"), ("reflected", "is reflected")]
    rows = rows[::-1]                                              # the first block at the top
    fig, ax = plt.subplots(figsize=(9, 4.8))
    left = [0.0] * len(rows)
    for key, label in parts:
        vals = [max(0.0, 100 * r[key]) for r in rows]
        ax.barh(range(len(rows)), vals, left=left, label=label)
        left = [l + v for l, v in zip(left, vals)]
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([names.get(r["block"], r["block"]) for r in rows])
    ax.set_xlim(0, 100)
    ax.set_xlabel("share of the incoming light (%)")
    ax.set_title("Where the light goes (one test digit)")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=3, frameon=False)
    save(fig, "budget.png")


# ---------- the scaling study ----------
def scaling(job, *more):
    """Tables and plots of the scaling job(s): docs/scaling/scaling_<job>.csv and .json, and strong_<job>.png,
    weak_<job>.png and time_<job>.png. The first job is the one-node study; further jobs (the two-node job) add
    points to the same series."""
    runs = []
    for jb in (job, *more):
        files = sorted(glob.glob("artifacts/scaling/%s/*.json" % jb))
        if not files:
            raise SystemExit("no files in artifacts/scaling/%s (pull them first: scripts/pull_artifacts.sh all)" % jb)
        for f in files:
            d = json.load(open(f))
            tag = os.path.basename(f)[:-5]
            series = tag.split("_np")[0] if "_np" in tag else tag.rsplit("_", 1)[0]
            if series.startswith("strong2_"):                  # two-node points join the one-node series, except the 32 + 32 split
                series = ("split_" if "spread" in tag else "strong_") + series[len("strong2_"):]
            d["tag"], d["series"], d["job"] = tag, series, jb
            runs.append(d)
    os.makedirs("docs/scaling", exist_ok=True)
    cols = ["job", "tag", "series", "r", "ranks", "dims_xyz", "cells", "steps", "wall_s", "cell_updates_per_s", "update_s_mean", "update_s_min", "update_s_max",
            "pack_s_mean", "mpi_s_mean", "wait_s_mean", "accum_s_mean", "barrier", "git"]
    with open("docs/scaling/scaling_%s.csv" % job, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for d in runs:
            w.writerow([d.get(c) if c != "dims_xyz" else "x".join(str(v) for v in d[c]) for c in cols])

    def med(series, np_):
        v = [d["cell_updates_per_s"] for d in runs if d["series"] == series and d["ranks"] == np_]
        return statistics.median(v) if v else None

    def spread(series, np_):
        v = [d["cell_updates_per_s"] for d in runs if d["series"] == series and d["ranks"] == np_]
        return (min(v), max(v)) if v else None

    summary = {"job": job, "strong": {}, "weak": [], "shapes": [], "alone": None, "barrier": []}
    strong = {}
    for r in (4, 6, 8):
        s = "strong_r%d" % r
        nps = sorted({d["ranks"] for d in runs if d["series"] == s})
        if not nps:
            continue
        base = nps[0]
        strong[r] = [(n, med(s, n) / med(s, base) * base, med(s, n) / med(s, base) * base / n, med(s, n), spread(s, n)) for n in nps]
        summary["strong"]["r%d" % r] = [{"processes": n, "speedup_vs_%d" % base: round(sp, 2), "efficiency": round(e, 3), "cell_updates_per_s": m,
                                         "min_max": list(mm)} for n, sp, e, m, mm in strong[r]]
    weak = []
    for r, n in ((4, 1), (8, 8), (12, 27), (16, 64), (20, 125)):
        for s in ("weak_r%d" % r, "weak2_r%d" % r):
            if med(s, n):
                weak.append((n, med(s, n) / n, r))
    alone = [d["cell_updates_per_s"] for d in runs if d["tag"].startswith("alone_")]
    if alone:
        summary["alone"] = {"runs": len(alone), "mean_per_core": statistics.mean(alone), "node_total": sum(alone)}
    summary["weak"] = [{"processes": n, "r": r, "cell_updates_per_s_per_process": v, "efficiency": round(v / weak[0][1], 3)} for n, v, r in weak]
    for d in runs:
        if d["series"].startswith("shape") or d["series"] == "strong_r6" and d["ranks"] == 64:
            summary["shapes"].append({"cut_xyz": d["dims_xyz"], "cell_updates_per_s": d["cell_updates_per_s"],
                                      "copy_share": d["pack_frac"], "mpi_share": d["mpi_frac"]})
        if d.get("barrier"):
            summary["barrier"].append({"processes": d["ranks"], "update": 1 - d["halo_frac"] - d["accum_frac"], "copy": d["pack_frac"],
                                       "transfer": d["mpi_frac"], "waiting_for_neighbours": d["wait_frac"]})
    summary["one_process_per_memory_domain"] = [{"processes": n, "cell_updates_per_s": med("spread_r6", n), "packed_into_one_domain": med("strong_r6", n)}
                                                for n in (2, 4, 8) if med("spread_r6", n)]
    if med("split_r6", 64):
        summary["64_processes_split_over_two_nodes"] = {"cell_updates_per_s": med("split_r6", 64), "on_one_node": med("strong_r6", 64)}
    first = {}                                                  # the first version of the solver, job 14246622 (short runs, default binding)
    for f in glob.glob("artifacts/scaling/strong_14246622_np*.json"):
        d = json.load(open(f))
        first[d["ranks"]] = d["cell_updates_per_s"]
    if first:
        summary["first_version_of_the_solver"] = [{"processes": n, "cell_updates_per_s": first[n], "speedup": round(first[n] / first[1], 1)} for n in sorted(first)]
    json.dump(summary, open("docs/scaling/scaling_%s.json" % job, "w"), indent=1)


    sizes = {4: "21 million cells", 6: "69 million cells", 8: "164 million cells"}
    ticks = sorted({n for r in strong for n, *_ in strong[r]})
    node = "64 per node" if max(ticks) > 64 else "one 64-core node"

    # 1. strong scaling in absolute terms: throughput, and throughput per process
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(11, 4.4))
    for r, marker in zip(sorted(strong), "os^"):
        xs, ys = [e[0] for e in strong[r]], [e[3] for e in strong[r]]
        ax.loglog(xs, [y / 1e9 for y in ys], marker + "-", base=2, label=sizes[r])
        bx.semilogx(xs, [y / n / 1e8 for y, n in zip(ys, xs)], marker + "-", base=2, label=sizes[r])
    if 6 in strong and strong[6][0][0] == 1:
        ax.loglog([1, 64], [strong[6][0][3] / 1e9, 64 * strong[6][0][3] / 1e9], "k--", base=2, label="ideal")
    if alone:
        ax.axhline(sum(alone) / 1e9, color="gray", linestyle=":", label="one node's limit")
        bx.axhline(statistics.mean(alone) / 1e8, color="gray", linestyle=":", label="one node's limit")
    log2_axis(ax.xaxis, ticks)
    log2_axis(ax.yaxis, [1, 2, 4, 8, 16, 32, 64])
    log2_axis(bx.xaxis, ticks)
    ax.set_xlabel("number of processes (%s)" % node)
    ax.set_ylabel("cell updates per second (billions)")
    ax.set_title("Strong scaling: the whole run")
    ax.legend(fontsize=10)
    bx.set_ylim(0, 16)
    bx.set_xlabel("number of processes (%s)" % node)
    bx.set_ylabel("cell updates per second per process (10$^8$)")
    bx.set_title("Strong scaling: per process")
    save(fig, "strong_%s.png" % job, "docs/scaling")

    # 2. weak scaling: efficiency as the problem grows with the process count
    if weak:
        fig, ax = plt.subplots(figsize=(6.4, 4.4))
        xs = [n for n, _, _ in weak]
        ax.semilogx(xs, [v / weak[0][1] for _, v, _ in weak], "o-", base=2, label="measured")
        ax.semilogx(xs, [1] * len(xs), "k--", base=2, label="ideal")
        if alone:
            full = [n for n in xs if n >= 8]
            ax.semilogx(full, [statistics.mean(alone) / weak[0][1]] * len(full), ":", color="gray", base=2, label="one node's limit")
        log2_axis(ax.xaxis, xs)
        ax.set_ylim(0, 1.1)
        ax.set_xlabel("number of processes (%s)" % node)
        ax.set_ylabel("parallel efficiency")
        ax.set_title("Weak scaling (20.5 million cells per process)")
        ax.legend()
        save(fig, "weak_%s.png" % job, "docs/scaling")

    # 3. where a process's time goes, strong series at 69 million cells
    s6 = sorted({d["ranks"] for d in runs if d["series"] == "strong_r6"})
    if s6:
        parts = [("update", "updating cells"), ("mpi", "MPI calls"), ("pack", "copying to and from buffers")]
        share = {k: [] for k, _ in parts}
        for n in s6:
            ds = [d for d in runs if d["series"] == "strong_r6" and d["ranks"] == n]
            pack, mpi = statistics.mean(d["pack_frac"] for d in ds), statistics.mean(d["mpi_frac"] + d["wait_frac"] for d in ds)
            share["pack"].append(100 * pack)
            share["mpi"].append(100 * mpi)
            share["update"].append(100 * (1 - pack - mpi - statistics.mean(d["accum_frac"] for d in ds)))
        fig, ax = plt.subplots(figsize=(8, 4.4))
        bottom = [0.0] * len(s6)
        for k, label in parts:
            ax.bar(range(len(s6)), share[k], bottom=bottom, label=label)
            bottom = [b + v for b, v in zip(bottom, share[k])]
        ax.set_xticks(range(len(s6)))
        ax.set_xticklabels([str(n) for n in s6])
        ax.set_ylim(0, 100)
        ax.set_xlabel("number of processes (69 million cells)")
        ax.set_ylabel("share of a process's time (%)")
        ax.set_title("Where a process's time goes")
        ax.grid(axis="x", visible=False)
        ax.legend(loc="lower left")
        save(fig, "time_%s.png" % job, "docs/scaling")
    print(json.dumps(summary, indent=1)[:3000])


if __name__ == "__main__":
    what = sys.argv[1]
    {"finding": finding, "verdict": verdict, "verification": verification, "speedup": speedup, "budget": budget}.get(what, lambda: scaling(*sys.argv[2:]))()
