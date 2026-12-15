"""Publish an immutable MongoDB snapshot from demo rows or the four team tables."""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import duckdb

from api.demo_data import SCHEMAS, load_demo
from api.storage import COLLECTION_KEYS, active_snapshot, connect, create_indexes, database

sys.path.append(str(Path(__file__).resolve().parents[1] / "classify"))
import auto_cards  # noqa: E402  (classify/ holds plain scripts, not a package)
import seller_cards  # noqa: E402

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
        if path is None:     # only action_cards may be left out
            sql.execute(f"CREATE TABLE {name} ({SCHEMAS[name]})")
            continue
        target = Path(path)
        if target.suffix.lower() == ".csv" and target.is_file():
            relation = sql.read_csv(str(target), date_format="%Y-%m-%d")
        elif target.suffix.lower() == ".json" and target.is_file():
            # e.g. the per-product cards from classify/seller_cards.py (one JSON object per line)
            relation = sql.read_json(str(target))
        else:
            glob = target / "**" / "*.parquet" if target.is_dir() else target
            relation = sql.read_parquet(str(glob), hive_partitioning=True)
        relation.create_view("input_" + name)
        specs = [spec.split() for spec in SCHEMAS[name].split(",")]
        columns = ", ".join(f"CAST({column} AS {kind}) AS {column}" for column, kind in specs)
        # Extra columns are kept as they are (the written cards add steps, quote, written_by).
        extra = [c for c in relation.columns if c not in {column for column, _ in specs}]
        if extra:
            columns += ", " + ", ".join(f'"{c}"' for c in extra)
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


# --serve-dir: tables already built by pipeline/serving_tables.py (full data). The import
# only copies them; the folder name for each collection:
SERVE_TABLES = {
    "alerts": "first_alerts",
    "products": "products",
    "product_history": "product_history",
    "department_months": "department_months",
    "failure_timing": "failure_timing",
}


def load_serving(sql, serve_dir, cards):
    """Views over the prebuilt serving tables, named like the QUERIES results."""
    root = Path(serve_dir)
    for name, folder in SERVE_TABLES.items():
        sql.read_parquet(str(root / folder / "*.parquet")).create_view("serve_" + name)
    sql.read_parquet(str(root / "showcase" / "*.parquet")).create_view("serve_showcase")
    sql.execute("""CREATE OR REPLACE VIEW serve_alerts_marked AS
        SELECT a.*, s.parent_asin IS NOT NULL AS showcase
        FROM serve_alerts a LEFT JOIN serve_showcase s USING (parent_asin)""")
    if not cards:
        sql.execute(f"CREATE TABLE serve_action_cards ({SCHEMAS['action_cards']})")
        return
    path = Path(cards)
    if path.suffix.lower() == ".json":
        relation = sql.read_json(str(path))
    elif path.suffix.lower() == ".csv":
        relation = sql.read_csv(str(path))
    else:
        relation = sql.read_parquet(str(path / "*.parquet") if path.is_dir() else str(path))
    relation.create_view("serve_action_cards")


SERVE_QUERIES = {
    "alerts": "SELECT * FROM serve_alerts_marked",
    "action_cards": "SELECT * FROM serve_action_cards",
    **{name: f"SELECT * FROM serve_{name}" for name in SERVE_TABLES if name != "alerts"},
}


def fetch(sql, query, args=()):
    cursor = sql.execute(query, args)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, values)) for values in cursor.fetchall()]


