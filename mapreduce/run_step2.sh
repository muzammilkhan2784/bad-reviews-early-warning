#!/usr/bin/env bash
# Step 2 on NYU Dataproc: MapReduce word counts on bad reviews, then the speed test.
# Run from the home folder after unpacking step2.tar.gz:
#     nohup bash step2/run_step2.sh > step2.log 2>&1 &
# Results land in ~/results/. Progress lines go to ~/results/status.txt.

set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
ME="/user/$(whoami)"
CLEAN="$ME/project/clean/reviews"
RAW="$ME/project/raw"
NEG="$ME/project/mr/neg_text"
OUT="$ME/project/mr/word_counts"
RES="$HOME/results"
mkdir -p "$RES"
STATUS="$RES/status.txt"
: > "$STATUS"
say() { echo "$(date '+%H:%M:%S') $*" | tee -a "$STATUS"; }

say "START step 2"

# 1. Spark: pull the text of every 1-2 star review into plain text for Hadoop Streaming.
say "1/4 exporting bad reviews (Spark)"
spark-submit --deploy-mode client "$HERE/export_negatives.py" "$CLEAN" "$NEG" \
    2> "$RES/export.log" | grep RESULT | tee -a "$STATUS"
[ "${PIPESTATUS[0]}" -eq 0 ] || { say "FAILED at export, see results/export.log"; exit 1; }

# 2. Hadoop Streaming MapReduce: count words and phrases per department.
say "2/4 MapReduce word count (Hadoop Streaming)"
JAR=$(ls /usr/lib/hadoop-mapreduce/hadoop-streaming*.jar /usr/lib/hadoop/hadoop-streaming*.jar \
         /usr/lib/hadoop*/*/hadoop-streaming*.jar 2>/dev/null | head -1)
[ -n "$JAR" ] || { say "FAILED: hadoop-streaming jar not found"; exit 1; }
hdfs dfs -rm -r -f -skipTrash "$OUT" > /dev/null 2>&1
T0=$(date +%s)
hadoop jar "$JAR" \
    -D mapreduce.job.name="bad-review-word-count" \
    -D mapreduce.job.reduces=20 \
    -files "$HERE/mapper.py,$HERE/reducer.py" \
    -mapper "python3 mapper.py" \
    -reducer "python3 reducer.py" \
    -input "$NEG" \
    -output "$OUT" > "$RES/mapreduce.log" 2>&1
[ $? -eq 0 ] || { say "FAILED at MapReduce, see results/mapreduce.log"; exit 1; }
say "RESULT MapReduce took $(( $(date +%s) - T0 )) seconds"

# 3. Top 50 words and phrases per department.
say "3/4 picking the top 50 per department"
hdfs dfs -cat "$OUT/part-*" | python3 "$HERE/top_words.py" "$RES/top_words.tsv" 50 | tee -a "$STATUS"

# 4. Speed test: raw JSON vs Parquet.
say "4/4 speed test (Spark)"
spark-submit --deploy-mode client "$HERE/speed_test.py" "$RAW" "$CLEAN" Toys_and_Games \
    2> "$RES/speed.log" | grep RESULT | tee "$RES/speed_test.txt" | tee -a "$STATUS"

# Storage sizes for the report.
{
  echo "Raw gzipped JSON (per department):"; hdfs dfs -du -h "$RAW"
  echo; echo "Clean Parquet (per department):"; hdfs dfs -du -h "$CLEAN"
  echo; echo "Totals:"; hdfs dfs -du -s -h "$RAW" "$CLEAN"
} > "$RES/sizes.txt" 2>&1

say "DONE. Files: results/top_words.tsv, results/speed_test.txt, results/sizes.txt"
