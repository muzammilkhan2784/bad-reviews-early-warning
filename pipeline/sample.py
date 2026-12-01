"""Write a small sample of the clean reviews for the team to build on.

The sample keeps WHOLE PRODUCTS: it picks a random set of products and keeps
every review for each of them. A plain random sample of reviews would leave
most products with one or two reviews, which breaks the 30-day alert rule.

Usage:
    spark-submit sample.py <clean_path> <out_path> [product_fraction]

Example (NYU Dataproc):
    spark-submit sample.py \
        /user/mp7654_nyu_edu/project/clean/reviews \
        /user/mp7654_nyu_edu/project/sample/reviews_sample 0.003
"""
import sys

from pyspark.sql import SparkSession, functions as F

src = sys.argv[1] if len(sys.argv) > 1 else "data/clean/reviews"
dst = sys.argv[2] if len(sys.argv) > 2 else "data/sample/reviews_sample"
fraction = float(sys.argv[3]) if len(sys.argv) > 3 else 0.003

spark = SparkSession.builder.appName("sample").getOrCreate()
spark.sparkContext.setLogLevel("WARN")

df = spark.read.parquet(src)

# Hash the product ID into 0..9999 and keep the products below the cut.
# The same products are picked every time this runs.
cut = int(round(fraction * 10000))
sample = df.filter(F.pmod(F.xxhash64("parent_asin"), F.lit(10000)) < cut)

sample.coalesce(1).write.mode("overwrite").parquet(dst)

s = spark.read.parquet(dst)
n = s.count()
p = s.select("parent_asin").distinct().count()
print(f"RESULT sample reviews={n:,} products={p:,} product_fraction={fraction}")
for row in s.groupBy("department").count().orderBy("department").collect():
    print(f"RESULT   {row['department']}: {row['count']:,}")
spark.stop()