def missing_cards(sql):
    """A rule-based card (no AI) for every flagged product the card file does not cover,
    so new data never shows a product without one."""
    alerts = fetch(sql, """
        SELECT parent_asin, department, min(date) AS alert_date, arg_min(n_reviews_30d, date) AS n_reviews_30d,
               arg_min(n_problem_30d, date) AS n_problem_30d, arg_min(problem_share_30d, date) AS problem_share_30d
        FROM daily WHERE alert IS TRUE AND parent_asin NOT IN (SELECT parent_asin FROM action_cards)
        GROUP BY ALL""")
    if not alerts:
        return []
    asins = [row["parent_asin"] for row in alerts]
    names = {row["parent_asin"]: row for row in fetch(sql, QUERIES["products"])}
    products = {row["parent_asin"]: {
        "product": names.get(row["parent_asin"]) or {"department": row["department"]},
        "alert": {**row, "alert_date": row["alert_date"].isoformat()}, "reviews": []} for row in alerts}
    labels = "l.complaint_type, l.failure_days, l.failure_bucket, l.failed_part"
    for review in fetch(sql, f"""
            SELECT r.review_id, r.parent_asin, r.department, r.rating, r.title, r.text, r.review_date,
                   r.helpful_vote, {labels}
            FROM tracked_reviews r LEFT JOIN reviews_labeled l USING (review_id)
            WHERE r.rating <= 2 AND list_contains(?, r.parent_asin)""", [asins]):
        if review["complaint_type"] is None:     # not labelled yet: auto_cards runs the keyword rules
            for field in ("complaint_type", "failed_part", "failure_days", "failure_bucket"):
                review.pop(field)
        products[review["parent_asin"]]["reviews"].append(review)
    others = sql.execute("""
        SELECT r.parent_asin, r.department, r.title, r.text, l.complaint_type
        FROM tracked_reviews r JOIN reviews_labeled l USING (review_id)
        WHERE l.complaint_type IN ('defect', 'safety') AND NOT list_contains(?, r.parent_asin)""", [asins]).fetchall()
    return list(auto_cards.cards_from_reviews(products, others).values())


def missing_serving_cards(sql, serve_dir):
    """The same for the tables from pipeline/serving_tables.py, which already hold the evidence."""
    root = Path(serve_dir)
    if not (root / "evidence").is_dir():
        return []
    have = {row[0] for row in sql.execute("SELECT parent_asin FROM serve_action_cards").fetchall()}
    rows = [row for row in seller_cards.load_evidence(str(root / "evidence")) if row["parent_asin"] not in have]
    if not rows:
        return []
    complaints = sql.execute("""SELECT parent_asin, department, title, text, complaint_type FROM read_parquet(?)
        WHERE complaint_type IN ('defect', 'safety')""", [str(root / "reviews_clean" / "*.parquet")]).fetchall()
    return list(auto_cards.cards_from_evidence(rows, complaints).values())


def insert_query(db, sql, name, snapshot, batch_size=5000, queries=None):
    cursor = sql.execute((queries or QUERIES)[name])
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


def publish(db, sql, mode, if_empty=False, serve=None, prune=False):
    if if_empty and active_snapshot(db):
        return None
    if not serve:
        prepare(sql)
    create_indexes(db)
    snapshot = uuid4().hex
    try:
        counts = {name: insert_query(db, sql, name, snapshot, queries=SERVE_QUERIES if serve else None)
                  for name in COLLECTION_KEYS}
        made = missing_serving_cards(sql, serve) if serve else missing_cards(sql)
        if made:
            db.action_cards.insert_many([{"snapshot": snapshot, **card} for card in made])
            counts["action_cards"] += len(made)
        counts["cards_made_by_rules"] = len(made)
        if serve:
            counts["showcase"] = db.alerts.count_documents({"snapshot": snapshot, "showcase": True})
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
    if prune:   # drop every older snapshot so re-imports don't pile up
        for name in COLLECTION_KEYS:
            db[name].delete_many({"snapshot": {"$ne": snapshot}})
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--if-empty", action="store_true", help="Seed only if no snapshot is active")
    for name in SCHEMAS:
        parser.add_argument("--" + name.replace("_", "-"))
    parser.add_argument("--serve-dir", help="tables built by pipeline/serving_tables.py (full data)")
    parser.add_argument("--prune", action="store_true", help="delete older snapshots after publishing")
    args = parser.parse_args()
    paths = {name: getattr(args, name) for name in SCHEMAS}
    if args.serve_dir:
        with connect() as client, duckdb.connect() as sql:
            db = database(client)
            load_serving(sql, args.serve_dir, args.action_cards)
            print(publish(db, sql, "real", serve=args.serve_dir, prune=args.prune))
        return
    if (args.demo and any(paths.values())) or (
            not args.demo and not all(path for name, path in paths.items() if name != "action_cards")):
        parser.error("Use --demo, or give --reviews-clean, --reviews-labeled and --product-daily "
                     "(--action-cards is optional: products without a card get one made by rules)")
    with connect() as client, duckdb.connect() as sql:
        db = database(client)
        if args.if_empty and active_snapshot(db):
            print("An active snapshot already exists.")
            return
        if args.demo:
            load_demo(sql)
        else:
            load_sources(sql, paths)
        print(publish(db, sql, "demo" if args.demo else "real", args.if_empty, prune=args.prune))


if __name__ == "__main__":
    main()
