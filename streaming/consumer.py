"""Spark Structured Streaming: read reviews from Kafka, keep a 30-day window per
product, apply the watch list and alert rule, and write results to MongoDB.

1. Batch step (once, at start): read reviews_clean history before --start for
   the department. This gives the department's normal problem share and each
   product's older history, which is what the batch system already knows.
2. Stream step: Kafka topic `reviews` -> per-product state
   (applyInPandasWithState, keyed by parent_asin) -> MongoDB:
     product_status  one document per product (Table 3 columns, latest values)
     watchlist       one document each time a product joins the watch list
     alerts          one document each time an alert fires (live feed)
     product_reviews each product's 1-2 star reviews (history and stream), which the
                     dashboard's "What to fix" card for a new product is made from
     run_info        the run's settings and department normal

Runs inside the `spark` service of docker-compose.yml. See README.md.
"""
import argparse
import json
import uuid

import pandas as pd
from pymongo import MongoClient, UpdateOne
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql import types as T
from pyspark.sql.streaming.state import GroupStateTimeout

import alert_rule as R

REVIEW_SCHEMA = T.StructType([
    T.StructField("review_id", T.StringType()),
    T.StructField("parent_asin", T.StringType()),
    T.StructField("department", T.StringType()),
    T.StructField("product_title", T.StringType()),
    T.StructField("rating", T.IntegerType()),
    T.StructField("title", T.StringType()),
    T.StructField("text", T.StringType()),
    T.StructField("review_ts_ms", T.LongType()),
    T.StructField("complaint_type", T.StringType()),   # filled once Tanisha's classifier runs
])

OUT_SCHEMA = T.StructType([
    T.StructField("kind", T.StringType()),             # status, watch or alert
    T.StructField("parent_asin", T.StringType()),
    T.StructField("department", T.StringType()),
    T.StructField("product_title", T.StringType()),
    T.StructField("date", T.StringType()),
    T.StructField("n_reviews_30d", T.LongType()),
    T.StructField("n_problem_30d", T.LongType()),
    T.StructField("problem_share_30d", T.DoubleType()),
    T.StructField("baseline_share", T.DoubleType()),
    T.StructField("dept_normal", T.DoubleType()),
    T.StructField("on_watchlist", T.BooleanType()),
    T.StructField("watch_date", T.StringType()),
    T.StructField("alert", T.BooleanType()),
    T.StructField("alert_date", T.StringType()),
    T.StructField("n_alerts", T.LongType()),
    T.StructField("last_problem", T.StringType()),
    T.StructField("n_batch_reviews", T.LongType()),
    T.StructField("bad_reviews", T.StringType()),      # JSON list, on status rows only
])
OUT_COLS = [f.name for f in OUT_SCHEMA.fields]


def parse_args():
    p = argparse.ArgumentParser()
    p.add_argument("--kafka", default="kafka:29092")
    p.add_argument("--topic", default="reviews")
    p.add_argument("--mongo", default="mongodb://mongo:27017")
    p.add_argument("--db", default="bad_reviews")
    p.add_argument("--history", required=True, help="reviews_clean Parquet (file or folder)")
    p.add_argument("--department", default="Beauty_and_Personal_Care")
    p.add_argument("--start", default="2022-01-01", help="same --start as the producer")
    p.add_argument("--trigger", default="2 seconds")
    return p.parse_args()


def complaint_type_udf():
    """Tanisha's keyword classifier (classify/rules.py) as a Spark UDF.

    Only 1 to 2 star reviews are labelled, like reviews_labeled (Table 2);
    everything else is "none". If rules.py is not shipped with the job the
    UDF is None and the rule falls back to 1 to 2 stars.
    """
    try:
        import rules  # noqa: F401  (shipped with --py-files)
    except ImportError:
        return None

    def label(text, department, title, rating):
        if rating is None or rating > 2:
            return "none"
        import rules as _rules
        return _rules.label_review(text or "", department, title)["complaint_type"]

    return F.udf(label, T.StringType())


