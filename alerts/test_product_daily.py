"""Checks for product_daily.py. Run from the repo root:

    .venv/bin/python alerts/test_product_daily.py            # small hand-made cases
    .venv/bin/python alerts/test_product_daily.py --sample   # + compare every row on the sample

The --sample check rebuilds the whole table with a plain Python loop (no Spark
windows) and compares every row and column, so a mistake in the window
functions would show up as a mismatch.
"""
import argparse
import bisect
import datetime as dt
import os
import sys
from collections import defaultdict

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config import DEFAULT, AlertConfig, get_spark  # noqa: E402
from product_daily import build, table_columns  # noqa: E402

D0 = dt.date(2020, 1, 1)
DEPT = "Electronics"


def day(i):
    return D0 + dt.timedelta(days=i)


# --------------------------------------------------------------------------
# Plain Python version of the rule (the "answer key")
# --------------------------------------------------------------------------
def reference(reviews: pd.DataFrame, cfg: AlertConfig) -> pd.DataFrame:
    """Same table as build(), computed with loops. reviews: parent_asin, department,
    review_date, rating, is_problem (one row per review)."""
    W = cfg.window_days
    r = reviews.copy()
    r["day"] = r["review_date"].map(lambda d: d.toordinal())
    last_day = r["day"].max()

    # Department normal per calendar day, from earlier days only.
    normal = {}
    for dept, g in r.groupby("department"):
        d0 = g["day"].min()
        size = last_day - d0 + 1
        n = np.zeros(size, dtype=np.int64)
        p = np.zeros(size, dtype=np.int64)
        np.add.at(n, g["day"].values - d0, 1)
        np.add.at(p, g["day"].values - d0, g["is_problem"].astype(int).values)
        cn = np.concatenate([[0], np.cumsum(n)])   # cn[i] = reviews on days d0 .. d0+i-1
        cp = np.concatenate([[0], np.cumsum(p)])
        for i in range(size):
            lo = max(0, i - cfg.dept_normal_days)
            tn, tp = cn[i] - cn[lo], cp[i] - cp[lo]
            if tn >= cfg.dept_min_reviews:
                normal[(dept, d0 + i)] = tp / tn
            elif cn[i] > 0:
                normal[(dept, d0 + i)] = cp[i] / cn[i]
            else:
                normal[(dept, d0 + i)] = None

    rows = []
    for asin, g in r.groupby("parent_asin", sort=False):
        dept = g["department"].iloc[0]
        per_day = defaultdict(lambda: [0, 0, 0])
        for d, prob, rating in zip(g["day"], g["is_problem"], g["rating"]):
            per_day[d][0] += 1
            per_day[d][1] += int(prob)
            per_day[d][2] += int(rating)
        rdays = sorted(per_day)
        cum_n = np.cumsum([per_day[d][0] for d in rdays])
        cum_p = np.cumsum([per_day[d][1] for d in rdays])
        cum_r = np.cumsum([per_day[d][2] for d in rdays])

        def upto(d):  # totals of review days <= d
            i = bisect.bisect_right(rdays, d)
            return (cum_n[i - 1], cum_p[i - 1], cum_r[i - 1]) if i else (0, 0, 0)

        events = sorted(set(rdays) | {d + W for d in rdays if d + W <= last_day})
        alert, alert_day, watch_day = False, None, None
        for d in events:
            n_day, p_day, _ = per_day.get(d, (0, 0, 0))
            n_tot, p_tot, r_tot = upto(d)
            n_old, p_old, _ = upto(d - W)
            n_win, p_win = n_tot - n_old, p_tot - p_old
            if p_day > 0 and watch_day is None:
                watch_day = d
            share = p_win / n_win if n_win else 0.0
            own = p_old / n_old if n_old >= cfg.min_history else 0.0
            dn = normal.get((dept, d))
            base = max(dn, own) if dn is not None else None
            fire = (watch_day is not None and n_day > 0 and n_win >= cfg.min_reviews
                    and p_win >= cfg.min_problems and base is not None and share >= cfg.ratio * base)
            if fire:
                alert = True
                alert_day = alert_day or d
            elif n_win == 0 or (base is not None and share <= base):
                alert = False
            rows.append({
                "parent_asin": asin, "department": dept, "date": dt.date.fromordinal(d),
                f"n_reviews_{W}d": n_win, f"n_problem_{W}d": p_win,
                f"problem_share_{W}d": round(share, 4),
                "on_watchlist": watch_day is not None, "alert": alert,
                "alert_date": dt.date.fromordinal(alert_day) if alert_day else None,
                "n_reviews_total": n_tot, "avg_rating_to_date": round(r_tot / n_tot, 4),
                "baseline_share": None if base is None else round(base, 4),
            })
    return pd.DataFrame(rows)


