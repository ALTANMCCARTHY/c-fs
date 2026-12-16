#!/usr/bin/env python3
"""Build the six compact figures for the C-fs formal paper.

All values are transcribed from the frozen v0.66 manuscript and its cited raw
result directories. No experiment is rerun and no values are interpolated.
"""
from pathlib import Path
import csv
import json
import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle
import numpy as np

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "figures"
OUT.mkdir(exist_ok=True)

mpl.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 7.4,
    "axes.titlesize": 8.0,
    "axes.labelsize": 7.4,
    "xtick.labelsize": 6.8,
    "ytick.labelsize": 6.8,
    "legend.fontsize": 6.5,
    "axes.linewidth": 0.6,
    "lines.linewidth": 1.4,
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "none",
    "figure.facecolor": "white",
    "axes.facecolor": "white",
    "savefig.facecolor": "white",
})
BLUE = "#0072B2"
GREEN = "#009E73"
ORANGE = "#E69F00"
RED = "#D55E00"
PURPLE = "#CC79A7"
GRAY = "#666666"
LIGHT = "#E9ECEF"
DARK = "#1F2933"


def clean(ax, grid=False):
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    if grid:
        ax.grid(axis="y", color="#D9DEE3", lw=0.45, zorder=0)
    ax.set_axisbelow(True)


def save(fig, name):
    fig.savefig(OUT / f"{name}.pdf", bbox_inches="tight", pad_inches=0.035)
    fig.savefig(OUT / f"{name}.png", dpi=320, bbox_inches="tight", pad_inches=0.035)
    plt.close(fig)


def box(ax, xy, w, h, text, fc="white", ec=DARK, fontsize=7.0, lw=0.8):
    x, y = xy
    p = FancyBboxPatch((x, y), w, h,
                       boxstyle="round,pad=0.012,rounding_size=0.02",
                       facecolor=fc, edgecolor=ec, linewidth=lw)
    ax.add_patch(p)
    ax.text(x+w/2, y+h/2, text, ha="center", va="center", fontsize=fontsize,
            color=DARK, linespacing=1.25)
    return p


def arrow(ax, start, end, color=GRAY, style="-", connectionstyle="arc3"):
    a = FancyArrowPatch(start, end, arrowstyle="-|>", mutation_scale=8,
                        linewidth=0.8, linestyle=style, color=color,
                        connectionstyle=connectionstyle)
    ax.add_patch(a)
    return a


# Figure 1: taxonomy
fig, ax = plt.subplots(figsize=(7.15, 1.65))
ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
ax.annotate("", xy=(0.97, 0.95), xytext=(0.05, 0.95),
            arrowprops=dict(arrowstyle="->", color=GRAY, lw=0.8))
ax.text(0.51, 1.01, "Increasing agent-side obligation", ha="center", va="bottom", color=GRAY)
xs = [0.03, 0.355, 0.68]
colors = [GREEN, BLUE, ORANGE]
heads = ["L0  Environment enforcement", "L1  Structured observation", "L2  Protocol adoption"]
bodies = [
    "C-fs applies the write predicate\nNo lease call or finish hook\nOrdinary errno remains visible",
    "The same C-fs decision is exposed\nExposure, reads, and uptake\nremain separate events",
    "The agent declares and releases leases\nIt handles protocol refusals\nand participates in finish semantics",
]
for x, c, h, b in zip(xs, colors, heads, bodies):
    box(ax, (x, 0.10), 0.29, 0.70, "", fc="white", ec=c, lw=1.25)
    ax.add_patch(Rectangle((x, 0.66), 0.29, 0.14, facecolor=c, edgecolor="none"))
    ax.text(x+0.145, 0.73, h, ha="center", va="center", color="white", weight="bold", fontsize=7.0)
    ax.text(x+0.145, 0.39, b, ha="center", va="center", color=DARK, fontsize=6.7, linespacing=1.45)
save(fig, "fig1_taxonomy")


