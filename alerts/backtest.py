"""Backtest: do our alerts come before the star rating drops?

product_daily has no look-ahead, so it replays history in date order. For every
product we take the FIRST day each rule flags it:

  problem-share alert   our rule (alert_date in product_daily)
  star-only rule        average stars in the window fell to a threshold or below, with the
                        same minimum review count. The threshold is picked so this rule flags
                        the SAME NUMBER of products as our alert (a like-for-like comparison).
  random eligible day   random days (5 draws per product) with enough reviews in the window:
                        the base rate. A rule is only useful if it beats this.

Outcome for every flag, the same for all three: did the product's average rating (all reviews
so far, what a shopper sees) fall at least drop_stars below its level on the flag day within
horizon_days? From that:

  hit rate      share of flags (with a full horizon of data after them) followed by that fall
  lift          hit rate / base-rate hit rate
  lead time     days from the flag to the fall (hits)
  bad reviews   1-2 star reviews between the flag and the fall: what acting at the flag,
                instead of waiting for the rating to fall, could have saved

And a recall check on rating drops: a product's rating "drops" the first day its average is
drop_stars below its best so far (with at least rating_min_reviews reviews). Of the drops a rule
could have caught at all (the product had enough reviews in the window in the year before),
how many were flagged 1..horizon days before?

Usage (repo root):
    .venv/bin/python alerts/backtest.py --input reviews_sample --labeled data/reviews_labeled
"""
import argparse
import os
import sys
from dataclasses import asdict, dataclass

import pandas as pd
from pyspark.sql import Window
from pyspark.sql import functions as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import AlertConfig, get_spark  # noqa: E402
from product_daily import build  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = ["problem-share alert", "star-only rule", "random eligible day"]


@dataclass(frozen=True)
class BacktestConfig:
    drop_stars: float = 0.3        # how far the average rating must fall
    rating_min_reviews: int = 20   # reviews before a product's best rating counts (recall check)
    horizon_days: int = 365        # the fall must come within this many days of the flag
    after_days: int = 90           # "bad reviews in the N days after the flag"
    random_draws: int = 5          # random eligible days per product (one draw is too noisy on the sample)
    seed: int = 7


BT = BacktestConfig()


