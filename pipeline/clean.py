"""Clean one Amazon Reviews 2023 department and write it as Parquet.

Usage:
    spark-submit clean.py <Dept> <raw_root> <out_path>

Example (NYU Dataproc):
    spark-submit clean.py All_Beauty \
        /user/mp7654_nyu_edu/project/raw \
        /user/mp7654_nyu_edu/project/clean/reviews

Input  : <raw_root>/<Dept>/<Dept>.jsonl.gz  and  <raw_root>/<Dept>/meta_<Dept>.jsonl.gz
Output : <out_path>/department=<Dept>/year=<YYYY>/*.parquet
         Columns follow docs/columns.md (table reviews_clean).
"""
import sys
import time

from pyspark.sql import SparkSession, functions as F, types as T

dept = sys.argv[1]
raw_root = sys.argv[2] if len(sys.argv) > 2 else "data/raw"
out = sys.argv[3] if len(sys.argv) > 3 else "data/clean/reviews"
raw = f"{raw_root}/{dept}"

spark = (
    SparkSession.builder.appName(f"clean-{dept}")
    # Re-running one department replaces only that department's folders.
    .config("spark.sql.sources.partitionOverwriteMode", "dynamic")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("WARN")

# Fixed schemas: faster than letting Spark guess, and the types never drift.
review_schema = T.StructType([
    T.StructField("rating", T.DoubleType()),
    T.StructField("title", T.StringType()),
    T.StructField("text", T.StringType()),
    T.StructField("asin", T.StringType()),
    T.StructField("parent_asin", T.StringType()),
    T.StructField("user_id", T.StringType()),
    T.StructField("timestamp", T.LongType()),          # milliseconds since 1970
    T.StructField("helpful_vote", T.LongType()),
    T.StructField("verified_purchase", T.BooleanType()),
])
meta_schema = T.StructType([
    T.StructField("parent_asin", T.StringType()),
    T.StructField("title", T.StringType()),
    T.StructField("store", T.StringType()),
    T.StructField("main_category", T.StringType()),
    T.StructField("price", T.StringType()),            # number, text or missing: read as text
])

t0 = time.time()
reviews_raw = spark.read.schema(review_schema).json(f"{raw}/{dept}.jsonl*")
meta_raw = spark.read.schema(meta_schema).json(f"{raw}/meta_{dept}.jsonl*")
n_raw = reviews_raw.count()

reviews = (
    reviews_raw
    .withColumn("review_ts", (F.col("timestamp") / 1000).cast("timestamp"))
    .withColumn("review_date", F.to_date("review_ts"))
    .withColumn("year", F.year("review_ts"))
    .withColumn("month", F.month("review_ts"))
    .withColumn("rating", F.col("rating").cast("int"))
    .withColumn("text", F.trim(F.coalesce(F.col("text"), F.lit(""))))
    .withColumn("title", F.coalesce(F.col("title"), F.lit("")))
    .filter(F.col("parent_asin").isNotNull())
    .filter(F.length("text") > 0)                      # we need the words
    .filter(F.col("rating").between(1, 5))
    .filter(F.col("year").between(1996, 2023))         # the dataset's real range
    .dropDuplicates(["user_id", "parent_asin", "timestamp", "text"])
    .withColumn("review_id", F.sha2(F.concat_ws(
        "|", "user_id", "parent_asin", F.col("timestamp").cast("string"), "text"), 256))
    .withColumn("text_len", F.length("text"))
    .withColumn("is_negative", F.col("rating") <= 2)
    .withColumn("department", F.lit(dept))
)

meta = (
    meta_raw
    .select("parent_asin",
            F.col("title").alias("product_title"),
            "store",
            "main_category",
            F.regexp_replace("price", "[^0-9.]", "").alias("price_txt"))
    .withColumn("price", F.when(F.col("price_txt") != "", F.col("price_txt").cast("double")))
    .drop("price_txt")
    .dropDuplicates(["parent_asin"])
)

clean = reviews.join(meta, "parent_asin", "left")

# Trust score, 0 to 1:
#   50% verified purchase
#   30% helpful votes (log scale, 20+ votes = full marks)
#   20% text length   (200+ characters = full marks)
clean = clean.withColumn("trust_score", F.round(
    0.5 * F.coalesce(F.col("verified_purchase").cast("int"), F.lit(0))
    + 0.3 * F.least(F.log1p(F.coalesce(F.col("helpful_vote"), F.lit(0))) / F.log1p(F.lit(20)), F.lit(1.0))
    + 0.2 * F.least(F.col("text_len") / F.lit(200), F.lit(1.0)), 3))

cols = ["review_id", "parent_asin", "asin", "user_id", "department", "main_category",
        "product_title", "store", "price", "rating", "is_negative", "title", "text",
        "text_len", "review_date", "review_ts", "year", "month",
        "verified_purchase", "helpful_vote", "trust_score"]

# One group of files per year, at most 1M reviews per file: few, large files.
(clean.select(cols)
      .repartition(64, "year", "month")
      .write.mode("overwrite")
      .option("maxRecordsPerFile", 1_000_000)
      .partitionBy("department", "year")
      .parquet(out))

# Read back what we wrote and report the numbers for docs/data_notes.md.
written = spark.read.parquet(out).filter(F.col("department") == dept)
s = written.agg(
    F.count("*").alias("n"),
    F.sum(F.col("product_title").isNotNull().cast("int")).alias("matched"),
    F.sum(F.col("is_negative").cast("int")).alias("neg"),
    F.countDistinct("parent_asin").alias("products"),
    F.min("review_date").alias("first"),
    F.max("review_date").alias("last"),
).first()

print(f"RESULT [{dept}] raw={n_raw:,} clean={s['n']:,} dropped={n_raw - s['n']:,}")
print(f"RESULT [{dept}] products={s['products']:,} matched_to_product_info={s['matched'] / s['n']:.1%}")
print(f"RESULT [{dept}] negative_1_2_star={s['neg'] / s['n']:.1%} dates={s['first']}..{s['last']}")
print(f"RESULT [{dept}] seconds={time.time() - t0:.0f}")
spark.stop()