# Figure 2: system design
fig, ax = plt.subplots(figsize=(7.15, 2.15))
ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
steps = [
    ("1  Intercept", "LD_PRELOAD\nlibc write paths"),
    ("2  Isolate", "COW shadow\nimmutable base"),
    ("3  Classify", "incremental AST\ncontract symbols"),
    ("4  Decide", "indexed leases\nEACCES on conflict"),
    ("5  Commit", "OCC + target lock\nEAGAIN if stale"),
    ("6  Accept", "compile + tests\ncontract gate"),
]
xs = np.linspace(0.015, 0.835, len(steps))
for i, (x, (h, b)) in enumerate(zip(xs, steps)):
    c = GREEN if i in (0, 5) else BLUE if i in (1, 4) else ORANGE
    box(ax, (x, 0.49), 0.15, 0.30, "", ec=c, lw=1.05)
    ax.text(x+0.075, 0.70, h, ha="center", va="center", weight="bold", color=c, fontsize=6.8)
    ax.text(x+0.075, 0.575, b, ha="center", va="center", fontsize=6.2, linespacing=1.35)
    if i < len(steps)-1:
        arrow(ax, (x+0.15, 0.64), (xs[i+1], 0.64))
box(ax, (0.19, 0.08), 0.62, 0.20,
    "Cross-process lifetime: shared fork/exec references  |  last close finalizes\n"
    "Lease safety: FNV-1a-64 buckets + token fencing + TTL  |  reaper discards interrupted candidates",
    fc="#F6F8FA", ec=GRAY, fontsize=6.4)
arrow(ax, (0.50, 0.49), (0.50, 0.28), color=GRAY)
box(ax, (0.70, 0.83), 0.285, 0.12,
    "Optional L1: whitelisted JSON sidecar", fc="#F4F8FB", ec=BLUE, fontsize=6.3)
arrow(ax, (0.665, 0.79), (0.76, 0.83), color=BLUE, style="--")
ax.text(0.02, 0.92, "Synchronous L0 safety", color=GREEN, weight="bold", fontsize=7.2)
save(fig, "fig2_architecture")


# Figure 3: coverage and boundaries
fig = plt.figure(figsize=(7.15, 2.35))
gs = fig.add_gridspec(1, 2, width_ratios=[0.78, 1.72], wspace=0.20)
ax = fig.add_subplot(gs[0, 0])
vals = [15, 5, 2]
labels = ["Synchronous refusal", "Close-only containment", "Documented bypass"]
cols = [GREEN, ORANGE, RED]
left = 0
for v, lab, c in zip(vals, labels, cols):
    ax.barh([0], [v], left=left, color=c, height=0.42, label=lab)
    if v > 2:
        ax.text(left+v/2, 0, str(v), color="white", weight="bold", ha="center", va="center", fontsize=8)
    else:
        ax.text(left+v+0.35, 0, str(v), color=RED, weight="bold", ha="left", va="center", fontsize=8)
    left += v
ax.set_xlim(0, 22); ax.set_yticks([]); ax.set_xlabel("Contract-conflict write idioms")
ax.set_title("(a) 20/22 contained and recorded", loc="left", weight="bold")
ax.legend(loc="lower center", bbox_to_anchor=(0.5, -0.67), frameon=False, ncol=1)
clean(ax)

ax = fig.add_subplot(gs[0, 1])
rows = ["open/openat/rename", "pwrite family", "writev family", "symbolic-link alias",
        "hard-link alias", "raw syscall/static link", "direct SYS_clone"]
states = [0, 1, 1, 0, 2, 2, 2]
labels_state = ["covered", "close-only", "bypass"]
cols_state = [GREEN, ORANGE, RED]
y = np.arange(len(rows))[::-1]
for yi, s, row in zip(y, states, rows):
    ax.add_patch(Rectangle((0, yi-0.32), 1, 0.64, facecolor=cols_state[s], edgecolor="white"))
    ax.text(0.025, yi, row, ha="left", va="center", color="white", fontsize=6.5)
    ax.text(0.975, yi, labels_state[s], ha="right", va="center", color="white", weight="bold", fontsize=6.5)
