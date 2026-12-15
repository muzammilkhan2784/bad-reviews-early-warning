"""Tailored "What to fix" cards for the flagged products the dashboard lists (full data).

Notebook 04 writes one template tip per product. On the full data every product a
visitor can open (the showcase from pipeline/serving_tables.py) gets a card written
for that product: an LLM reads the product's own numbers and complaint reviews and
writes the diagnosis and the steps. This is the one place the project uses an LLM:
per product, never per review (classification stays rule-based).

Nothing the LLM writes is trusted as is. `check` tests every card against the
product's evidence: every number must come from the facts or the quoted reviews, the
quote must be copied word for word from one of the product's reviews, and steps that
repeat across many products (generic advice) are rejected. Cards that fail are sent
back once with the reasons; anything still failing gets the rule-based card
(classify/rule_cards.py), which needs no LLM.

No LLM? Run prepare, then finish: every product gets the rule-based card.

    python classify/seller_cards.py prepare --evidence <serve>/evidence --reviews <serve>/reviews_clean --work <dir>
    (optional, with an LLM: it writes <work>/written/<batch>.json for each
     <work>/batches/<batch>.json, following <work>/PROMPT.md; then run check)
    python classify/seller_cards.py check  --work <dir>
    python classify/seller_cards.py finish --work <dir> --out <serve>/action_cards.json [--rules-only]
"""
import argparse
import glob
import html
import json
import os
import re
from collections import Counter

from rule_cards import complaint_phrases, is_electrical, is_textile, part_fits, rule_card
from symptoms import SAFETY, count_symptoms, rank_symptoms

PROBLEMS = ("defect", "safety")
OWNER = {"defect": "vendor", "safety": "vendor"}
BUCKETS = ("dead_on_arrival", "early", "durability", "wear_out")
BUCKET_TEXT = {"dead_on_arrival": "in the first week", "early": "within 3 months",
               "durability": "between 3 months and 2 years", "wear_out": "after more than 2 years"}
PART_TEXT = {"charging_port": "charging port", "heating_element": "heating element", "earbud": "earbuds",
             "connectivity": "Bluetooth/Wi-Fi connection", "audio": "sound/speaker", "limb": "arms and legs",
             "pieces": "parts", "storage": "storage/drive", "plating": "plating/finish"}
REVIEWS_PER_PACKET = 8
TAGS = re.compile(r"<[^>]+>")
SAMPLE_COUNT = re.compile(r"\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+(?:other\s+|more\s+)?"
                          r"(?:of the\s+)?(?:reviews|reviewers|buyers|customers|people|complaints)\b", re.I)
NUMBER = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])\d+(?:\.\d+)?")

PROMPT = """# Writing the "What to fix" cards

You are writing the "What to fix" card for flagged Amazon products, one card per product.
A product is flagged when the share of its recent 1-2 star reviews that report a defect or a
safety problem jumps to at least twice its usual level. The card is read by the seller (or
the Amazon team) who has to act on it, on the product page of a dashboard. It is shown as:

    Check the defect.  <recommendation>
    WHAT TO DO
    1. <step>   2. <step>   3. <step>
    "<quote>"  One buyer's review

Each batch file lists packets. A packet holds one product's facts (counts computed from all of
its reviews) and up to 8 of its most helpful complaint reviews (R1..R8). Write from the packet
only. Do not use outside knowledge about the brand or product.

For each product write:
- recommendation: 2 or 3 short sentences that say what is going wrong with THIS product, how
  often, and when it tends to happen. Name the part or the failure the reviews describe (for
  example "the TV gets stuck in a reboot loop after a software update"), not just the category.
  Use one or two numbers from the facts (for example "94 of the 205 defect reviews name the
  screen"). Do not start with "As a seller" and do not repeat the headline.
- steps: 2 or 3 concrete actions, each one sentence, written as an instruction. They must
  follow from what these reviews say (what to test, what to change, what to tell buyers, what
  to check with the factory). If the facts show 3 or more safety complaints, one step must deal
  with the safety risk. If fit_small/fit_big show a clear direction, you may use it.
  Avoid advice that would fit any product ("monitor reviews", "improve quality control",
  "contact the manufacturer", "respond to customers") unless you say exactly what to check.
- quote: a short excerpt (one sentence or part of one, 20 to 200 characters) copied EXACTLY,
  character for character, from one review in the packet that shows the main problem. Do not
  fix spelling, do not join pieces with "...", do not add or drop words.
- quote_review: the label of that review, for example "R2".

Rules for numbers: every number you write must appear in the packet (facts or the quoted
reviews). Do not work out new percentages or totals; the facts already include the shares you
may need (for example main_share_of_bad_pct). You only see a few of the product's reviews, so
never count them yourself ("four reviews describe a shock"): say "some buyers" or "one buyer",
or use a count from the facts.
Plain, simple English. No marketing tone, no exclamation marks, no emojis.

Write a JSON array to the output file named in your task, one object per packet, in order:
[{"parent_asin": "...", "recommendation": "...", "steps": ["...", "..."], "quote": "...", "quote_review": "R1"}]
"""


