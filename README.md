# Before the Bad Reviews Pile Up

Early detection of product quality problems from Amazon reviews.
NYU CS-GY 6513 Big Data, Fall 2026.

Team: Muzammilkhan Pathan, Tanisha Kanal, Quincy Oldland, Rohit Farfad.

## What it does

Star ratings react slowly. This system reads the review text, picks out real
product problems (broken, unsafe, fake, expired), and raises an alert when a
product's share of those problems jumps, before the average rating drops.
For each flagged product it shows what fails, when it fails, and who should
fix it (the seller or Amazon).

## Data

Amazon Reviews 2023 (McAuley Lab, UCSD): https://amazon-reviews-2023.github.io/

Five departments: Electronics, Home_and_Kitchen, Clothing_Shoes_and_Jewelry,
Toys_and_Games, Beauty_and_Personal_Care. All_Beauty is the small practice set.

Raw and clean data live on the NYU Dataproc cluster (HDFS). A small sample is
on the team's shared Drive.

The repo holds only small files:

- `classify/hand_labels.xlsx`: the 300 hand-labelled reviews (review text and
  our labels), used to test the classifier.
- `classify/results/` and `docs/results/`: summary CSVs (counts, metrics,
  action cards).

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
| docs/ | Shared column list, data notes, charts |

## Shared column list

See [docs/columns.md](docs/columns.md). Everyone codes against these names.

## Dashboard and API

From the repo root, start the dashboard, FastAPI, MongoDB, and Milvus:

```bash
docker compose up --build
```

Open [the dashboard](http://localhost:8080) or [the API docs](http://localhost:8080/api/docs).
An empty database gets synthetic reviews, alerts, action cards, and three
example recall matches. The search becomes available after the first MiniLM
model download and indexing job finish. Use [the recall view](http://localhost:8080/recalls)
to download its match table.

See [dashboard setup and data import](api/README.md) for the Kafka replay connection,
the four real input tables, the CPSC recall check, and the complaint evidence export.

## Run the cleaning job (on the cluster)

```bash
spark-submit pipeline/clean.py All_Beauty /user/<netid>_nyu_edu/project/raw /user/<netid>_nyu_edu/project/clean/reviews
```
