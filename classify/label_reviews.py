"""Label every 1-2 star review with the word lists (rules.py), one department at a time.

Script version of 01_label_reviews.ipynb for the full data (the notebook needs
Jupyter and was written for the sample).

Usage (paths can be local or HDFS):
    spark-submit --py-files classify/rules.py classify/label_reviews.py \
        --input  <reviews_clean>  --output <reviews_labeled>  --results <folder for CSVs>

Output: <output>/department=<Dept>/*.parquet with the 6 columns of Table 2 in
docs/columns.md (review_id, complaint_type, owner, failure_days,
failure_bucket, failed_part). One folder per department: a finished department
is skipped when the job is run again (use --force to redo it).
"""
import argparse
import os
import time

from pyspark.sql import SparkSession, functions as F, types as T

PRACTICE_DEPT = "All_Beauty"

OUT_SCHEMA = T.StructType([
    T.StructField("review_id", T.StringType()),
    T.StructField("complaint_type", T.StringType()),
    T.StructField("owner", T.StringType()),
    T.StructField("failure_days", T.IntegerType()),
    T.StructField("failure_bucket", T.StringType()),
    T.StructField("failed_part", T.StringType()),
])
COLS = [f.name for f in OUT_SCHEMA.fields]


def label_batches(batches):
    """Runs on the workers: label each batch of reviews with rules.label_review."""
    import pandas as pd
    import rules
    for pdf in batches:
        rows = [rules.label_review(t, d, ti) for t, d, ti in zip(pdf["text"], pdf["department"], pdf["title"])]
        out = pd.DataFrame(rows, columns=COLS[1:])
        out.insert(0, "review_id", pdf["review_id"].values)
        out["failure_days"] = out["failure_days"].astype("Int32")
        yield out


def exists(spark, path):
    jvm = spark.sparkContext._jvm
    p = jvm.org.apache.hadoop.fs.Path(path)
    return p.getFileSystem(spark.sparkContext._jsc.hadoopConfiguration()).exists(p)


def summaries(spark, output, results):
    """The small CSVs the report and dashboard use (same files as notebook 01)."""
    import pandas as pd
    os.makedirs(results, exist_ok=True)
    counts = (spark.read.parquet(output)
              .groupBy("department", "complaint_type", "owner", "failure_bucket", "failed_part")
              .count().toPandas())

    by_type = counts.groupby(["complaint_type", "owner"], dropna=False)["count"].sum().reset_index(name="n")
    by_type = by_type.sort_values("n", ascending=False)
    by_type["pct"] = (100 * by_type.n / by_type.n.sum()).round(1)
    by_type.to_csv(f"{results}/complaint_types.csv", index=False)

    dept_type = counts.pivot_table(index="department", columns="complaint_type", values="count",
                                   aggfunc="sum", fill_value=0)
    (100 * dept_type.div(dept_type.sum(axis=1), axis=0)).round(1).to_csv(
        f"{results}/complaint_types_by_department.csv")

    q = counts[counts.complaint_type.isin(["defect", "safety"])]
    buckets = q.pivot_table(index="department", columns="failure_bucket", values="count",
                            aggfunc="sum", fill_value=0)
    order = ["dead_on_arrival", "early", "durability", "wear_out", "unknown"]
    buckets = buckets[[c for c in order if c in buckets.columns]]
    known = buckets.drop(columns="unknown", errors="ignore")
    timing = (100 * known.div(known.sum(axis=1), axis=0)).round(1)
    timing["share_with_timing_%"] = (100 * known.sum(axis=1) / buckets.sum(axis=1)).round(1)
    timing.to_csv(f"{results}/failure_timing_by_department.csv")

    parts = (counts[counts.failed_part.notna()]
             .groupby(["department", "failed_part"])["count"].sum().reset_index(name="n"))
    parts["rk"] = parts.groupby("department")["n"].rank(method="first", ascending=False).astype(int)
    parts[parts.rk <= 8].sort_values(["department", "rk"]).to_csv(
        f"{results}/top_failed_parts.csv", index=False)
    print(by_type.to_string(index=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", required=True, help="reviews_clean (Parquet, partitioned by department)")
    ap.add_argument("--output", required=True, help="reviews_labeled folder to write")
    ap.add_argument("--results", help="folder for the summary CSVs (skipped if not given)")
    ap.add_argument("--departments", help="comma-separated list (default: every department in the input)")
    ap.add_argument("--force", action="store_true", help="relabel departments that are already done")
    ap.add_argument("--summary-only", action="store_true", help="only rebuild the summary CSVs")
    a = ap.parse_args()

    spark = (SparkSession.builder.appName("label-reviews")
             .config("spark.sql.execution.arrow.pyspark.enabled", "true")
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")
    import rules  # noqa: F401  (shipped with --py-files; fail early if missing)

    reviews = spark.read.parquet(a.input)
    if a.departments:
        depts = [d.strip() for d in a.departments.split(",") if d.strip()]
    else:
        depts = sorted(r[0] for r in reviews.select("department").distinct().collect()
                       if r[0] != PRACTICE_DEPT)

    for dept in ([] if a.summary_only else depts):
        out = f"{a.output}/department={dept}"
        if exists(spark, f"{out}/_SUCCESS") and not a.force:
            print(f"RESULT [{dept}] already labeled, skipped")
            continue
        t0 = time.time()
        bad = (reviews.filter((F.col("department") == dept) & (F.col("rating") <= 2))
               .select("review_id", "department", "title", "text"))
        bad.mapInPandas(label_batches, schema=OUT_SCHEMA).write.mode("overwrite").parquet(out)
        n = spark.read.parquet(out).count()
        print(f"RESULT [{dept}] labeled={n:,} seconds={time.time() - t0:.0f}", flush=True)

    if a.results:
        summaries(spark, a.output, a.results)
    spark.stop()


if __name__ == "__main__":
    main()