ax.set_yticks([]); ax.set_xticks([]); ax.set_xlim(0, 1); ax.set_ylim(-0.6, len(rows)-0.4)
ax.set_title("(b) Mechanism coverage by operation family", loc="left", weight="bold")
for sp in ax.spines.values(): sp.set_visible(False)
save(fig, "fig3_coverage")


# Figure 4: concurrency, lifetime, and scale
fig, axes = plt.subplots(1, 3, figsize=(7.15, 2.2), gridspec_kw={"width_ratios": [1.15, 1.0, 1.0], "wspace": 0.38})
ax = axes[0]
labels = ["fork\nconflict", "fork\ncommit", "no lost\nupdate", "crash\ncleanup"]
vals = [30, 30, 30, 30]
bars = ax.bar(np.arange(4), vals, color=[GREEN, GREEN, BLUE, GREEN], width=0.65, zorder=3)
for b in bars: ax.text(b.get_x()+b.get_width()/2, 30.7, "30/30", ha="center", fontsize=6.3)
ax.set_ylim(0, 35); ax.set_xticks(np.arange(4), labels, rotation=0); ax.set_ylabel("Successful seeded schedules")
ax.set_title("(a) Lifetime and recovery", loc="left", weight="bold"); clean(ax, True)

ax = axes[1]
x = np.arange(3)
vals = [25.29, 201.79, 858.38]
bars = ax.bar(x, vals, color=BLUE, width=0.58, zorder=3)
for b, v in zip(bars, vals): ax.text(b.get_x()+b.get_width()/2, v+25, f"{v:.2f}", ha="center", fontsize=6.2)
ax.set_xticks(x, ["1k", "5k", "20k"]); ax.set_xlabel("Live lease records"); ax.set_ylabel("Saved time (µs/write)")
ax.set_ylim(0, 1000); ax.set_title("(b) Indexed vs. linear lookup", loc="left", weight="bold"); clean(ax, True)

ax = axes[2]
n = np.array([2, 3, 4, 5, 6, 7, 8])
stale = (n-1)/(n+1)*100
ax.plot(n, stale, color=RED, marker="o", ms=3.5, zorder=3)
ax.plot(n, n, color=BLUE, marker="s", ms=3.2, zorder=3)
ax.text(8.08, stale[-1]-2, "stale %", color=RED, fontsize=6.1, va="center")
ax.text(8.08, n[-1]+5, "attempts", color=BLUE, fontsize=6.1, va="center")
ax.set_xlim(1.8, 8.65); ax.set_ylim(0, 76)
ax.set_xticks(n); ax.set_xlabel("Writers N"); ax.set_ylabel("Percent / attempts")
ax.set_title("(c) Bounded deterministic retry", loc="left", weight="bold")
clean(ax, True)
save(fig, "fig4_concurrency_scale")


# Figure 5: latency chain. Panels are separate rounds by design.
fig, axes = plt.subplots(1, 4, figsize=(7.15, 2.45), gridspec_kw={"wspace": 0.42})
funcs = np.array([2, 16, 64, 256])
x = np.arange(4)
ax = axes[0]
y = [168.12, 168.72, 174.43, 191.15]
ax.plot(x, y, color=RED, marker="o", ms=3.5)
for xi, yi in zip(x, y): ax.text(xi, yi+4, f"{yi:.1f}", ha="center", fontsize=5.8)
ax.set_ylim(150, 205); ax.set_xticks(x, funcs); ax.set_xlabel("Functions")
ax.set_ylabel("Added latency (ms)"); ax.set_title("(a) Fresh COW baseline", loc="left", weight="bold"); clean(ax, True)

