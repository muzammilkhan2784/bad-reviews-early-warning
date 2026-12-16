"""Rough money estimate: what fixing a product at alert time could save in returns.

Run after control_treatment.py (it reads the matched pairs it saves):

    .venv/bin/python alerts/money.py --input reviews_sample

Writes alerts/results/money_estimate.md (the write-up) and alerts/results/money_estimate.csv.

Per flagged product, over the 90 days after the alert:

  1. extra bad reviews  = the product's 1-2 star reviews minus what it would have had at its matched
                          controls' 1-2 star share (control vs treatment, matched on rating too)   MEASURED
  2. avoidable          = extra x share a fix prevents x share of the 90 days after the fix lands
  3. unhappy buyers     = avoidable / share of unhappy buyers who write a review
  4. returns            = unhappy buyers x share who return the item
  5. money              = returns x the product's price x cost of a return (share of the price)

The range comes from a Monte Carlo: the measured part is resampled over flagged products (with each
product's own price), each assumption is drawn from a triangular distribution (low, central, high),
and the number of flagged products per year from a Poisson. Stacking every assumption at its extreme
at once (all low or all high) is shown only as a footnote: it is very unlikely and gives a
meaninglessly wide range, so it is not used.
"""
import argparse
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DAYS = 90
SAMPLE_PRODUCT_SHARE = 0.003     # the team sample keeps 0.3% of products (pipeline/sample.py)
N_DRAWS = 20000

# name: (low, central, high, description, where it comes from). "low" = the value that saves least.
ASSUMPTIONS = {
    "fix_effect": (0.25, 0.50, 1.00, "share of the extra bad reviews a fix prevents",
                   "Assumption, no source. A fix may cover only part of the problem (one batch, one part)."),
    "fix_lag_days": (60, 30, 14, "days from the alert until fixed units reach buyers",
                     "Assumption, no source. Units already in the warehouse still ship."),
    "review_rate": (0.10, 0.05, 0.02, "share of unhappy buyers who write a review",
                    "Assumption, no source found. Self-reported surveys (e.g. ShopperApproved 2021: 43% "
                    "'often or always') overstate it; unhappy buyers review more often than happy ones."),
    "return_rate": (0.30, 0.50, 0.70, "share of unhappy buyers who return the item",
                    "Assumption, no source. For context: 17.6% of all online sales are returned "
                    "(NRF / Appriss Retail 2023)."),
    "return_cost": (0.20, 0.27, 0.30, "cost of one return as a share of the item price",
                    "Published estimates: 27% (Optoro) and 21% (Pitney Bowes), both quoted by Eightx. The 30% high "
                    "value is our own. Apparel can be higher (one estimate: 66%), and "
                    "defective items often can't be resold, so this is on the low side."),
}


def extra_bad_reviews(ct_dir, version):
    """Per flagged product: extra 1-2 star reviews in the 90 days after the alert vs its matched controls."""
    f = pd.read_parquet(os.path.join(ct_dir, version, "flagged.parquet"))
    c = pd.read_parquet(os.path.join(ct_dir, version, "controls.parquet"))
    pairs = pd.read_parquet(os.path.join(ct_dir, version, "pairs.parquet"))
    for df, cols in ((f, ["index_date"]), (c, ["index_date"]), (pairs, ["index_date", "control_date"])):
        for col in cols:
            df[col] = pd.to_datetime(df[col])
    ctrl = (pairs.merge(c.rename(columns={"parent_asin": "control_asin", "index_date": "control_date"}),
                        on=["control_asin", "control_date"])
            .groupby("parent_asin").bad_share_next_90d.mean().rename("control_bad_share"))
    m = f.merge(ctrl, on="parent_asin").merge(pairs[["parent_asin", "department"]].drop_duplicates(), on="parent_asin")
    m = m[m.reviews_next_90d > 0].copy()
    m["bad_next"] = m.bad_share_next_90d * m.reviews_next_90d
    m["expected_bad"] = m.control_bad_share * m.reviews_next_90d
    m["extra_bad"] = m.bad_next - m.expected_bad
    return m


def dollars(x):
    """$1.2M, $35K or $35: readable at any size."""
    if abs(x) >= 1e6:
        return f"${x / 1e6:,.1f}M"
    if abs(x) >= 1e4:
        return f"${x / 1e3:,.0f}K"
    return f"${x:,.0f}"


