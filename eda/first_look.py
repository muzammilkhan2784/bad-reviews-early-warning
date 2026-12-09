"""First look at the data: charts for the report + a findings file.

Usage:
    python eda/first_look.py <path to reviews_sample parquet file or folder>

Writes:
    docs/charts/*.png      charts for the report
    docs/eda_findings.md   the numbers behind them, in tables

Two kinds of chart:
  - "full_" charts use the full cleaning results from the NYU cluster (215M reviews)
  - "sample_" charts use the team sample (0.3% of products, every review kept),
    so they show shares and shapes, not totals
"""
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CHARTS = ROOT / "docs" / "charts"
CHARTS.mkdir(parents=True, exist_ok=True)
SAMPLE = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "data" / "sample" / "reviews_sample")

# ---- style -----------------------------------------------------------------
INK, MUTED, GRID = "#1a1a1a", "#6b6b6b", "#e7e7e7"
# Fixed department order and colours (validated for colour-blind separation).
DEPTS = ["Electronics", "Home_and_Kitchen", "Clothing_Shoes_and_Jewelry",
         "Beauty_and_Personal_Care", "Toys_and_Games"]
NICE = {"Electronics": "Electronics", "Home_and_Kitchen": "Home & Kitchen",
        "Clothing_Shoes_and_Jewelry": "Clothing, Shoes & Jewelry",
        "Beauty_and_Personal_Care": "Beauty & Personal Care", "Toys_and_Games": "Toys & Games"}
COLOR = dict(zip(DEPTS, ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]))
ONE = "#257de0"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
    "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "axes.titlesize": 12,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.titlepad": 30,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.spines.left": False, "figure.dpi": 150, "savefig.bbox": "tight",
    "legend.frameon": False,
})


def save(fig, name, source):
    fig.tight_layout()
    # Source note sits below everything else (outside the plot area).
    fig.text(fig.axes[0].get_position().x0, -0.02, source, color=MUTED, fontsize=8,
             ha="left", va="top", transform=fig.transFigure)
    fig.savefig(CHARTS / name, facecolor="white")
    plt.close(fig)
    print("chart", name)


FULL_SRC = "Source: Amazon Reviews 2023, all reviews in 5 departments, cleaned on NYU Dataproc (215M reviews)."
SAMPLE_SRC = "Source: team sample, 0.3% of products with every review kept (590K reviews)."

# ---- full-data numbers (from pipeline/clean.py RESULT lines, Nov 30 2026) ----
full = pd.DataFrame({
    "department": DEPTS,
    "clean_reviews": [43_368_326, 66_600_981, 65_245_442, 23_632_807, 16_061_332],
    "raw_reviews": [43_886_944, 67_409_944, 66_033_346, 23_911_390, 16_260_406],
    "products": [1_609_131, 3_730_628, 7_212_948, 1_028_126, 889_856],
    "bad_share": [0.173, 0.157, 0.142, 0.172, 0.147],
    "clean_minutes": [2476 / 60, 3601 / 60, 3007 / 60, 980 / 60, 665 / 60],
})
full["reviews_per_product"] = full["clean_reviews"] / full["products"]

# Chart 1: reviews per department (full data)
d = full.sort_values("clean_reviews")
fig, ax = plt.subplots(figsize=(7.5, 3.2))
ax.barh([NICE[x] for x in d.department], d.clean_reviews / 1e6, color=ONE, height=0.6)
for y, v in enumerate(d.clean_reviews / 1e6):
    ax.text(v + 0.8, y, f"{v:.1f}M", va="center", color=INK, fontsize=9)
ax.set_title("215 million clean reviews across five departments")
ax.set_xlabel("Clean reviews (millions)")
ax.grid(axis="y", visible=False)
ax.set_xlim(0, d.clean_reviews.max() / 1e6 * 1.15)
save(fig, "full_reviews_per_department.png", FULL_SRC)

# Chart 2: share of 1-2 star reviews (full data)
d = full.sort_values("bad_share")
fig, ax = plt.subplots(figsize=(7.5, 3.2))
ax.barh([NICE[x] for x in d.department], d.bad_share * 100, color=ONE, height=0.6)
for y, v in enumerate(d.bad_share * 100):
    ax.text(v + 0.2, y, f"{v:.1f}%", va="center", color=INK, fontsize=9)
ax.set_title("Only 1 in 6 reviews is a bad one (1-2 stars)")
ax.set_xlabel("Share of reviews with 1 or 2 stars (%)")
ax.grid(axis="y", visible=False)
ax.set_xlim(0, 20)
save(fig, "full_bad_share_by_department.png", FULL_SRC)

# ---- sample ------------------------------------------------------------------
cols = ["parent_asin", "department", "rating", "is_negative", "year", "verified_purchase",
        "helpful_vote", "trust_score", "text_len", "price"]
df = pd.read_parquet(SAMPLE, columns=cols)
df = df[df.department.isin(DEPTS)]
print("sample rows", len(df))

