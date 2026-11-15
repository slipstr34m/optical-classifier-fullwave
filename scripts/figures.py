"""The README's charts, drawn from the committed result files (light and dark versions of each).

  python scripts/figures.py finding            docs/figures/finding_{light,dark}.png   cheap model's score vs full simulation
  python scripts/figures.py budget             docs/figures/budget_{light,dark}.png    where the light goes, per block
  python scripts/figures.py scaling <job id>   docs/scaling/*.png + docs/scaling/scaling_<job id>.csv

Colours and mark sizes follow one small system: three categorical hues that were checked for colour-blind
separation on both surfaces, one blue ramp for before/after, text always in ink colours, hairline solid grid.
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
from matplotlib.patches import FancyBboxPatch, Rectangle

THEMES = {
    "light": {"surface": "#fcfcfb", "ink": "#0b0b0b", "ink2": "#52514e", "muted": "#898781", "grid": "#e1e0d9", "axis": "#c3c2b7",
              "cat": ["#2a78d6", "#eb6834", "#1baf7a"], "before": "#86b6ef", "after": "#1c5cab", "link": "#cde2fb", "context": "#c3c2b7"},
    "dark": {"surface": "#1a1a19", "ink": "#f0efec", "ink2": "#c3c2b7", "muted": "#898781", "grid": "#2c2c2a", "axis": "#383835",
             "cat": ["#3987e5", "#d95926", "#199e70"], "before": "#184f95", "after": "#6da7ec", "link": "#0d366b", "context": "#52514e"},
}
FONT = ["Helvetica Neue", "Arial", "DejaVu Sans"]
PLAIN = {"a0": "Designed assuming air inside the block · air pockets",
         "b_nlo1.00": "Designed assuming polymer · air pockets",
         "b2_air": "Same, with absorbing side walls in the design model · air pockets",
         "c32_air": "Designed with the refined model · air pockets",
         "c32_air_s1": "The same again from a different random start · air pockets",
         "c34_air": "Refined model with finer steps · air pockets",
         "c32_air_ft1": "Refined model, corrected once by the full simulation · air pockets",
         "c32_air_ft2": "Refined model, corrected twice by the full simulation · air pockets",
         "b_nlo1.40": "Designed assuming polymer · liquid with n = 1.40",
         "c32_water": "Designed with the refined model · water, n = 1.33"}


def style(ax, t, grid="x"):
    ax.set_facecolor(t["surface"])
    for s in ("top", "right", "left", "bottom"):
        ax.spines[s].set_visible(False)
    ax.tick_params(colors=t["muted"], length=0, labelsize=9)
    ax.grid(axis=grid, color=t["grid"], linewidth=0.8, linestyle="-")
    ax.set_axisbelow(True)


def save(fig, t, name, folder="docs/figures"):
    os.makedirs(folder, exist_ok=True)
    fig.savefig(os.path.join(folder, name), dpi=200, facecolor=t["surface"])
    plt.close(fig)
    print("wrote", os.path.join(folder, name))


def finding():
    rows = []
    for f in sorted(glob.glob("artifacts/scores/*_r6*.json")):
        d = json.load(open(f))
        if "accuracy_full_wave" in d:
            rows.append(d)
    order = {k: i for i, k in enumerate(PLAIN)}
    rows.sort(key=lambda d: order.get(d["design"], 99))
    for mode, t in THEMES.items():
        fig, ax = plt.subplots(figsize=(8.6, 0.62 * len(rows) + 1.5))
        fig.patch.set_facecolor(t["surface"])
        style(ax, t)
        for i, d in enumerate(rows):
            y = len(rows) - 1 - i
            a, b = 100 * d["accuracy_design_model"], 100 * d["accuracy_full_wave"]
            ax.plot([a, b], [y, y], color=t["link"], linewidth=2, solid_capstyle="round", zorder=2)
            ax.scatter([a], [y], s=70, color=t["before"], edgecolors=t["surface"], linewidths=1.5, zorder=3)
            ax.scatter([b], [y], s=70, color=t["after"], edgecolors=t["surface"], linewidths=1.5, zorder=4)
            close = abs(a - b) < 6
            ax.annotate("%.1f%%" % b, (b, y), xytext=(-9 if not close else -9, 0), textcoords="offset points", ha="right", va="center",
                        fontsize=10, fontweight="bold", color=t["ink"], fontfamily=FONT)
            ax.annotate("%.1f%%" % a, (a, y), xytext=(9, 0), textcoords="offset points", ha="left", va="center", fontsize=9, color=t["ink2"],
                        fontfamily=FONT)
            ax.text(0, y + 0.36, PLAIN.get(d["design"], d["design"]), fontsize=9, color=t["ink2"], ha="left", va="center", fontfamily=FONT,
                    bbox={"facecolor": t["surface"], "edgecolor": "none", "pad": 1.5}, zorder=5)
        ax.set_xlim(0, 104)
        ax.set_ylim(-0.6, len(rows) - 0.25)
        ax.set_yticks([])
        ax.set_xticks([0, 20, 40, 60, 80, 100])
        ax.set_xticklabels(["0", "20", "40", "60", "80", "100%"], fontfamily=FONT)
        ax.axvline(10, color=t["axis"], linewidth=0.8)
        ax.text(10.8, -0.5, "guessing", fontsize=8, color=t["muted"], ha="left", va="bottom", fontfamily=FONT)
        top = 1 - 0.16 / fig.get_figheight()
        fig.text(0.02, top, "Digits read correctly, of 10,000 unseen ones", fontsize=12, fontweight="bold", color=t["ink"], ha="left", va="top", fontfamily=FONT)
        handles = [plt.Line2D([], [], marker="o", linestyle="", markersize=7, color=c, label=l)
                   for c, l in ((t["before"], "what the cheap design model promised"), (t["after"], "what the full simulation measured"))]
        leg = fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.012, 1 - 0.42 / fig.get_figheight()), ncol=2, frameon=False, fontsize=9,
                         handletextpad=0.3, columnspacing=2.0)
        for txt in leg.get_texts():
            txt.set_color(t["ink2"]); txt.set_fontfamily(FONT)
        fig.subplots_adjust(left=0.03, right=0.985, top=1 - 0.95 / fig.get_figheight(), bottom=0.45 / fig.get_figheight())
        save(fig, t, "finding_%s.png" % mode)


def heading(fig, t, title, swatches):
    """Title and a one-row legend of square swatches under it, at fixed distances from the top edge."""
    h = fig.get_figheight()
    fig.text(0.02, 1 - 0.16 / h, title, fontsize=12, fontweight="bold", color=t["ink"], ha="left", va="top", fontfamily=FONT)
    handles = [plt.Line2D([], [], marker="s", linestyle="", markersize=7, color=c, label=l) for c, l in swatches]
    leg = fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.012, 1 - 0.42 / h), ncol=len(swatches), frameon=False, fontsize=9,
                     handletextpad=0.3, columnspacing=2.0)
    for txt in leg.get_texts():
        txt.set_color(t["ink2"]); txt.set_fontfamily(FONT)
    fig.subplots_adjust(left=0.03, right=0.965, top=1 - 0.95 / h, bottom=0.45 / h)


def rounded_bar(ax, x0, x1, y, h, color, round_end, t):
    """A bar segment whose data end is rounded by 4 px and whose other end is square."""
    if x1 - x0 <= 0:
        return
    fig = ax.figure
    fig.canvas.draw()
    p0, p1 = ax.transData.transform((0, 0)), ax.transData.transform((1, 1))
    sx, sy = p1[0] - p0[0], p1[1] - p0[1]
    r = 4 * fig.dpi / 100 / sx
    if round_end and x1 - x0 > 2 * r:
        ax.add_patch(FancyBboxPatch((x0, y - h / 2), x1 - x0, h, boxstyle="round,pad=0,rounding_size=%f" % r, mutation_aspect=sx / sy,
                                    linewidth=0, facecolor=color, zorder=3))
        ax.add_patch(Rectangle((x0, y - h / 2), (x1 - x0) / 2, h, linewidth=0, facecolor=color, zorder=3))
    else:
        ax.add_patch(Rectangle((x0, y - h / 2), x1 - x0, h, linewidth=0, facecolor=color, zorder=3))


def budget():
    rows = json.load(open("artifacts/scores/energy_budget.json"))
    names = {"empty box": "Empty box (no block)", "solid polymer block": "Solid polymer block, no pockets", "b_nlo1.45": "Polymer + liquid, n = 1.45",
             "b_nlo1.40": "Polymer + liquid, n = 1.40", "b_nlo1.30": "Polymer + liquid, n = 1.30", "b_nlo1.00": "Polymer + air pockets",
             "a0": "Polymer + air pockets (first design model)", "c32_air": "Polymer + air pockets (refined design model)",
             "c32_air_ft1": "Polymer + air pockets (refined design model, corrected once)", "c32_water": "Polymer + water pockets (refined design model)"}
    parts = [("reaches_detector_plane", "reaches the detector plane"), ("leaves_through_the_sides", "leaves through the sides"), ("reflected", "is reflected back")]
    for mode, t in THEMES.items():
        fig, ax = plt.subplots(figsize=(8.6, 0.5 * len(rows) + 1.5))
        fig.patch.set_facecolor(t["surface"])
        style(ax, t)
        ax.set_xlim(0, 100)
        ax.set_ylim(-0.7, len(rows) - 0.3)
        heading(fig, t, "Where the incoming light goes (one test digit, full simulation)", [(c, l) for c, (_, l) in zip(t["cat"], parts)])
        gap = 0.35                                              # about 2 px of surface between segments, in percent
        for i, r in enumerate(rows):
            y = len(rows) - 1 - i
            x = 0.0
            vals = [max(0.0, 100 * r[k]) for k, _ in parts]
            for j, v in enumerate(vals):
                last = j == len(vals) - 1
                rounded_bar(ax, x + (gap if j else 0), x + v, y, 0.42, t["cat"][j], last, t)
                if v > 9:
                    ax.text(x + v / 2, y, "%.0f%%" % v, ha="center", va="center", fontsize=8.5, color="#ffffff", fontfamily=FONT, zorder=5)
                x += v
            ax.text(0, y + 0.38, names.get(r["block"], r["block"]), fontsize=9, color=t["ink2"], ha="left", va="center", fontfamily=FONT)
        ax.set_yticks([])
        ax.set_xticks([0, 25, 50, 75, 100])
        ax.set_xticklabels(["0", "25", "50", "75", "100%"], fontfamily=FONT)
        save(fig, t, "budget_%s.png" % mode)


def scaling(job, *more):
    """Tables and charts of the scaling job(s): docs/scaling/scaling_<job>.csv and .json plus charts per theme.
    The first job is the one-node study; further jobs (the two-node job) add points to the same series."""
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

    labels = {4: "2.1e7 cells (r = 4)", 6: "6.9e7 cells (r = 6)", 8: "1.6e8 cells (r = 8)"}
    for mode, t in THEMES.items():
        # 1. strong scaling in absolute terms: throughput of the node, and throughput per process (two charts, one measure each)
        fig, axes = plt.subplots(1, 2, figsize=(9.6, 3.9))
        fig.patch.set_facecolor(t["surface"])
        for ax in axes:
            style(ax, t, grid="both")
        ax = axes[0]
        one = strong[6][0][3] if 6 in strong and strong[6][0][0] == 1 else None
        if one:
            ax.plot([1, 64], [one / 1e9, 64 * one / 1e9], color=t["context"], linewidth=1.2, zorder=1)
            ax.text(1.25, 1.25 * one / 1e9 * 1.32, "if every process ran like one alone", color=t["muted"], fontsize=8, va="bottom", ha="left", fontfamily=FONT,
                    rotation=35.5, rotation_mode="anchor")
        if alone:
            ax.axhline(sum(alone) / 1e9, color=t["context"], linewidth=1.2, zorder=1)
            ax.text(1, sum(alone) / 1e9 * 1.06, "one node's ceiling: 64 separate runs at once", color=t["muted"], fontsize=8, va="bottom", ha="left", fontfamily=FONT)
            axes[1].axhline(statistics.mean(alone) / 1e8, color=t["context"], linewidth=1.2, zorder=1)
            axes[1].text(1, statistics.mean(alone) / 1e8 + 0.25, "per core, 64 separate runs", color=t["muted"], fontsize=8, va="bottom", ha="left", fontfamily=FONT)
        for i, r in enumerate(sorted(strong)):
            xs, ys = [n for n, *_ in strong[r]], [m / 1e9 for _, _, _, m, _ in strong[r]]
            ax.plot(xs, ys, color=t["cat"][i], linewidth=2, marker="o", markersize=6, markeredgecolor=t["surface"], markeredgewidth=1.5, zorder=3, label=labels[r])
            axes[1].plot(xs, [10 * y / n for y, n in zip(ys, xs)], color=t["cat"][i], linewidth=2, marker="o", markersize=6,
                         markeredgecolor=t["surface"], markeredgewidth=1.5, zorder=3)
            ax.annotate("%.0f" % ys[-1], (xs[-1], ys[-1]), xytext=(7, -2), textcoords="offset points", fontsize=8.5, color=t["ink2"], fontfamily=FONT)
        two = any(n > 64 for r in strong for n, *_ in strong[r])
        for a in axes:
            a.set_xscale("log", base=2)
            a.set_xticks([1, 2, 4, 8, 16, 32, 64] + ([128] if two else []))
            a.set_xticklabels(["1", "2", "4", "8", "16", "32", "64"] + (["128"] if two else []), fontfamily=FONT)
            a.set_xlabel("processes (64 per node; 128 = two nodes)" if two else "processes on one 64-core node", color=t["muted"], fontsize=9, fontfamily=FONT)
            a.set_xlim(0.85, 230 if two else 110)
        ax.set_yscale("log", base=2)
        ax.set_yticks([1, 2, 4, 8, 16, 32, 64])
        ax.set_yticklabels(["1", "2", "4", "8", "16", "32", "64"], fontfamily=FONT)
        ax.set_ylim(0.9, 150)
        ax.set_title("Cell updates per second, in billions", loc="left", fontsize=10.5, color=t["ink"], fontweight="bold", fontfamily=FONT)
        axes[1].set_ylim(0, 16)
        axes[1].set_yticks([0, 4, 8, 12, 16])
        axes[1].set_yticklabels(["0", "4", "8", "12", "16"], fontfamily=FONT)
        axes[1].set_title("Per process, in hundreds of millions", loc="left", fontsize=10.5, color=t["ink"], fontweight="bold", fontfamily=FONT)
        leg = ax.legend(loc="lower right", bbox_to_anchor=(1.0, 0.0), frameon=False, fontsize=8.5, handlelength=1.6)
        for txt in leg.get_texts():
            txt.set_color(t["ink2"]); txt.set_fontfamily(FONT)
        fig.subplots_adjust(left=0.06, right=0.95, top=0.9, bottom=0.14, wspace=0.22)
        save(fig, t, "strong_%s_%s.png" % (job, mode), "docs/scaling")

        # 2. weak scaling: speed per process as the problem grows with the process count
        if weak:
            fig, ax = plt.subplots(figsize=(5.6, 3.6))
            fig.patch.set_facecolor(t["surface"])
            style(ax, t, grid="both")
            xs, ys = [n for n, _, _ in weak], [v / 1e8 for _, v, _ in weak]
            ax.plot(xs, ys, color=t["cat"][0], linewidth=2, marker="o", markersize=6, markeredgecolor=t["surface"], markeredgewidth=1.5, zorder=3)
            ax.annotate("%.0f%% of one process alone" % (100 * weak[-1][1] / weak[0][1]), (xs[-1], ys[-1]), xytext=(-6, 9), textcoords="offset points",
                        fontsize=8.5, color=t["ink2"], ha="right", fontfamily=FONT)
            if alone:
                ax.axhline(statistics.mean(alone) / 1e8, color=t["context"], linewidth=1.2, zorder=1)
                ax.text(1, statistics.mean(alone) / 1e8, "64 separate runs at once, no messages", color=t["muted"], fontsize=8, va="bottom", ha="left", fontfamily=FONT)
            ax.set_xscale("log", base=2)
            ax.set_xticks(xs)
            ax.set_xticklabels([str(n) for n in xs], fontfamily=FONT)
            ax.set_ylim(0, max(ys) * 1.15)
            ax.set_xlabel("processes (2.05e7 cells each)", color=t["muted"], fontsize=9, fontfamily=FONT)
            ax.set_title("Cell updates per second per process, in units of 1e8", loc="left", fontsize=10.5, color=t["ink"], fontweight="bold", fontfamily=FONT)
            for lab in ax.get_yticklabels():
                lab.set_fontfamily(FONT)
            fig.subplots_adjust(left=0.09, right=0.97, top=0.88, bottom=0.16)
            save(fig, t, "weak_%s_%s.png" % (job, mode), "docs/scaling")

        # 3. where a process's time goes, strong series at r = 6
        s6 = sorted({d["ranks"] for d in runs if d["series"] == "strong_r6"})
        if s6:
            fig, ax = plt.subplots(figsize=(8.6, 0.46 * len(s6) + 1.5))
            fig.patch.set_facecolor(t["surface"])
            style(ax, t)
            ax.set_xlim(0, 100)
            ax.set_ylim(-0.7, len(s6) - 0.3)
            parts = [("update", "updating cells"), ("mpi", "MPI calls (moving data and waiting for neighbours)"), ("pack", "copying to and from buffers")]
            for i, n in enumerate(s6):
                ds = [d for d in runs if d["series"] == "strong_r6" and d["ranks"] == n]
                frac = {"pack": statistics.mean(d["pack_frac"] for d in ds), "mpi": statistics.mean(d["mpi_frac"] + d["wait_frac"] for d in ds)}
                frac["update"] = 1 - frac["pack"] - frac["mpi"] - statistics.mean(d["accum_frac"] for d in ds)
                y, x = len(s6) - 1 - i, 0.0
                for j, (k, _) in enumerate(parts):
                    v = 100 * frac[k]
                    rounded_bar(ax, x + (0.35 if j else 0), x + v, y, 0.42, t["cat"][j], j == len(parts) - 1, t)
                    if v > 9:
                        ax.text(x + v / 2, y, "%.0f%%" % v, ha="center", va="center", fontsize=8.5, color="#ffffff", fontfamily=FONT, zorder=5)
                    x += v
                ax.text(-1.2, y, "%d" % n, fontsize=9, color=t["ink2"], ha="right", va="center", fontfamily=FONT)
            ax.set_yticks([])
            ax.set_xticks([0, 25, 50, 75, 100])
            ax.set_xticklabels(["0", "25", "50", "75", "100%"], fontfamily=FONT)
            heading(fig, t, "Where a process's time goes, by number of processes (6.9e7 cells)", [(c, l) for c, (_, l) in zip(t["cat"], parts)])
            fig.subplots_adjust(left=0.06)
            save(fig, t, "time_%s_%s.png" % (job, mode), "docs/scaling")
    print(json.dumps(summary, indent=1)[:3000])


if __name__ == "__main__":
    what = sys.argv[1]
    if what == "finding":
        finding()
    elif what == "budget":
        budget()
    elif what == "scaling":
        scaling(*sys.argv[2:])