def wilson(k, n, z=1.96):
    """95% confidence interval for a share k/n (Wilson), in percent."""
    if not n:
        return None, None
    ph = k / n
    centre = (ph + z * z / (2 * n)) / (1 + z * z / n)
    half = z * ((ph * (1 - ph) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
    return round(100 * (centre - half), 1), round(100 * (centre + half), 1)


def prepare(detail, cfg: AlertConfig, bt: BacktestConfig):
    """Daily rows with the columns the backtest needs."""
    s = f"{cfg.window_days}d"
    cum = Window.partitionBy("parent_asin").orderBy("date").rowsBetween(Window.unboundedPreceding, 0)
    has_reviews = F.col("n_reviews_day") > 0
    rated = has_reviews & (F.col("n_reviews_total") >= bt.rating_min_reviews)
    d = (detail
         .withColumn("eligible", has_reviews & (F.col(f"n_reviews_{s}") >= cfg.min_reviews))
         .withColumn("window_stars", F.col(f"avg_rating_{s}"))
         .withColumn("peak_rating", F.max(F.when(rated, F.col("avg_rating_to_date"))).over(cum)))
    return d.withColumn("dropped", rated & (F.col("avg_rating_to_date") <= F.col("peak_rating") - bt.drop_stars))


def flag_days(d, data_end, bt: BacktestConfig):
    """First flag day per product for each rule, plus the star threshold used."""
    alert = (d.filter("alert_fired").groupBy("parent_asin").agg(F.min("date").alias("flag_date"))
             .withColumn("rule", F.lit(RULES[0])).withColumn("draw", F.lit(0)))
    k = alert.count()

    lowest = d.filter("eligible").groupBy("parent_asin").agg(F.min("window_stars").alias("lowest"))
    threshold = (lowest.orderBy("lowest").limit(k).agg(F.max("lowest")).first()[0]) if k else None
    star = (d.filter(F.col("eligible") & (F.col("window_stars") <= F.lit(threshold if k else -1.0)))
            .groupBy("parent_asin").agg(F.min("date").alias("flag_date"))
            .withColumn("rule", F.lit(RULES[1])).withColumn("draw", F.lit(0)))

    out = alert.unionByName(star)
    eligible = d.filter("eligible").select("parent_asin", "date")
    for i in range(bt.random_draws):
        rnd = (eligible
               .withColumn("r", F.row_number().over(Window.partitionBy("parent_asin").orderBy(
                   F.xxhash64("parent_asin", "date", F.lit(bt.seed + i)))))
               .filter("r = 1").select("parent_asin", F.col("date").alias("flag_date"))
               .withColumn("rule", F.lit(RULES[2])).withColumn("draw", F.lit(i)))
        out = out.unionByName(rnd)
    return out, threshold


def outcomes(d, flags, bt: BacktestConfig) -> pd.DataFrame:
    """One row per (product, rule, draw): rating at the flag, when it fell, bad reviews."""
    H = bt.horizon_days
    at_flag = flags.join(d.select("parent_asin", "department", F.col("date").alias("flag_date"),
                                  F.col("avg_rating_to_date").alias("rating_at_flag")),
                         ["parent_asin", "flag_date"])
    # "already dropped": the product had dropped below its best on or before the flag day.
    ever = d.filter("dropped").groupBy("parent_asin").agg(F.min("date").alias("first_drop"))
    at_flag = (at_flag.join(ever, "parent_asin", "left")
               .withColumn("already_dropped", F.coalesce(F.col("first_drop") <= F.col("flag_date"), F.lit(False))))

    # Only the days in the year after each flag matter (the fall and the bad-review counts
    # all fall inside it), so keep just those rows before grouping. On the full data this
    # cuts the product-day x flag rows several times over; the results are the same.
    keys = ["parent_asin", "rule", "draw"]
    later = (F.col("date") > F.col("flag_date"))
    j = (d.select("parent_asin", "date", "n_reviews_day", "n_negative_day", "avg_rating_to_date")
         .join(at_flag.select(*keys, "flag_date", "rating_at_flag"), "parent_asin")
         .filter(later & (F.col("date") <= F.date_add("flag_date", H))))
    fell = (F.col("n_reviews_day") > 0) & \
        (F.col("avg_rating_to_date") <= F.col("rating_at_flag") - bt.drop_stars)
    agg = j.groupBy(*keys).agg(
        F.min(F.when(fell, F.col("date"))).alias("fall_date"),
        F.sum(F.when(F.col("date") <= F.date_add("flag_date", bt.after_days),
                     F.col("n_negative_day")).otherwise(0)).alias("bad_after_flag"))
    # Flags with no later days keep a row (no fall, no bad reviews after).
    g = (at_flag.select(*keys, "department", "flag_date", "rating_at_flag", "already_dropped")
         .join(agg, keys, "left")
         .withColumn("bad_after_flag", F.coalesce(F.col("bad_after_flag"), F.lit(0).cast("long"))))
    # Bad reviews from the flag up to the fall (only for flags that were followed by a fall).
    k = j.join(g.select(*keys, "fall_date"), keys)
    to_fall = (k.filter(later & (F.col("date") <= F.col("fall_date")))
               .groupBy(*keys).agg(F.sum("n_negative_day").alias("bad_flag_to_fall")))
    out = g.join(to_fall, keys, "left").select(
        "parent_asin", "department", "rule", "draw", "flag_date", "rating_at_flag",
        "already_dropped", "fall_date", "bad_after_flag", "bad_flag_to_fall").toPandas()
    for c in ("flag_date", "fall_date"):
        out[c] = pd.to_datetime(out[c])
    out["lead_days"] = (out.fall_date - out.flag_date).dt.days
    return out


def drop_recall(d, flags, bt: BacktestConfig) -> pd.DataFrame:
    """Per product with a rating drop that a rule could have caught: drop date and each rule's flag."""
    H = bt.horizon_days
    drops = d.filter("dropped").groupBy("parent_asin").agg(F.min("date").alias("drop_date"))
    able = (d.join(drops, "parent_asin")
            .filter(F.col("eligible") & (F.col("date") < F.col("drop_date"))
                    & (F.col("date") >= F.date_sub("drop_date", H)))
            .select("parent_asin", "department", "drop_date").distinct())
    out = (able.join(flags.filter(F.col("rule") != RULES[2]), "parent_asin", "left")
           .groupBy("parent_asin", "department", "drop_date").pivot("rule", RULES[:2]).agg(F.first("flag_date"))
           .toPandas())
    for c in ["drop_date"] + RULES[:2]:
        out[c] = pd.to_datetime(out[c])
    return out


def summarize(oc: pd.DataFrame, rec: pd.DataFrame, data_end, bt: BacktestConfig) -> list:
    H = bt.horizon_days
    data_end = pd.Timestamp(data_end)
    base = None
    rows = []
    for rule in reversed(RULES):          # random day first, so lift can use it
        f = oc[oc.rule == rule]
        draws = max(1, f["draw"].nunique()) if len(f) else 1   # random day: several draws per product
        follow = f[f.flag_date <= data_end - pd.Timedelta(days=H)]
        hit = follow.fall_date.notna().mean() if len(follow) else None
        k_hits, n_follow = follow.fall_date.notna().sum() / draws, len(follow) / draws
        if rule == RULES[2]:
            base = hit
        hits = f[f.fall_date.notna()]
        row = {
            "rule": rule,
            "flagged_products": f.parent_asin.nunique(),
            "with_full_year_after": round(n_follow),
            "hit_rate_%": None if hit is None else round(100 * hit, 1),
            "hit_rate_95ci": "{}-{}".format(*wilson(round(k_hits), round(n_follow))),
            "lift_vs_random": None if not (hit and base) else round(hit / base, 2),
            "median_lead_days": float(hits.lead_days.median()) if len(hits) else None,
            "bad_reviews_flag_to_fall_median": float(hits.bad_flag_to_fall.median()) if len(hits) else None,
            "bad_reviews_flag_to_fall_total": round(hits.bad_flag_to_fall.sum() / draws) if len(hits) else 0,
            f"bad_reviews_{bt.after_days}d_after_flag_median": float(f.bad_after_flag.median()) if len(f) else None,
            "median_rating_at_flag": round(float(f.rating_at_flag.median()), 2) if len(f) else None,
            "already_dropped_when_flagged_%": round(100 * f.already_dropped.mean(), 1) if len(f) else None,
        }
        if rule in rec.columns:
            lead = (rec.drop_date - rec[rule]).dt.days
            row["catchable_rating_drops"] = len(rec)
            row["drops_flagged_early_%"] = round(100 * lead.between(1, H).mean(), 1) if len(rec) else None
            row["drops_median_warning_days"] = float(lead[lead.between(1, H)].median()) if lead.between(1, H).any() else None
        rows.append(row)
    return list(reversed(rows))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", default="reviews_sample")
    p.add_argument("--labeled", default=None, help="reviews_labeled; adds the defect + safety runs")
    p.add_argument("--windows", default="14,30,60")
    p.add_argument("--results", default=os.path.join(HERE, "results"))
    p.add_argument("--products-out", default="data/backtest", help="per-flag details, one Parquet per run")
    p.add_argument("--runs", default=None,
                   help="which runs, e.g. 'defect+safety:14,defect+safety:30,1-2 stars:30' "
                        "(default: both problem types x every --windows value)")
    p.add_argument("--draws", type=int, default=BT.random_draws,
                   help="random eligible days per product (5 on the sample; 1 is plenty on the full data)")
    p.add_argument("--detail", default=None,
                   help="optional product_daily detail already built (product_daily.py --detail-output), "
                        "reused for the run named in --detail-run")
    p.add_argument("--detail-run", default="defect+safety:30",
                   help="which run --detail was built for, e.g. '1-2 stars:30' or 'defect+safety:14' "
                        "(product_daily.py --window, with or without --labeled)")
    a = p.parse_args()
    bt = BacktestConfig(random_draws=a.draws)

    spark = get_spark("backtest")
    reviews = spark.read.parquet(a.input).select(
        "review_id", "parent_asin", "department", "review_date", "rating", "is_negative")
    data_end = reviews.filter(F.col("department") != "All_Beauty").agg(F.max("review_date")).first()[0]
    labels = spark.read.parquet(a.labeled) if a.labeled else None
    if a.runs:
        runs = [(m.strip(), int(w)) for m, w in (r.rsplit(":", 1) for r in a.runs.split(","))]
    else:
        runs = [(m, int(w)) for m in (["1-2 stars"] + (["defect+safety"] if labels is not None else []))
                for w in a.windows.split(",")]

    rows, dept_rows = [], []
    os.makedirs(a.products_out, exist_ok=True)
    for mode, w in runs:
        labeled = labels if mode == "defect+safety" else None
        if mode == "defect+safety" and labeled is None:
            raise SystemExit("defect+safety runs need --labeled")
        cfg = AlertConfig(window_days=w)
        if a.detail and f"{mode}:{w}" == a.detail_run.strip():
            detail = spark.read.parquet(a.detail)
        else:
            detail = build(reviews, cfg, labeled)
        d = prepare(detail, cfg, bt).cache()
        flags, threshold = flag_days(d, data_end, bt)
        flags = flags.cache()
        oc = outcomes(d, flags, bt)
        rec = drop_recall(d, flags, bt)
        d.unpersist()
        flags.unpersist()
        tag = f"{'stars' if labeled is None else 'defect_safety'}_{w}d"
        oc.to_parquet(os.path.join(a.products_out, f"flags_{tag}.parquet"), index=False)
        rec.to_parquet(os.path.join(a.products_out, f"drops_{tag}.parquet"), index=False)
        for r in summarize(oc, rec, data_end, bt):
            rows.append({"problem": mode, "window_days": w,
                         "star_threshold": None if threshold is None else round(threshold, 3), **r})
        for dep in sorted(oc.department.unique()):
            for r in summarize(oc[oc.department == dep], rec[rec.department == dep], data_end, bt):
                dept_rows.append({"problem": mode, "window_days": w, "department": dep, **r})
        print(f"done: {mode}, {w}-day window", flush=True)

    out = pd.DataFrame(rows)
    os.makedirs(a.results, exist_ok=True)
    out.to_csv(os.path.join(a.results, "backtest_summary.csv"), index=False)
    pd.DataFrame(dept_rows).to_csv(os.path.join(a.results, "backtest_by_department.csv"), index=False)
    with open(os.path.join(a.results, "backtest_settings.txt"), "w") as f:
        f.write(f"input={a.input}\nlabeled={a.labeled}\ndata_end={data_end}\nruns={runs}\n")
        f.write(f"alert rule={asdict(AlertConfig())} (window varies)\nbacktest={asdict(bt)}\n")
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    print(out.to_string(index=False))
    spark.stop()


if __name__ == "__main__":
    main()
