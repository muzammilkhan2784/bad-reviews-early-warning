"""Export the text of every 1-2 star review as tab-separated lines for Hadoop Streaming.

Output line format:  <department> TAB <review title + text, one line, no tabs>

Usage:
    spark-submit export_negatives.py <clean_path> <out_path>

Example (NYU Dataproc):
    spark-submit export_negatives.py \
        /user/mp7654_nyu_edu/project/clean/reviews \
        /user/mp7654_nyu_edu/project/mr/neg_text
"""
import sys

from pyspark.sql import SparkSession, functions as F

src, dst = sys.argv[1], sys.argv[2]

spark = SparkSession.builder.appName("export-negatives").getOrCreate()
spark.sparkContext.setLogLevel("WARN")

neg = (spark.read.parquet(src)
       .filter(F.col("is_negative") & (F.col("department") != "All_Beauty"))
       .select(F.concat_ws("\t", "department",
                           F.regexp_replace(F.concat_ws(" ", "title", "text"), r"[\t\r\n]+", " "))
               .alias("value")))

neg.repartition(200).write.mode("overwrite").text(dst)
print(f"RESULT negative reviews exported={spark.read.text(dst).count():,}")
spark.stop()
