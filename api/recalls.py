"""Match CPSC recall candidates by brand and product title, then compare dates."""
import argparse
import csv
from dataclasses import dataclass
from datetime import date
from io import StringIO
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlparse
from uuid import uuid4

import duckdb
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from api.demo_data import load_demo
from api.import_results import load_sources
from api.storage import active_snapshot, connect, database

CPSC_URL = "https://www.saferproducts.gov/RestWebServices/Recall"
LEGAL_SUFFIX = re.compile(r"(?: (?:incorporated|inc|llc|ltd|limited|corp|corporation|co|company|gmbh|plc))+$")
TOKEN = re.compile(r"[a-z0-9]+")
MODEL_TOKEN = re.compile(r"(?=[a-z0-9]*[a-z])(?=[a-z0-9]*[0-9])[a-z0-9]{2,}")
FIELDS = ("parent_asin", "department", "product_title", "store", "recall_id", "recall_number",
          "recall_title", "recall_url", "recall_date", "alert_date", "alert_before_recall",
          "lead_days", "outcome", "match_method", "source")


@dataclass(frozen=True)
class Recall:
    recall_id: str
    recall_number: str
    recall_date: date
    title: str
    url: str | None
    brands: tuple[str, ...]
    products: tuple[tuple[str, str], ...]


def tokens(value):
    value = (value or "").replace("’", "").replace("'", "")
    value = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode().lower()
    return TOKEN.findall(value.replace("&", " and "))


def brand_key(value):
    head = re.split(r",\s*(?:of|based in|dba)\b", value or "", maxsplit=1, flags=re.I)[0]
    return LEGAL_SUFFIX.sub("", " ".join(tokens(head)))


def parse_recall(row):
    headline = row.get("Title") or ""
    title_parts = re.split(r"\s+recalls?\s+", headline, maxsplit=1, flags=re.I)
    organizations = [
        org.get("Name") for field in ("Manufacturers", "Importers", "Distributors")
        for org in (row.get(field) or []) if org.get("Name")
    ]
    if len(title_parts) == 2:
        organizations.append(title_parts[0])
    brands = tuple(sorted({brand_key(name) for name in organizations} - {""}))
    products = [
        (p.get("Name") or "", p.get("Model") or "")
        for p in row.get("Products") or [] if p.get("Name") or p.get("Model")
    ]
    if len(title_parts) == 2 and not products:
        subject = re.split(r"\s+(?:due to|because of|over)\s+", title_parts[1], maxsplit=1, flags=re.I)[0]
        products.append((subject, ""))
    url = urlparse(row.get("URL") or "")
    safe_url = (url.hostname or "") in {"cpsc.gov", "www.cpsc.gov"}
    return Recall(
        str(row["RecallID"]), str(row.get("RecallNumber") or ""), date.fromisoformat(row["RecallDate"][:10]),
        headline, url._replace(scheme="https").geturl() if safe_url else None, brands, tuple(products),
    )


def fetch_recalls(start, end):
    recalls = {}
    with requests.Session() as session:
        session.headers.update({
            "User-Agent": "ReviewSignal/1.0 (NYU Big Data course project)",
            "Accept": "application/json",
        })
        retries = Retry(total=3, backoff_factor=0.5, status_forcelist=(429, 500, 502, 503, 504))
        session.mount("https://", HTTPAdapter(max_retries=retries))
        while start <= end:
            finish = min(date(start.year, 12, 31), end)
            response = session.get(
                CPSC_URL,
                params={"format": "json", "RecallDateStart": start.isoformat(), "RecallDateEnd": finish.isoformat()},
                timeout=(10, 90),
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, list):
                raise ValueError("CPSC did not return a recall list")
            for row in payload:
                if start <= date.fromisoformat(row["RecallDate"][:10]) <= finish:
                    recalls[str(row["RecallID"])] = row
            start = date(start.year + 1, 1, 1)
    return list(recalls.values())


