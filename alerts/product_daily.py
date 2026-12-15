"""Build Table 3, product_daily: rolling problem counts, watch list and alerts.

Usage (laptop, from the repo root):
    .venv/bin/python alerts/product_daily.py --input reviews_sample --output product_daily

Usage (NYU Dataproc):
    spark-submit alerts/product_daily.py \
        --input  /user/mp7654_nyu_edu/project/clean/reviews \
        --output /user/mp7654_nyu_edu/project/product_daily
    Add --labeled <reviews_labeled path> once Tanisha's table exists.

Which days get a row
--------------------
A row for every product on every calendar day would be ~40x more rows than
reviews (most products get a review every few months), so the table is sparse
but exact: a product has a row on each day it gets a review, and on each day an
old review drops out of the window. Between two rows nothing changes, so a
chart can draw the values as steps.

What counts as a problem
------------------------
Without --labeled: any 1-2 star review (is_negative).
With --labeled: complaint_type in AlertConfig.problem_types. Reviews missing
from reviews_labeled (3-5 stars) count as complaint_type = none.

No look-ahead
-------------
Every value on a row uses only reviews written on or before that date, so the
table can be replayed day by day for the backtest.
"""
import argparse
import os
import sys

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import DEFAULT, AlertConfig, get_spark  # noqa: E402

PRACTICE_DEPT = "All_Beauty"


def table_columns(window_days=30):
    """The columns.md Table 3 columns (names carry the window, e.g. _30d)."""
    s = f"{window_days}d"
    return ["parent_asin", "department", "date", f"n_reviews_{s}", f"n_problem_{s}",
            f"problem_share_{s}", "on_watchlist", "alert", "alert_date"]


def mark_problems(reviews: DataFrame, cfg: AlertConfig, labeled: DataFrame = None) -> DataFrame:
    """One row per review with an is_problem flag."""
    r = reviews.filter(F.col("department") != PRACTICE_DEPT)
    if labeled is None:
        return r.select("parent_asin", "department", "review_date", "rating",
                        F.col("is_negative").alias("is_problem"))
    r = r.select("review_id", "parent_asin", "department", "review_date", "rating")
    # reviews_labeled only holds 1-2 star reviews, so only those need the join;
    # 3-5 star reviews are never a problem. Same result as joining every review,
    # but the full data joins about 60M rows instead of 380M.
    bad = r.filter(F.col("rating") <= 2).join(labeled.select("review_id", "complaint_type"), "review_id", "left")
    is_problem = F.coalesce(F.col("complaint_type").isin(list(cfg.problem_types)), F.lit(False))
    cols = ["parent_asin", "department", "review_date", "rating"]
    return (bad.select(*cols, is_problem.alias("is_problem"))
            .unionByName(r.filter(~(F.col("rating") <= 2)).select(*cols, F.lit(False).alias("is_problem"))))


def department_normal(day_counts: DataFrame, cfg: AlertConfig, max_day=None) -> DataFrame:
    """Department's normal problem share for every calendar day, from earlier days only.

    Share over the previous cfg.dept_normal_days days (not counting today). When
    that period has fewer than cfg.dept_min_reviews reviews (early years), use the
    department's share over all earlier days. Null when there is no earlier review.
    """
    dept_day = day_counts.groupBy("department", "day").agg(
        F.sum("n_day").alias("n"), F.sum("p_day").alias("p"))
    if max_day is None:
        max_day = dept_day.agg(F.max("day")).first()[0]
    calendar = (dept_day.groupBy("department").agg(F.min("day").alias("d0"))
                .select("department", F.explode(F.sequence("d0", F.lit(max_day))).alias("day")))
    dense = calendar.join(dept_day, ["department", "day"], "left").fillna(0, ["n", "p"])

    by_day = Window.partitionBy("department").orderBy("day")
    trailing = by_day.rangeBetween(-cfg.dept_normal_days, -1)
    to_date = by_day.rangeBetween(Window.unboundedPreceding, -1)
    t_n, t_p = F.sum("n").over(trailing), F.sum("p").over(trailing)
    c_n, c_p = F.sum("n").over(to_date), F.sum("p").over(to_date)
    normal = (F.when(t_n >= cfg.dept_min_reviews, t_p / t_n)
              .when(c_n > 0, c_p / c_n))
    return dense.select("department", "day", normal.alias("dept_normal"))


