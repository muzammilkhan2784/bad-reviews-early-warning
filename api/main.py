"""Read-only API for the batch results and current Kafka replay."""
from collections import defaultdict
from contextlib import asynccontextmanager
from functools import lru_cache
import os
from pathlib import Path
import sys
import threading
import time
from typing import Annotated

import duckdb
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure

from api.storage import active_snapshot, connect, database

sys.path.append(str(Path(__file__).resolve().parents[1] / "classify"))
import auto_cards  # noqa: E402  (classify/ holds plain scripts, not a package)

PUBLIC_FIELDS = {"_id": 0, "snapshot": 0}
TIMING_BUCKETS = ("dead_on_arrival", "early", "durability", "wear_out", "unknown")

# Backtest outputs (read-only) from alerts/backtest.py, 30-day defect+safety rule.
DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
FLAGS_FILE = DATA_DIR / "backtest" / "flags_defect_safety_30d.parquet"
DETAIL_GLOB = DATA_DIR / "product_daily_detail_ds" / "**" / "*.parquet"
REVIEWS_GLOB = DATA_DIR / "reviews_clean" / "**" / "*.parquet"
LABELS_GLOB = DATA_DIR / "reviews_labeled" / "**" / "*.parquet"
DATA_END = "2023-09-12"  # last review date, from alerts/results/backtest_settings.txt


@lru_cache(maxsize=1)
def backtest_outcomes():
    """Per flagged product: rating when flagged, when it fell, and the star-only rule's flag."""
    if not FLAGS_FILE.is_file():
        return {}
    try:
        return _read_outcomes()
    except duckdb.Error:
        return {}


def _read_outcomes():
    with duckdb.connect() as sql:
        # n_safety_30d / n_defect_30d: labelled reviews in the 30 days up to the flag.
        cursor = sql.execute("""
            WITH a AS (
                SELECT * FROM read_parquet(?) WHERE rule = 'problem-share alert' AND draw = 0
            ), s AS (
                SELECT parent_asin, flag_date FROM read_parquet(?) WHERE rule = 'star-only rule' AND draw = 0
            ), mix AS (
                SELECT a.parent_asin,
                       count(*) FILTER (WHERE l.complaint_type = 'safety') AS n_safety_30d,
                       count(*) FILTER (WHERE l.complaint_type = 'defect') AS n_defect_30d
                FROM a
                JOIN read_parquet(?, hive_partitioning = true) r
                  ON r.parent_asin = a.parent_asin
                 AND r.review_date BETWEEN CAST(a.flag_date AS DATE) - INTERVAL 29 DAY AND CAST(a.flag_date AS DATE)
                JOIN read_parquet(?, hive_partitioning = true) l USING (review_id)
                GROUP BY a.parent_asin
            )
            SELECT a.parent_asin, CAST(a.flag_date AS DATE) AS flag_date, a.rating_at_flag,
                   CAST(a.fall_date AS DATE) AS fall_date, a.lead_days, a.already_dropped,
                   a.bad_after_flag, CAST(s.flag_date AS DATE) AS star_only_date,
                   coalesce(mix.n_safety_30d, 0) AS n_safety_30d,
                   coalesce(mix.n_defect_30d, 0) AS n_defect_30d
            FROM a LEFT JOIN s USING (parent_asin) LEFT JOIN mix USING (parent_asin)
        """, [str(FLAGS_FILE), str(FLAGS_FILE), str(REVIEWS_GLOB), str(LABELS_GLOB)])
        columns = [column[0] for column in cursor.description]
        rows = cursor.fetchall()
    out = {}
    for values in rows:
        row = dict(zip(columns, values))
        for field in ("flag_date", "fall_date", "star_only_date"):
            row[field] = row[field].isoformat() if row[field] else None
        if row["lead_days"] is not None:
            row["lead_days"] = int(row["lead_days"])
        out[row.pop("parent_asin")] = row
    return out