ax = axes[1]
savings = [130.44, 132.70, 131.76, 134.16]
resid = [46.79, 47.05, 51.20, 63.83]
ax.plot(x, savings, color=GREEN, marker="o", ms=3.4, label="fresh − persistent")
ax.plot(x, resid, color=RED, marker="s", ms=3.2, label="persistent − no gate")
ax.set_xticks(x, funcs); ax.set_xlabel("Functions"); ax.set_ylabel("Paired median (ms)")
ax.set_title("(b) Persistent verdict", loc="left", weight="bold"); ax.legend(frameon=False, loc="center left", fontsize=5.7); clean(ax, True)

ax = axes[2]
file_ref = [59.44, 60.84, 64.01, 78.79]
memfd = [48.60, 49.63, 53.39, 67.49]
ax.plot(x, file_ref, color=GRAY, marker="o", ms=3.3, label="file reference")
ax.plot(x, memfd, color=BLUE, marker="s", ms=3.3, label="memfd reference")
ax.fill_between(x, memfd, file_ref, color=BLUE, alpha=0.10)
ax.text(0.04, 0.95, "10.93–11.46 ms saved", transform=ax.transAxes, va="top", fontsize=6.2, color=BLUE)
ax.set_xticks(x, funcs); ax.set_xlabel("Functions"); ax.set_ylabel("Raw median (ms)")
ax.set_title("(c) Anonymous reference", loc="left", weight="bold"); ax.legend(frameon=False, fontsize=5.7, loc="upper left", bbox_to_anchor=(0, 0.82)); clean(ax, True)

ax = axes[3]
old = [8.285, 8.408, 8.508, 8.829]
new = [0.037, 0.040, 0.045, 0.055]
ax.plot(x, old, color=RED, marker="o", ms=3.3, label="open/write/close")
ax.plot(x, new, color=GREEN, marker="s", ms=3.3, label="preopened O_APPEND")
ax.text(0.04, 0.80, "Audit: 8.250–8.777 ms saved\nE2E: 7.856–9.815 ms saved",
        transform=ax.transAxes, va="top", fontsize=5.8)
ax.set_xticks(x, funcs); ax.set_xlabel("Functions"); ax.set_ylabel("Direct audit I/O (ms)")
ax.set_title("(d) WGA1 audit descriptor", loc="left", weight="bold"); ax.legend(frameon=False, fontsize=5.6, loc="center left"); clean(ax, True)
save(fig, "fig5_latency")


# Figure 6: four arms and local concurrency validation
fig = plt.figure(figsize=(7.15, 2.5))
gs = fig.add_gridspec(1, 2, width_ratios=[1.25, 1.0], wspace=0.24)
ax = fig.add_subplot(gs[0, 0]); ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.axis("off")
ax.text(0.0, 0.98, "(a) Treatment assignment", weight="bold", va="top")
cols = ["Arm", "Protocol", "C-fs gate", "Observation"]
colx = [0.04, 0.22, 0.50, 0.76]
for x0, c in zip(colx, cols): ax.text(x0, 0.85, c, weight="bold", fontsize=6.8)
arm_rows = [
    ("A", "none", "none", "ordinary errors", GRAY),
    ("B", "Seamlock-style", "none", "protocol native", RED),
    ("C", "none", "enabled", "ordinary errors", GREEN),
    ("D", "none", "same as C", "structured records", BLUE),
]
for i, (a, p, g, o, c) in enumerate(arm_rows):
    yy = 0.68 - i*0.18
    ax.add_patch(FancyBboxPatch((0.0, yy-0.065), 0.10, 0.13, boxstyle="round,pad=0.005", fc=c, ec="none"))
    ax.text(0.05, yy, a, color="white", weight="bold", ha="center", va="center")
    ax.text(colx[1], yy, p, va="center", fontsize=6.5)
    ax.text(colx[2], yy, g, va="center", fontsize=6.5)
    ax.text(colx[3], yy, o, va="center", fontsize=6.2)
ax.text(0.0, 0.01, "Common tasks, budgets, concurrent roles, and arm-blind acceptance", fontsize=6.2, color=GRAY)