def factor(v):
    """Everything after the measured part: dollars per (extra bad review x dollar of price)."""
    return (v["fix_effect"] * (DAYS - v["fix_lag_days"]) / DAYS / v["review_rate"]
            * v["return_rate"] * v["return_cost"])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", default="reviews_sample", help="reviews_clean (for prices)")
    p.add_argument("--control-treatment", default="data/control_treatment")
    p.add_argument("--backtest", default="data/backtest/flags_defect_safety_30d.parquet",
                   help="backtest flags (for how many products are flagged per year)")
    p.add_argument("--year", type=int, default=2022, help="year used for 'flagged per year' (last full year)")
    p.add_argument("--product-share", type=float, default=SAMPLE_PRODUCT_SHARE,
                   help="share of all products in --input (0.003 for the sample, 1 for the full data)")
    p.add_argument("--results", default=os.path.join(HERE, "results"))
    p.add_argument("--seed", type=int, default=1)
    a = p.parse_args()
    rng = np.random.default_rng(a.seed)

    # --- measured: extra bad reviews x the product's own price -------------------------------
    m = extra_bad_reviews(a.control_treatment, "rating")
    reviews = pd.read_parquet(a.input, columns=["parent_asin", "department", "price"])
    n_depts = reviews.department.nunique()   # departments in the data (for the labels)
    price = reviews.groupby("parent_asin").price.max()
    dept_median = (reviews.drop_duplicates("parent_asin").groupby("department").price.median())
    m["price"] = m.parent_asin.map(price)
    m["price_known"] = m.price.notna()
    m["price"] = m.price.fillna(m.department.map(dept_median))
    m["extra_x_price"] = m.extra_bad * m.price
    boot = np.array([m.extra_x_price.sample(len(m), replace=True, random_state=int(s)).mean()
                     for s in rng.integers(0, 2**31, 4000)])
    boot_extra = np.array([m.extra_bad.sample(len(m), replace=True, random_state=int(s)).mean()
                           for s in rng.integers(0, 2**31, 4000)])

    # --- flagged products per year -------------------------------------------------------------
    flags = pd.read_parquet(a.backtest)
    alerts = flags[(flags.rule == "problem-share alert") & (flags["draw"] == 0)]
    per_year_sample = int((pd.to_datetime(alerts.flag_date).dt.year == a.year).sum())
    per_year = per_year_sample / a.product_share

    # --- Monte Carlo ---------------------------------------------------------------------------
    draws = {k: rng.triangular(min(lo, hi), ce, max(lo, hi), N_DRAWS) for k, (lo, ce, hi, *_) in ASSUMPTIONS.items()}
    measured = rng.choice(boot, N_DRAWS)
    years = (rng.poisson(per_year_sample, N_DRAWS) / a.product_share) if a.product_share < 1 else np.full(N_DRAWS, per_year)
    per_product = measured * factor(draws)
    per_year_money = per_product * years
    pct = lambda x: np.percentile(x, [50, 10, 90])  # noqa: E731

    # Pieces of the chain (median and 80% range), for the table.
    extra = rng.choice(boot_extra, N_DRAWS)
    avoid = extra * draws["fix_effect"] * (DAYS - draws["fix_lag_days"]) / DAYS
    buyers = avoid / draws["review_rate"]
    returns = buyers * draws["return_rate"]

    # --- one at a time: which input drives the range --------------------------------------------
    cen = {k: t[1] for k, t in ASSUMPTIONS.items()}
    sens = [("Extra bad reviews x price (measured; 95% range)",
             max(np.percentile(boot, 2.5), 0) * factor(cen) * per_year,
             np.percentile(boot, 97.5) * factor(cen) * per_year)]
    for k, (lo, ce, hi, desc, _) in ASSUMPTIONS.items():
        sens.append((desc[0].upper() + desc[1:], m.extra_x_price.mean() * factor({**cen, k: lo}) * per_year,
                     m.extra_x_price.mean() * factor({**cen, k: hi}) * per_year))
    if a.product_share < 1:
        lo_n, hi_n = np.percentile(rng.poisson(per_year_sample, 100000), [10, 90]) / a.product_share
        sens.append(("Flagged products per year (sample count)", m.extra_x_price.mean() * factor(cen) * lo_n,
                     m.extra_x_price.mean() * factor(cen) * hi_n))
    sens.sort(key=lambda r: -(r[2] / max(r[1], 1e-9)))

    rows = [
        ("extra_bad_reviews_per_product", *pct(extra)),
        ("bad_reviews_avoided_per_product", *pct(avoid)),
        ("unhappy_buyers_avoided_per_product", *pct(buyers)),
        ("returns_avoided_per_product", *pct(returns)),
        ("money_saved_per_product", *pct(per_product)),
        ("flagged_products_per_year", *pct(years)),
        ("money_saved_per_year_all_departments", *pct(per_year_money)),
    ]
    out = pd.DataFrame(rows, columns=["measure", "median", "p10", "p90"])
    os.makedirs(a.results, exist_ok=True)
    out.round(3).to_csv(os.path.join(a.results, "money_estimate.csv"), index=False)

    r = out.set_index("measure")
    one = lambda x: f"{x:.1f}"  # noqa: E731
    whole = lambda x: f"{x:,.0f}"  # noqa: E731
    short_source = {
        "fix_effect": "Assumption (no source)",
        "fix_lag_days": "Assumption (no source)",
        "review_rate": "No source found; surveys overstate it",
        "return_rate": "Assumption (no source)",
        "return_cost": "Optoro 27%, Pitney Bowes 21% (both quoted by Eightx); 30% is our own",
    }
    top3 = ", ".join(name.split(" (")[0].lower() for name, _, _ in sens[:3])
    lines = [
        "# Money estimate (rough)",
        "",
        f"What fixing a flagged product at alert time could save in **returns** over the 90 days after the alert "
        f"(`alerts/money.py`, {a.input}).",
        "",
        "| | Median | 80% range |",
        "|---|---|---|",
        "| Extra bad reviews vs matched products (measured) | {} | {} - {} |".format(*map(one, r.loc["extra_bad_reviews_per_product"])),
        "| Returns avoided per product | {} | {} - {} |".format(*map(whole, r.loc["returns_avoided_per_product"])),
        "| Money saved per flagged product | {} | {} - {} |".format(*map(dollars, r.loc["money_saved_per_product"])),
        "| **Money saved per year, {} departments** ({} flagged products) | **{}** | **{} - {}** |".format(
            n_depts, whole(r.loc["flagged_products_per_year", "median"]),
            *map(dollars, r.loc["money_saved_per_year_all_departments"])),
        "",
        "**How:** extra bad reviews x share a fix prevents x share of the 90 days after the fix lands / share of unhappy "
        "buyers who write a review x share who return x the product's price x cost of a return.",
        "",
        f"**Monte Carlo:** the calculation is repeated {N_DRAWS:,} times, each time with random values for the "
        "uncertain inputs within their ranges below. The median is the middle result; the 80% range leaves out the "
        "most extreme 10% at each end.",
        "",
        "| Input | Low | Central | High | Source |",
        "|---|---|---|---|---|",
        "| Extra bad reviews per product | {} | {} | {} | Measured: control vs treatment, matched on rating "
        "too ({} products; range = 80%) |".format(*map(one, r.loc["extra_bad_reviews_per_product", ["p10", "median", "p90"]]),
                                                    len(m)),
    ]
    for k, (lo, ce, hi, desc, _) in ASSUMPTIONS.items():
        show = (lambda x: f"{x:g} days") if k == "fix_lag_days" else (lambda x: f"{100 * x:g}%")
        lines.append(f"| {desc[0].upper() + desc[1:]} | {show(lo)} | {show(ce)} | {show(hi)} | {short_source[k]} |")
    lines += [
        "",
        f"Prices are each product's own (missing: department median). Flagged products per year: {per_year_sample} "
        f"first alerts in {a.year}" + (f", scaled up from the sample ({a.product_share:g} of products)." if a.product_share < 1 else "."),
        "",
        f"**Biggest drivers of the range:** {top3}. "
        + ("The measured one will narrow on the full data; the others need outside information."
           if a.product_share < 1 else "The measured one comes from the full data; the others need outside information."),
        "",
        "**Not included:** lost sales from the lower rating, problems lasting past 90 days (the 1-2 star "
        "share doesn't fade by itself), safety costs, and the cost of the fix.",
        "",
        "Sources: [NRF / Appriss Retail 2023](https://nrf.com/research/2023-consumer-returns-retail-industry), "
        "[Eightx](https://eightx.co/blog/average-ecommerce-returns-processing-cost-per-item-by-vertical-2026), "
        "[Shopify](https://www.shopify.com/blog/ecommerce-returns), "
        "[ShopperApproved 2021](https://results.shopperapproved.com/blog/ecommerce-psychology-of-product-reviews-survey-2021).",
    ]
    with open(os.path.join(a.results, "money_estimate.md"), "w") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
