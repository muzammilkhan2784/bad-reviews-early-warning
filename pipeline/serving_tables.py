"""Build the small tables the dashboard serves, from the full-data outputs (Spark).

The dashboard import (api/import_results.py) used to run its queries over the raw
review tables with DuckDB. That works for the 0.3% sample but not for 380M reviews,
so on the full data the heavy work is done once here and the import only copies
these small tables into MongoDB (import_results.py --serve-dir).

Usage:
    spark-submit pipeline/serving_tables.py --reviews <reviews_clean> --labeled <reviews_labeled> \
        --detail <product_daily_detail> --out <serve folder> [--per-department 100] [--pin ASIN ...]

Writes (Parquet folders under --out):
  first_alerts       first alert row of every flagged product (columns of Table 3)
  products_all       one row per product: department, latest title and store (for the recall check)
  department_months  reviews and defect/safety complaints per department per month
  failure_timing     defect/safety complaints per department per failure bucket
  showcase           the products the dashboard lists: the most recent first alerts in each
                     department, plus pinned products
  product_history    daily rows (Table 3 + 30-day rating) for the showcase products
  products           department, title and store of every flagged product
  reviews_clean      the showcase products' 1-2 star reviews (for the vector index and star lookups)
  evidence           one JSON packet per showcase product: everything its "What to fix" card may use
"""
import argparse

from pyspark.sql import SparkSession, Window, functions as F

PRACTICE_DEPT = "All_Beauty"
PROBLEMS = ["defect", "safety"]
TABLE3 = ["parent_asin", "department", "date", "n_reviews_30d", "n_problem_30d", "problem_share_30d",
          "on_watchlist", "alert", "alert_date"]
# Complaint types from most to least serious (classify/rules.py PRIORITY).
PRIORITY = ["safety", "defect", "fake", "expired", "not_as_described", "fit", "packaging", "shipping", "price"]


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--reviews", required=True)
    p.add_argument("--labeled", required=True)
    p.add_argument("--detail", required=True, help="product_daily detail (product_daily.py --detail-output)")
    p.add_argument("--out", required=True)
    p.add_argument("--per-department", type=int, default=100, help="showcase products per department")
    p.add_argument("--pin", nargs="*", default=[], help="parent_asins always in the showcase")
    p.add_argument("--extra", default=None, help="optional text file of more parent_asins for the showcase")
    p.add_argument("--evidence-reviews", type=int, default=12, help="most helpful complaint reviews per product")
    p.add_argument("--vector-reviews", type=int, default=300, help="1-2 star reviews per showcase product to index")
    p.add_argument("--only", nargs="*", default=None, help="build only these tables")
    return p.parse_args()


