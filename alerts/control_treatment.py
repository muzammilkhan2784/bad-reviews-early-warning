"""Control vs treatment: what happens to flagged products over the next 90 days,
compared with similar products that were not flagged?

Treatment: products our alert flagged (first alert_date), with 90+ days of data after it.
Controls:  products with no alert up to 90 days after the same date that, on a review day in the
           same calendar month (--time-unit; quarter or year on the small sample), were in the same
             - department
             - price band (doubling bands: $8-16, $16-32, ...; missing price = its own band)
             - review count band (doubling bands of reviews so far, and of reviews in the window)
           and busy enough to alert (min_reviews in the window).
           Exact matching on these bands; up to --k random controls per flagged product.
           With --match-rating also the same 0.25-star band of the rating shoppers see.

Outcomes, from the reviews themselves, over the 90 days after the date (and the 90 before):
  rating_change_90d   average rating shoppers see 90 days later minus on the day
  stars_next_90d      average stars of the reviews written in the next 90 days
  bad_share_next_90d  share of those that are 1-2 stars
  reviews_next_90d    how many reviews came in (a rough sales proxy)

Nobody acted on these alerts, so this shows what happens to flagged products if nobody acts,
not the effect of acting.

Usage (repo root):
    .venv/bin/python alerts/control_treatment.py --input reviews_sample --labeled data/reviews_labeled \
        --time-unit year --no-window-band --rating-step 0.5     # the sample is too small for months
    Full data: leave the matching options at their defaults (month, window band, 0.25 stars).
"""
import argparse
import os
import sys

import numpy as np
import pandas as pd
from pyspark.sql import Window
from pyspark.sql import functions as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import AlertConfig, get_spark  # noqa: E402
from product_daily import PRACTICE_DEPT, build  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DAYS = 90
OUTCOMES = ["rating_change_90d", "stars_next_90d", "bad_share_next_90d", "reviews_next_90d"]


def log2_band(col):
    return F.floor(F.log2(F.greatest(col.cast("double"), F.lit(1.0))))


def index_days(detail, prices, cfg: AlertConfig, data_end, match_rating: bool, k: int, seed: int = 11,
               time_unit: str = "month", window_band: bool = True, rating_step: float = 0.25):
    """Treated (product, index_date) and up to k matched controls per treated product.

    time_unit "month" (full data) or "quarter" / "year" (the sample is too small for months).
    """
    s = f"{cfg.window_days}d"
    last_ok = F.date_sub(F.lit(data_end), DAYS)
    first_alert = detail.filter("alert_fired").groupBy("parent_asin").agg(F.min("date").alias("first_alert"))

    days = (detail.filter((F.col("n_reviews_day") > 0) & (F.col(f"n_reviews_{s}") >= cfg.min_reviews)
                          & (F.col("date") <= last_ok))
            .join(prices, "parent_asin", "left")
            .join(first_alert, "parent_asin", "left")
            .withColumn("period", F.trunc("date", time_unit))
            .withColumn("total_band", log2_band(F.col("n_reviews_total")))
            .withColumn("window_band", log2_band(F.col(f"n_reviews_{s}")))
            .withColumn("price_band", F.when(F.col("price").isNull(), F.lit(-99))
                        .otherwise(log2_band(F.col("price"))))
            .withColumn("rating_band", F.floor(F.col("avg_rating_to_date") / rating_step)))
    keys = (["department", "period", "price_band", "total_band"] + (["window_band"] if window_band else [])
            + (["rating_band"] if match_rating else []))

    treated = (days.filter(F.col("date") == F.col("first_alert"))
               .select("parent_asin", F.col("date").alias("index_date"), *keys))

    # Controls: not alerted up to 90 days after; one random eligible day per product per period.
    ctrl = (days.filter(F.col("first_alert").isNull() | (F.col("first_alert") > F.date_add("date", DAYS)))
            .withColumn("r", F.row_number().over(
                Window.partitionBy("parent_asin", "period").orderBy(F.xxhash64("parent_asin", "date", F.lit(seed)))))
            .filter("r = 1")
            .select(F.col("parent_asin").alias("control_asin"), F.col("date").alias("control_date"), *keys))
    pairs = (treated.join(ctrl, keys)
             .withColumn("r", F.row_number().over(Window.partitionBy("parent_asin").orderBy(
                 F.xxhash64("control_asin", "control_date", F.lit(seed + 1)))))
             .filter(F.col("r") <= k).drop("r"))
    return treated, pairs