@asynccontextmanager
async def lifespan(app):
    with connect() as client:
        app.state.db = database(client)
        live_uri = os.getenv("LIVE_MONGO_URI")
        database_name = os.getenv("LIVE_MONGO_DB", "bad_reviews")
        if live_uri:
            with MongoClient(live_uri, serverSelectionTimeoutMS=1500) as live_client:
                app.state.live = live_client[database_name]
                yield
        else:
            app.state.live = client[database_name]
            yield


app = FastAPI(
    title="Before the Bad Reviews Pile Up", lifespan=lifespan,
    docs_url="/api/docs", redoc_url="/api/redoc", openapi_url="/api/openapi.json",
)


@app.exception_handler(ConnectionFailure)
async def connection_error(_request, _exc):
    return JSONResponse(status_code=503, content={"detail": "MongoDB is temporarily unavailable"})


def dataset(request: Request):
    db = request.app.state.db
    active = active_snapshot(db)
    if not active:
        raise HTTPException(503, "No results have been imported")
    return db, active


Dataset = Annotated[tuple, Depends(dataset)]
Limit = Annotated[int, Query(ge=1, le=200)]


def rows(db, collection, scope, order):
    return list(db[collection].find(scope, PUBLIC_FIELDS).sort(order))


@app.get("/api/health")
def health(request: Request):
    request.app.state.db.command("ping")
    return {"status": "ok"}


@app.get("/api/dataset")
def dataset_info(data: Dataset):
    return data[1]


def first_alerts(db, scope):
    return db.alerts.aggregate([
        {"$match": scope},
        {"$sort": {"date": 1, "parent_asin": 1}},
        {"$group": {"_id": "$parent_asin", "first": {"$first": "$$ROOT"}}},
        {"$replaceWith": "$first"},
        {"$set": {"alert_date": {"$ifNull": ["$alert_date", "$date"]}}},
        {"$sort": {"alert_date": -1, "parent_asin": 1}},
        {"$project": PUBLIC_FIELDS},
    ])


@app.get("/api/alerts")
def alerts(data: Dataset, limit: Annotated[int, Query(ge=1, le=500)] = 100, department: str | None = None):
    db, active = data
    # Full-data snapshots store every flagged product's first alert but list only the
    # showcase products (the ones with a history and a "What to fix" card).
    scope = {"snapshot": active["snapshot"], "showcase": {"$ne": False}}
    if department:
        scope["department"] = department
    cursor = first_alerts(db, scope)
    with cursor:
        items = [row for _, row in zip(range(limit), cursor)]
    products = db.products.find(
        {"snapshot": active["snapshot"], "parent_asin": {"$in": [r["parent_asin"] for r in items]}},
        PUBLIC_FIELDS,
    )
    by_id = {product["parent_asin"]: product for product in products}
    outcomes = backtest_outcomes()
    return [row | by_id.get(row["parent_asin"], {}) | outcomes.get(row["parent_asin"], {}) for row in items]


@app.get("/api/departments")
def departments(data: Dataset):
    db, active = data
    scope = {"snapshot": active["snapshot"]}
    monthly = rows(db, "department_months", scope, [("department", 1), ("month", 1)])
    timing_rows = rows(db, "failure_timing", scope, [("department", 1), ("failure_bucket", 1)])
    totals = defaultdict(lambda: {"n_reviews": 0, "n_problems": 0})
    buckets = defaultdict(dict)
    for row in monthly:
        row["problem_share"] = row["n_problems"] / row["n_reviews"]
        total = totals[row["department"]]
        total["n_reviews"] += row["n_reviews"]
        total["n_problems"] += row["n_problems"]
    for row in timing_rows:
        buckets[row["department"]][row["failure_bucket"]] = row["n_problems"]
    summary = [
        {"department": department, **total, "problem_share": total["n_problems"] / total["n_reviews"]}
        for department, total in totals.items()
    ]
    timing = [
        {"department": department, **{bucket: buckets[department].get(bucket, 0) for bucket in TIMING_BUCKETS}}
        for department in totals
    ]
    return {"summary": summary, "monthly": monthly, "failure_timing": timing}