def main():
    a = parse_args()
    spark = (SparkSession.builder.appName("serving-tables")
             .config("spark.sql.session.timeZone", "UTC").getOrCreate())
    spark.sparkContext.setLogLevel("WARN")
    want = lambda name: a.only is None or name in a.only  # noqa: E731
    out = lambda name: f"{a.out}/{name}"  # noqa: E731

    reviews = spark.read.parquet(a.reviews).filter(F.col("department") != PRACTICE_DEPT)
    labels = spark.read.parquet(a.labeled).select(
        "review_id", "complaint_type", "failure_days", "failure_bucket", "failed_part")
    detail = spark.read.parquet(a.detail).filter(F.col("department") != PRACTICE_DEPT)

    # 1. First alert per flagged product (the API only ever uses the first one).
    if want("first_alerts"):
        first = (detail.filter("alert")
                 .withColumn("r", F.row_number().over(Window.partitionBy("parent_asin").orderBy("date")))
                 .filter("r = 1").select(*TABLE3))
        first.write.mode("overwrite").parquet(out("first_alerts"))
    first = spark.read.parquet(out("first_alerts"))

    # 2. One row per product for the recall check (no review text).
    if want("products_all"):
        (reviews.groupBy("parent_asin", "department")
         .agg(F.max_by("product_title", "review_ts").alias("product_title"),
              F.max_by("store", "review_ts").alias("store"),
              F.max("price").alias("price"),
              F.count("*").alias("n_reviews"))
         .write.mode("overwrite").parquet(out("products_all")))
    products_all = spark.read.parquet(out("products_all"))

    # 3. Department summaries (the same counts as import_results.py QUERIES).
    bad = (reviews.filter(F.col("rating") <= 2)
           .select("review_id", "parent_asin", "department", "review_date")
           .join(labels, "review_id", "left"))
    if want("department_months"):
        all_m = reviews.groupBy("department", F.date_format("review_date", "yyyy-MM").alias("month")) \
                       .agg(F.count("*").alias("n_reviews"))
        prob_m = (bad.filter(F.col("complaint_type").isin(PROBLEMS))
                  .groupBy("department", F.date_format("review_date", "yyyy-MM").alias("month"))
                  .agg(F.count("*").alias("n_problems")))
        (all_m.join(prob_m, ["department", "month"], "left").fillna(0, ["n_problems"])
         .coalesce(1).write.mode("overwrite").parquet(out("department_months")))
    if want("failure_timing"):
        (bad.filter(F.col("complaint_type").isin(PROBLEMS))
         .groupBy("department", F.coalesce("failure_bucket", F.lit("unknown")).alias("failure_bucket"))
         .agg(F.count("*").alias("n_problems"))
         .coalesce(1).write.mode("overwrite").parquet(out("failure_timing")))

    # 4. Showcase: the most recent first alerts per department, plus pinned / extra products.
    if want("showcase"):
        recent = (first.withColumn("k", F.row_number().over(
                      Window.partitionBy("department").orderBy(F.col("alert_date").desc(), "parent_asin")))
                  .filter(F.col("k") <= a.per_department)
                  .select("parent_asin", F.lit("recent").alias("why")))
        extra = list(a.pin)
        if a.extra:
            with open(a.extra, encoding="utf-8") as f:
                extra += [line.strip() for line in f if line.strip()]
        picked = recent
        if extra:
            pins = (spark.createDataFrame([(x,) for x in sorted(set(extra))], ["parent_asin"])
                    .join(first.select("parent_asin"), "parent_asin")      # flagged products only
                    .join(recent.select("parent_asin"), "parent_asin", "left_anti")
                    .withColumn("why", F.lit("pinned")))
            picked = recent.unionByName(pins)
        picked.coalesce(1).write.mode("overwrite").parquet(out("showcase"))
    showcase = spark.read.parquet(out("showcase")).select("parent_asin")
    keep = F.broadcast(showcase)

    # 5. Daily history for the showcase products (Table 3 + the 30-day average rating).
    if want("product_history"):
        (detail.join(keep, "parent_asin")
         .select(*TABLE3, F.round("avg_rating_30d", 3).alias("avg_rating_30d"))
         .write.mode("overwrite").parquet(out("product_history")))

    # 6. Title / store of every flagged product.
    if want("products"):
        (products_all.join(first.select("parent_asin"), "parent_asin")
         .select("parent_asin", "department", "product_title", "store")
         .write.mode("overwrite").parquet(out("products")))

    # 7. The showcase products' 1-2 star reviews (at most --vector-reviews each, most helpful first):
    #    what the vector index embeds and the API reads star ratings from. Written as
    #    "reviews_clean" so the API's DATA_DIR/reviews_clean lookups work unchanged.
    if want("reviews_clean"):
        w = Window.partitionBy("parent_asin").orderBy(F.col("helpful_vote").desc(), "review_id")
        (reviews.join(keep, "parent_asin").filter(F.col("rating") <= 2)
         .select("review_id", "parent_asin", "department", "rating", "is_negative", "title", "text",
                 "helpful_vote", "review_date")
         .join(labels.select("review_id", "complaint_type"), "review_id", "left")
         .withColumn("k", F.row_number().over(w)).filter(F.col("k") <= a.vector_reviews).drop("k")
         .coalesce(8).write.mode("overwrite").parquet(out("reviews_clean")))

    # 8. Evidence packets for the showcase products' "What to fix" cards.
    if want("evidence"):
        evidence(spark, a, reviews, labels, detail, first, products_all, keep, out("evidence"))
    spark.stop()


