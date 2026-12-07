"""Terminal live feed of alerts from MongoDB (stand-in until Rohit's dashboard
reads the same `alerts` and `product_status` collections).

  python live_feed.py
"""
import argparse
import sys
import time

from pymongo import MongoClient


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser()
    p.add_argument("--mongo", default="mongodb://localhost:27017")
    p.add_argument("--db", default="bad_reviews")
    a = p.parse_args()
    db = MongoClient(a.mongo)[a.db]

    print("Waiting for the consumer to start...")
    info = None
    while info is None:
        info = db.run_info.find_one()
        time.sleep(1)
    r = info["rule"]
    print(f"\nLive alerts: {info['department']} from {info['start']}")
    print(f"Department normal problem share: {info['dept_normal']:.1%}. "
          f"Alert when 30-day share >= {r['ratio']:g}x normal with at least "
          f"{r['min_reviews']} reviews and {r['min_problems']} problems.\n")

    last_id = None
    last_status = 0.0
    while True:
        q = {"_id": {"$gt": last_id}} if last_id else {}
        for d in db.alerts.find(q).sort("_id", 1):
            last_id = d["_id"]
            again = "" if d["n_alerts"] == 1 else f" (alert #{d['n_alerts']})"
            print(f"ALERT {d['date']}  {(d['product_title'] or d['parent_asin'])[:70]}{again}")
            print(f"      {d['n_problem_30d']} of {d['n_reviews_30d']} reviews in 30 days are problems "
                  f"({d['problem_share_30d']:.0%} vs usual {d['baseline_share']:.0%}). "
                  f"Watched since {d['watch_date']}.")
            if d.get("last_problem"):
                print(f"      Latest: \"{d['last_problem'][:150]}\"")
            print()
        if time.monotonic() - last_status > 10:
            last_status = time.monotonic()
            latest = db.product_status.find_one(sort=[("date", -1)])
            if latest:
                print(f"-- up to {latest['date']}: {db.product_status.count_documents({}):,} products seen, "
                      f"{db.product_status.count_documents({'alert': True})} alerting now, "
                      f"{db.alerts.count_documents({})} alerts so far --\n")
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
