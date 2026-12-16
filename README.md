# Before the Bad Reviews Pile Up

Early detection of product quality problems from Amazon reviews.
NYU CS-GY 6513 Big Data, Fall 2026.

Team: Muzammilkhan Pathan, Tanisha Kanal, Quincy Oldland, Rohit Farfad.

## What it does

Star ratings react slowly. This system reads the review text, picks out real
quality problems (defect and safety complaints), and raises an alert when a
product's share of those problems jumps, before the average rating drops.
For each flagged product it shows what fails, when it fails, and who should
fix it (the seller or Amazon), with a "What to fix" card that rules build from
the product's own reviews. No AI service is needed to run any of it.

## Dashboard

These are real screenshots, showing the 0.3% team sample.

**The main finding.** On the sample, an alert is 1.8 times as likely as a random day to be followed by a
rating fall. On the full data it is 1.4 times (see [Results](#results-so-far)).

![First page of the dashboard: after an alert the rating falls 19.8% of the time, on a random day 11.1%](docs/screenshots/01-department-overview.png)

**One flagged product.** Our alert fired 47 days before this TV's rating fell.

![Product page of a TCL TV with its rating and problem share over time](docs/screenshots/05a-product-top.png)

**What to fix.** Rules write this card from the product's own reviews. No AI is used.

![What to fix card: the part that failed, who should fix it, steps and a buyer quote](docs/screenshots/05b-product-card.png)

**Live replay.** Alerts appear as reviews arrive through Kafka and Spark.

![Live feed of alerts, each with its problem share and a buyer quote](docs/screenshots/06-live-alert-feed.png)

| Which department has the most problems | When products break |
|---|---|
| ![Heatmap of problem share by department and month](docs/screenshots/02-monthly-heatmap.png) | ![Bars of failure timing by department](docs/screenshots/03-failure-timing.png) |
| **All flagged products** | **Similar complaints, found by meaning** |
| ![List of flagged products](docs/screenshots/04-flagged-products.png) | ![Six similar complaints about the TV](docs/screenshots/05c-similar-complaints.png) |

## Data

Amazon Reviews 2023 (McAuley Lab, UCSD): https://amazon-reviews-2023.github.io/

Five departments: Electronics, Home_and_Kitchen, Clothing_Shoes_and_Jewelry,
Toys_and_Games, Beauty_and_Personal_Care. All_Beauty is the small practice set.
After the presentation we added ten more departments for the full-data alert test.

Raw and clean data live on the NYU Dataproc cluster (HDFS). A small sample is
on the team's shared Drive.

The repo holds only small files:

- `classify/hand_labels.xlsx`: the 300 hand-labelled reviews (review text and
  our labels), used to test the classifier.
- `classify/results/` and `docs/results/`: summary CSVs (counts, metrics,
  action cards).

## How it fits together

```
raw JSON (HDFS) -> Spark clean -> Parquet (reviews_clean)
                                    |-> MapReduce word counts -> word lists
                                    |-> classify/  complaint type, owner, failed part   (reviews_labeled)
                                    |-> alerts/    watch list + 30-day alert, backtest  (product_daily)
                                    |-> streaming/ Kafka -> Spark Structured Streaming  (same rule, live)
MongoDB + Milvus <- api/ import  -> FastAPI -> React dashboard
```

One alert rule everywhere (`alerts/config.py` and `streaming/alert_rule.py`): a problem review is a
defect or safety complaint; a product alerts when it has 10+ reviews and 3+ problem reviews in the
last 30 days and its problem share is at least 2x its usual share.

## Results so far

Cleaning and the main alert test ran on the full data. The other rows are from the team sample
(0.3% of products, every review for each), so read those as first results.

| Part | Result |
|---|---|
| Cleaning (full data) | 217.5M raw reviews -> 214.9M clean, 14.5M products, about 3 hours on NYU Dataproc. Parquet is 7x faster to query than the raw JSON. |
| **Alerts (full data, 15 departments)** | 380.2M clean reviews, 24.0M products, 225,405 flagged. **18.8%** of alerts are followed by a 0.3-star rating fall within a year, 1.4x a random day (13.2%) and better than a star-only rule (17.0%); the 95% ranges do not overlap. Strongest in Toys (1.9x). Beauty and Clothing are barely above chance. Tables in [`alerts/results/full_run`](alerts/results/full_run). |
| Classifier | Quality problem or not: precision 0.79, recall 0.66, F1 0.72 (word lists alone, 135 hand-labelled test reviews; 0.73 with the Spark ML hybrid). Exact match over 10 types: 0.60. The first version of the word lists scored F1 0.59 and put 45.5% of bad reviews in "other"; the wider lists put 38.2% there. Labeller agreement 0.83 (kappa 0.79). |
| Alerts (sample) | 362 flagged products. 19.8% are followed by a 0.3-star rating fall within a year, 1.8x a random day (11.1%). Alerts fire at a median 4.00 stars; a star-only rule fires at 3.74 and about 4 weeks later. The sample was too small to prove the edge over the star-only rule, and the full data corrects two of these numbers: 1.4x, not 1.8x, and about 5 days of extra warning, not 4 weeks. |
| What to fix cards | Made by rules during the import, and for new products when a live alert is opened. All 362 flagged products pass the automatic check; so do 1,639 products that were never flagged (225 of those get a general card). |
| Control vs treatment | Flagged products keep almost twice the 1-2 star share of matched products for the next 90 days, and lose 0.06 stars vs 0.01. |
| Money (rough) | About $41 in avoided returns per flagged product, $716K a year across 5 departments (80% range $289K to $1.6M). Assumptions in `alerts/results/money_estimate.md`. |
| Streaming | 17,033 Beauty reviews replayed through Kafka: 32 alerts on 15 products, identical to a plain Python run and to the batch table. |
| Recall check | 2,506 CPSC recalls (2015 to 2023) against the sample: 3 candidate matches, none flagged. Needs the full data. |

## Folders

| Folder | What is in it |
|---|---|
| pipeline/ | Spark cleaning job and the team sample |
| eda/ | First look at the data, charts |
| mapreduce/ | Hadoop Streaming word counts on negative reviews |
| streaming/ | Kafka + Spark Structured Streaming live demo |
| classify/ | Complaint types, who fixes it, failure timing |
| alerts/ | Watch list, 30-day alert rule, backtesting |
| vector/ | Embeddings, Milvus, seller tips |
| api/ | FastAPI backend |
| dashboard/ | React + Plotly dashboard |
| demo-dashboard/ | The dashboard shown in the class demo, with a replay button (port 8091) |
| docs/ | Shared column list, data notes, charts, dashboard screenshots, report, presentation |

## Shared column list

See [docs/columns.md](docs/columns.md). Everyone codes against these names.

## Run the dashboard and API

From the repo root, start the dashboard, FastAPI, MongoDB, and Milvus:

```bash
docker compose up --build
```

Open [the dashboard](http://localhost:8080) or [the API docs](http://localhost:8080/api/docs).
If port 8080 is taken, set `DASHBOARD_PORT` (for example `DASHBOARD_PORT=8090 docker compose up --build`).
An empty database gets synthetic reviews, alerts, action cards, and three
example recall matches. The search becomes available after the first MiniLM
model download and indexing job finish. Use [the recall view](http://localhost:8080/recalls)
to download its match table.

See [dashboard setup and data import](api/README.md) for the Kafka replay connection,
the real input tables, the CPSC recall check, and the complaint evidence export.

## Run the cleaning job (on the cluster)

```bash
spark-submit pipeline/clean.py All_Beauty /user/<netid>_nyu_edu/project/raw /user/<netid>_nyu_edu/project/clean/reviews
```

## Run the whole thing on the sample

Put the unzipped `reviews_sample/` folder in the repo root, then:

```bash
# 1. Labels (Tanisha's rules) and the alert table (Quincy), see alerts/README.md
python alerts/label_sample.py
python alerts/product_daily.py --input reviews_sample --labeled data/reviews_labeled --output data/product_daily

# 2. Dashboard with the real tables
mkdir -p data/reviews_clean && cp reviews_sample/*.parquet data/reviews_clean/
docker compose up --build -d
docker compose exec api python -m api.import_results --reviews-clean /data/reviews_clean \
  --reviews-labeled /data/reviews_labeled --product-daily /data/product_daily
# The import also makes the "What to fix" card for every flagged product.
# Then refresh the two parts that depend on the import:
docker compose run --rm vector-index python -m vector.search index --reviews-clean /data/reviews_clean --reviews-labeled /data/reviews_labeled
docker compose exec api python -m api.recalls --reviews-clean /data/reviews_clean --start 2015-01-01 --end 2023-12-31 --output /data/recall_matches.csv

# 3. Live demo (see streaming/README.md), then point the dashboard at it
LIVE_MONGO_URI=mongodb://host.docker.internal:27017 docker compose up -d api

# 4. Optional: the dashboard from the class demo, on http://localhost:8091
cd demo-dashboard && SAMPLE_PATH=/path/to/reviews_sample docker compose up -d --build
```

## Tests

```bash
python classify/test_rules.py      # 184 cases for the complaint labels
python classify/test_symptoms.py   # 32 cases for the failure rules behind the cards
```

## Report and presentation

The project report (PDF and Word) is in [docs/report](docs/report).
Slides and the speaker script are in [docs/presentation](docs/presentation).
All dashboard screenshots are in [docs/screenshots](docs/screenshots).