REVIEW_FIELDS = ["review_id", "parent_asin", "department", "rating", "title", "text", "review_date", "complaint_type"]


def load_history(spark, a, label):
    """Batch step: department normal share and per-product history before --start."""
    hist = (spark.read.parquet(a.history)
            .where((F.col("department") == a.department)
                   & (F.col("review_ts") < F.to_timestamp(F.lit(a.start)))))
    if label is None:
        problem = F.col("rating") <= 2
    else:
        hist = hist.withColumn("complaint_type", label("text", "department", "title", "rating")).cache()
        problem = F.col("complaint_type").isin(sorted(R.PROBLEM_TYPES))
    dept_normal = hist.agg(F.avg(problem.cast("double"))).first()[0]
    rows = (hist.groupBy("parent_asin")
            .agg(F.count("*").alias("n"),
                 F.sum(problem.cast("int")).alias("p"),
                 F.min(F.when(problem, F.to_date("review_ts"))).alias("first_problem"))
            .collect())
    seed = {r.parent_asin: (int(r.n), int(r.p), r.first_problem.isoformat() if r.first_problem else None)
            for r in rows}
    bad = (hist.where("rating <= 2").withColumn("review_date", F.date_format("review_ts", "yyyy-MM-dd")))
    if label is None:
        bad = bad.withColumn("complaint_type", F.lit(None).cast("string"))
    return (dept_normal if dept_normal is not None else 0.15), seed, bad.select(*REVIEW_FIELDS, "helpful_vote")


def bad_reviews_json(pdf):
    """This batch's 1-2 star reviews of one product, as JSON."""
    bad = pdf[pdf["rating"] <= 2].copy()
    bad["review_date"] = pd.to_datetime(bad["review_ts"]).dt.strftime("%Y-%m-%d")
    return bad[REVIEW_FIELDS].to_json(orient="records") if len(bad) else None


def make_state_fn(dept_normal, seed, cfg):
    def fn(key, pdfs, state):
        asin = key[0]
        if state.exists:
            st = json.loads(state.get[0])
        else:
            st = R.new_state(*seed.get(asin, (0, 0, None)))
        pdf = pd.concat(list(pdfs)).sort_values("review_ts")
        events = R.update(st, pdf.to_dict("records"), dept_normal, cfg)
        state.update((json.dumps(st),))
        rows = events + [R.row("status", st, dept_normal, cfg)]
        out = pd.DataFrame(rows)
        out["parent_asin"] = asin
        out["n_batch_reviews"] = len(pdf)
        out["bad_reviews"] = [bad_reviews_json(pdf) if r["kind"] == "status" else None for r in rows]
        yield out[OUT_COLS]
    return fn


def make_sink(db):
    totals = {"reviews": 0, "alerts": 0, "watch": 0}

    def sink(batch_df, batch_id):
        rows = [r.asDict() for r in batch_df.collect()]
        if not rows:
            return
        status = [r for r in rows if r["kind"] == "status"]
        watch = sorted((r for r in rows if r["kind"] == "watch"), key=lambda r: r["date"])
        alerts = sorted((r for r in rows if r["kind"] == "alert"), key=lambda r: r["date"])
        db.product_status.bulk_write([
            UpdateOne({"parent_asin": r["parent_asin"]},
                      {"$set": {k: v for k, v in r.items() if k not in ("kind", "n_batch_reviews", "bad_reviews")}},
                      upsert=True)
            for r in status])
        bad = [x for r in status if r["bad_reviews"] for x in json.loads(r["bad_reviews"])]
        if bad:      # upsert: Spark may run a batch twice after a failure
            db.product_reviews.bulk_write(
                [UpdateOne({"review_id": x["review_id"]}, {"$set": x}, upsert=True) for x in bad], ordered=False)
        watch, alerts = ([{k: v for k, v in r.items() if k != "bad_reviews"} for r in rows_] for rows_ in (watch, alerts))
        if watch:
            db.watchlist.insert_many([dict(r, batch_id=batch_id) for r in watch])
        if alerts:
            db.alerts.insert_many([dict(r, batch_id=batch_id) for r in alerts])

        n = sum(r["n_batch_reviews"] for r in status)
        totals["reviews"] += n
        totals["watch"] += len(watch)
        totals["alerts"] += len(alerts)
        last_day = max(r["date"] for r in status)
        print(f"[batch {batch_id}] up to {last_day}: {n:,} reviews, {len(status):,} products, "
              f"+{len(watch)} watch, +{len(alerts)} alerts "
              f"(total {totals['reviews']:,} reviews, {totals['alerts']} alerts)", flush=True)
        for r in alerts:
            print(f"   ALERT {r['date']}  {r['parent_asin']}  "
                  f"{r['n_problem_30d']}/{r['n_reviews_30d']} problem reviews in 30 days "
                  f"({r['problem_share_30d']:.0%} vs usual {r['baseline_share']:.0%})  "
                  f"{(r['product_title'] or '')[:60]}", flush=True)
    return sink