def evidence(spark, a, reviews, labels, detail, first, products_all, keep, path):
    """Everything a card may say about one product, computed from its own reviews."""
    r = (reviews.join(keep, "parent_asin")
         .select("review_id", "parent_asin", "department", "rating", "title", "text", "review_date",
                 "helpful_vote", "verified_purchase"))
    b = r.filter(F.col("rating") <= 2).join(labels, "review_id", "left").cache()

    alert = (first.select("parent_asin", F.col("alert_date").alias("a_date"))
             .join(keep, "parent_asin"))
    at_alert = (detail.join(F.broadcast(alert), "parent_asin")
                .filter(F.col("date") == F.col("a_date"))
                .select("parent_asin", F.col("a_date").alias("alert_date"), "n_reviews_30d", "n_problem_30d", "problem_share_30d",
                        "dept_normal", "own_share", "baseline_share",
                        F.col("avg_rating_to_date").alias("rating_at_alert"),
                        F.col("n_reviews_total").alias("reviews_before_alert")))
    # The rating shoppers saw 90 and 365 days later, and the last day in the data.
    later = detail.join(F.broadcast(alert), "parent_asin").select(
        "parent_asin", "date", "a_date", "avg_rating_to_date", "n_reviews_total")
    def rating_after(days, name):  # noqa: E306
        w = Window.partitionBy("parent_asin").orderBy(F.col("date").desc())
        return (later.filter(F.col("date") <= F.date_add("a_date", days))
                .withColumn("k", F.row_number().over(w)).filter("k = 1")
                .select("parent_asin", F.col("avg_rating_to_date").alias(name)))
    last = (later.withColumn("k", F.row_number().over(Window.partitionBy("parent_asin").orderBy(F.col("date").desc())))
            .filter("k = 1").select("parent_asin", F.col("avg_rating_to_date").alias("rating_last"),
                                    F.col("date").alias("last_review_date"),
                                    F.col("n_reviews_total").alias("reviews_total")))

    # Counts over all of the product's 1-2 star reviews.
    types = (b.groupBy("parent_asin").pivot("complaint_type", PRIORITY + ["other"]).count().fillna(0))
    for t in PRIORITY + ["other"]:
        types = types.withColumnRenamed(t, f"n_{t}")
    q = b.filter(F.col("complaint_type").isin(PROBLEMS))
    w_rank = Window.partitionBy("parent_asin").orderBy(F.col("n").desc(), F.col("k"))
    parts = (q.filter(F.col("failed_part").isNotNull())
             .groupBy("parent_asin", F.col("failed_part").alias("k")).agg(F.count("*").alias("n"))
             .withColumn("r", F.row_number().over(w_rank)).filter("r <= 6")
             .groupBy("parent_asin").agg(F.sort_array(F.collect_list(F.struct(F.col("r"), F.col("k").alias("part"),
                                                                              F.col("n")))).alias("parts")))
    timing = (q.groupBy("parent_asin").agg(
        *[F.sum((F.col("failure_bucket") == x).cast("int")).alias(f"t_{x}")
          for x in ("dead_on_arrival", "early", "durability", "wear_out")],
        F.sum(F.col("failure_days").isNotNull().cast("int")).alias("n_with_days"),
        F.percentile_approx("failure_days", 0.5).alias("median_failure_days")))
    windows = (b.join(F.broadcast(alert), "parent_asin").groupBy("parent_asin").agg(
        F.sum((F.col("complaint_type").isin(PROBLEMS) & (F.col("review_date") <= F.col("a_date"))
               & (F.col("review_date") > F.date_sub("a_date", 30))).cast("int")).alias("problems_30d_before"),
        F.sum((F.col("complaint_type").isin(PROBLEMS) & (F.col("review_date") > F.col("a_date"))
               & (F.col("review_date") <= F.date_add("a_date", 90))).cast("int")).alias("problems_90d_after"),
        F.sum(((F.col("review_date") > F.col("a_date"))
               & (F.col("review_date") <= F.date_add("a_date", 90))).cast("int")).alias("bad_90d_after"),
        F.min(F.when(F.col("complaint_type").isin(PROBLEMS), F.col("review_date"))).alias("first_problem_date")))
    # Fit complaints: too small vs too big (for fit / sizing advice).
    fit = (b.filter(F.col("complaint_type") == "fit").groupBy("parent_asin").agg(
        F.sum(F.lower("text").rlike(r"\b(too small|runs small|too tight|tight|smaller|size up|narrow|short)\b")
              .cast("int")).alias("fit_small"),
        F.sum(F.lower("text").rlike(r"\b(too big|runs big|runs large|too large|loose|bigger|size down|baggy|wide|long)\b")
              .cast("int")).alias("fit_big")))

    # The reviews a card may quote: the most helpful complaint reviews of the main problem types.
    focus = F.col("complaint_type").isin(PRIORITY)
    w_top = Window.partitionBy("parent_asin").orderBy(
        F.col("complaint_type").isin(PROBLEMS).desc(), F.col("helpful_vote").desc(),
        F.length("text").desc(), "review_id")
    top = (b.filter(focus & (F.length("text") >= 40))
           .withColumn("k", F.row_number().over(w_top)).filter(F.col("k") <= a.evidence_reviews)
           .groupBy("parent_asin").agg(F.sort_array(F.collect_list(F.struct(
               F.col("k"), F.substring("review_id", 1, 12).alias("id"),
               F.date_format("review_date", "yyyy-MM-dd").alias("date"), "rating", "complaint_type",
               "failed_part", "failure_days", "helpful_vote", F.substring(F.regexp_replace("title", r"(?i)<br\s*/?>", " "), 1, 160).alias("title"),
               F.substring(F.trim(F.regexp_replace("text", r"(?i)<br\s*/?>|\s+", " ")), 1, 900).alias("text"))))
               .alias("reviews")))

    packet = (alert.select("parent_asin")
              .join(products_all, "parent_asin", "left")
              .join(at_alert, "parent_asin", "left")
              .join(rating_after(90, "rating_90d_after"), "parent_asin", "left")
              .join(rating_after(365, "rating_365d_after"), "parent_asin", "left")
              .join(last, "parent_asin", "left")
              .join(types, "parent_asin", "left")
              .join(parts, "parent_asin", "left")
              .join(timing, "parent_asin", "left")
              .join(windows, "parent_asin", "left")
              .join(fit, "parent_asin", "left")
              .join(top, "parent_asin", "left"))
    packet.coalesce(4).write.mode("overwrite").json(path)
    b.unpersist()


if __name__ == "__main__":
    main()
