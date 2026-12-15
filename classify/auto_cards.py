"""Make a "What to fix" card for any product straight from its reviews. No AI, no Spark.

Used in two places, so a new product never waits for someone to write its card:
  * api/import_results.py: every flagged product that has no card gets one during the import.
  * api/main.py: a product flagged by the live feed gets one when its page is opened.

Same path as the batch cards: label the reviews (rules.py), add up the evidence, build the card
(rule_cards.py), then run the same check as every other card (seller_cards.check_card).
"""
import re
from collections import Counter
from datetime import date

import rules
from seller_cards import PROBLEMS, card_row, packet_of, read_complaints, rules_card

SMALL = re.compile(r"\b(too small|runs small|too tight|tight|smaller|size up|narrow|short)\b")
BIG = re.compile(r"\b(too big|runs big|runs large|too large|loose|bigger|size down|baggy|wide|long)\b")
BREAKS = re.compile(r"<br\s*/?>", re.I)
BUCKETS = ("dead_on_arrival", "early", "durability", "wear_out")


def labelled(review):
    """The review with its complaint labels, running the keyword classifier when they are missing."""
    if review.get("complaint_type") and "failed_part" in review:
        return review
    return {**review, **rules.label_review(review.get("text") or "", review.get("department"), review.get("title"))}


def evidence_row(asin, reviews, product, alert=None):
    """The evidence for one product, like pipeline/serving_tables.py builds it with Spark.

    reviews: its 1-2 star reviews (review_id, rating, title, text, review_date, helpful_vote, department,
    and the labels when known). product: title, store, department. alert: the numbers on the alert day.
    """
    reviews = [labelled(r) for r in reviews if (r.get("rating") or 0) <= 2]
    kinds = Counter(r["complaint_type"] or "other" for r in reviews)
    quality = [r for r in reviews if r["complaint_type"] in PROBLEMS]
    parts = Counter(r["failed_part"] for r in quality if r["failed_part"])
    days = sorted(r["failure_days"] for r in quality if r["failure_days"] is not None)
    fit = [(r.get("text") or "").lower() for r in reviews if r["complaint_type"] == "fit"]

    def day(r):
        d = r.get("review_date")
        return d.isoformat() if isinstance(d, date) else str(d or "")[:10]

    best = sorted((r for r in reviews if r["complaint_type"] in rules.PRIORITY and len(r.get("text") or "") >= 40),
                  key=lambda r: (r["complaint_type"] not in PROBLEMS, -(r.get("helpful_vote") or 0),
                                 -len(r["text"]), r["review_id"]))
    buckets = Counter(r["failure_bucket"] for r in quality)
    return {
        "parent_asin": asin, "department": product.get("department"), "product_title": product.get("product_title"),
        "store": product.get("store"), **(alert or {}),
        **{f"n_{k}": kinds.get(k, 0) for k in (*rules.PRIORITY, "other")},
        "parts": [{"part": p, "n": n} for p, n in sorted(parts.items(), key=lambda x: (-x[1], x[0]))[:6]],
        **{f"t_{b}": buckets.get(b, 0) for b in BUCKETS},
        "median_failure_days": days[(len(days) - 1) // 2] if days else None,
        "fit_small": sum(bool(SMALL.search(t)) for t in fit) if fit else None,
        "fit_big": sum(bool(BIG.search(t)) for t in fit) if fit else None,
        "reviews": [{"id": r["review_id"][:12], "date": day(r), "rating": r["rating"],
                     "complaint_type": r["complaint_type"], "failed_part": r["failed_part"],
                     "failure_days": r["failure_days"], "helpful_vote": r.get("helpful_vote") or 0,
                     "title": BREAKS.sub(" ", r.get("title") or "")[:160],
                     "text": re.sub(r"\s+", " ", BREAKS.sub(" ", r.get("text") or "")).strip()[:900]}
                    for r in best[:12]],
    }


def cards_from_evidence(rows, complaints):
    """{parent_asin: card} for evidence rows. complaints: (parent_asin, department, title, text,
    complaint_type) of defect/safety reviews, from these products and others to compare with."""
    packets = {e["parent_asin"]: packet_of(e) for e in rows if e.get("n_defect") or e.get("n_safety")}
    read_complaints(packets, list(complaints))
    out = {}
    for asin, packet in packets.items():
        body, problems = rules_card(packet)
        # A card may go without a quote (no review has a usable sentence), but not with a failed check.
        if [p for p in problems if not p.startswith("quote")]:
            raise ValueError(f"card for {asin} failed the check: {problems}")
        if problems:
            body["quote"] = body["quote_review_id"] = None
        out[asin] = card_row(packet, body, "rules")
    return out


def cards_from_reviews(products, others=()):
    """{parent_asin: card}. products: {asin: {"product": {...}, "alert": {...}, "reviews": [...]}}."""
    rows, complaints = [], list(others)
    for asin, p in products.items():
        reviews = [labelled(r) for r in p["reviews"]]
        rows.append(evidence_row(asin, reviews, p["product"], p.get("alert")))
        complaints += [(asin, p["product"].get("department"), r.get("title"), r.get("text"), r["complaint_type"])
                       for r in reviews if r["complaint_type"] in PROBLEMS and (r.get("rating") or 0) <= 2]
    return cards_from_evidence(rows, complaints)
