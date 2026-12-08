"""Stand-in reviews_labeled for the sample, so the backtest can use defect + safety
before Tanisha's official table exists.

Runs Tanisha's classify/rules.py unchanged (same call as classify/01_label_reviews.ipynb,
without Spark). Only for local testing on the sample: the real table comes from her
notebook on the cluster.

    .venv/bin/python alerts/label_sample.py --input reviews_sample --output data/reviews_labeled
"""
import argparse
import os
import sys
import time

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "classify"))
import rules  # noqa: E402

COLS = ["review_id", "complaint_type", "owner", "failure_days", "failure_bucket", "failed_part"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input", default="reviews_sample")
    p.add_argument("--output", default="data/reviews_labeled")
    a = p.parse_args()

    t0 = time.time()
    df = pd.read_parquet(a.input, columns=["review_id", "department", "rating", "title", "text"])
    bad = df[(df.rating <= 2) & (df.department != "All_Beauty")]
    rows = [rules.label_review(t, d, ti) for t, d, ti in zip(bad.text, bad.department, bad.title)]
    out = pd.DataFrame(rows)
    out.insert(0, "review_id", bad.review_id.values)
    out["failure_days"] = out["failure_days"].astype("Int32")
    os.makedirs(a.output, exist_ok=True)
    out[COLS].to_parquet(os.path.join(a.output, "part-0.parquet"), index=False)

    print(f"RESULT {len(out):,} bad reviews labelled in {time.time() - t0:.0f} s -> {a.output}")
    print(out.complaint_type.value_counts(normalize=True).mul(100).round(1).to_string())


if __name__ == "__main__":
    main()