# Chart 3: rating distribution per department (100% stacked, diverging colours)
STAR_COL = {1: "#e76624", 2: "#f8a77e", 3: "#c9c9c9", 4: "#84b9f3", 5: "#257de0"}
rd = (df.groupby(["department", "rating"]).size().unstack(fill_value=0)
        .reindex(DEPTS[::-1]))
rd = rd.div(rd.sum(axis=1), axis=0) * 100
fig, ax = plt.subplots(figsize=(8, 3.4))
left = np.zeros(len(rd))
for s in [1, 2, 3, 4, 5]:
    ax.barh([NICE[x] for x in rd.index], rd[s], left=left, color=STAR_COL[s], height=0.6,
            edgecolor="white", linewidth=1.5, label=f"{s} star" + ("s" if s > 1 else ""))
    if s in (1, 5):
        for y, (l, v) in enumerate(zip(left, rd[s])):
            ax.text(l + v / 2, y, f"{v:.0f}%", va="center", ha="center",
                    color="white" if s == 5 else INK, fontsize=8.5, fontweight="bold")
    left += rd[s].values
ax.set_xlim(0, 100)
ax.set_xlabel("Share of reviews (%)")
ax.set_title("Reviews pile up at 5 stars, with a second bump at 1 star")
ax.grid(False)
ax.legend(ncol=5, loc="lower left", bbox_to_anchor=(0, 1.0), fontsize=8.5)
save(fig, "sample_rating_distribution.png", SAMPLE_SRC)

# Chart 4: reviews per year (share of each department's reviews)
yr = df[(df.year >= 2005) & (df.year <= 2023)]
py = yr.groupby(["year", "department"]).size().unstack(fill_value=0)
py = py.div(py.sum(axis=0), axis=1) * 100
fig, ax = plt.subplots(figsize=(8, 3.6))
for dpt in DEPTS:
    ax.plot(py.index, py[dpt], color=COLOR[dpt], linewidth=2, label=NICE[dpt])
ax.set_title("Most reviews were written from 2018 on")
ax.set_ylabel("Share of the department's reviews (%)")
ax.set_xticks(range(2005, 2024, 2))
ax.legend(loc="upper left", fontsize=8.5)
ax.text(2023, ax.get_ylim()[1] * 0.02, "2023 = Jan to Sep only", ha="right", color=MUTED, fontsize=8)
save(fig, "sample_reviews_per_year.png", SAMPLE_SRC)

# Chart 5: share of bad reviews by year
by = df[(df.year >= 2012) & (df.year <= 2023)].groupby(["year", "department"]).is_negative.mean().unstack() * 100
fig, ax = plt.subplots(figsize=(8, 3.6))
for dpt in DEPTS:
    ax.plot(by.index, by[dpt], color=COLOR[dpt], linewidth=2, label=NICE[dpt])
ax.set_title("The share of bad reviews has risen since 2015")
ax.set_ylabel("Reviews with 1-2 stars (%)")
ax.set_xticks(range(2012, 2024, 1))
ax.tick_params(axis="x", labelsize=8)
ax.set_ylim(0, max(25, float(np.nanmax(by.values)) * 1.1))
ax.legend(loc="lower left", ncol=2, fontsize=8.5)
save(fig, "sample_bad_share_by_year.png", SAMPLE_SRC)

# Chart 6: reviews per product (whole products are in the sample, so this is fair)
per = df.groupby(["department", "parent_asin"]).size().rename("n").reset_index()
bins = [0, 1, 5, 20, 100, np.inf]
labels = ["1 review", "2-5", "6-20", "21-100", "100+"]
per["bucket"] = pd.cut(per.n, bins=bins, labels=labels)
pb = per.groupby(["department", "bucket"], observed=False).size().unstack(fill_value=0).reindex(DEPTS[::-1])
pb = pb.div(pb.sum(axis=1), axis=0) * 100
SEQ = ["#cce3fd", "#9dc8f7", "#6aabf1", "#2370cd", "#0f4a96"]
fig, ax = plt.subplots(figsize=(8, 3.4))
left = np.zeros(len(pb))
for lab, colr in zip(labels, SEQ):
    ax.barh([NICE[x] for x in pb.index], pb[lab], left=left, color=colr, height=0.6,
            edgecolor="white", linewidth=1.5, label=lab)
    if lab in ("1 review", "100+"):
        for y, (l, v) in enumerate(zip(left, pb[lab])):
            if v >= 4:
                ax.text(l + v / 2, y, f"{v:.0f}%", va="center", ha="center",
                        color="white" if lab == "100+" else INK, fontsize=8.5, fontweight="bold")
    left += pb[lab].values
ax.set_xlim(0, 100)
ax.set_xlabel("Share of products (%)")
ax.set_title("Most products have very few reviews", pad=42)
ax.grid(False)
ax.legend(ncol=5, loc="lower left", bbox_to_anchor=(0, 1.0), fontsize=8.5,
          title="Reviews per product:", title_fontsize=8.5, alignment="left")
save(fig, "sample_reviews_per_product.png", SAMPLE_SRC)

