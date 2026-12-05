"""Charts for the report from the cluster results (speed test and storage sizes).

The numbers come from docs/results/speed_test.txt and docs/results/sizes.txt
(made by mapreduce/run_step2.sh on NYU Dataproc, Dec 4, 2026).

Usage:
    python eda/results_charts.py
"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CHARTS = ROOT / "docs" / "charts"
CHARTS.mkdir(parents=True, exist_ok=True)

INK, MUTED, GRID = "#1a1a1a", "#6b6b6b", "#e7e7e7"
BLUE, GREY = "#257de0", "#b5b5b5"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
    "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "axes.titlesize": 12,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.titlepad": 30,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.spines.left": False, "figure.dpi": 150, "savefig.bbox": "tight",
    "legend.frameon": False,
})

SRC = "Source: NYU Dataproc cluster, Dec 4, 2026 (pipeline/speed_test.py, hdfs dfs -du)."


def save(fig, name):
    fig.tight_layout()
    fig.text(fig.axes[0].get_position().x0, -0.02, SRC, color=MUTED, fontsize=8,
             ha="left", va="top", transform=fig.transFigure)
    fig.savefig(CHARTS / name, facecolor="white")
    plt.close(fig)
    print("chart", name)


# Chart 1: speed test. Same question each time: reviews, bad reviews, average rating.
labels = ["Raw JSON, Toys & Games\n(16M reviews)",
          "Parquet, Toys & Games\n(16M reviews)",
          "Parquet, all 5 departments\n(215M reviews)"]
secs = [118.4, 17.6, 95.5]
colors = [GREY, BLUE, BLUE]
fig, ax = plt.subplots(figsize=(7.5, 3.0))
y = np.arange(len(labels))[::-1]
ax.barh(y, secs, color=colors, height=0.6)
for yi, v in zip(y, secs):
    ax.text(v + 2, yi, f"{v:.1f} s", va="center", color=INK, fontsize=9)
ax.set_yticks(y, labels)
ax.set_title("Parquet answers for all 5 departments faster than JSON answers for one")
ax.set_xlabel("Seconds to answer the same question (lower is better)")
ax.grid(axis="y", visible=False)
ax.set_xlim(0, 140)
save(fig, "full_speed_test.png")

# Chart 2: storage size on HDFS, raw gzipped JSON vs clean Parquet.
depts = ["Home & Kitchen", "Clothing, Shoes\n& Jewelry", "Electronics",
         "Beauty & Personal\nCare", "Toys & Games"]
raw_gb = [10.5, 10.4, 7.3, 3.4, 2.4]
clean_gb = [17.4, 15.4, 12.6, 6.0, 4.1]
fig, ax = plt.subplots(figsize=(7.5, 3.4))
x = np.arange(len(depts))
w = 0.38
ax.bar(x - w / 2, raw_gb, w, color=GREY, label="Raw gzipped JSON (about 34 GB in all)")
ax.bar(x + w / 2, clean_gb, w, color=BLUE, label="Clean Parquet (about 56 GB in all)")
for xi, r, c in zip(x, raw_gb, clean_gb):
    ax.text(xi - w / 2, r + 0.3, f"{r:g}", ha="center", color=INK, fontsize=8)
    ax.text(xi + w / 2, c + 0.3, f"{c:g}", ha="center", color=INK, fontsize=8)
ax.set_xticks(x, depts, fontsize=8)
ax.set_ylabel("GB on HDFS")
ax.set_title("Clean Parquet takes more space than the raw files")
ax.grid(axis="x", visible=False)
ax.set_ylim(0, 20)
ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, fontsize=8)
save(fig, "full_storage_size.png")
