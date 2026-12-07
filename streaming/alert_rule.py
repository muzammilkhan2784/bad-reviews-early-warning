"""Watch list and 30-day alert rule used by the streaming demo.

The numbers in RuleConfig are stand-ins until Quincy's batch rule (alerts/)
is final. Change them here and both the consumer and any test pick them up.

Rule, per product (parent_asin):
  - A review is a "problem" when Tanisha's complaint_type is defect, safety,
    fake or expired. Until that column exists, any 1 to 2 star review counts.
  - Watch list: the product joins after its first problem review.
  - Alert: a watched product alerts when, over the last 30 days,
      * it has at least min_reviews reviews and min_problems problem reviews, and
      * its problem share is at least `ratio` times its baseline, where the
        baseline is the department's normal share, or the product's own older
        share if that is higher and it has enough history.
  - The alert clears when the 30-day share falls back to the baseline.
    alert_date always keeps the first day the alert fired.
"""
import datetime as dt
from dataclasses import dataclass

PROBLEM_TYPES = {"defect", "safety", "fake", "expired"}


@dataclass(frozen=True)
class RuleConfig:
    window_days: int = 30
    min_reviews: int = 5      # reviews in the last 30 days
    min_problems: int = 3     # problem reviews in the last 30 days
    ratio: float = 2.0        # 30-day share must be this many times the baseline
    min_history: int = 20     # older reviews needed before the product's own share is used


DEFAULT = RuleConfig()


def is_problem(rating, complaint_type=None):
    if isinstance(complaint_type, str) and complaint_type:
        return complaint_type in PROBLEM_TYPES
    return int(rating) <= 2


def new_state(hist_n=0, hist_p=0, first_problem=None):
    """State for a product. hist_* come from the batch history before the stream starts."""
    return {
        "window": [],            # [[day_ordinal, n_reviews, n_problem], ...] for the last 30 days
        "hist_n": int(hist_n),   # reviews older than the window
        "hist_p": int(hist_p),
        "on_watchlist": first_problem is not None,
        "watch_date": first_problem,
        "alert": False,
        "alert_date": None,
        "n_alerts": 0,
        "department": None,
        "product_title": None,
        "last_date": None,
        "last_problem": None,
    }


def _evict(st, today, cfg):
    """Move days that fell out of the 30-day window into the history counts."""
    oldest = today - cfg.window_days + 1
    w = st["window"]
    while w and w[0][0] < oldest:
        _, n, p = w.pop(0)
        st["hist_n"] += n
        st["hist_p"] += p


def metrics(st, dept_normal, cfg=DEFAULT):
    n30 = sum(d[1] for d in st["window"])
    p30 = sum(d[2] for d in st["window"])
    share = p30 / n30 if n30 else 0.0
    own = st["hist_p"] / st["hist_n"] if st["hist_n"] >= cfg.min_history else 0.0
    baseline = max(dept_normal, own)
    return {"n30": n30, "p30": p30, "share": share, "baseline": baseline}


def row(kind, st, dept_normal, cfg=DEFAULT, date=None):
    m = metrics(st, dept_normal, cfg)
    return {
        "kind": kind,
        "department": st["department"],
        "product_title": st["product_title"],
        "date": date or st["last_date"],
        "n_reviews_30d": m["n30"],
        "n_problem_30d": m["p30"],
        "problem_share_30d": round(m["share"], 4),
        "baseline_share": round(m["baseline"], 4),
        "dept_normal": round(dept_normal, 4),
        "on_watchlist": bool(st["on_watchlist"]),
        "watch_date": st["watch_date"],
        "alert": bool(st["alert"]),
        "alert_date": st["alert_date"],
        "n_alerts": st["n_alerts"],
        "last_problem": st["last_problem"],
    }


def update(st, reviews, dept_normal, cfg=DEFAULT):
    """Apply reviews (dicts, sorted by review_ts) to one product's state.

    Returns the watch and alert events that fired, in order.
    """
    events = []
    for r in reviews:
        ts = r["review_ts"]
        day = ts.date() if hasattr(ts, "date") else dt.date.fromisoformat(str(ts)[:10])
        o = day.toordinal()
        _evict(st, o, cfg)

        prob = is_problem(r["rating"], r.get("complaint_type"))
        w = st["window"]
        if w and w[-1][0] == o:
            w[-1][1] += 1
            w[-1][2] += int(prob)
        else:
            w.append([o, 1, int(prob)])

        st["department"] = r.get("department") or st["department"]
        st["product_title"] = r.get("product_title") or st["product_title"]
        st["last_date"] = day.isoformat()

        if prob:
            text = " ".join(str(r.get("text") or "").split())[:200]
            st["last_problem"] = f"{int(r['rating'])} star: {r.get('title') or ''} - {text}".strip()
            if not st["on_watchlist"]:
                st["on_watchlist"] = True
                st["watch_date"] = day.isoformat()
                events.append(row("watch", st, dept_normal, cfg, day.isoformat()))

        m = metrics(st, dept_normal, cfg)
        fire = (
            st["on_watchlist"]
            and m["n30"] >= cfg.min_reviews
            and m["p30"] >= cfg.min_problems
            and m["share"] >= cfg.ratio * m["baseline"]
        )
        if fire and not st["alert"]:
            st["alert"] = True
            st["n_alerts"] += 1
            if not st["alert_date"]:
                st["alert_date"] = day.isoformat()
            events.append(row("alert", st, dept_normal, cfg, day.isoformat()))
        elif st["alert"] and (m["n30"] == 0 or m["share"] <= m["baseline"]):
            st["alert"] = False
    return events
