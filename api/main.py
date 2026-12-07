"""Read-only API for the batch results and current Kafka replay."""
from collections import defaultdict
from contextlib import asynccontextmanager
import os
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure

from api.storage import active_snapshot, connect, database

PUBLIC_FIELDS = {"_id": 0, "snapshot": 0}
TIMING_BUCKETS = ("dead_on_arrival", "early", "durability", "wear_out", "unknown")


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
def alerts(data: Dataset, limit: Limit = 100, department: str | None = None):
    db, active = data
    scope = {"snapshot": active["snapshot"]}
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
    return [row | by_id.get(row["parent_asin"], {}) for row in items]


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
        except ConnectionFailure:
            live = None
        if live is None:
            raise HTTPException(404, "Product not found")
        return {"product": live, "alert_date": live.get("alert_date"), "history": [], "action_card": None}
    return {
        "product": product or {"parent_asin": parent_asin, "department": (event or {}).get("department")},
        "alert_date": (event.get("alert_date") or event["date"]) if event else None,
        "history": history,
        "action_card": card,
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


@app.get("/api/products/{parent_asin}/similar-complaints")
def similar_complaints(parent_asin: str, data: Dataset, limit: Annotated[int, Query(ge=1, le=50)] = 8):
    from pymilvus.exceptions import MilvusException

    from vector.search import evidence_for_product, milvus

    db, active = data
    snapshot = active["snapshot"]
    if not db.products.find_one({"snapshot": snapshot, "parent_asin": parent_asin}):
        raise HTTPException(404, "Product not found in the imported results")
    index = db.vector_indexes.find_one({"_id": snapshot})
    if index is None:
        return {"status": "not_indexed", "complaints": []}
    try:
        with milvus() as client:
            evidence = evidence_for_product(db, client, snapshot, index, parent_asin, limit)
    except MilvusException as exc:
        raise HTTPException(503, "The complaint search is temporarily unavailable") from exc
    return {"status": "ready", "complaints": evidence}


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