def outcomes(reviews, idx):
    """Outcomes for (parent_asin, index_date) rows, computed from Table 1 reviews."""
    r = reviews.select("parent_asin", "review_date", "rating")
    j = r.join(idx, "parent_asin")
    d, i = F.col("review_date"), F.col("index_date")
    before = d <= i
    prev = (d > F.date_sub(i, DAYS)) & before
    nxt = (d > i) & (d <= F.date_add(i, DAYS))

    def n(c):
        return F.sum(c.cast("int"))

    def total(c):
        return F.sum(F.when(c, F.col("rating")).otherwise(0))

    def bad(c):
        return F.sum((c & (F.col("rating") <= 2)).cast("int"))

    g = j.groupBy("parent_asin", "index_date").agg(
        n(before).alias("n_before"), total(before).alias("sum_before"),
        n(prev).alias("n_prev"), total(prev).alias("sum_prev"), bad(prev).alias("bad_prev"),
        n(nxt).alias("n_next"), total(nxt).alias("sum_next"), bad(nxt).alias("bad_next"))
    return (g.withColumn("rating_at_index", F.col("sum_before") / F.col("n_before"))
             .withColumn("rating_change_90d",
                         (F.col("sum_before") + F.col("sum_next")) / (F.col("n_before") + F.col("n_next"))
                         - F.col("rating_at_index"))
             .withColumn("stars_prev_90d", F.col("sum_prev") / F.col("n_prev"))
             .withColumn("stars_next_90d", F.when(F.col("n_next") > 0, F.col("sum_next") / F.col("n_next")))
             .withColumn("bad_share_prev_90d", F.col("bad_prev") / F.col("n_prev"))
             .withColumn("bad_share_next_90d", F.when(F.col("n_next") > 0, F.col("bad_next") / F.col("n_next")))
             .withColumn("reviews_prev_90d", F.col("n_prev"))
             .withColumn("reviews_next_90d", F.col("n_next"))
             .select("parent_asin", "index_date", "rating_at_index", "stars_prev_90d", "bad_share_prev_90d",
                     "reviews_prev_90d", *OUTCOMES))


def rating_paths(reviews, idx) -> pd.DataFrame:
    """Per (parent_asin, index_date): reviews and star total up to the day (week 0) and in each
    week after it (weeks 1-13, up to day 90). Small, so the week-by-week rating path can be drawn."""
    r = reviews.select("parent_asin", "review_date", "rating").join(idx, "parent_asin")
    days = F.datediff("review_date", "index_date")
    r = r.filter(days <= DAYS).withColumn("week", F.when(days <= 0, 0).otherwise(F.ceil(days / 7)))
    return (r.groupBy("parent_asin", "index_date", "week")
             .agg(F.count("*").alias("n"), F.sum("rating").alias("stars")).toPandas())