# Chart 7: trust score distribution
fig, ax = plt.subplots(figsize=(7.5, 3.2))
ax.hist(df.trust_score, bins=np.linspace(0, 1, 21), color=ONE, edgecolor="white", linewidth=1.5)
ax.set_title("Unverified purchases are the low-trust tail (below 0.5)")
ax.set_xlabel("Trust score (0 = least trustworthy, 1 = most)")
ax.set_ylabel("Reviews")
ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / 1000:.0f}K"))
save(fig, "sample_trust_score.png",
     "Trust score = 50% verified purchase + 30% helpful votes + 20% review length.\n" + SAMPLE_SRC)

# ---- findings file -------------------------------------------------------------
g = df.groupby("department")
stats = pd.DataFrame({
    "reviews": g.size(),
    "products": g.parent_asin.nunique(),
    "verified_%": g.verified_purchase.mean() * 100,
    "has_helpful_vote_%": g.helpful_vote.apply(lambda s: (s > 0).mean() * 100),
    "median_text_chars": g.text_len.median(),
    "price_known_%": g.price.apply(lambda s: s.notna().mean() * 100),
    "median_price_$": g.price.median(),
    "mean_trust": g.trust_score.mean(),
}).reindex(DEPTS)
per_stats = per.groupby("department").n.agg(
    median_reviews_per_product="median",
    share_1_review=lambda s: (s == 1).mean() * 100,
    share_5_or_fewer=lambda s: (s <= 5).mean() * 100,
    share_100_plus=lambda s: (s >= 100).mean() * 100).reindex(DEPTS)
neg_15 = df[df.year == 2015].is_negative.mean() * 100
neg_22 = df[df.year == 2022].is_negative.mean() * 100


def md_table(frame, fmt):
    head = "| Department | " + " | ".join(frame.columns) + " |"
    sep = "|---" * (len(frame.columns) + 1) + "|"
    rows = [f"| {NICE[i]} | " + " | ".join(fmt(c, v) for c, v in r.items()) + " |"
            for i, r in frame.iterrows()]
    return "\n".join([head, sep] + rows)


def f(c, v):
    if c in ("reviews", "products") or c.startswith("median_text"):
        return f"{v:,.0f}"
    if c == "mean_trust":
        return f"{v:.2f}"
    if c.endswith("$"):
        return f"${v:,.2f}"
    return f"{v:.1f}"


full_tbl = full.set_index("department")[["raw_reviews", "clean_reviews", "products",
                                         "reviews_per_product", "bad_share", "clean_minutes"]].copy()
full_tbl["bad_share"] *= 100
full_tbl.columns = ["raw reviews", "clean reviews", "products", "reviews per product",
                    "1-2 star %", "clean time (min)"]


def ff(c, v):
    if c in ("raw reviews", "clean reviews", "products"):
        return f"{v:,.0f}"
    return f"{v:.1f}"


per_named = per_stats.rename(columns={
    "median_reviews_per_product": "median reviews per product",
    "share_1_review": "% with 1 review", "share_5_or_fewer": "% with 5 or fewer",
    "share_100_plus": "% with 100+"})

text = f"""# First look at the data (EDA findings)

Charts are in `docs/charts/`. Made by `eda/first_look.py`.

## Key findings

1. **The data is big and skewed.** 215 million clean reviews across 14.5 million products.
   Home & Kitchen and Clothing alone hold 61% of all reviews.
2. **Bad reviews are the minority.** Only 14 to 17% of reviews have 1 or 2 stars, and most
   reviews are 5 stars. Real product-quality complaints are a smaller slice still, so this
   is a rare-event problem, which is why we flag products early (the watch list).
3. **Most products have very few reviews.** In the sample, {per_stats.share_5_or_fewer.mean():.0f}% of
   products (average across departments) have 5 reviews or fewer, while a small group of
   products with 100+ reviews holds most of the reviews. An alert needs a minimum review
   count, or a single angry review would trigger it.
4. **Bad reviews are becoming more common.** The share of 1-2 star reviews went from
   {neg_15:.1f}% in 2015 to {neg_22:.1f}% in 2022 across the five departments.
5. **Most reviews are recent and verified.** Most reviews were written from 2018 on, and
   {stats['verified_%'].mean():.0f}% are verified purchases (average across departments),
   so the trust score mostly separates reviews by helpful votes and length.

## Full data (NYU cluster, all reviews)

{md_table(full_tbl, ff)}

## Sample: review details

{md_table(stats, f)}

## Sample: reviews per product

{md_table(per_named, lambda c, v: f"{v:.1f}")}

## Sample: share of 1-2 star reviews by year (%)

| Year | """ + " | ".join(NICE[d] for d in DEPTS) + """ |
|---""" + "|---" * len(DEPTS) + "|\n" + "\n".join(
    f"| {y} | " + " | ".join(f"{by.loc[y, d]:.1f}" for d in DEPTS) + " |" for y in by.index) + "\n"

(ROOT / "docs" / "eda_findings.md").write_text(text, encoding="utf-8")
print("wrote docs/eda_findings.md")
print(per_stats.round(1).to_string())
print(stats.round(1).to_string())
print("neg 2015", round(neg_15, 1), "neg 2022", round(neg_22, 1))