def clean_text(text):
    t = html.unescape(text or "")
    t = TAGS.sub(" ", t)
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", t).strip()


def pct(a, b):
    return round(100 * a / b) if a is not None and b else None


def load_evidence(path):
    rows = []
    for f in sorted(glob.glob(os.path.join(path, "*.json"))):
        with open(f, encoding="utf-8") as fh:
            rows += [json.loads(line) for line in fh if line.strip()]
    return rows


def facts_of(e):
    """The numbers and names a card may use, from one evidence packet."""
    n = lambda k: e.get(k) or 0  # noqa: E731
    counts = {t: n(f"n_{t}") for t in ("safety", "defect", "fake", "expired", "not_as_described", "fit",
                                       "packaging", "shipping", "price", "other")}
    n_bad = sum(counts.values())
    main = "safety" if counts["safety"] >= counts["defect"] and counts["safety"] > 0 else "defect"
    n_quality = counts["defect"] + counts["safety"]
    parts = [{"part": PART_TEXT.get(p["part"], p["part"]).replace("_", " "), "code": p["part"], "n": p["n"]}
             for p in (e.get("parts") or [])]
    timing = {b: n(f"t_{b}") for b in BUCKETS}
    dated = sum(timing.values())
    bucket = max(BUCKETS, key=lambda b: (timing[b], -BUCKETS.index(b))) if dated else None
    med = e.get("median_failure_days")
    return {
        "product": {"title": clean_text(e.get("product_title"))[:200], "store": e.get("store"),
                    "department": (e.get("department") or "").replace("_", " "), "price": e.get("price"),
                    "reviews_total": e.get("reviews_total") or e.get("n_reviews")},
        "alert": {"date": e.get("alert_date"), "problem_reviews_30d": e.get("n_problem_30d"),
                  "reviews_30d": e.get("n_reviews_30d"),
                  "problem_share_30d_pct": pct(e.get("problem_share_30d"), 1),
                  "usual_share_pct": pct(e.get("baseline_share"), 1),
                  "reviews_before_alert": e.get("reviews_before_alert")},
        "rating": {"at_alert": round(e["rating_at_alert"], 2) if e.get("rating_at_alert") else None,
                   "90_days_after": round(e["rating_90d_after"], 2) if e.get("rating_90d_after") else None,
                   "365_days_after": round(e["rating_365d_after"], 2) if e.get("rating_365d_after") else None,
                   "latest": round(e["rating_last"], 2) if e.get("rating_last") else None,
                   "last_review_date": e.get("last_review_date")},
        "complaints_1_2_star": {"total": n_bad, **{k: v for k, v in counts.items() if v}},
        "main_problem": main,
        "main_problem_reviews": counts[main],
        "main_share_of_bad_pct": pct(counts[main], n_bad),
        "defect_or_safety_reviews": n_quality,
        "failed_parts": [{"part": p["part"], "reviews": p["n"], "share_of_defect_safety_pct": pct(p["n"], n_quality)}
                         for p in parts],
        "failure_timing": {"reviews_that_say_when": dated,
                           **{BUCKET_TEXT[b]: timing[b] for b in BUCKETS if timing[b]},
                           "median_days_to_failure": med,
                           "median_months_to_failure": round(med / 30) if med else None},
        "problem_reviews_90_days_after_alert": e.get("problems_90d_after"),
        "fit_small": e.get("fit_small"), "fit_big": e.get("fit_big"),
        "_part_code": parts[0]["code"] if parts else None, "_part_codes": [p["code"] for p in parts],
        "_bucket": bucket,
    }


