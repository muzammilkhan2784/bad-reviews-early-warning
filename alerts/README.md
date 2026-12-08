# alerts/ (Quincy)

Catches products that are starting to go bad, and tests whether the alerts come early.
Output: **`product_daily`** (Table 3 in `docs/columns.md`).

## Files

| File | What it does |
|---|---|
| `product_daily.py` | Spark job: 30-day rolling counts, watch list, alert, `alert_date` → `product_daily` |
| `backtest.py` | Do alerts come before the rating falls? vs a star-only rule and random days; 14 / 30 / 60-day windows |
| `control_treatment.py` | Flagged products vs matched unflagged ones over the next 90 days |
| `money.py` | Rough money estimate → `results/money_estimate.md` (every assumption and source) |
| `charts.py` | Charts → `docs/charts/backtest_*.png`, `control_treatment.png` |
| `config.py` | Rule numbers (`AlertConfig`) and `get_spark()` (laptop and spark-submit) |
| `test_product_daily.py` | Edge cases, plus `--sample`: checks every row against a plain Python version |
| `label_sample.py` | Stand-in `reviews_labeled` for the sample, from Tanisha's `rules.py` (local testing only) |

## The rule

- **Problem review:** `complaint_type` is defect or safety (`--labeled`). Without labels, any 1-2 star review.
- **Watch list:** from the product's first problem review.
- **Alert:** on a day with new reviews, the product has 10+ reviews and 3+ problem reviews in the last 30 days, and
  its problem share is at least 2x its baseline. Baseline = the higher of the department's share over the previous
  365 days and the product's own older share (if 20+ older reviews). It clears when the share falls back to the
  baseline; `alert_date` is the first day it fired.
- **No look-ahead:** each row uses only reviews up to its date.
- **Rows:** only on days a product's numbers change (a review comes in or leaves the window), not every day.
  Between rows nothing changes, so draw it as steps.

## Run it

Setup (Spark 3.5 needs Python 3.11/3.12, `pandas<3` and Java 17; `get_spark()` picks Java 17 if your default is newer):

```bash
$(brew --prefix python@3.11)/bin/python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt "pandas<3" "numpy<2.3"
```

On the sample (unzipped `reviews_sample/` in the repo root), in this order:

```bash
.venv/bin/python alerts/product_daily.py --input reviews_sample --output data/product_daily
.venv/bin/python alerts/test_product_daily.py --sample
.venv/bin/python alerts/label_sample.py
.venv/bin/python alerts/backtest.py --input reviews_sample --labeled data/reviews_labeled
.venv/bin/python alerts/control_treatment.py --input reviews_sample --labeled data/reviews_labeled \
    --time-unit year --no-window-band --rating-step 0.5
.venv/bin/python alerts/money.py --input reviews_sample
.venv/bin/python alerts/charts.py
```

On the full data: `spark-submit --py-files alerts/config.py alerts/<script>.py --input <reviews_clean> --labeled
<reviews_labeled>`. Use the default matching options for `control_treatment.py` (the ones above are for the small
sample) and `money.py --product-share 1`.

## Results on the sample (Dec 8, wider word lists, defect + safety, 30-day window)

Tables are in `results/`. The sample is small (0.3% of products), so read these as first results.

| Rule | Followed by a 0.3-star fall within a year | vs random | Median warning | Rating when flagged |
|---|---|---|---|---|
| **Our alert** (362 products) | **19.8%** (95% range 15.9-24.5) | **1.8x** | **82 days** | **4.00** |
| Star-only rule (same number of flags) | 16.8% (13.2-21.2) | 1.5x | 54 days | 3.74 |
| Random day (base rate) | 11.1% (9.4-13.1) | 1.0x | | 4.36 |

- **Alerts beat chance** and fire while the product still shows about 4 stars, about 3 months before the rating falls.
- **The edge over a star-only rule is not proven yet** (ranges overlap); the full data should tell.
- **30 days is the best window** (1.8x chance; 14 days 1.5x, 60 days 1.6x).
- **Most alerts (80%) are not followed by a fall.** An alert means "look at this product now", not a prediction.
- **By department:** best in Toys (3.2x chance), then Electronics and Home (about 1.5x). Clothing is too uncertain
  to call, and in Beauty the alert is no better than chance: Beauty has few defect complaints, and Clothing ratings
  fall mostly over fit (28%) and listing (11%) complaints, not defects (24%).
- **Control vs treatment:** flagged products keep almost twice the 1-2 star share of matched products (26.8% vs 14.3%) in
  the 90 days after the alert. Matched on rating too, they lose 0.06 stars vs 0.01 (difference -0.05, range -0.08
  to -0.02). Nobody acted on these alerts, so this is what happens if nobody does.
- **Money:** about $41 in returns per flagged product over 90 days, $716K a year across the 5 departments (80%
  range $289K-$1.6M, from a Monte Carlo). Lost sales and safety costs are not included.

## Notes

- The sample's `review_ts` is stored in nanoseconds, which Spark 3.5 can't read. These scripts only use `review_date`.
- All_Beauty (practice set) is left out.