COMPARE_SECONDS = 30
_comparison = {}


def live_comparison(live, department):
    """Other live products' complaints in the department, to tell what is unusual about one. Cached briefly."""
    made, found = _comparison.get(department, (0, None))
    if found is None or time.monotonic() - made > COMPARE_SECONDS:
        found = [(r["parent_asin"], department, r.get("title"), r.get("text"), r["complaint_type"])
                 for r in live.product_reviews.find(
                     {"department": department, "complaint_type": {"$in": ["defect", "safety"]}},
                     {"_id": 0, "parent_asin": 1, "title": 1, "text": 1, "complaint_type": 1}).limit(5000)]
        _comparison[department] = (time.monotonic(), found)
    return found


def live_card(live, product):
    """The "What to fix" card for a product that so far exists only in the live feed, made by
    rules from the reviews received up to now. None until it has a defect or safety complaint."""
    asin, department = product["parent_asin"], product.get("department")
    reviews = list(live.product_reviews.find({"parent_asin": asin}, {"_id": 0}))
    if not reviews:
        return None
    others = [row for row in live_comparison(live, department) if row[0] != asin]
    alert = live.alerts.find_one({"parent_asin": asin}, {"_id": 0}, sort=[("_id", 1)]) or product
    numbers = {k: alert.get(k) for k in ("alert_date", "n_reviews_30d", "n_problem_30d", "problem_share_30d",
                                         "baseline_share")}
    return auto_cards.cards_from_reviews(
        {asin: {"product": product, "alert": numbers, "reviews": reviews}}, others).get(asin)


@app.get("/api/products/{parent_asin}")
def product_history(parent_asin: str, data: Dataset, request: Request):
    db, active = data
    scope = {"snapshot": active["snapshot"], "parent_asin": parent_asin}
    product = db.products.find_one(scope, PUBLIC_FIELDS)
    card = db.action_cards.find_one(scope, PUBLIC_FIELDS)
    history = rows(db, "product_history", scope, [("date", 1)])
    event = db.alerts.find_one(scope, PUBLIC_FIELDS, sort=[("date", 1)])
    if not (product or card or history or event):
        try:
            live = request.app.state.live.product_status.find_one({"parent_asin": parent_asin}, {"_id": 0})
            card = live_card(request.app.state.live, live) if live else None
        except ConnectionFailure:
            live = None
        if live is None:
            raise HTTPException(404, "Product not found")
        return {"product": live, "alert_date": live.get("alert_date"), "history": [], "action_card": card}
    return {
        "product": product or {"parent_asin": parent_asin, "department": (event or {}).get("department")},
        "alert_date": (event.get("alert_date") or event["date"]) if event else None,
        "history": history,
        "action_card": card,
    }


@app.get("/api/products/{parent_asin}/outcome")
def product_outcome(parent_asin: str):
    """What happened after the flag (backtest), the usual problem share that day, and the overall rating over time."""
    outcome = backtest_outcomes().get(parent_asin)
    if outcome is None:
        return {"found": False, "data_end": DATA_END}
    baseline = own = dept = None
    overall = []
    try:
        with duckdb.connect() as sql:
            # Read-only: one row per product-day from alerts/product_daily.py.
            found = sql.execute(
                "SELECT CAST(date AS VARCHAR), avg_rating_to_date, baseline_share, own_share, dept_normal "
                "FROM read_parquet(?, hive_partitioning = true) WHERE parent_asin = ? ORDER BY date",
                [str(DETAIL_GLOB), parent_asin],
            ).fetchall()
        for day, rating, base, own_share, dept_normal in found:
            if rating is not None:
                overall.append([day, round(rating, 4)])
            if day == outcome["flag_date"]:
                baseline, own, dept = base, own_share, dept_normal
    except duckdb.Error:
        pass
    return {
        "found": True, "data_end": DATA_END, **outcome, "baseline_share": baseline,
        "own_share": own, "dept_normal": dept, "overall_rating": overall,
    }


