# classify/ (Tanisha)

Works out, for every 1–2★ review, **what the complaint is about** and **who should fix it**, then writes a
short tip for each flagged product.

Output tables (see `docs/columns.md`):

* **`reviews_labeled`**: `review_id, complaint_type, owner, failure_days, failure_bucket, failed_part`.
  Only 1–2★ reviews are in it; any review not in it counts as `none`.
* **`action_cards`**: `parent_asin, owner, main_problem, failed_part, failure_bucket, recommendation`.

## Files

| file | what it does |
|---|---|
| `rules.py` | the word lists and all the logic (complaint type, owner, failure days/bucket, failed part) |
| `test_rules.py` | 184 tricky cases ("break out" = safety, "not worth it" = other…). Run `python test_rules.py` after any change |
| `01_label_reviews.ipynb` | applies the rules with Spark → `reviews_labeled` + summary CSVs in `results/` |
| `02_make_labeling_sheet.ipynb` | picks 300 bad reviews → `hand_labels.xlsx` (the answer sheet) |
| `sheet_layout.py` | the sheet layout: labeller split, tune/test split, owner formula, agreement_check tab |
| `03_train_and_compare.ipynb` | Spark ML (TF-IDF + logistic regression) vs word lists: precision, recall, F1 |
| `04_seller_tips.ipynb` | one card + tip per flagged product → `action_cards` |

## Complaint types (most serious first)

If a review fits more than one type, the most serious one wins:

`safety > defect > fake > expired > not_as_described > fit > packaging > shipping > price > other`

| type | owner | examples |
|---|---|---|
| safety | vendor | rash, burned my skin, caught fire, melted, sharp edges, choking hazard; Beauty "broke me out" |
| defect | vendor | stopped working, broke, leaked, fell apart, ripped, shrank, missing pieces, battery died |
| fake | vendor | fake, counterfeit, knock-off, not genuine, not the original |
| expired | vendor | expired, old stock, dried out, separated |
| not_as_described | vendor | not as pictured, looks nothing like, different colour, see-through, not compatible |
| fit | vendor | runs small, too tight, doesn't fit, size up |
| packaging | amazon | box crushed, package opened, leaked all over the box |
| shipping | amazon | arrived broken, never arrived, wrong item, late, used item |
| price | vendor | overpriced, dollar store, not worth the price |
| other | (empty) | "not worth it", "don't buy", "poor quality" on its own, Beauty "didn't work for my hair" |

Rules agreed with the group:
* "not worth it", "don't buy", "not recommend" on their own → other.
* "poor quality" / "cheap" on their own → other; defect only if something actually failed.
* Beauty: "didn't work" → other, unless it's an electric device (dryer, trimmer, "won't turn on").
* `failure_days`, `failure_bucket`, `failed_part` are filled only for defect and safety.
  `failure_bucket` = dead_on_arrival (<7 days), early (<90), durability (90–730), wear_out (>730), unknown.
* The review title is used as well as the text (titles often say "Broke after 2 weeks").

## Step by step

1. **Run on the sample.** Put the unzipped `reviews_sample` folder next to the notebooks and run `01_label_reviews.ipynb`.
   Read the examples at the bottom; if something is wrong, fix `rules.py`, add a case to `test_rules.py`, rerun.
2. **Hand-label.** Upload `hand_labels.xlsx` to the BigData-Project Drive folder (opens in Google Sheets).
   Rows 1–150 = Tanisha, 151–300 = Muzammil. Fill in `complaint_type` and `failed_part`; `owner` fills itself in.
   Then each person labels their 15 rows in the `agreement_check` tab **without looking** at the other's answers.
   Download from Google Sheets as .xlsx (so the owner formulas are saved as values) and put it next to the notebooks.
   * Rows 1–100 (`split = tune`) may be used to improve `rules.py`.
   * Rows 101–300 (`split = test`) are only for the final score. Don't change the rules because of them.
3. **Compare.** Run `03_train_and_compare.ipynb`. It writes `results/model_comparison.csv`,
   `results/per_type_metrics.csv` and `results/labeller_agreement.csv` for the report. The headline score uses
   the random reviews in the test rows. Improve `rules.py` only from the "mistakes" table (tune rows), then rerun 01 and 03.
4. **Run on the full data.** Muzammil runs notebook 01 on the cluster with `INPUT_PATH` set to the HDFS path of
   `reviews_clean` (~34M bad reviews, about 20–40 min). `rules.py` must sit next to the notebook.
5. **Seller tips.** When Quincy's `product_daily` exists, set `ALERTS_PATH` in notebook 04; when Rohit's search
   results exist, set `SIMILAR_PATH`. Run it to get `action_cards`.
6. **Push to GitHub.** Commit the notebooks, `rules.py`, `test_rules.py`, `README.md` and `results/*.csv` to `classify/`.
   Don't commit data folders (`reviews_sample/`, `reviews_labeled/`, `action_cards/`, `models/`).

## No AI calls per review

Everything in `reviews_labeled` comes from keyword rules (`rules.py`) and a Spark ML logistic regression.
Nothing is sent to ChatGPT/Claude, so it scales to the full 34M reviews. Only the optional seller-tip text in
notebook 04 can use an LLM (a few hundred products).

## Results on the hand labels (Dec 8, wider word lists)

300 reviews labelled by Tanisha (1–150) and Muzammil (151–300). Rules were tuned on rows 1–100 only;
scores below are on the **135 random reviews in rows 101–300** (`results/model_comparison.csv`).

| method | accuracy | macro-F1 | quality problem precision | recall | F1 |
|---|---|---|---|---|---|
| A word lists | 60% | 0.43 | 79% | 66% | 0.72 |
| B model (weak labels) | 60% | 0.47 | 82% | 64% | 0.72 |
| C model (hand labels) | 47% | 0.21 | 79% | 52% | 0.63 |
| D hybrid | 62% | 0.44 | 77% | 69% | 0.73 |

First version of the word lists (Dec 7), same test rows: A 47% / F1 0.59, D hybrid 50% / F1 0.64.

* Tuning on rows 1–100 alone did not carry over to the test rows (they stayed at about 50%). What did work: reading
  samples of the 93k unlabelled bad reviews that landed in `other`, adding 151 checked patterns for the complaints the
  lists missed ("lasted 3 months", "then died", "only one of three worked"), and fixing wrong matches ("toxic smell",
  "on Fire TV", Beauty "doesn't last"). The test rows were never looked at for this and were scored once at the end.
* `other` fell from 45.5% to 38.2% of bad reviews. On the test rows the lists still say `other` 40% of the time and the
  hand labels 28%, so some real complaints are still missed.
* The word lists are precise for safety (92%), fake, packaging, and now find about 6 in 10 real defects (was 5 in 10).
* `python score_rules.py --reviews <reviews_clean>` scores `rules.py` on the hand labels without Spark.
* The wider lists label about 4x slower than the first version.
  So `reviews_labeled` **undercounts** problems; trends over time and between departments are still comparable
  because the same rules run everywhere.
* Labeller agreement on 30 double-labelled rows (15 each, labelled blind): 83%, Cohen's kappa 0.78.
  On the yes/no question "is this a defect or safety problem?" the two labellers agreed on 97%.

## Known limits

* Word lists miss complaints in other languages and very indirect wording; that's what the model comparison measures.
* `failed_part` is the part named closest to the failure; it can be wrong when a review names several parts.
* About a third of defect reviews say *when* it failed; the rest are `unknown`.