def reviews_of(e):
    out = []
    for i, r in enumerate((e.get("reviews") or [])[:REVIEWS_PER_PACKET], 1):
        out.append({"label": f"R{i}", "id": r["id"], "date": r["date"], "stars": r["rating"],
                    "type": r["complaint_type"], "part": r.get("failed_part"), "days": r.get("failure_days"),
                    "helpful": r.get("helpful_vote"), "title": clean_text(r.get("title"))[:160],
                    "text": clean_text(r.get("text"))[:600]})
    return out


def packet_of(e):
    """One product's packet (what a card is written from), from its evidence row."""
    f = facts_of(e)
    return {"parent_asin": e["parent_asin"],
            "facts": {k: v for k, v in f.items() if not k.startswith("_")},
            "reviews": reviews_of(e),
            "_meta": {k: f[k] for k in ("_part_code", "_part_codes", "_bucket")}}


def build_packets(rows, reviews=None):
    rows = sorted(rows, key=lambda e: (e.get("department") or "", e["parent_asin"]))
    packets = {e["parent_asin"]: packet_of(e) for e in rows if e.get("n_defect") or e.get("n_safety")}
    if reviews:
        add_phrases(packets, reviews)
    return packets


def prepare(a):
    os.makedirs(os.path.join(a.work, "batches"), exist_ok=True)
    os.makedirs(os.path.join(a.work, "written"), exist_ok=True)
    rows = load_evidence(a.evidence)
    packets = build_packets(rows, a.reviews)
    with open(os.path.join(a.work, "packets.json"), "w", encoding="utf-8") as fh:
        json.dump(packets, fh, ensure_ascii=False)
    asins = list(packets)
    names = []
    for i in range(0, len(asins), a.batch):
        name = f"batch_{i // a.batch:03d}"
        names.append(name)
        with open(os.path.join(a.work, "batches", name + ".json"), "w", encoding="utf-8") as fh:
            json.dump([{k: v for k, v in packets[x].items() if k != "_meta"} for x in asins[i:i + a.batch]],
                      fh, ensure_ascii=False, indent=1)
    with open(os.path.join(a.work, "PROMPT.md"), "w", encoding="utf-8") as fh:
        fh.write(PROMPT)
    print(f"{len(packets)} packets in {len(names)} batches ({len(rows) - len(packets)} skipped: no defect/safety reviews)")


def add_phrases(packets, path):
    """Words and phrases that come up far more in this product's defect/safety reviews than in
    the rest of its department's (classify/rule_cards.py). Read from the serving reviews table."""
    import duckdb
    src = os.path.join(path, "*.parquet").replace("\\", "/")
    rows = duckdb.sql(f"SELECT parent_asin, department, title, text, complaint_type FROM read_parquet('{src}') "
                      "WHERE complaint_type IN ('defect', 'safety')").fetchall()
    read_complaints(packets, rows)


def read_complaints(packets, rows):
    """Add what the complaints say to each packet: phrases and symptoms, with review counts.
    rows: (parent_asin, department, title, text, complaint_type) of defect/safety reviews. Rows of products
    without a packet only serve as the comparison group."""
    titles = {x: f"{p['facts']['product']['title']} {p['facts']['product']['store'] or ''}" for x, p in packets.items()}
    texts, unsafe = {}, {}
    for asin, _, title, text, kind in rows:
        if asin in packets:
            t = clean_text(f"{title or ''}. {text or ''}")
            texts.setdefault(asin, []).append(t)
            if kind == "safety":
                unsafe.setdefault(asin, []).append(t)
    found = complaint_phrases([r[:4] for r in rows], titles)
    for x, p in packets.items():
        f = p["facts"]
        hit = found.get(x)
        if hit and hit["phrases"]:
            f["complaint_phrases"] = hit["phrases"]
        if x in texts:
            name, dept = f["product"]["title"] or "", f["product"]["department"] or ""
            # Electrical by its title, or because buyers name a battery, cord, motor...
            powered = is_electrical(name, dept) or any(
                c["part"] in ("battery", "charger", "charging port", "cord", "power", "motor", "switch") and c["reviews"] >= 2
                for c in f["failed_parts"])
            f["complaint_reviews_read"] = len(texts[x])
            f["symptoms"] = [{"code": c, "reviews": n} for c, n in rank_symptoms(
                count_symptoms(texts[x]), len(texts[x]), powered,
                is_textile(name) or dept.startswith("Clothing"), f["main_problem"] == "safety")][:3]
            hazards = Counter({c: n for c, n in count_symptoms(unsafe.get(x, [])).items() if c in SAFETY and n >= 2})
            if hazards:
                f["safety_symptom"] = hazards.most_common(1)[0][0]


