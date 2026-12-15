# Dashboard and data handoff

Run `docker compose up --build` from the repository root. Open
[Review Signal](http://localhost:8080) and [FastAPI docs](http://localhost:8080/api/docs).
Set `DASHBOARD_PORT` to use another local port. Docker keeps the MongoDB data,
Milvus index, and model cache in named volumes.

The dashboard opens with synthetic data on the first run. The complaint index
runs separately and can take longer on the first launch while it downloads
`sentence-transformers/all-MiniLM-L6-v2`. Use
`docker compose logs vector-index` to see when indexing finishes.

## Load the team results

Put the three tables under the ignored `data/` directory. Use local Parquet files
or entire Spark Parquet directories copied from HDFS or Drive. The importer also
accepts CSV files with the same headers. The "What to fix" cards are made by rules
during the import. To use your own cards instead, add `--action-cards /data/your_cards.json`;
any flagged product missing from that file still gets a rule-made card.

```bash
docker compose exec api python -m api.import_results \
  --reviews-clean /data/reviews_clean \
  --reviews-labeled /data/reviews_labeled \
  --product-daily /data/product_daily
```

Each successful import publishes a new snapshot. The API sees the new results
together, and restart seeding preserves the active dataset. The `alerts`
collection holds only `alert = true` rows. The flagged-products page shows
the first alert per product. Full daily histories for alerted products and
products with action cards retain Quincy's 30-day problem counts. The average
rating is computed over the same 30 calendar days from `reviews_clean`.

Department shares use defect and safety labels as the numerator and all clean
reviews as the denominator. The timing breakdown uses those same complaint types
and reports timing coverage separately. This department definition follows the
proposal. The product page shows Quincy's problem counts as supplied.

## Connect the Kafka replay

If using the existing standalone demo, start it using
[the streaming instructions](../streaming/README.md), then point the dashboard
API at its exposed MongoDB port. On Docker Desktop, run:

```bash
LIVE_MONGO_URI=mongodb://host.docker.internal:27017 docker compose up -d api
```

The live feed reads the streaming `bad_reviews` database by default. Set
`LIVE_MONGO_DB` if the consumer writes to a different database. If the Kafka demo
uses the dashboard's MongoDB server, omit `LIVE_MONGO_URI`. The imported results
use the separate `bad_reviews_dashboard` database.

## Export evidence for seller tips

After importing real results, index the same two review tables. The command
indexes the 1–2-star reviews in batches. Test on the team sample before
running embeddings on the full cluster dataset.

```bash
docker compose run --rm vector-index python -m vector.search index \
  --reviews-clean /data/reviews_clean --reviews-labeled /data/reviews_labeled

docker compose exec api python -m vector.search search PRODUCT_PARENT_ASIN

docker compose exec api python -m vector.search export \
  --output /data/similar_complaints.parquet
```

Search ranks distinct complaints for the same product against the centroid of up
to five helpful reviews about its main complaint. If the main complaint has
no labeled evidence, search uses defect and safety complaints. Results appear
under the action card and at `GET /api/products/{parent_asin}/similar-complaints`.

The evidence export includes `parent_asin` and `review_id` for `SIMILAR_PATH` in
[classify notebook 04](../classify/04_seller_tips.ipynb), plus rank and cosine
similarity. The notebook can retrieve the review text and use it to build the
seller-tip prompt. The dashboard does not need this: its cards come from the import.

The search index and the recall check belong to one import, so run both again after
every new import.

## Check CPSC recalls

```bash
docker compose exec api python -m api.recalls \
  --reviews-clean /data/reviews_clean \
  --start 2020-01-01 --end 2023-12-31 \
  --output /data/recall_matches.csv
```

Omit the dates to check from the earliest review through today. Use
`--recalls-json /data/recalls.json` to replay a saved response from the
[official CPSC API](https://www.cpsc.gov/Recalls/CPSC-Recalls-Application-Program-Interface-API-Information).
The matcher requires a normalized brand and a compatible name or model,
then compares the first alert and recall dates. Positive lead days mean the
alert came first. Same-day alerts, alerts after a recall, and matched products
with no alert have separate outcomes. These are candidate matches based on
listing metadata. The Recall Checks page links to the public notices and
downloads the current match table.
