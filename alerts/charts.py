"""Backtest charts for the report. Run after backtest.py:

    .venv/bin/python alerts/charts.py

Reads   alerts/results/backtest_*.csv, data/backtest/*.parquet, data/product_daily_detail_ds,
        reviews_sample + data/reviews_labeled (complaint mix)
        data/control_treatment (run control_treatment.py first)
Writes  docs/charts/backtest_*.png and control_treatment.png  (same style as eda/first_look.py)

Colours: our alert = blue, star-only rule = orange, random day = grey (the base rate).
Departments keep the colours used in eda/ (Clothing green). The orange is below 3:1
contrast on white, so every series is also labelled in text.
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from backtest import BT, wilson  # noqa: E402

CHARTS = os.path.join(ROOT, "docs", "charts")
RESULTS = os.path.join(HERE, "results")
DATA = os.path.join(ROOT, "data")
os.makedirs(CHARTS, exist_ok=True)

# ---- style (from eda/first_look.py) --------------------------------------------
INK, MUTED, GRID = "#1a1a1a", "#6b6b6b", "#e7e7e7"
OURS, STAR, RANDOM = "#257de0", "#f47230", "#9a9a9a"
RULE_COLOR = {"problem-share alert": OURS, "star-only rule": STAR, "random eligible day": RANDOM}
RULE_LABEL = {"problem-share alert": "Our alert", "star-only rule": "Star-only rule",
              "random eligible day": "Random day (base rate)"}
RULES = list(RULE_COLOR)
DEPTS = ["Electronics", "Home_and_Kitchen", "Clothing_Shoes_and_Jewelry",
         "Beauty_and_Personal_Care", "Toys_and_Games"]
NICE = {"Electronics": "Electronics", "Home_and_Kitchen": "Home & Kitchen",
        "Clothing_Shoes_and_Jewelry": "Clothing, Shoes & Jewelry",
        "Beauty_and_Personal_Care": "Beauty & Personal Care", "Toys_and_Games": "Toys & Games"}
CLOTHING = "#00b894"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
    "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "axes.titlesize": 12,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.titlepad": 30,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.8, "axes.spines.top": False, "axes.spines.right": False,
    "axes.spines.left": False, "figure.dpi": 150, "savefig.bbox": "tight",
    "legend.frameon": False,
})

END = pd.Timestamp("2023-09-12")
FOLLOW_END = END - pd.Timedelta(days=BT.horizon_days)
SOURCE = ("Source: team sample (0.3% of products, every review), Amazon Reviews 2023. "
          "Problem = defect or safety review (Tanisha's word lists). "
          "Fall = average rating 0.3 stars below its level on the flag day, within a year.")


def save(fig, name, source=SOURCE):
    fig.tight_layout()
    fig.text(fig.axes[0].get_position().x0, -0.02, source, color=MUTED, fontsize=7.5,
             ha="left", va="top", transform=fig.transFigure, wrap=True)
    fig.savefig(os.path.join(CHARTS, name), facecolor="white")
    plt.close(fig)
    print("chart", name)


def subtitle(ax, text):
    ax.text(0, 1.02, text, transform=ax.transAxes, color=MUTED, fontsize=9, va="bottom")


def flags(tag="defect_safety_30d", first_draw_only=True):
    f = pd.read_parquet(os.path.join(DATA, "backtest", f"flags_{tag}.parquet"))
    if first_draw_only:
        f = f[f["draw"] == 0]
    return f


# ---- 1. hit rate by window -----------------------------------------------------
def chart_hit_rate():
    s = pd.read_csv(os.path.join(RESULTS, "backtest_summary.csv"))
    s = s[s.problem == "defect+safety"]
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.4), sharex=True, sharey=True)
    for ax, w in zip(axes, (14, 30, 60)):
        sub = s[s.window_days == w].set_index("rule").loc[RULES]
        for i, (rule, r) in enumerate(sub.iterrows()):
            y = len(RULES) - 1 - i
            lo, hi = (float(x) for x in r["hit_rate_95ci"].split("-"))
            ax.plot([lo, hi], [y, y], color=RULE_COLOR[rule], lw=2, solid_capstyle="round")
            ax.scatter(r["hit_rate_%"], y, s=60, color=RULE_COLOR[rule], zorder=3,
                       edgecolor="white", linewidth=2)
            ax.text(hi + 0.8, y, f"{r['hit_rate_%']:.0f}%", va="center", fontsize=9, color=INK)
        ax.set_title(f"{w}-day window", fontsize=10, pad=8, loc="left",
                     fontweight="bold" if w == 30 else "normal")
        ax.set_yticks(range(len(RULES)))
        ax.set_yticklabels([RULE_LABEL[r] for r in reversed(RULES)])
        ax.set_xlim(0, 30)
        ax.grid(axis="y", visible=False)
        ax.tick_params(axis="y", length=0)
    fig.supxlabel("flags followed by a rating fall within a year (%)", color=MUTED, fontsize=10, y=0.02)
    lift = s[(s.window_days == 30) & (s.rule == RULES[0])].lift_vs_random.iloc[0]
    fig.suptitle(f"Our 30-day alert is followed by a rating fall {lift:.1f}x as often as a random day",
                 x=0.01, ha="left", fontweight="bold", fontsize=12, y=1.08)
    fig.text(0.01, 0.99, "Dot = hit rate, line = 95% range. Against the star-only rule the ranges still overlap "
             "on the sample.", color=MUTED, fontsize=9)
    save(fig, "backtest_hit_rate.png")


# ---- 2. rating when flagged ----------------------------------------------------
def chart_rating_at_flag():
    f = flags()
    fig, ax = plt.subplots(figsize=(8, 3.2))
    rng = np.random.default_rng(1)
    for i, rule in enumerate(RULES):
        v = f[f.rule == rule].rating_at_flag.dropna()
        y = len(RULES) - 1 - i
        ax.scatter(v, y + rng.uniform(-0.18, 0.18, len(v)), s=6, color=RULE_COLOR[rule], alpha=0.35, lw=0)
        q1, med, q3 = v.quantile([0.25, 0.5, 0.75])
        ax.plot([q1, q3], [y, y], color=INK, lw=2, solid_capstyle="round", zorder=3)
        ax.scatter(med, y, s=70, color=RULE_COLOR[rule], edgecolor="white", linewidth=2, zorder=4)
        ax.text(med, y - 0.36, f"median {med:.2f}", ha="center", va="center", fontsize=9, color=INK)
    ax.set_ylim(-0.65, len(RULES) - 0.6)
    ax.set_yticks(range(len(RULES)))
    ax.set_yticklabels([RULE_LABEL[r] for r in reversed(RULES)])
    ax.set_xlim(1, 5.05)
    ax.set_xlabel("average star rating a shopper sees on the day the product is flagged")
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    ax.set_title("Our alert fires while the product still shows about 4 stars")
    subtitle(ax, "One dot per flagged product (30-day window). Black line = middle half, big dot = median.")
    save(fig, "backtest_rating_at_flag.png")


# ---- 3. lead time --------------------------------------------------------------
def chart_lead_time():
    f = flags()
    f = f[f.fall_date.notna()]
    fig, ax = plt.subplots(figsize=(8, 3.6))
    for rule in RULES[:2]:
        v = np.sort(f[f.rule == rule].lead_days.values)
        share = 1 - np.arange(len(v)) / len(v)            # share of falls warned at least x days ahead
        med = float(np.median(v))
        ax.step(v, 100 * share, where="post", color=RULE_COLOR[rule], lw=2,
                label=f"{RULE_LABEL[rule]}: median {med:.0f} days (n={len(v)})")
        ax.scatter([med], [50], s=50, color=RULE_COLOR[rule], edgecolor="white", linewidth=2, zorder=3)
    ax.legend(loc="upper right", fontsize=9)
    ax.set_xlim(0, 365)
    ax.set_ylim(0, 102)
    ax.set_xticks([0, 30, 90, 180, 270, 365])
    ax.set_xlabel("days between the flag and the rating fall")
    ax.set_ylabel("falls warned at least this early (%)")
    ax.set_title("When our alert is right, it warns about 3 months before the rating falls")
    subtitle(ax, "Flags (30-day window) that were followed by a rating fall within a year. Dot = median.")
    save(fig, "backtest_lead_time.png")


# ---- 4. by department ----------------------------------------------------------
def chart_by_department():
    d = pd.read_csv(os.path.join(RESULTS, "backtest_by_department.csv"))
    d = d[(d.problem == "defect+safety") & (d.window_days == 30)]
    order = (d[d.rule == RULES[0]].set_index("department")["lift_vs_random"]
             .reindex(DEPTS).sort_values().index.tolist())
    fig, ax = plt.subplots(figsize=(8, 3.6))
    for y, dep in enumerate(order):
        ours = d[(d.department == dep) & (d.rule == RULES[0])].iloc[0]
        base = d[(d.department == dep) & (d.rule == RULES[2])].iloc[0]
        lo, hi = (float(x) for x in ours["hit_rate_95ci"].split("-"))
        ax.plot([lo, hi], [y, y], color=OURS, lw=2, alpha=0.35, solid_capstyle="round")
        ax.scatter(ours["hit_rate_%"], y, s=60, color=OURS, edgecolor="white", linewidth=2, zorder=4)
        ax.scatter(base["hit_rate_%"], y, s=150, facecolor="none", edgecolor=RANDOM, linewidth=2, zorder=5)
        ax.text(max(hi, base["hit_rate_%"]) + 1, y, f"{ours['lift_vs_random']:.1f}x  (n={ours['with_full_year_after']})",
                va="center", fontsize=9, color=INK)
    ax.set_yticks(range(len(order)))
    ax.set_yticklabels([NICE[x] for x in order])
    ax.set_xlim(0, 60)
    ax.set_xlabel("flags followed by a rating fall within a year (%)")
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    ax.scatter([], [], s=60, color=OURS, label="Our alert (line = 95% range)")
    ax.scatter([], [], s=150, facecolor="none", edgecolor=RANDOM, linewidth=2, label="Random day (base rate)")
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, fontsize=9, borderaxespad=0.3)
    ax.set_title("Alerts do best in Toys, Home and Electronics; Clothing and Beauty are too uncertain to call",
                 pad=48)
    ax.text(0, 1.2, "30-day window. Number = how many times the random-day rate "
            "(n = alerts with a year of data after).", transform=ax.transAxes, color=MUTED, fontsize=9)
    save(fig, "backtest_by_department.png")


# ---- 4b. the full-data run (15 departments) -----------------------------------
def chart_full_run():
    """alerts/results/full_run/ holds the same backtest on all 380M clean reviews."""
    d = pd.read_csv(os.path.join(RESULTS, "full_run", "backtest_by_department.csv"))
    order = d[d.rule == RULES[0]].set_index("department")["lift_vs_random"].sort_values().index.tolist()
    fig, ax = plt.subplots(figsize=(8, 6.4))
    marks = {RULES[2]: dict(s=110, facecolor="none", edgecolor=RANDOM, linewidth=2, zorder=3),
             RULES[1]: dict(s=48, color=STAR, marker="D", edgecolor="white", linewidth=1, zorder=4),
             RULES[0]: dict(s=70, color=OURS, edgecolor="white", linewidth=1.5, zorder=5)}
    for y, dep in enumerate(order):
        hit = d[d.department == dep].set_index("rule")["hit_rate_%"]
        ax.plot([hit.min(), hit.max()], [y, y], color=GRID, lw=3, zorder=1)
        for rule, style in marks.items():
            ax.scatter(hit[rule], y, **style)
        lift = d[(d.department == dep) & (d.rule == RULES[0])]["lift_vs_random"].iloc[0]
        ax.text(hit.max() + 0.8, y, f"{lift:.2f}x", va="center", fontsize=9, color=INK)
    ax.set_yticks(range(len(order)))
    ax.set_yticklabels([NICE.get(x, x.replace("_and_", " & ").replace("_", " ")) for x in order])
    ax.set_xlim(0, 26)
    ax.set_xlabel("flags followed by a rating fall within a year (%)")
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    for rule in RULES:
        ax.scatter([], [], label=RULE_LABEL[rule], **{k: v for k, v in marks[rule].items() if k != "zorder"})
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, fontsize=9, borderaxespad=0.3)
    ax.set_title("On the full data, the alert is above a random day in all 15 departments", pad=46)
    ax.text(0, 1.09, "Number = how many times the random-day rate. Beauty and Clothing are barely above it.",
            transform=ax.transAxes, color=MUTED, fontsize=9)
    fig.savefig(os.path.join(CHARTS, "full_backtest_15_departments.png"))
    plt.close(fig)


# ---- 5. what pulls Clothing ratings down --------------------------------------
def chart_clothing_mix():
    r = pd.read_parquet(os.path.join(ROOT, "reviews_sample"),
                        columns=["review_id", "parent_asin", "department", "review_date", "rating"])
    r = r[(r.department != "All_Beauty") & (r.rating <= 2)]
    r["review_date"] = pd.to_datetime(r["review_date"])
    lab = pd.read_parquet(os.path.join(DATA, "reviews_labeled"), columns=["review_id", "complaint_type"])
    drops = pd.read_parquet(os.path.join(DATA, "backtest", "drops_defect_safety_30d.parquet"),
                            columns=["parent_asin", "drop_date"])
    x = r.merge(lab, on="review_id").merge(drops, on="parent_asin")
    x = x[(x.review_date <= x.drop_date) & (x.review_date > x.drop_date - pd.Timedelta(days=90))]
    groups = {"defect + safety\n(what the alert counts)": ["defect", "safety"], "fit": ["fit"],
              "not as described": ["not_as_described"]}
    x["group"] = "other types"
    for g, types in groups.items():
        x.loc[x.complaint_type.isin(types), "group"] = g
    x["who"] = np.where(x.department == "Clothing_Shoes_and_Jewelry", "Clothing", "Other 4 departments")
    mix = x.groupby("who").group.value_counts(normalize=True).mul(100).unstack(0)
    cats = list(groups)
    n_drops = x.groupby("who").parent_asin.nunique()

    fig, ax = plt.subplots(figsize=(8, 3.4))
    h = 0.36
    for i, cat in enumerate(cats):
        y = len(cats) - 1 - i
        for j, (who, col) in enumerate((("Clothing", CLOTHING), ("Other 4 departments", RANDOM))):
            yy = y + (h / 2 + 0.02) * (1 if j == 0 else -1)
            v = mix.loc[cat, who]
            ax.barh(yy, v, height=h, color=col)
            ax.text(v + 0.8, yy, f"{v:.0f}%", va="center", fontsize=9, color=INK)
    ax.set_yticks(range(len(cats)))
    ax.set_yticklabels(list(reversed(cats)))
    ax.set_xlim(0, 50)
    ax.set_xlabel("share of 1-2 star reviews in the 90 days before a rating drop (%)")
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    from matplotlib.patches import Patch
    ax.set_axisbelow(True)
    ax.legend(handles=[Patch(color=CLOTHING, label=f"Clothing ({n_drops['Clothing']} rating drops)"),
                       Patch(color=RANDOM, label=f"Other 4 departments ({n_drops['Other 4 departments']} rating drops)")],
              loc="lower right", fontsize=9)
    ax.set_title("Clothing ratings fall mostly over fit and listing problems, not defects")
    subtitle(ax, "The rest of the bad reviews are 'other' (no specific complaint), price, shipping, etc.")
    save(fig, "backtest_clothing_mix.png")


# ---- 6. one product, start to finish -------------------------------------------
def chart_example():
    f = flags()
    # Fixed rule: a hit outside Clothing/Beauty, 45-200 days' warning, still 4+ stars when flagged,
    # most bad reviews between the alert and the fall.
    hits = f[(f.rule == RULES[0]) & f.fall_date.notna() & f.lead_days.between(45, 200)
             & ~f.department.isin(["Clothing_Shoes_and_Jewelry", "Beauty_and_Personal_Care"])
             & (f.rating_at_flag >= 4.0)]
    ex = hits.sort_values(["bad_flag_to_fall", "parent_asin"], ascending=[False, True]).iloc[0]
    det = pd.read_parquet(os.path.join(DATA, "product_daily_detail_ds"),
                          filters=[("parent_asin", "==", ex.parent_asin)])
    det["date"] = pd.to_datetime(det["date"])
    det = det.sort_values("date")
    start, stop = ex.flag_date - pd.Timedelta(days=240), ex.fall_date + pd.Timedelta(days=120)
    det = det[(det.date >= start) & (det.date <= stop)]
    title = pd.read_parquet(os.path.join(ROOT, "reviews_sample"), columns=["parent_asin", "product_title"],
                            filters=[("parent_asin", "==", ex.parent_asin)]).product_title.iloc[0]

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(9, 5.2), sharex=True, gridspec_kw={"hspace": 0.35})
    a1.step(det.date, 100 * det.problem_share_30d, where="post", color=OURS, lw=2)
    a1.step(det.date, 100 * det.baseline_share * 2, where="post", color=MUTED, lw=1)
    a1.text(det.date.iloc[0], 100 * det.baseline_share.iloc[0] * 2 + 2, "alert line (2x usual share)",
            fontsize=8.5, color=MUTED)
    a1.set_ylabel("defect + safety reviews,\nlast 30 days (%)")
    a1.set_ylim(0, 100 * det.problem_share_30d.max() * 1.25)
    a2.step(det.date, det.avg_rating_to_date, where="post", color=INK, lw=2)
    a2.set_ylabel("average rating\nshoppers see")
    r0 = ex.rating_at_flag
    a2.axhline(r0 - BT.drop_stars, color=MUTED, lw=1)
    a2.text(det.date.iloc[0], r0 - BT.drop_stars - 0.08, f"0.3 stars below the rating on alert day ({r0:.2f})",
            fontsize=8.5, color=MUTED, va="top")
    lo = min(det.avg_rating_to_date.min(), r0 - BT.drop_stars) - 0.25
    a2.set_ylim(lo, max(det.avg_rating_to_date.max(), r0) + 0.2)
    for ax in (a1, a2):
        ax.axvline(ex.flag_date, color=OURS, lw=1.5)
        ax.axvline(ex.fall_date, color=INK, lw=1)
    a1.text(ex.flag_date, a1.get_ylim()[1], " alert", color=OURS, fontsize=9, va="top", fontweight="bold")
    a2.text(ex.fall_date, a2.get_ylim()[1], " rating fell", color=INK, fontsize=9, va="top")
    a1.set_title(f"Example: the alert came {int(ex.lead_days)} days before the rating fell")
    name = title if len(title) <= 90 else title[:87] + "..."
    subtitle(a1, f"{name} ({NICE[ex.department]}). {int(ex.bad_flag_to_fall)} bad reviews came in between the two.")
    save(fig, "backtest_example_product.png")


# ---- 7. control vs treatment ---------------------------------------------------
CT = os.path.join(DATA, "control_treatment")
FLAGGED, CONTROL = OURS, RANDOM


def rating_path(version):
    """Average change in the rating shoppers see, week by week after the alert, for flagged
    products and their matched controls (controls averaged per flagged product first)."""
    paths = pd.read_parquet(os.path.join(CT, version, "paths.parquet"))
    pairs = pd.read_parquet(os.path.join(CT, version, "pairs.parquet"))
    for c in ("index_date", "control_date"):
        pairs[c] = pd.to_datetime(pairs[c])
    paths["index_date"] = pd.to_datetime(paths["index_date"])
    wide = (paths.pivot_table(index=["parent_asin", "index_date"], columns="week", values=["n", "stars"],
                              aggfunc="sum", fill_value=0)
            .reindex(columns=pd.MultiIndex.from_product([["n", "stars"], range(14)]), fill_value=0))
    n, st = wide["n"].cumsum(axis=1), wide["stars"].cumsum(axis=1)
    change = (st / n).sub(st[0] / n[0], axis=0)            # rating at week w minus at the alert day
    flagged = change.loc[list(zip(pairs.parent_asin, pairs.index_date))].groupby(level=0).first()
    ctrl = change.loc[list(zip(pairs.control_asin, pairs.control_date))].reset_index(drop=True)
    ctrl.index = pairs.parent_asin.values
    ctrl = ctrl.groupby(level=0).mean()
    return flagged.mean(), ctrl.mean(), len(flagged)


def chart_control_treatment():
    res = pd.read_csv(os.path.join(RESULTS, "control_treatment.csv"))
    base = res[~res.matched_on.str.contains("rating")].set_index("measure")
    rated = res[res.matched_on.str.contains("rating")].set_index("measure")

    fig, (a1, a2) = plt.subplots(1, 2, figsize=(10, 3.8), gridspec_kw={"width_ratios": [1, 1.5], "wspace": 0.35})

    # Left: 1-2 star share before and after (dept + period + price + review count)
    x = [0, 1]
    for who, col, color in (("flagged", "flagged", FLAGGED), ("matched", "matched_controls", CONTROL)):
        y = [100 * base.loc["bad_share_prev_90d", col], 100 * base.loc["bad_share_next_90d", col]]
        a1.plot(x, y, color=color, lw=2, marker="o", markersize=7, markeredgecolor="white", markeredgewidth=2)
        a1.text(1.08, y[1], f"{y[1]:.0f}%", va="center", fontsize=9, color=INK)
        a1.text(-0.08, y[0], f"{y[0]:.0f}%", va="center", ha="right", fontsize=9, color=INK)
    a1.text(0.5, 100 * base.loc["bad_share_next_90d", "flagged"] + 3.5, "Flagged products", ha="center",
            fontsize=9, color=INK)
    a1.text(0.5, 100 * base.loc["bad_share_next_90d", "matched_controls"] - 4, "Matched, not flagged",
            ha="center", fontsize=9, color=INK)
    a1.set_xticks(x)
    a1.set_xticklabels(["90 days before\nthe alert", "90 days after\nthe alert"])
    a1.set_xlim(-0.35, 1.35)
    a1.set_ylim(0, 40)
    a1.set_ylabel("1-2 star reviews (%)")
    a1.grid(axis="x", visible=False)
    a1.set_title("Bad reviews keep coming", fontsize=11, pad=8)
    a1.text(0, -0.32, f"n = {int(base.loc['bad_share_next_90d', 'products'])} flagged products, matched on "
            "department, year,\nprice band and review count", transform=a1.transAxes, fontsize=8, color=MUTED)

    # Right: week-by-week rating change (also matched on rating)
    f, c, n = rating_path("rating")
    days = np.array(range(14)) * 7
    days[-1] = 90
    a2.plot(days, f.values, color=FLAGGED, lw=2, label="Flagged products")
    a2.plot(days, c.values, color=CONTROL, lw=2, label="Matched, not flagged")
    a2.axhline(0, color=MUTED, lw=0.8)
    d = rated.loc["rating_change_90d"]
    a2.text(91, f.values[-1], f"{f.values[-1]:+.2f}", va="center", fontsize=9, color=INK)
    a2.text(91, c.values[-1], f"{c.values[-1]:+.2f}", va="center", fontsize=9, color=INK)
    a2.set_xlim(0, 100)
    a2.set_xticks([0, 30, 60, 90])
    a2.set_xlabel("days after the alert")
    a2.set_ylabel("change in the rating\nshoppers see (stars)")
    lo = min(f.min(), c.min())
    a2.set_ylim(min(-0.08, lo * 1.3), 0.02)
    a2.legend(loc="lower left", fontsize=9)
    a2.set_title("Similar starting rating, but the flagged products slip", fontsize=11, pad=8)
    a2.text(0, -0.32, f"n = {n} flagged products, also matched on rating (half-star band). Difference after 90 days "
            f"{d['difference']:+.2f} stars\n(95% range {d['diff_95_low']:+.2f} to {d['diff_95_high']:+.2f}).",
            transform=a2.transAxes, fontsize=8, color=MUTED)

    fig.suptitle("Left alone, flagged products keep getting twice the bad reviews of similar products",
                 x=0.01, ha="left", fontweight="bold", fontsize=12, y=1.06)
    fig.text(0.01, 0.97, "Nobody acted on these alerts: this is what happens if nobody does.",
             color=MUTED, fontsize=9)
    fig.savefig(os.path.join(CHARTS, "control_treatment.png"), facecolor="white", bbox_inches="tight")
    plt.close(fig)
    print("chart control_treatment.png")


if __name__ == "__main__":
    chart_hit_rate()
    chart_rating_at_flag()
    chart_lead_time()
    chart_by_department()
    chart_full_run()
    chart_clothing_mix()
    chart_example()
    chart_control_treatment()