# ---------------------------------------------------------------- checking

def numbers_in(text):
    return {float(m.replace(",", "")) for m in NUMBER.findall(text or "")}


def allowed_numbers(packet):
    nums = set(float(x) for x in range(0, 13)) | {24.0, 30.0, 48.0, 60.0, 90.0, 100.0, 365.0}

    def walk(v):
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            nums.add(float(v))
            nums.add(float(round(v)))
            nums.add(round(float(v), 1))
        elif isinstance(v, str):
            nums.update(numbers_in(v))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(packet["facts"])
    for r in packet["reviews"]:
        nums.update(numbers_in(r["text"]))
        nums.update(numbers_in(r["title"]))
    return nums


def facts_numbers(packet):
    nums = set()

    def walk(v):
        if isinstance(v, bool) or v is None:
            return
        if isinstance(v, (int, float)):
            nums.update({float(v), float(round(v)), round(float(v), 1)})
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk({k: v for k, v in packet["facts"].items() if k != "product"})
    return nums


def norm_quote(s):
    return re.sub(r"\s+", " ", clean_text(s)).strip().casefold()


def step_key(s):
    return re.sub(r"[^a-z ]", "", re.sub(r"\d+", "#", s.lower())).strip()


def check_card(card, packet):
    problems = []
    rec = (card.get("recommendation") or "").strip()
    steps = [s.strip() for s in (card.get("steps") or []) if isinstance(s, str) and s.strip()]
    quote = (card.get("quote") or "").strip().strip('"').strip()
    if not 60 <= len(rec) <= 520:
        problems.append(f"recommendation must be 60-520 characters (is {len(rec)})")
    if rec.lower().startswith(("as a seller", "check the")):
        problems.append("recommendation must not start with 'As a seller' or repeat the headline")
    if not 2 <= len(steps) <= 3:
        problems.append(f"need 2 or 3 steps (got {len(steps)})")
    if any(len(s) > 240 for s in steps):
        problems.append("each step must be at most 240 characters")
    if "!" in rec + "".join(steps):
        problems.append("no exclamation marks")
    allowed = allowed_numbers(packet)
    bad_nums = sorted({x for x in numbers_in(rec + " " + " ".join(steps)) if x not in allowed})
    if bad_nums:
        problems.append("numbers not found in the packet: " + ", ".join(f"{x:g}" for x in bad_nums))
    if not numbers_in(rec) & facts_numbers(packet):
        problems.append("recommendation should use at least one count from the facts")
    counted = SAMPLE_COUNT.search(rec + " " + " ".join(steps))
    if counted:
        problems.append(f"'{counted.group(0)}' counts the sample reviews; say 'some buyers' or use a count from the facts")
    by_label = {r["label"]: r for r in packet["reviews"]}
    source = by_label.get((card.get("quote_review") or "").strip())
    if not 20 <= len(quote) <= 220:
        problems.append(f"quote must be 20-220 characters (is {len(quote)})")
    elif source is None:
        problems.append("quote_review must be one of " + ", ".join(by_label))
    elif norm_quote(quote) not in norm_quote(source["text"]) and norm_quote(quote) not in norm_quote(source["title"]):
        problems.append(f"quote is not copied exactly from {source['label']}")
    return problems, {"recommendation": rec, "steps": steps, "quote": quote,
                      "quote_review_id": source["id"] if source else None}