def main():
    a = parse_args()
    cfg = R.DEFAULT
    spark = (SparkSession.builder.appName("bad-reviews-stream")
             .config("spark.sql.shuffle.partitions", "4")
             .config("spark.sql.session.timeZone", "UTC")
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")

    label = complaint_type_udf()
    problem_rule = ("complaint_type in " + ", ".join(sorted(R.PROBLEM_TYPES)) + " (classify/rules.py)"
                    if label is not None else "1-2 stars (rules.py not shipped)")
    print(f"Problem review = {problem_rule}", flush=True)
    dept_normal, seed, old_bad = load_history(spark, a, label)
    print(f"History before {a.start} for {a.department}: {len(seed):,} products, "
          f"department normal problem share {dept_normal:.1%}", flush=True)

    db = MongoClient(a.mongo)[a.db]
    for name in ("product_status", "watchlist", "alerts", "run_info", "product_reviews"):
        db[name].drop()
    db.product_status.create_index("parent_asin", unique=True)
    db.product_reviews.create_index("review_id", unique=True)
    db.product_reviews.create_index("parent_asin")
    db.product_reviews.create_index([("department", 1), ("complaint_type", 1)])
    chunk = []
    for r in old_bad.dropDuplicates(["review_id"]).toLocalIterator():
        chunk.append(r.asDict())
        if len(chunk) == 5000:
            db.product_reviews.insert_many(chunk)
            chunk = []
    if chunk:
        db.product_reviews.insert_many(chunk)
    db.run_info.insert_one({"department": a.department, "start": a.start,
                            "dept_normal": dept_normal, "products_in_history": len(seed),
                            "rule": {**cfg.__dict__, "problem": problem_rule}})

    reviews = (spark.readStream.format("kafka")
               .option("kafka.bootstrap.servers", a.kafka)
               .option("subscribe", a.topic)
               .option("startingOffsets", "latest")
               .option("failOnDataLoss", "false")
               .load()
               .select(F.from_json(F.col("value").cast("string"), REVIEW_SCHEMA).alias("r"))
               .select("r.*")
               .withColumn("review_ts", F.timestamp_millis("review_ts_ms"))
               # One broken message must not stop the feed: skip anything without these fields.
               .dropna(subset=["review_id", "parent_asin", "rating", "review_ts"]))
    if label is not None:
        # Classify each review as it arrives, unless the producer already sent a label.
        reviews = reviews.withColumn(
            "complaint_type",
            F.coalesce(F.col("complaint_type"), label("text", "department", "title", "rating")))

    results = reviews.groupBy("parent_asin").applyInPandasWithState(
        make_state_fn(dept_normal, seed, cfg), OUT_SCHEMA, "state string",
        "append", GroupStateTimeout.NoTimeout)

    query = (results.writeStream
             .outputMode("append")
             .foreachBatch(make_sink(db))
             .option("checkpointLocation", f"/tmp/checkpoints/{uuid.uuid4().hex}")
             .trigger(processingTime=a.trigger)
             .start())
    print(f"Listening on Kafka topic '{a.topic}'. Start the producer now.", flush=True)
    query.awaitTermination()


if __name__ == "__main__":
    main()
