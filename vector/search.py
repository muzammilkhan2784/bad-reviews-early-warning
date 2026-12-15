"""Index negative reviews in Milvus and retrieve evidence for flagged products."""
import argparse
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
from uuid import uuid4

import duckdb
from pymilvus import DataType, MilvusClient

from api.demo_data import load_demo
from api.import_results import load_sources
from api.storage import active_snapshot, connect, database

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DIMENSION = 384
PROBLEM_TYPES = ("defect", "safety")
OUTPUT_FIELDS = ["review_id", "parent_asin", "complaint_type", "title", "text", "helpful_vote"]


@contextmanager
def milvus():
    client = MilvusClient(
        uri=os.getenv("MILVUS_URI", "http://localhost:19530"),
        token=os.getenv("MILVUS_TOKEN", ""),
        timeout=10,
    )
    try:
        yield client
    finally:
        client.close()


def create_collection(client, name):
    schema = client.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field("review_id", DataType.VARCHAR, is_primary=True, max_length=160)
    schema.add_field("parent_asin", DataType.VARCHAR, max_length=80)
    schema.add_field("complaint_type", DataType.VARCHAR, max_length=40)
    schema.add_field("title", DataType.VARCHAR, max_length=1024)
    schema.add_field("text", DataType.VARCHAR, max_length=8192)
    schema.add_field("helpful_vote", DataType.INT64)
    schema.add_field("embedding", DataType.FLOAT_VECTOR, dim=DIMENSION)
    indexes = client.prepare_index_params()
    indexes.add_index("embedding", index_type="AUTOINDEX", metric_type="COSINE")
    indexes.add_index("parent_asin", index_type="INVERTED")
    client.create_collection(name, schema=schema, index_params=indexes, consistency_level="Strong")


def index_reviews(db, client, active, sql, batch_size, if_ready=False):
    from sentence_transformers import SentenceTransformer

    snapshot = active["snapshot"]
    if if_ready and db.vector_indexes.find_one({"_id": snapshot}):
        return None
    model = SentenceTransformer(os.getenv("MINILM_MODEL_PATH") or MODEL, device="cpu")
    name = "complaints_" + uuid4().hex
    create_collection(client, name)
    count = 0
    try:
        cursor = sql.execute("""
            SELECT r.review_id, r.parent_asin, coalesce(l.complaint_type, 'other') AS complaint_type,
                   coalesce(r.title, '') AS title, r.text, coalesce(r.helpful_vote, 0) AS helpful_vote
            FROM reviews_clean r LEFT JOIN reviews_labeled l USING (review_id)
            WHERE r.is_negative AND r.department <> 'All_Beauty'
              AND r.text IS NOT NULL AND length(trim(r.text)) > 0
        """)
        while rows := cursor.fetchmany(batch_size):
            evidence = [
                dict(zip(OUTPUT_FIELDS, (rid, asin, label, title[:240], text[:1800], votes)))
                for rid, asin, label, title, text, votes in rows
            ]
            texts = [f"{row['title']}. {row['text']}".strip(". ") for row in evidence]
            embeddings = model.encode(texts, batch_size=32, normalize_embeddings=True, show_progress_bar=False)
            payload = [
                {**row, "embedding": embedding.tolist()}
                for row, embedding in zip(evidence, embeddings, strict=True)
            ]
            client.upsert(name, payload, timeout=120)
            count += len(payload)
        client.flush(name, timeout=120)
        client.load_collection(name, timeout=120)
    except Exception:
        client.drop_collection(name)
        raise
    metadata = {"collection": name, "model": MODEL, "count": count}
    db.vector_indexes.update_one({"_id": snapshot}, {"$set": metadata}, upsert=True)
    return metadata


def centroid(anchors):
    sums = [sum(values) for values in zip(*(row["embedding"] for row in anchors), strict=True)]
    length = math.sqrt(sum(value * value for value in sums))
    return [value / length for value in sums] if length else anchors[0]["embedding"]


def similar(client, name, asin, main_problem, limit):
    product_filter = f"parent_asin == {json.dumps(asin, ensure_ascii=False)}"
    labels = [main_problem] if main_problem and main_problem != "other" else list(PROBLEM_TYPES)
    filter_expression = f"{product_filter} and complaint_type in {json.dumps(labels)}"
    sources = client.query(
        name, filter=filter_expression,
        output_fields=["review_id", "embedding", "helpful_vote"], limit=1000,
    )
    if not sources and labels != list(PROBLEM_TYPES):
        filter_expression = f"{product_filter} and complaint_type in {json.dumps(list(PROBLEM_TYPES))}"
        sources = client.query(
            name, filter=filter_expression,
            output_fields=["review_id", "embedding", "helpful_vote"], limit=1000,
        )
    if not sources:
        return []
    anchors = sorted(sources, key=lambda row: (-row["helpful_vote"], row["review_id"]))[:5]
    result = client.search(
        name, [centroid(anchors)], filter=filter_expression, anns_field="embedding",
        limit=limit * 4, output_fields=OUTPUT_FIELDS,
        search_params={"metric_type": "COSINE"},
    )
    evidence = []
    seen = set()
    for row in result[0]:
        entity = row["entity"]
        wording = " ".join(entity["text"].casefold().split())
        if wording in seen:
            continue
        seen.add(wording)
        evidence.append({**entity, "similarity_score": row["distance"]})
        if len(evidence) == limit:
            break
    return evidence


