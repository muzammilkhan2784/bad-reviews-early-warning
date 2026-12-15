# Shared column list

Everyone codes against these exact column names. Please do not rename columns.
If you need a new column, add it here first and tell the group.

## Table 1: reviews_clean (Muzammil)

One row per review, already joined to its product.

| Column | Type | Meaning |
|---|---|---|
| review_id | string | Unique ID for the review (hash of user, product, time and text) |
| parent_asin | string | Product ID. Use this for all product-level work |
| asin | string | Variant ID (a size or colour of the product) |
| user_id | string | Reviewer ID |
| department | string | Category file name, e.g. All_Beauty |
| main_category | string | From product info. Not reliable as a department label |
| product_title | string | Product name |
| store | string | Brand or seller name |
| price | double | Price in dollars, null if missing |
| rating | int | 1 to 5 stars |
| is_negative | boolean | True when rating is 1 or 2 |
| title | string | Review title |
| text | string | Review text |
| text_len | int | Number of characters in text |
| review_date | date | Day the review was written |
| review_ts | timestamp | Exact time the review was written |
| year | int | Year of the review (also a folder in the Parquet files) |
| month | int | Month of the review |
| verified_purchase | boolean | Amazon's verified purchase flag |
| helpful_vote | long | Number of helpful votes |
| trust_score | double | 0 to 1, higher means more trustworthy |

## Table 2: reviews_labeled (Tanisha)

Joins to Table 1 on review_id. **Only 1 to 2 star reviews** (is_negative = true, about 34M rows),
not all 215M. A review that is not in this table counts as complaint_type = none.

| Column | Meaning |
|---|---|
| review_id | Same ID as Table 1 |
| complaint_type | defect, safety, fake, expired, shipping, packaging, price, fit, not_as_described, other |
| owner | vendor or amazon (who should fix it) |
| failure_days | Days until it failed, if the review says so |
| failure_bucket | dead_on_arrival, early, durability, wear_out, unknown |
| failed_part | e.g. battery, handle, zipper |

Labeling rules (agreed Dec 6):

- **defect** means something physically broke, stopped working or is missing (pump broke,
  dryer died, zipper split, missing pieces). An electric device that "didn't work" is a defect.
- **"Didn't work for me"** about a cream, shampoo or similar (the product did nothing, or did not
  suit the person's hair or skin) is **other**, not defect.
- **not_as_described** (owner vendor): the item is different from the listing (looks different,
  wrong colour or material, not compatible, much smaller than pictured).
- If a review fits more than one type, pick the most serious:
  safety > defect > fake > expired > not_as_described > fit > packaging > shipping > price > other.
- Reviews that only say the person is unhappy ("not worth it", "don't buy") are **other**.

## Table 3: product_daily (Quincy)

One row per product on each day its numbers change (a review comes in or leaves the 30-day window). Draw it as step lines.

| Column | Meaning |
|---|---|
| parent_asin, department, date | Product and day |
| n_reviews_30d | Reviews in the last 30 days |
| n_problem_30d | Problem reviews in the last 30 days |
| problem_share_30d | n_problem_30d divided by n_reviews_30d |
| on_watchlist | True after the first 1 to 2 star problem review |
| alert | True when the 30-day problem share is well above normal |
| alert_date | First day the alert fired |

## Table 4: action_cards (Tanisha writes the text, Rohit stores it)

One row per flagged product.

| Column | Meaning |
|---|---|
| parent_asin | Product |
| owner | Who should act: vendor or amazon |
| main_problem | The main complaint type |
| failed_part | The part that fails most |
| failure_bucket | When it usually fails |
| recommendation | What buyers report and what to fix, written by rules from the product's reviews |

## Working without waiting

- Tanisha: start from the raw review file. You only need text and rating.
- Quincy: treat every review with is_negative = true as a problem for now. Switch to complaint_type when Table 2 exists.
  Table 2 only has 1 to 2 star reviews, so left-join it to Table 1 and treat missing rows as none.
  Count a review as a problem when complaint_type is defect or safety (as in the proposal).
  n_reviews_30d still counts every review from Table 1.
- Rohit: use made-up rows with these column names, then swap in the real tables.
