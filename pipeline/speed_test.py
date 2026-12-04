"""Speed test: the same question asked of raw JSON and of clean Parquet.

Question: for each department, how many reviews, how many are 1-2 stars,
and what is the average rating?

Runs three timed tests:
  1. raw gzipped JSON, one department
  2. clean Parquet, the same department
  3. clean Parquet, all five departments

Why the gap is big: a .jsonl.gz file cannot be split, so one CPU core must
unzip and parse the whole file. Parquet is split into many column files, so
every core works at once and only the columns the question needs are read.

Usage:
    spark-submit speed_test.py <raw_root> <clean_path> <dept>
"""
import sys
import time

from pyspark.sql import SparkSession, functions as F, types as T

raw_root, clean_path, dept = sys.argv[1], sys.argv[2], sys.argv[3]

spark = SparkSession.builder.appName("speed-test").getOrCreate()
spark.sparkContext.setLogLevel("WARN")


def question(df):
    return (df.groupBy("department")
              .agg(F.count("*").alias("reviews"),
                   F.sum((F.col("rating") <= 2).cast("int")).alias("bad"),
                   F.round(F.avg("rating"), 3).alias("avg_rating"))
              .orderBy("department")
              .collect())


def timed(label, make_df):
    t0 = time.time()
    rows = question(make_df())
    secs = time.time() - t0
    print(f"RESULT {label}: {secs:.1f} seconds")
    for r in rows:
        print(f"RESULT    {r['department']}: reviews={r['reviews']:,} bad={r['bad']:,} avg={r['avg_rating']}")
    return secs


schema = T.StructType([T.StructField("rating", T.DoubleType())])

json_secs = timed(
    f"1. raw JSON, {dept}",
    lambda: spark.read.schema(schema).json(f"{raw_root}/{dept}/{dept}.jsonl.gz")
                 .withColumn("department", F.lit(dept)))

parquet_secs = timed(
    f"2. Parquet, {dept}",
    lambda: spark.read.parquet(clean_path).filter(F.col("department") == dept))

all_secs = timed(
    "3. Parquet, all 5 departments",
    lambda: spark.read.parquet(clean_path).filter(F.col("department") != "All_Beauty"))

print(f"RESULT Parquet is {json_secs / parquet_secs:.0f}x faster than raw JSON for {dept}")
print(f"RESULT All 5 departments on Parquet took {all_secs:.1f}s vs {json_secs:.1f}s for one department on JSON")
spark.stop()