ax = fig.add_subplot(gs[0, 1])
for i, (a, c) in enumerate([("A", GRAY), ("B", RED), ("C", GREEN), ("D", BLUE)]):
    yy = 3-i
    ax.barh(yy, 2, left=249, height=0.48, color=c, alpha=0.85)
    ax.text(260, yy, "~249–251 ms", va="center", fontsize=6.4)
ax.set_yticks([3, 2, 1, 0], ["A", "B", "C", "D"])
ax.set_xlim(245, 275); ax.set_xlabel("Measured process overlap (ms)")
ax.set_title("(b) Local runner validation", loc="left", weight="bold")
ax.text(0.02, -0.34, "8 adapter cells; 14 checks\nC/D: 24/24 matched mechanism comparisons",
        transform=ax.transAxes, fontsize=6.2, va="top")
clean(ax, False)
save(fig, "fig6_four_arm")


# Machine-readable plotted data and provenance
rows = []
def emit(figure, panel, xname, xvalue, series, value, unit, source):
    rows.append({"figure": figure, "panel": panel, "x": xname, "x_value": xvalue,
                 "series": series, "value": value, "unit": unit, "source": source})
for x0, v in zip(funcs, [168.12, 168.72, 174.43, 191.15]): emit("fig5", "a", "functions", x0, "admit-no_gate", v, "ms", "results/ast_cost/summary.json")
for x0, v, r in zip(funcs, savings, resid):
    emit("fig5", "b", "functions", x0, "fresh-persistent", v, "ms", "results/persistent_symbol/benchmark/")
    emit("fig5", "b", "functions", x0, "persistent-no_gate", r, "ms", "results/persistent_symbol/benchmark/")
for x0, f, m in zip(funcs, file_ref, memfd):
    emit("fig5", "c", "functions", x0, "file_ref", f, "ms", "results/refmap_registration/formal/")
    emit("fig5", "c", "functions", x0, "memfd_ref", m, "ms", "results/refmap_registration/formal/")
for x0, o, n0 in zip(funcs, old, new):
    emit("fig5", "d", "functions", x0, "open_write_close", o, "ms", "results/verdict_audit_append/benchmark/")
    emit("fig5", "d", "functions", x0, "wga1", n0, "ms", "results/verdict_audit_append/benchmark/")
for n0, v in zip([1000, 5000, 20000], [25.29, 201.79, 858.38]): emit("fig4", "b", "leases", n0, "indexed-linear", v, "us", "results/indexed_leases/indexed_leases.json")
with (OUT / "figure_data.csv").open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
provenance = {
    "paper": "C-fs formal paper",
    "source_manuscript": "../main.tex (v0.66)",
    "experiment_rerun": False,
    "transformations": [
        "selected frozen summary values; no interpolation",
        "latency panels kept as separate measurement rounds",
        "Fig. 4(c) plots schedule-derived stale fraction (N-1)/(N+1) and pinned-writer attempt bound N",
        "Fig. 6(b) displays the reported approximate 249-251 ms range for every normal arm, not fabricated per-arm point estimates"
    ],
    "raw_result_roots": [
        "../../experiments/results/write_paths_symbol_api/coverage.json",
        "../../experiments/results/lease_nonopen_overlap_ttl_alias/",
        "../../experiments/results/adversarial/stress/stress.json",
        "../../experiments/results/retry_matrix/summary.json",
        "../../experiments/results/indexed_leases/indexed_leases.json",
        "../../experiments/results/ast_cost/summary.json",
        "../../experiments/results/persistent_symbol/benchmark/",
        "../../experiments/results/refmap_registration/formal/",
        "../../experiments/results/verdict_audit_append/benchmark/",
        "../../experiments/results/confirmatory_runner/",
        "../../experiments/results/agent_channel_live/",
        "../../experiments/results/agent_channel_cd_adversarial/"
    ],
    "palette": {"blue": BLUE, "green": GREEN, "orange": ORANGE, "red": RED, "gray": GRAY},
    "software": {"python": __import__("sys").version.split()[0], "matplotlib": mpl.__version__},
}
(OUT / "figure_provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
print(f"wrote 6 figures and provenance to {OUT}")
