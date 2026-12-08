"""Publish an immutable MongoDB snapshot from demo rows or the four team tables."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import duckdb

from api.demo_data import SCHEMAS, load_demo
from api.storage import COLLECTION_KEYS, active_snapshot, connect, create_indexes, database

# Department reports use the proposal's defect/safety definition. Product history
# uses Quincy's counts as supplied, including any differences in his definition.
QUERIES = {
    "alerts": "SELECT * FROM daily WHERE alert IS TRUE",
    "action_cards": "SELECT * FROM action_cards",
    "products": """
        SELECT parent_asin, arg_max(department, review_ts) AS department,
               arg_max(product_title, review_ts) AS product_title,
               arg_max(store, review_ts) AS store
        FROM tracked_reviews
        GROUP BY parent_asin
    """,
    "department_months": """
        SELECT r.department, strftime(r.review_date, '%Y-%m') AS month,
               count(*) AS n_reviews,
               count(*) FILTER (WHERE l.complaint_type IN ('defect', 'safety')) AS n_problems
        FROM reviews_clean r
        LEFT JOIN reviews_labeled l USING (review_id)
        WHERE r.department <> 'All_Beauty'
        GROUP BY 1, 2
    """,
    "failure_timing": """
        SELECT r.department, coalesce(l.failure_bucket, 'unknown') AS failure_bucket,
               count(*) AS n_problems
        FROM reviews_labeled l
        JOIN reviews_clean r USING (review_id)
        WHERE l.complaint_type IN ('defect', 'safety') AND r.department <> 'All_Beauty'
        GROUP BY r.department, failure_bucket
    """,
    "product_history": """
        WITH ratings AS (
            SELECT parent_asin, review_date AS date, sum(rating) AS stars, count(rating) AS n
            FROM tracked_reviews GROUP BY parent_asin, date
        ), timeline AS (
            SELECT parent_asin, date FROM ratings
            UNION
            SELECT parent_asin, date FROM daily SEMI JOIN tracked USING (parent_asin)
        ), rolling AS (
            SELECT t.parent_asin, t.date,
                   round(sum(stars) OVER w / nullif(sum(n) OVER w, 0), 3) AS avg_rating_30d
            FROM timeline t LEFT JOIN ratings USING (parent_asin, date)
            WINDOW w AS (PARTITION BY t.parent_asin ORDER BY t.date
                         RANGE BETWEEN INTERVAL 29 DAYS PRECEDING AND CURRENT ROW)
        )
        SELECT d.*, r.avg_rating_30d
        FROM daily d JOIN rolling r USING (parent_asin, date)
        SEMI JOIN tracked USING (parent_asin)
    """,
}


def load_sources(sql, paths):
    for name, path in paths.items():
        target = Path(path)
        if target.suffix.lower() == ".csv" and target.is_file():
            relation = sql.read_csv(str(target), date_format="%Y-%m-%d")
        else:
            glob = target / "**" / "*.parquet" if target.is_dir() else target
            relation = sql.read_parquet(str(glob), hive_partitioning=True)
        relation.create_view("input_" + name)
        columns = ", ".join(
            f"CAST({column} AS {kind}) AS {column}"
            for column, kind in (spec.split() for spec in SCHEMAS[name].split(","))
        )
        sql.execute(f"CREATE VIEW {name} AS SELECT {columns} FROM input_{name}")


def prepare(sql):
    sql.execute("""
        CREATE VIEW daily AS
        SELECT * FROM product_daily WHERE department <> 'All_Beauty';
        CREATE TEMP TABLE tracked AS
        SELECT parent_asin FROM daily WHERE alert IS TRUE
        UNION
        SELECT parent_asin FROM action_cards;
        CREATE VIEW tracked_reviews AS
        SELECT r.* FROM reviews_clean r SEMI JOIN tracked USING (parent_asin)
        WHERE r.department <> 'All_Beauty';
    """)


def insert_query(db, sql, name, snapshot, batch_size=5000):
    cursor = sql.execute(QUERIES[name])
    columns = [column[0] for column in cursor.description]
    total = 0
    while rows := cursor.fetchmany(batch_size):
        docs = []
        for values in rows:
            doc = dict(zip(columns, values))
            for field in ("date", "alert_date"):
                if doc.get(field) is not None:
                    doc[field] = doc[field].isoformat()
            docs.append({"snapshot": snapshot, **doc})
        db[name].insert_many(docs, ordered=False)
        total += len(docs)
    return total


def publish(db, sql, mode, if_empty=False):
    if if_empty and active_snapshot(db):
        return None
    prepare(sql)
    create_indexes(db)
    snapshot = uuid4().hex
    try:
        counts = {name: insert_query(db, sql, name, snapshot) for name in COLLECTION_KEYS}
    except Exception:
        for name in COLLECTION_KEYS:
            db[name].delete_many({"snapshot": snapshot})
        raise
    data = {"snapshot": snapshot, "mode": mode, "counts": counts,
            "published_at": datetime.now(timezone.utc).isoformat()}
    db.datasets.update_one(
        {"_id": "active"},
        {"$setOnInsert" if if_empty else "$set": data},
        upsert=True,
    )
    if if_empty and active_snapshot(db)["snapshot"] != snapshot:
        for name in COLLECTION_KEYS:
            db[name].delete_many({"snapshot": snapshot})
        return None
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--if-empty", action="store_true", help="Seed only if no snapshot is active")
    for name in SCHEMAS:
        parser.add_argument("--" + name.replace("_", "-"))
    args = parser.parse_args()
    paths = {name: getattr(args, name) for name in SCHEMAS}
    if (args.demo and any(paths.values())) or (not args.demo and not all(paths.values())):
        parser.error("Use --demo or supply all four input table paths")
    with connect() as client, duckdb.connect() as sql:
        db = database(client)
        if args.if_empty and active_snapshot(db):
            print("An active snapshot already exists.")
            return
        if args.demo:
            load_demo(sql)
        else:
            load_sources(sql, paths)
        print(publish(db, sql, "demo" if args.demo else "real", args.if_empty))


if __name__ == "__main__":
    main()