def run_spark(spark, reviews: pd.DataFrame, cfg: AlertConfig) -> pd.DataFrame:
    sdf = spark.createDataFrame(reviews.assign(review_id=[f"r{i}" for i in range(len(reviews))],
                                               is_negative=reviews["is_problem"]))
    cols = table_columns(cfg.window_days) + ["n_reviews_total", "avg_rating_to_date", "baseline_share"]
    return build(sdf, cfg).select(cols).toPandas()


def compare(got: pd.DataFrame, exp: pd.DataFrame, label: str) -> int:
    key = ["parent_asin", "date"]
    got = got.sort_values(key).reset_index(drop=True)
    exp = exp.sort_values(key).reset_index(drop=True)
    if len(got) != len(exp):
        print(f"FAIL {label}: {len(got)} rows from Spark, {len(exp)} expected")
        m = got.merge(exp, on=key, how="outer", indicator=True)
        print(m[m["_merge"] != "both"][key + ["_merge"]].head(10).to_string())
        return 1
    bad = 0
    for c in exp.columns:
        a, b = got[c], exp[c]
        if c == "date" or c.endswith("_date") and not c.startswith("avg_"):
            a, b = pd.to_datetime(a), pd.to_datetime(b)       # date objects vs datetime64
            same = (a == b) | (a.isna() & b.isna())
        elif c in key:
            same = (a == b)
        elif a.dtype.kind == "f" or b.dtype.kind == "f" or c.startswith(("problem_share", "avg_", "baseline")):
            # Spark rounds halves up, Python's round() to even: allow one unit in the 4th decimal.
            a, b = pd.to_numeric(a), pd.to_numeric(b)
            same = ((a - b).abs() < 1.5e-4) | (a.isna() & b.isna())
        else:
            same = (a.astype(object).where(a.notna(), None) == b.astype(object).where(b.notna(), None))
        if not same.all():
            bad += 1
            idx = ~same
            print(f"FAIL {label}: column {c}, {int(idx.sum())} rows differ, e.g.")
            print(pd.concat([got.loc[idx, key + [c]].head(5),
                             exp.loc[idx, [c]].head(5).rename(columns={c: c + "_expected"})], axis=1).to_string())
    print(("OK  " if not bad else "FAIL"), f"{label}: {len(got):,} rows, {len(exp.columns)} columns")
    return bad


# --------------------------------------------------------------------------
# Small hand-made cases
# --------------------------------------------------------------------------
def background(n_days=400, per_day=1, bad_every=10, asin="BG"):
    """A steady product so the department has a normal share (here 10%)."""
    rows = []
    k = 0
    for i in range(n_days):
        for _ in range(per_day):
            prob = k % bad_every == 0
            rows.append((asin, DEPT, day(i), 1 if prob else 5, prob))
            k += 1
    return rows


def frame(rows):
    return pd.DataFrame(rows, columns=["parent_asin", "department", "review_date", "rating", "is_problem"])


def check(cond, msg):
    print(("OK  " if cond else "FAIL"), msg)
    return 0 if cond else 1


