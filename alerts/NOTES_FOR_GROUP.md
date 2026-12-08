# Notes for the group (alerts/, Quincy)

Details and results: `alerts/README.md`.

- **Muzammil:** set `PROBLEM_TYPES = {"defect", "safety"}` and `min_reviews = 10` in `streaming/alert_rule.py`, and fix
  the "problem" line in `docs/columns.md` (it says "anything except other or price"). Then please run
  `product_daily.py`, `backtest.py` and `control_treatment.py` on the full data (commands in the README).
- **Tanisha:** send the HDFS path of `reviews_labeled` when it's ready. The full-data alerts need it.
- **Rohit:** `product_daily` only has a row on days a product's numbers change, so draw it as step lines (don't fill
  gaps with zeros). Alert rows are `alert = true`.
- **Everyone, please OK:** 30-day window, and "rating fell" = the average rating drops 0.3 stars within a year (the
  backtest depends on both).