def build(reviews: DataFrame, cfg: AlertConfig = DEFAULT, labeled: DataFrame = None) -> DataFrame:
    """product_daily with extra detail columns. Use table_columns() to keep only Table 3."""
    W = cfg.window_days
    r = mark_problems(reviews, cfg, labeled).withColumn("day", F.expr("unix_date(review_date)"))

    # 1. Reviews per product per day.
    day_counts = r.groupBy("parent_asin", "department", "day").agg(
        F.count("*").alias("n_day"),
        F.sum(F.col("is_problem").cast("int")).alias("p_day"),
        F.sum((F.col("rating") <= 2).cast("int")).alias("neg_day"),
        F.sum("rating").alias("rating_sum_day"))

    # 2. Add a zero row on the day each review day leaves the window (day + W),
    #    up to the last day in the data, so the counts drop back when it does.
    #    (The last day comes from the review dates alone, so the join above is not run an extra time.)
    last_day = (reviews.filter(F.col("department") != PRACTICE_DEPT)
                .agg(F.expr("unix_date(max(review_date))")).first()[0])
    drop_out = (day_counts.select("parent_asin", "department", (F.col("day") + W).alias("day"))
                .filter(F.col("day") <= last_day)
                .withColumn("n_day", F.lit(0)).withColumn("p_day", F.lit(0))
                .withColumn("neg_day", F.lit(0)).withColumn("rating_sum_day", F.lit(0)))
    days = (day_counts.unionByName(drop_out)
            .groupBy("parent_asin", "department", "day")
            .agg(F.sum("n_day").alias("n_day"), F.sum("p_day").alias("p_day"),
                 F.sum("neg_day").alias("neg_day"), F.sum("rating_sum_day").alias("rating_sum_day")))

    # 3. Rolling window (last W days, today included) and running totals.
    by_day = Window.partitionBy("parent_asin").orderBy("day")
    win = by_day.rangeBetween(-(W - 1), 0)
    cum = by_day.rangeBetween(Window.unboundedPreceding, 0)
    days = (days
            .withColumn("n_win", F.sum("n_day").over(win))
            .withColumn("p_win", F.sum("p_day").over(win))
            .withColumn("rating_sum_win", F.sum("rating_sum_day").over(win))
            .withColumn("n_total", F.sum("n_day").over(cum))
            .withColumn("p_total", F.sum("p_day").over(cum))
            .withColumn("rating_sum_total", F.sum("rating_sum_day").over(cum))
            .withColumn("watch_day", F.min(F.when(F.col("p_day") > 0, F.col("day"))).over(cum)))

    # 4. Baseline = the higher of the department normal and the product's own
    #    share before the window (only with enough older reviews).
    #    The days with reviews are exactly day_counts, so the normal is built from it directly.
    #    It is small (departments x days), so it is broadcast instead of shuffled.
    normal = department_normal(day_counts, cfg, max_day=last_day)
    days = days.join(F.broadcast(normal), ["department", "day"], "left")
    hist_n = F.col("n_total") - F.col("n_win")
    hist_p = F.col("p_total") - F.col("p_win")
    days = (days
            .withColumn("share", F.when(F.col("n_win") > 0, F.col("p_win") / F.col("n_win")).otherwise(0.0))
            .withColumn("own_share", F.when(hist_n >= cfg.min_history, hist_p / hist_n).otherwise(0.0))
            .withColumn("baseline", F.when(F.col("dept_normal").isNotNull(),
                                           F.greatest("dept_normal", "own_share"))))

    # 5. Alert. It fires on a day with new reviews when the product is watched, has
    #    enough reviews and problems in the window, and its share is >= ratio x baseline.
    #    It clears when the share falls back to the baseline (or the window is empty),
    #    like streaming/alert_rule.py. The on/off state between those days is the
    #    last fire/clear signal so far: last(..., ignorenulls) over the running window.
    on_watch = F.col("watch_day").isNotNull()
    fire = (on_watch & (F.col("n_day") > 0)
            & (F.col("n_win") >= cfg.min_reviews) & (F.col("p_win") >= cfg.min_problems)
            & F.col("baseline").isNotNull() & (F.col("share") >= cfg.ratio * F.col("baseline")))
    clear = (F.col("n_win") == 0) | (F.col("share") <= F.col("baseline"))
    signal = F.when(fire, True).when(clear, False)
    days = (days
            .withColumn("alert_fired", fire)
            .withColumn("alert", F.coalesce(F.last(signal, ignorenulls=True).over(cum), F.lit(False)))
            .withColumn("alert_day", F.min(F.when(fire, F.col("day"))).over(cum)))

    s = f"{W}d"
    to_date = lambda c: F.date_from_unix_date(F.col(c))  # noqa: E731
    return days.select(
        "parent_asin", "department", to_date("day").alias("date"),
        F.col("n_win").alias(f"n_reviews_{s}"),
        F.col("p_win").alias(f"n_problem_{s}"),
        F.round("share", 4).alias(f"problem_share_{s}"),
        on_watch.alias("on_watchlist"),
        "alert",
        to_date("alert_day").alias("alert_date"),
        # detail columns (not in columns.md; used by the backtest)
        F.col("n_day").alias("n_reviews_day"),
        F.col("p_day").alias("n_problem_day"),
        F.col("neg_day").alias("n_negative_day"),
        F.round(F.col("rating_sum_win") / F.col("n_win"), 4).alias(f"avg_rating_{s}"),
        F.col("n_total").alias("n_reviews_total"),
        F.col("p_total").alias("n_problem_total"),
        F.round(F.col("rating_sum_total") / F.col("n_total"), 4).alias("avg_rating_to_date"),
        to_date("watch_day").alias("watch_date"),
        F.round("dept_normal", 4).alias("dept_normal"),
        F.round("own_share", 4).alias("own_share"),
        F.round("baseline", 4).alias("baseline_share"),
        "alert_fired",
    )


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", default="reviews_sample", help="reviews_clean Parquet folder")
    p.add_argument("--output", default="product_daily", help="where to write Table 3 (Parquet)")
    p.add_argument("--detail-output", default=None, help="optional: also write all detail columns here")
    p.add_argument("--labeled", default=None, help="reviews_labeled Parquet; omit to use 1-2 stars")
    p.add_argument("--window", type=int, default=DEFAULT.window_days)
    p.add_argument("--min-reviews", type=int, default=DEFAULT.min_reviews)
    p.add_argument("--min-problems", type=int, default=DEFAULT.min_problems)
    p.add_argument("--ratio", type=float, default=DEFAULT.ratio)
    return p.parse_args(argv)