def product_match(brand, title, recall_name, recalled_model):
    product_tokens = tokens(title)
    recall_tokens = tokens(recall_name)
    model_tokens = set(tokens(recalled_model))
    product_models = {token for token in product_tokens if MODEL_TOKEN.fullmatch(token)}
    recall_models = {token for token in recall_tokens + list(model_tokens) if MODEL_TOKEN.fullmatch(token)}
    if product_models and recall_models and product_models.isdisjoint(recall_models):
        return None
    brand_tokens = set(brand.split())
    name = [t for t in recall_tokens if t not in brand_tokens and t not in recall_models]
    product = [t for t in product_tokens if t not in brand_tokens and t not in product_models]
    shared = set(name) & set(product)
    if recall_models:
        if product_models & recall_models and (not name or shared):
            return "brand + model"
        return None
    if len(set(name)) >= 2 and len(shared) / len(set(name)) >= 0.85:
        return "brand + product name"
    return None


def alert_dates(db, snapshot):
    return {
        row["_id"]: date.fromisoformat(row["first_alert"])
        for row in db.alerts.aggregate([
            {"$match": {"snapshot": snapshot}},
            {"$group": {
                "_id": "$parent_asin",
                "first_alert": {"$min": {"$ifNull": ["$alert_date", "$date"]}},
            }},
        ])
    }


def match_recalls(sql, recalls, alerts, source):
    by_brand = {}
    for recall in recalls:
        for brand in recall.brands:
            by_brand.setdefault(brand, []).append(recall)
    if not by_brand:
        return []
    sql.create_function("recall_brand_key", brand_key, ["VARCHAR"], "VARCHAR")
    sql.execute("CREATE TEMP TABLE recall_brands (brand VARCHAR)")
    sql.executemany("INSERT INTO recall_brands VALUES (?)", [(brand,) for brand in by_brand])
    cursor = sql.execute("""
        WITH products AS (
            SELECT DISTINCT parent_asin, department, store, product_title
            FROM reviews_clean
            WHERE department <> 'All_Beauty' AND store IS NOT NULL AND product_title IS NOT NULL
        ), branded AS (
            SELECT *, recall_brand_key(store) AS brand FROM products
        )
        SELECT parent_asin, department, store, product_title, brand
        FROM branded SEMI JOIN recall_brands USING (brand)
        ORDER BY parent_asin, department, store, product_title
    """)
    matches = {}
    while products := cursor.fetchmany(5000):
        for asin, department, store, title, brand in products:
            alert = alerts.get(asin)
            for recall in by_brand[brand]:
                methods = {product_match(brand, title, name, model) for name, model in recall.products}
                method = next((m for m in ("brand + model", "brand + product name") if m in methods), None)
                key = (asin, recall.recall_id)
                if method is None or (key in matches and matches[key]["match_method"] == "brand + model"):
                    continue
                days = (recall.recall_date - alert).days if alert else None
                outcome = ("before_recall" if days > 0 else "same_day" if days == 0 else "after_recall") if alert else "no_alert"
                matches[key] = {
                    "parent_asin": asin, "department": department, "product_title": title, "store": store,
                    "recall_id": recall.recall_id, "recall_number": recall.recall_number, "recall_title": recall.title,
                    "recall_url": recall.url, "recall_date": recall.recall_date.isoformat(),
                    "alert_date": alert.isoformat() if alert else None, "alert_before_recall": days > 0 if alert else False,
                    "lead_days": days, "outcome": outcome, "match_method": method, "source": source,
                }
    return sorted(matches.values(), key=lambda row: (row["recall_date"], row["parent_asin"]))


def demo_recalls():
    return [
        {"RecallID": "DEMO-01", "RecallDate": "2023-09-08T00:00:00",
         "Title": "Aster Audio recalls Trailwave Wireless Earbuds T20",
         "Manufacturers": [{"Name": "Aster Audio, LLC"}],
         "Products": [{"Name": "Trailwave Wireless Earbuds", "Model": "T20"}]},
        {"RecallID": "DEMO-02", "RecallDate": "2023-06-10T00:00:00",
         "Title": "Northline Home recalls Summit Electric Kettle K12",
         "Importers": [{"Name": "Northline Home, Inc., of Seattle, Washington"}],
         "Products": [{"Name": "Summit Electric Kettle", "Model": "K12"}]},
        {"RecallID": "DEMO-03", "RecallDate": "2023-07-18T00:00:00",
         "Title": "Meridian Kitchen recalls Switchcraft Hand Mixer M2",
         "Products": [{"Name": "Switchcraft Hand Mixer", "Model": "M2"}]},
    ]