def hand_cases(spark):
    cfg = DEFAULT
    W = cfg.window_days
    bad = 0

    # 1. One bad review: counted for exactly W days, then a zero row on day + W.
    rows = background() + [("ONE", DEPT, day(400), 1, True)]
    out = run_spark(spark, frame(rows), cfg)
    one = out[out.parent_asin == "ONE"].sort_values("date")
    bad += check(list(one.date) == [day(400)], "ONE: review on the last day in the data, no zero row after it")
    rows = background(n_days=460) + [("ONE", DEPT, day(400), 1, True)]
    out = run_spark(spark, frame(rows), cfg)
    one = out[out.parent_asin == "ONE"].sort_values("date")
    bad += check(list(one.date) == [day(400), day(400 + W)], f"ONE: rows on the review day and day+{W}")
    bad += check(list(one[f"n_reviews_{W}d"]) == [1, 0], "ONE: window count 1 then 0")
    bad += check(list(one.on_watchlist) == [True, True], "ONE: stays on the watch list")
    bad += check(not one.alert.any(), "ONE: no alert from one review")

    # 2. Minimum reviews: 9 reviews with 5 bad must not alert, 10 with 5 bad must.
    nine = [("NINE", DEPT, day(420), 1 if i < 5 else 5, i < 5) for i in range(9)]
    ten = [("TEN", DEPT, day(420), 1 if i < 5 else 5, i < 5) for i in range(10)]
    out = run_spark(spark, frame(background(460) + nine + ten), cfg)
    bad += check(not out[out.parent_asin == "NINE"].alert.any(), "NINE: below min_reviews, no alert")
    t = out[(out.parent_asin == "TEN") & (out.date == day(420))].iloc[0]
    bad += check(bool(t.alert) and t.alert_date == day(420), "TEN: alert fires on the day, alert_date set")
    bad += check(abs(t.baseline_share - 0.1) < 0.01, f"TEN: baseline is the 10% dept normal (got {t.baseline_share})")

    # 3. Clears when the share falls back, alert_date keeps the first day, no look-ahead.
    rows = (background(460) + ten
            + [("TEN", DEPT, day(410), 5, False)]                                 # before the alert
            + [("TEN", DEPT, day(425), 5, False) for _ in range(60)])             # many good reviews
    out = run_spark(spark, frame(rows), cfg)
    t = out[out.parent_asin == "TEN"].set_index("date")
    bad += check(pd.isna(t.loc[day(410), "alert_date"]) and not t.loc[day(410), "alert"],
                 "TEN: no alert_date before the alert (no look-ahead)")
    bad += check(bool(t.loc[day(420), "alert"]), "TEN: alert on day 420")
    bad += check(not t.loc[day(425), "alert"] and t.loc[day(425), "alert_date"] == day(420),
                 "TEN: cleared on day 425 (share 5/71 <= 10%), alert_date still day 420")

    # 4. Everything also matches the loop version.
    bad += compare(run_spark(spark, frame(rows), cfg), reference(frame(rows), cfg), "hand cases vs loop")
    return bad


def sample_check(spark, path, cfg):
    cols = ["parent_asin", "department", "review_date", "rating", "is_negative"]
    pdf = pd.read_parquet(path, columns=cols)
    pdf = pdf[pdf.department != "All_Beauty"].rename(columns={"is_negative": "is_problem"})
    print(f"sample: {len(pdf):,} reviews, {pdf.parent_asin.nunique():,} products")
    sdf = spark.read.parquet(path).select("review_id", *cols)
    out_cols = table_columns(cfg.window_days) + ["n_reviews_total", "avg_rating_to_date", "baseline_share"]
    got = build(sdf, cfg).select(out_cols).toPandas()
    exp = reference(pdf, cfg)
    for c in ("alert",):
        print(f"      alerted products: Spark {got[got[c]].parent_asin.nunique()}, loop {exp[exp[c]].parent_asin.nunique()}")
    return compare(got, exp, f"sample, window {cfg.window_days}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--sample", nargs="?", const="reviews_sample", default=None)
    a = p.parse_args()
    spark = get_spark("test-product-daily")
    bad = hand_cases(spark)
    if a.sample:
        for w in (30, 14):
            bad += sample_check(spark, a.sample, AlertConfig(window_days=w))
    print(f"\n{bad} failures")
    spark.stop()
    return bad


if __name__ == "__main__":
    raise SystemExit(main())