def main(argv=None):
    a = parse_args(argv)
    cfg = AlertConfig(window_days=a.window, min_reviews=a.min_reviews,
                      min_problems=a.min_problems, ratio=a.ratio)
    spark = get_spark("product-daily")
    # Only the columns we need: the sample's review_ts is stored in nanoseconds,
    # which Spark 3.5 cannot read, and we never need it here.
    reviews = spark.read.parquet(a.input).select(
        "review_id", "parent_asin", "department", "review_date", "rating", "is_negative")
    labeled = spark.read.parquet(a.labeled) if a.labeled else None

    pd_all = build(reviews, cfg, labeled)
    if a.detail_output:
        pd_all.write.mode("overwrite").partitionBy("department").parquet(a.detail_output)
        pd_all = spark.read.parquet(a.detail_output)
    pd_all.select(table_columns(cfg.window_days)).write.mode("overwrite") \
        .partitionBy("department").parquet(a.output)

    # Summary for the notes.
    t = spark.read.parquet(a.output)
    print(f"RESULT config {cfg}")
    print(f"RESULT problem = {'complaint_type in ' + str(cfg.problem_types) if labeled is not None else '1-2 stars'}")
    print(f"RESULT rows={t.count():,} written to {a.output}")
    summary = (t.groupBy("department", "parent_asin")
               .agg(F.max(F.col("on_watchlist").cast("int")).alias("watched"),
                    F.max(F.col("alert").cast("int")).alias("alerted"))
               .groupBy("department")
               .agg(F.count("*").alias("products"), F.sum("watched").alias("on_watchlist"),
                    F.sum("alerted").alias("alerted"))
               .orderBy("department").toPandas())
    summary.loc[len(summary)] = ["TOTAL", *summary[["products", "on_watchlist", "alerted"]].sum()]
    summary["alerted_%"] = (100 * summary.alerted / summary.products).round(2)
    print("RESULT products per department:")
    print(summary.to_string(index=False))
    spark.stop()


if __name__ == "__main__":
    main()