def check(a):
    packets = json.load(open(os.path.join(a.work, "packets.json"), encoding="utf-8"))
    written = {}
    for f in sorted(glob.glob(os.path.join(a.work, "written", "*.json"))):
        try:
            for c in json.load(open(f, encoding="utf-8")):
                if isinstance(c, dict) and c.get("parent_asin") in packets:
                    written[c["parent_asin"]] = c          # later files (retries) win
        except (json.JSONDecodeError, TypeError) as err:
            print(f"unreadable {os.path.basename(f)}: {err}")
    results = {}
    for asin, c in written.items():
        problems, clean = check_card(c, packets[asin])
        results[asin] = {"ok": not problems, "problems": problems, **clean}
    # Generic advice: the same step (numbers aside) on many products.
    seen = Counter(step_key(s) for r in results.values() for s in r["steps"])
    openers = Counter(" ".join(r["recommendation"].lower().split()[:6]) for r in results.values())
    for r in results.values():
        rep = [s for s in r["steps"] if seen[step_key(s)] >= 3]
        if rep:
            r["problems"].append("step repeated on other products (too generic): " + rep[0])
        if openers[" ".join(r["recommendation"].lower().split()[:6])] >= 6:
            r["problems"].append("recommendation opens like many other cards; write it for this product")
        r["ok"] = not r["problems"]
    missing = [x for x in packets if x not in results]
    failed = {k: v for k, v in results.items() if not v["ok"]}
    with open(os.path.join(a.work, "check.json"), "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=1)
    # Retry batches: the failed and missing packets with the reasons.
    retry_dir = os.path.join(a.work, "retry")
    os.makedirs(retry_dir, exist_ok=True)
    for f in glob.glob(os.path.join(retry_dir, "*.json")):
        os.remove(f)
    todo = list(failed) + missing
    for i in range(0, len(todo), a.batch):
        chunk = []
        for x in todo[i:i + a.batch]:
            p = {k: v for k, v in packets[x].items() if k != "_meta"}
            if x in failed:
                p["previous_card"] = {k: written[x].get(k) for k in ("recommendation", "steps", "quote", "quote_review")}
                p["fix_these_problems"] = failed[x]["problems"]
            chunk.append(p)
        with open(os.path.join(retry_dir, f"retry_{i // a.batch:03d}.json"), "w", encoding="utf-8") as fh:
            json.dump(chunk, fh, ensure_ascii=False, indent=1)
    reasons = Counter(p.split(":")[0].split(" (")[0] for v in failed.values() for p in v["problems"])
    print(f"{len(packets)} packets | written {len(results)} | passed {len(results) - len(failed)} | "
          f"failed {len(failed)} | missing {len(missing)} | retry batches {-(-len(todo) // a.batch) if todo else 0}")
    for k, v in reasons.most_common():
        print(f"  {v:4d}  {k}")


# ---------------------------------------------------------------- rule-based cards

def rules_card(packet):
    """The rule-based card (no LLM), checked like an LLM card. Returns (card body, problems)."""
    card = rule_card(packet, PART_TEXT, PROBLEMS)
    problems, clean = check_card(card, packet)
    return clean, problems


def card_row(packet, body, written_by):
    f, meta = packet["facts"], packet["_meta"]
    code = meta["_part_code"]
    if written_by == "rules" and code and not part_fits(code, f["product"]["title"] or "", f["product"]["department"] or ""):
        code = None
    return {"parent_asin": packet["parent_asin"], "owner": OWNER[f["main_problem"]], "main_problem": f["main_problem"],
            "failed_part": code, "failure_bucket": meta["_bucket"] or "unknown", **body, "written_by": written_by}


def finish(a):
    packets = json.load(open(os.path.join(a.work, "packets.json"), encoding="utf-8"))
    path = os.path.join(a.work, "check.json")
    results = {} if a.rules_only or not os.path.exists(path) else json.load(open(path, encoding="utf-8"))
    cards, n_ai, flagged = [], 0, Counter()
    for asin, p in packets.items():
        r = results.get(asin)
        if r and r["ok"]:
            body = {k: r[k] for k in ("recommendation", "steps", "quote", "quote_review_id")}
            n_ai += 1
        else:
            body, problems = rules_card(p)
            flagged.update(x.split(":")[0].split(" (")[0] for x in problems)
        cards.append(card_row(p, body, "llm" if r and r["ok"] else "rules"))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        for c in cards:
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    print(f"{len(cards)} cards -> {a.out}: {n_ai} written by the LLM and checked, {len(cards) - n_ai} rule-based")
    for k, v in flagged.most_common():
        print(f"  rule-based cards failing the check: {v:4d}  {k}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("prepare")
    s.add_argument("--evidence", required=True)
    s.add_argument("--reviews", help="serving reviews_clean folder (parquet); adds the complaint phrases")
    s.add_argument("--work", required=True)
    s.add_argument("--batch", type=int, default=15)
    s = sub.add_parser("check")
    s.add_argument("--work", required=True)
    s.add_argument("--batch", type=int, default=15)
    s = sub.add_parser("finish")
    s.add_argument("--work", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--rules-only", action="store_true", help="ignore LLM cards; every product gets the rule-based card")
    a = p.parse_args()
    {"prepare": prepare, "check": check, "finish": finish}[a.cmd](a)


if __name__ == "__main__":
    main()
