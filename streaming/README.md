# Live alert demo (Kafka + Spark Structured Streaming)

Replays old reviews in date order, sped up, and shows products being flagged
as the reviews arrive. Demo only: the main results come from the batch jobs.

```
reviews_clean Parquet --producer.py--> Kafka topic "reviews" (3 partitions, keyed by product)
        |                                        |
        | batch: history before --start          v
        +------------------------------> consumer.py (Spark Structured Streaming)
                                           30-day window per product, watch list, alert rule
                                                 |
                                                 v
                                   MongoDB: product_status, watchlist, alerts,
                                            product_reviews (the 1-2 star reviews)
                                                 |
                                                 v
                                   live_feed.py (terminal) / Rohit's dashboard
```

## Files

| File | What it does |
|---|---|
| `producer.py` | Reads one department from reviews_clean, sorts by `review_ts`, sends each review to Kafka. `--days-per-second 7` plays one week per second. |
| `consumer.py` | Spark job. Reads the history before `--start` once (department normal share, each product's past), then reads the Kafka stream and keeps per-product state with `applyInPandasWithState`. Writes to MongoDB. |
| `alert_rule.py` | The watch list and alert rule, plus its numbers (`RuleConfig`). |
| `live_feed.py` | Prints alerts from MongoDB as they fire. |
| `docker-compose.yml`, `Dockerfile.spark` | Kafka, MongoDB and Spark 3.5.3 in Docker. |

## The rule (same numbers as `alerts/config.py`)

- **Problem review:** `complaint_type` is defect or safety. The consumer runs Tanisha's
  keyword classifier (`classify/rules.py`) on every 1 to 2 star review as it arrives, and on
  the history, so the stream and the batch table use the same definition.
- **Watch list:** a product joins after its first problem review.
- **Alert:** a watched product with at least **10** reviews and **3** problem reviews in the last
  30 days, whose 30-day problem share is at least **2x** its usual share. "Usual" is the
  department's normal share, or the product's own older share if that is higher and it has
  20+ older reviews.
- The alert clears when the share falls back to usual. `alert_date` keeps the first day it fired.

The consumer also stores each product's 1-2 star reviews in `product_reviews`. The dashboard API uses
them to make a "What to fix" card for a product it has never seen. A message with no review id, product,
rating or date is skipped, so one bad message cannot stop the stream.

To change the numbers, edit `RuleConfig` in `alert_rule.py` and `AlertConfig` in `alerts/config.py` together.

## Run it

Needs Docker Desktop and Python 3.10+. Put the team sample (`reviews_sample.parquet`, or the
unzipped `reviews_sample` folder) somewhere local.

Once:

```powershell
cd streaming
copy .env.example .env    # then set SAMPLE_PATH in .env
python -m venv ..\.venv
..\.venv\Scripts\pip install pandas pyarrow kafka-python pymongo
```

Terminal 1, start Kafka, MongoDB and the Spark consumer. Wait for "Start the producer now":

```powershell
docker compose up --build
```

Terminal 2, the live feed:

```powershell
..\.venv\Scripts\python live_feed.py
```

Terminal 3, play the reviews (Beauty_and_Personal_Care, Jan 2022 to Sep 2023, about 90 seconds):

```powershell
..\.venv\Scripts\python producer.py --data C:/path/to/reviews_sample.parquet --days-per-second 7
```

To run again, restart the consumer first (it clears MongoDB and starts from new messages), then
the producer: `docker compose restart spark`. Wait for a **new** "Start the producer now" line, or the
first reviews are missed. Stop everything with `docker compose down`.

## Test run (Dec 8, team sample, Beauty_and_Personal_Care from 2022-01-01)

- Problem review = defect or safety, labelled inside the stream by `classify/rules.py`.
- History before 2022: 2,480 products, department normal problem share 3.4%.
- Stream: 17,033 reviews, 1,190 products, all 17,033 processed.
- 132 products joined the watch list, 32 alerts fired on 15 products.
- The 32 alerts match a plain Python run of `alert_rule.py` over the same reviews exactly
  (same products, same dates), so the Kafka partitions and micro-batches keep each product's
  reviews in order.
- The same 15 products are the ones the batch table (`alerts/product_daily.py`) flags from 2022 on,
  so the live rule and the batch rule agree.

## How the pieces connect

| From | What | Where it is used |
|---|---|---|
| Quincy | Alert numbers (10 reviews, 3 problems, 2x usual) | `RuleConfig` in `alert_rule.py`, same as `alerts/config.py` |
| Tanisha | `complaint_type` per review | `classify/rules.py` runs as a Spark UDF in `consumer.py` |
| Rohit | Live alert feed in the dashboard | The API reads the `bad_reviews` database: start the dashboard with `LIVE_MONGO_URI=mongodb://host.docker.internal:27017` |