def persist(db, snapshot, matches, source):
    # Store metadata separately so clients can distinguish a completed check
    # with zero matches from a snapshot that has not been checked yet.
    check = uuid4().hex
    db.recall_matches.create_index([("check", 1), ("recall_date", -1), ("parent_asin", 1)])
    try:
        if matches:
            db.recall_matches.insert_many([{"check": check, **row} for row in matches])
    except Exception:
        db.recall_matches.delete_many({"check": check})
        raise
    db.recall_checks.update_one(
        {"_id": snapshot}, {"$set": {"check": check, "source": source, "count": len(matches)}}, upsert=True
    )


def csv_lines(matches):
    buffer = StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDS)
    writer.writeheader()
    yield buffer.getvalue()
    for row in matches:
        buffer.seek(0)
        buffer.truncate()
        writer.writerow({
            key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
            for key, value in row.items() if key in FIELDS
        })
        yield buffer.getvalue()


def write_csv(path, matches):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8") as file:
        file.writelines(csv_lines(matches))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviews-clean", help="The review table used for the active real snapshot")
    parser.add_argument("--products", help="Full data: one row per product (parent_asin, department, "
                        "product_title, store) from pipeline/serving_tables.py products_all, used instead "
                        "of scanning every review")
    parser.add_argument("--recalls-json", help="Optional saved CPSC JSON array")
    parser.add_argument("--start", type=date.fromisoformat, help="First recall date to fetch, YYYY-MM-DD")
    parser.add_argument("--end", type=date.fromisoformat, default=date.today(), help="Last recall date to fetch, YYYY-MM-DD")
    parser.add_argument("--output", help="Also write a CSV match table")
    parser.add_argument("--seed-demo", action="store_true", help="Run with demo recalls only for a demo snapshot")
    parser.add_argument("--if-ready", action="store_true", help="Keep the existing recall check for the active snapshot")
    args = parser.parse_args()
    with connect() as client, duckdb.connect() as sql:
        db = database(client)
        active = active_snapshot(db)
        if not active:
            parser.error("Import results before checking recalls")
        if args.if_ready and db.recall_checks.find_one({"_id": active["snapshot"]}):
            print("The active snapshot already has a recall check.")
            return
        if args.seed_demo and active["mode"] != "demo":
            print("The active snapshot uses real data. Run a CPSC check with --reviews-clean.")
            return
        if active["mode"] == "demo":
            load_demo(sql)
        elif args.products:
            # Same columns the match query reads from reviews_clean, one row per product.
            glob = str(Path(args.products) / "*.parquet") if Path(args.products).is_dir() else args.products
            sql.execute("CREATE VIEW reviews_clean AS SELECT parent_asin, department, product_title, store, "
                        "CAST(NULL AS DATE) AS review_date FROM read_parquet(?)", [glob])
        else:
            if not args.reviews_clean:
                parser.error("--reviews-clean (or --products) is required for the active real snapshot")
            load_sources(sql, {"reviews_clean": args.reviews_clean})
        if args.seed_demo:
            raw, source = demo_recalls(), "demo"
        elif args.recalls_json:
            raw, source = json.loads(Path(args.recalls_json).read_text(encoding="utf-8")), "cpsc"
        else:
            start = args.start or sql.execute("SELECT min(review_date) FROM reviews_clean").fetchone()[0]
            if start is None or start > args.end:
                parser.error("The recall start date must be on or before the end date")
            raw, source = fetch_recalls(start, args.end), "cpsc"
        matches = match_recalls(sql, map(parse_recall, raw), alert_dates(db, active["snapshot"]), source)
        persist(db, active["snapshot"], matches, source)
        if args.output:
            write_csv(args.output, matches)
        print(f"Matched {len(matches)} product/recall pairs from {len(raw)} {source} records.")


if __name__ == "__main__":
    main()
