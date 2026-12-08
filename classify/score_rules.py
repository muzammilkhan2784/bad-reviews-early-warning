"""Score the word lists (rules.py) against the hand labels, without Spark.

    python classify/score_rules.py --reviews reviews_sample

Prints the same numbers as method A in 03_train_and_compare.ipynb, for the tune rows, all test rows and
the random test rows (the headline). Use it after every change to rules.py. It never prints test-row text:
only the tune rows may be read to improve the rules.
"""
import argparse
import os
import sys

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rules  # noqa: E402

TYPES = rules.PRIORITY
QUALITY = {"defect", "safety"}


def summary(gold, pred):
    f1s = []
    for t in TYPES:
        tp = ((pred == t) & (gold == t)).sum()
        fp = ((pred == t) & (gold != t)).sum()
        fn = ((pred != t) & (gold == t)).sum()
        if tp + fn:
            p = tp / (tp + fp) if tp + fp else 0.0
            r = tp / (tp + fn)
            f1s.append(2 * p * r / (p + r) if p + r else 0.0)
    g, p_ = gold.isin(QUALITY), pred.isin(QUALITY)
    tp, fp, fn = (g & p_).sum(), (~g & p_).sum(), (g & ~p_).sum()
    qp, qr = tp / max(1, tp + fp), tp / max(1, tp + fn)
    return {"n": len(gold), "accuracy": (gold == pred).mean(), "macro_f1": sum(f1s) / len(f1s),
            "quality_precision": qp, "quality_recall": qr,
            "quality_f1": 2 * qp * qr / (qp + qr) if qp + qr else 0.0,
            "other_share_gold": (gold == "other").mean(), "other_share_pred": (pred == "other").mean()}


def load_gold(hand_path, reviews_path):
    hand = pd.read_excel(hand_path, sheet_name="labels", dtype={"review_id": str})
    hand["gold"] = hand["complaint_type"].fillna("").astype(str).str.strip().str.lower()
    hand = hand[hand.gold.isin(TYPES)][["review_id", "gold", "split", "sample_group"]]
    rev = pd.read_parquet(reviews_path, columns=["review_id", "department", "title", "text"])
    return hand.merge(rev, on="review_id")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reviews", default="reviews_sample")
    ap.add_argument("--hand", default=os.path.join(HERE, "hand_labels.xlsx"))
    ap.add_argument("--confusion", action="store_true", help="also print the hand label vs rule table (counts only)")
    a = ap.parse_args()

    ev = load_gold(a.hand, a.reviews)
    ev["pred"] = [rules.label_review(t, d, ti)["complaint_type"] for t, d, ti in zip(ev.text, ev.department, ev.title)]
    test = ev[ev.split == "test"]
    groups = [("tune rows (rules were tuned on these)", ev[ev.split == "tune"]),
              ("test rows, all", test),
              ("test rows, random (headline)", test[test.sample_group == "random"])]
    out = pd.DataFrame([{"reviews": name, **summary(sub.gold, sub.pred)} for name, sub in groups]).round(3)
    print(out.to_string(index=False))
    if a.confusion:
        print("\nTest rows, all: hand label (rows) vs word lists (columns)")
        print(pd.crosstab(test.gold, test.pred).to_string())


if __name__ == "__main__":
    main()