@app.get("/api/live")
def live_feed(request: Request, limit: Limit = 50):
    live = request.app.state.live
    try:
        info = live.run_info.find_one({}, {"_id": 0})
        entries = [
            {**row, "_id": str(row["_id"])}
            for row in live.alerts.find().sort("_id", -1).limit(limit)
        ]
    except ConnectionFailure:
        return {"status": "unavailable", "run": None, "alerts": []}
    return {"status": "replaying" if info else "waiting", "run": info, "alerts": entries}


# One Milvus client for the whole process. Opening and closing a client per request broke
# searches that were still running (pymilvus shares one connection per address).
_milvus_lock = threading.Lock()
_milvus_client = None


def milvus_client(fresh=False):
    global _milvus_client
    from pymilvus import MilvusClient

    if fresh or _milvus_client is None:
        _milvus_client = MilvusClient(
            uri=os.getenv("MILVUS_URI", "http://localhost:19530"),
            token=os.getenv("MILVUS_TOKEN", ""),
            timeout=10,
        )
    return _milvus_client


@app.get("/api/products/{parent_asin}/similar-complaints")
def similar_complaints(parent_asin: str, data: Dataset, limit: Annotated[int, Query(ge=1, le=50)] = 8):
    from pymilvus.exceptions import MilvusException

    from vector.search import evidence_for_product

    db, active = data
    snapshot = active["snapshot"]
    if not db.products.find_one({"snapshot": snapshot, "parent_asin": parent_asin}):
        raise HTTPException(404, "Product not found in the imported results")
    index = db.vector_indexes.find_one({"_id": snapshot})
    if index is None:
        return {"status": "not_indexed", "complaints": []}
    evidence = None
    with _milvus_lock:
        for attempt in (0, 1):
            try:
                evidence = evidence_for_product(db, milvus_client(fresh=attempt > 0), snapshot, index, parent_asin, limit)
                break
            except MilvusException as exc:
                if attempt:
                    raise HTTPException(503, "The complaint search is temporarily unavailable") from exc
    stars = review_stars(parent_asin, [row["review_id"] for row in evidence])
    return {"status": "ready", "complaints": [row | {"rating": stars.get(row["review_id"])} for row in evidence]}


def review_stars(parent_asin, review_ids):
    """Star rating of each quoted review (read-only lookup in reviews_clean)."""
    if not review_ids:
        return {}
    try:
        with duckdb.connect() as sql:
            found = sql.execute(
                "SELECT review_id, rating FROM read_parquet(?, hive_partitioning = true) "
                "WHERE parent_asin = ? AND list_contains(?, review_id)",
                [str(REVIEWS_GLOB), parent_asin, review_ids],
            ).fetchall()
    except duckdb.Error:
        return {}
    return dict(found)


def recall_rows(db, check):
    return db.recall_matches.find(
        {"check": check["check"]}, {"_id": 0, "check": 0},
    ).sort([("recall_date", -1), ("parent_asin", 1)])


@app.get("/api/recalls")
def recall_results(data: Dataset, limit: Limit = 200):
    db, active = data
    check = db.recall_checks.find_one({"_id": active["snapshot"]})
    if check is None:
        return {"source": None, "total": 0, "matches": []}
    return {"source": check["source"], "total": check["count"], "matches": list(recall_rows(db, check).limit(limit))}


@app.get("/api/recalls.csv")
def recall_csv(data: Dataset):
    from api.recalls import csv_lines

    db, active = data
    check = db.recall_checks.find_one({"_id": active["snapshot"]})
    if check is None:
        raise HTTPException(404, "No recall check exists for the active results")
    return StreamingResponse(
        csv_lines(recall_rows(db, check)), media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="recall_matches.csv"'},
    )
