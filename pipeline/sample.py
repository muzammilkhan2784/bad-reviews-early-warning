"""Write a small random sample of the clean reviews for the team to build on.

Usage:
    spark-submit sample.py <clean_path> <out_path> [fraction]

Example (NYU Dataproc):
    spark-submit sample.py \
        /user/mp7654_nyu_edu/project/clean/reviews \
        /user/mp7654_nyu_edu/project/sample/reviews_5pct 0.05
"""
import sys

from pyspark.sql import SparkSession

src = sys.argv[1] if len(sys.argv) > 1 else "data/clean/reviews"
dst = sys.argv[2] if len(sys.argv) > 2 else "data/sample/reviews_5pct"
fraction = float(sys.argv[3]) if len(sys.argv) > 3 else 0.05

spark = SparkSession.builder.appName("sample").getOrCreate()
spark.sparkContext.setLogLevel("WARN")

df = spark.read.parquet(src)
# seed=42 so everyone gets the same sample if this is re-run
sample = df.sample(fraction=fraction, seed=42)
sample.coalesce(1).write.mode("overwrite").parquet(dst)

print(f"RESULT sample rows={spark.read.parquet(dst).count():,} fraction={fraction}")
spark.stop()