def compare(t: pd.DataFrame, c: pd.DataFrame, pairs: pd.DataFrame, n_boot=2000, seed=5) -> pd.DataFrame:
    """Treated vs the mean of its own controls, with bootstrap 95% ranges over treated products."""
    cm = (pairs.merge(c.rename(columns={"parent_asin": "control_asin", "index_date": "control_date"}),
                      on=["control_asin", "control_date"])
          .groupby("parent_asin")[OUTCOMES + ["rating_at_index", "stars_prev_90d", "bad_share_prev_90d",
                                              "reviews_prev_90d"]].mean())
    m = t.set_index("parent_asin").join(cm, rsuffix="_ctrl", how="inner")
    rng = np.random.default_rng(seed)
    rows = []
    for col in ["rating_at_index", "stars_prev_90d", "bad_share_prev_90d", "reviews_prev_90d"] + OUTCOMES:
        a, b = m[col], m[col + "_ctrl"]
        ok = a.notna() & b.notna()
        diff = (a - b)[ok].values
        boots = [rng.choice(diff, len(diff)).mean() for _ in range(n_boot)] if len(diff) else [np.nan]
        rows.append({"measure": col, "period": "before (balance check)" if col in (
                         "rating_at_index", "stars_prev_90d", "bad_share_prev_90d", "reviews_prev_90d")
                     else "next 90 days",
                     "flagged": a[ok].mean(), "matched_controls": b[ok].mean(), "difference": diff.mean(),
                     "diff_95_low": np.percentile(boots, 2.5), "diff_95_high": np.percentile(boots, 97.5),
                     "products": int(ok.sum())})
    return pd.DataFrame(rows)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", default="reviews_sample")
    p.add_argument("--labeled", default=None, help="reviews_labeled; omit to use 1-2 stars as problems")
    p.add_argument("--k", type=int, default=5, help="controls per flagged product")
    p.add_argument("--time-unit", default="month", choices=["month", "quarter", "year"],
                   help="match controls in the same calendar month (full data) or quarter / year (sample)")
    p.add_argument("--no-window-band", action="store_true",
                   help="don't match on reviews in the window (only total reviews); needed on the sample")
    p.add_argument("--rating-step", type=float, default=0.25,
                   help="width of the rating bands for the rating-matched version (0.5 on the sample)")
    p.add_argument("--results", default=os.path.join(HERE, "results"))
    p.add_argument("--data-out", default="data/control_treatment",
                   help="matched pairs and week-by-week rating paths, for charts.py")
    p.add_argument("--detail", default=None,
                   help="optional product_daily detail already built with the same --labeled "
                        "(product_daily.py --detail-output), so it is not rebuilt")
    p.add_argument("--prices-out", default=None,
                   help="optional: also save one price per product (parent_asin, department, price) "
                        "for money.py, so it never has to load every review")
    a = p.parse_args()

    spark = get_spark("control-treatment")
    reviews = (spark.read.parquet(a.input)
               .select("review_id", "parent_asin", "department", "review_date", "rating", "is_negative", "price")
               .filter(F.col("department") != PRACTICE_DEPT))
    labeled = spark.read.parquet(a.labeled) if a.labeled else None
    data_end = reviews.agg(F.max("review_date")).first()[0]
    prices = reviews.groupBy("parent_asin").agg(F.max("price").alias("price"))
    if a.prices_out:
        (reviews.groupBy("parent_asin", "department").agg(F.max("price").alias("price"))
         .write.mode("overwrite").parquet(a.prices_out))
    cfg = AlertConfig(window_days=30)
    detail = (spark.read.parquet(a.detail) if a.detail else build(reviews, cfg, labeled)).cache()

    tables = []
    for match_rating in (False, True):
        treated, pairs = index_days(detail, prices, cfg, data_end, match_rating, a.k, time_unit=a.time_unit,
                                    window_band=not a.no_window_band, rating_step=a.rating_step)
        pairs = pairs.cache()
        t_idx = treated.select("parent_asin", "index_date")
        c_idx = pairs.select(F.col("control_asin").alias("parent_asin"),
                             F.col("control_date").alias("index_date")).distinct()
        t = outcomes(reviews, t_idx).toPandas()
        c = outcomes(reviews, c_idx).toPandas()
        pp = pairs.select("parent_asin", "index_date", "control_asin", "control_date", "department").toPandas()
        version = "rating" if match_rating else "base"
        out_dir = os.path.join(a.data_out, version)
        os.makedirs(out_dir, exist_ok=True)
        pp.to_parquet(os.path.join(out_dir, "pairs.parquet"), index=False)
        rating_paths(reviews, t_idx.unionByName(c_idx).distinct()).to_parquet(
            os.path.join(out_dir, "paths.parquet"), index=False)
        t.to_parquet(os.path.join(out_dir, "flagged.parquet"), index=False)
        c.to_parquet(os.path.join(out_dir, "controls.parquet"), index=False)
        n_treated = treated.count()
        res = compare(t, c, pp)
        label = (f"dept + {a.time_unit} + price + review count"
                 + (f" + rating ({a.rating_step} stars)" if match_rating else ""))
        res.insert(0, "matched_on", label)
        res["flagged_with_follow_up"] = n_treated
        res["flagged_matched"] = pp.parent_asin.nunique()
        tables.append(res.assign(by_department=False))

        # by department (next-90-day outcomes only)
        dep = pp.drop_duplicates("parent_asin")[["parent_asin", "department"]]
        for d, ids in dep.groupby("department").parent_asin:
            r = compare(t[t.parent_asin.isin(ids)], c, pp[pp.parent_asin.isin(ids)])
            r = r[r.period == "next 90 days"]
            r.insert(0, "matched_on", label)
            r.insert(1, "department", d)
            tables.append(r.assign(by_department=True))
        print(f"done: matched on {label}: {pp.parent_asin.nunique()} of {n_treated} flagged products matched",
              flush=True)
        pairs.unpersist()

    out = pd.concat(tables, ignore_index=True)
    out["by_department"] = out["by_department"].astype(bool)
    os.makedirs(a.results, exist_ok=True)
    num = ["flagged", "matched_controls", "difference", "diff_95_low", "diff_95_high"]
    out[num] = out[num].round(4)
    out[~out.by_department].drop(columns=["department", "by_department"], errors="ignore") \
        .to_csv(os.path.join(a.results, "control_treatment.csv"), index=False)
    out[out.by_department].drop(columns=["by_department"]) \
        .to_csv(os.path.join(a.results, "control_treatment_by_department.csv"), index=False)
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 20)
    print(out[~out.by_department].drop(columns=["department", "by_department"], errors="ignore").to_string(index=False))
    spark.stop()


if __name__ == "__main__":
    main()