def evidence_for_product(db, client, snapshot, index, asin, limit):
    card = db.action_cards.find_one({"snapshot": snapshot, "parent_asin": asin})
    return similar(client, index["collection"], asin, card.get("main_problem") if card else None, limit)


def export_evidence(db, client, active, index, limit, output):
    snapshot = active["snapshot"]
    asins = sorted(db.alerts.distinct("parent_asin", {"snapshot": snapshot}))
    target = Path(output).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.suffix.lower() not in (".csv", ".parquet"):
        raise ValueError("The evidence output must end in .csv or .parquet")
    with duckdb.connect() as sql:
        sql.execute("""CREATE TABLE evidence (
            parent_asin VARCHAR, review_id VARCHAR, similarity_score DOUBLE, rank INTEGER
        )""")
        for asin in asins:
            matches = evidence_for_product(db, client, snapshot, index, asin, limit)
            if matches:
                sql.executemany("INSERT INTO evidence VALUES (?, ?, ?, ?)", [
                    (asin, row["review_id"], row["similarity_score"], rank)
                    for rank, row in enumerate(matches, start=1)
                ])
        count = sql.execute("SELECT count(*) FROM evidence").fetchone()[0]
        file_type = "parquet" if target.suffix.lower() == ".parquet" else "csv"
        sql.execute(f"COPY (SELECT * FROM evidence ORDER BY parent_asin, rank) TO ? (FORMAT {file_type})", [str(target)])
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("index")
    ingest.add_argument("--reviews-clean")
    ingest.add_argument("--reviews-labeled")
    ingest.add_argument("--complaints", help="Full data: the showcase reviews table from pipeline/serving_tables.py")
    ingest.add_argument("--if-ready", action="store_true")
    ingest.add_argument("--seed-demo", action="store_true", help="Skip indexing when a real snapshot is active")
    ingest.add_argument("--batch-size", type=int, default=256)
    find = commands.add_parser("search")
    find.add_argument("parent_asin")
    find.add_argument("--limit", type=int, default=8)
    export = commands.add_parser("export")
    export.add_argument("--output", required=True)
    export.add_argument("--limit", type=int, default=8)
    args = parser.parse_args()
    if args.command == "index" and not 1 <= args.batch_size <= 2000:
        parser.error("--batch-size must be between 1 and 2000")
    if args.command != "index" and not 1 <= args.limit <= 50:
        parser.error("--limit must be between 1 and 50")

    with connect() as mongo:
        db = database(mongo)
        active = active_snapshot(db)
        if not active:
            parser.error("Import the dashboard snapshot before building or querying the vector index")
        index = db.vector_indexes.find_one({"_id": active["snapshot"]})
        if args.command == "index":
            if args.seed_demo and active["mode"] != "demo":
                print("The active snapshot uses real data. Run index with the two review tables.")
                return
            if args.if_ready and index:
                print("The active snapshot already has a vector index.")
                return
            with duckdb.connect() as sql, milvus() as client:
                if active["mode"] == "demo":
                    if args.reviews_clean or args.reviews_labeled:
                        parser.error("Publish the real results before indexing real reviews")
                    load_demo(sql)
                elif args.complaints:
                    # Full data: pipeline/serving_tables.py reviews_clean (showcase products' 1-2 star
                    # reviews, already labeled). Shaped like the two tables the index query joins.
                    glob = str(Path(args.complaints) / "*.parquet") if Path(args.complaints).is_dir() else args.complaints
                    sql.execute("CREATE VIEW complaints AS SELECT * FROM read_parquet(?)", [glob])
                    sql.execute("CREATE VIEW reviews_clean AS SELECT review_id, parent_asin, department, title, "
                                "text, helpful_vote, is_negative FROM complaints")
                    sql.execute("CREATE VIEW reviews_labeled AS SELECT review_id, complaint_type FROM complaints")
                else:
                    if not (args.reviews_clean and args.reviews_labeled):
                        parser.error("Pass --reviews-clean and --reviews-labeled for the active real snapshot")
                    load_sources(sql, {
                        "reviews_clean": args.reviews_clean, "reviews_labeled": args.reviews_labeled,
                    })
                print(index_reviews(db, client, active, sql, args.batch_size, args.if_ready))
            return
        if not index:
            parser.error("No vector index has been built for the active snapshot")
        with milvus() as client:
            if args.command == "search":
                print(json.dumps(evidence_for_product(db, client, active["snapshot"], index, args.parent_asin, args.limit),
                                 indent=2, ensure_ascii=False))
            else:
                print(f"Wrote {export_evidence(db, client, active, index, args.limit, args.output)} evidence rows")


if __name__ == "__main__":
    main()
