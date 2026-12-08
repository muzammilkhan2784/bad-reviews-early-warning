"""Replay clean reviews into Kafka in date order, sped up.

Reads Table 1 (reviews_clean) Parquet for one department, sorts by review_ts,
and sends each review as JSON to the Kafka topic `reviews`, keyed by
parent_asin so every product's reviews stay in order on one partition.

Example (laptop, after `docker compose up`):
  python producer.py --data /path/to/reviews_sample.parquet \
      --department Beauty_and_Personal_Care --start 2022-01-01 --days-per-second 7
"""
import argparse
import json
import time

import pandas as pd
from kafka import KafkaProducer

COLS = ["review_id", "parent_asin", "department", "product_title", "rating",
        "title", "text", "review_ts"]


def parse_args():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", required=True, help="reviews_clean Parquet file or folder")
    p.add_argument("--department", default="Beauty_and_Personal_Care")
    p.add_argument("--start", default="2022-01-01", help="first review day to send (YYYY-MM-DD)")
    p.add_argument("--end", default=None, help="stop before this day (YYYY-MM-DD)")
    p.add_argument("--days-per-second", type=float, default=7.0,
                   help="simulated days per real second (7 = one week per second)")
    p.add_argument("--kafka", default="localhost:9092")
    p.add_argument("--topic", default="reviews")
    return p.parse_args()


def main():
    a = parse_args()
    df = pd.read_parquet(a.data, columns=COLS, filters=[("department", "==", a.department)])
    start = pd.Timestamp(a.start)
    df = df[df["review_ts"] >= start]
    if a.end:
        df = df[df["review_ts"] < pd.Timestamp(a.end)]
    df = df.sort_values("review_ts").reset_index(drop=True)
    if df.empty:
        raise SystemExit(f"No reviews for {a.department} from {a.start}")

    last = df["review_ts"].iloc[-1]
    days = (last.normalize() - start).days + 1
    print(f"{len(df):,} reviews, {df['parent_asin'].nunique():,} products, "
          f"{a.start} to {last.date()} ({days} days). "
          f"At {a.days_per_second:g} days/s this takes about {days / a.days_per_second:.0f} s.")

    producer = KafkaProducer(
        bootstrap_servers=a.kafka,
        key_serializer=lambda k: k.encode("utf-8"),
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        linger_ms=20,
    )

    t0 = time.monotonic()
    sent = 0
    shown_month = None
    df["day"] = df["review_ts"].dt.normalize()
    for day, g in df.groupby("day", sort=True):
        wait = t0 + (day - start).days / a.days_per_second - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        for r in g.itertuples(index=False):
            producer.send(a.topic, key=r.parent_asin, value={
                "review_id": r.review_id,
                "parent_asin": r.parent_asin,
                "department": r.department,
                "product_title": (r.product_title or "")[:150],
                "rating": int(r.rating),
                "title": (r.title or "")[:150],
                "text": (r.text or "")[:1500],
                "review_ts_ms": int(r.review_ts.value // 1_000_000),
            })
        sent += len(g)
        month = day.strftime("%Y-%m")
        if month != shown_month:
            shown_month = month
            print(f"  {day.date()}  sent {sent:,} reviews")
    producer.flush()
    print(f"Done: sent {sent:,} reviews in {time.monotonic() - t0:.0f} s.")


if __name__ == "__main__":
    main()
