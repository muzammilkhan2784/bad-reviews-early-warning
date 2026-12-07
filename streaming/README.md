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
                                   MongoDB: product_status, watchlist, alerts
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

## The rule (stand-in numbers until Quincy's are final)

- **Problem review:** `complaint_type` is defect, safety, fake or expired. Until Tanisha's
  classifier output is in the stream, any 1 to 2 star review counts.
- **Watch list:** a product joins after its first problem review.
- **Alert:** a watched product with at least **5** reviews and **3** problem reviews in the last
  30 days, whose 30-day problem share is at least **2x** its usual share. "Usual" is the
  department's normal share, or the product's own older share if that is higher and it has
  20+ older reviews.
- The alert clears when the share falls back to usual. `alert_date` keeps the first day it fired.

To change the numbers, edit `RuleConfig` in `alert_rule.py`.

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
the producer: `docker compose restart spark`. Stop everything with `docker compose down`.

## Test run (Dec 6, team sample, Beauty_and_Personal_Care from 2022-01-01)

- History before 2022: 2,480 products, department normal problem share 16.0%.
- Stream: 17,033 reviews, 1,190 products, all 17,033 processed.
- 316 products joined the watch list, 89 alerts fired.
- The 89 alerts match a plain Python run of `alert_rule.py` over the same reviews exactly
  (same products, same dates), so the Kafka partitions and micro-batches keep each product's
  reviews in order.

## Still to plug in

| From | What | Where it goes |
|---|---|---|
| Quincy | Final alert numbers (minimum reviews, how far above usual) | `RuleConfig` in `alert_rule.py` |
| Rohit | MongoDB database and collection names the dashboard reads | `--db` in `consumer.py`, collection names in `make_sink` |
| Tanisha | `complaint_type` per review | Add it to the producer message; the consumer already reads it |
