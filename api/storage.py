"""MongoDB connections and indexes for batch results."""
import os

from pymongo import ASCENDING, MongoClient

COLLECTION_KEYS = {
    "alerts": ("date", "parent_asin"),
    "action_cards": ("parent_asin",),
    "products": ("parent_asin",),
    "product_history": ("parent_asin", "date"),
    "department_months": ("department", "month"),
    "failure_timing": ("department", "failure_bucket"),
}


def connect():
    return MongoClient(
        os.getenv("MONGO_URI", "mongodb://localhost:27018"),
        serverSelectionTimeoutMS=4000,
    )


def database(client):
    return client[os.getenv("MONGO_DB", "bad_reviews_dashboard")]


def create_indexes(db):
    for name, keys in COLLECTION_KEYS.items():
        db[name].create_index(
            [(key, ASCENDING) for key in ("snapshot", *keys)], unique=True
        )
    db.alerts.create_index([("snapshot", 1), ("parent_asin", 1), ("date", 1)])
    db.alerts.create_index([("snapshot", 1), ("showcase", 1), ("department", 1), ("date", 1)])


def active_snapshot(db):
    return db.datasets.find_one({"_id": "active"}, {"_id": 0})
