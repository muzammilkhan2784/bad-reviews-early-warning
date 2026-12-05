# Data notes

## Where the data is

| What | Where |
|---|---|
| Raw files (5 departments + All_Beauty) | NYU Dataproc HDFS `/user/mp7654_nyu_edu/project/raw/<Dept>/` |
| Clean Parquet (Table 1, reviews_clean) | NYU Dataproc HDFS `/user/mp7654_nyu_edu/project/clean/reviews/department=<Dept>/year=<YYYY>/` |
| Small sample for the team | Shared Drive folder `BigData-Project/sample/` |

Raw sizes on HDFS (gzipped JSON Lines): Beauty_and_Personal_Care 3.4 GB, Toys_and_Games 2.4 GB,
Electronics 7.3 GB, Home_and_Kitchen 10.5 GB, Clothing_Shoes_and_Jewelry 10.4 GB. Total about 34 GB.

## Cleaning results (pipeline/clean.py, run Nov 30, 2026 on NYU Dataproc)

| Department | Raw reviews | Clean reviews | Dropped | Products | Matched to product info | 1-2 star share | Dates | Runtime |
|---|---|---|---|---|---|---|---|---|
| All_Beauty (practice) | 701,528 | 693,547 | 7,981 | 112,496 | 100% | 20.7% | 2000-11-01 to 2023-09-09 | 45 s |
| Toys_and_Games | 16,260,406 | 16,061,332 | 199,074 | 889,856 | 100% | 14.7% | 1998-10-18 to 2023-09-13 | 11 min |
| Beauty_and_Personal_Care | 23,911,390 | 23,632,807 | 278,583 | 1,028,126 | 100% | 17.2% | 2000-04-01 to 2023-09-13 | 16 min |
| Electronics | 43,886,944 | 43,368,326 | 518,618 | 1,609,131 | 100% | 17.3% | 1996-11-18 to 2023-09-13 | 41 min |
| Clothing_Shoes_and_Jewelry | 66,033,346 | 65,245,442 | 787,904 | 7,212,948 | 100% | 14.2% | 1998-07-11 to 2023-09-13 | 50 min |
| Home_and_Kitchen | 67,409,944 | 66,600,981 | 808,963 | 3,730,628 | 100% | 15.7% | 1998-05-29 to 2023-09-13 | 60 min |
| **5 departments total** | **217,502,030** | **214,908,888** | **2,593,142 (1.2%)** | **14,470,689** | **100%** | | | **about 3 hours** |

What was dropped: reviews with empty text, a rating outside 1 to 5, a missing product ID, a date
outside 1996 to 2023, or an exact duplicate (same user, product, time and text).

## Things to know about the data

- Timestamps are milliseconds since 1970. clean.py turns them into review_ts and review_date.
- Use parent_asin for product-level work. asin is the size or colour variant.
- main_category is not a reliable department label. Use department (the file name).
- price comes in as a number, text or missing. clean.py keeps only the number; missing stays null.
- There are no star-only ratings. Every review has text.
- Bad reviews are a minority (14 to 17% are 1 to 2 stars), and true product-quality complaints are rarer still.
- Clothing has many more products per review than the other departments (7.2M products for 65M reviews),
  so most clothing products have very few reviews. Alert rules need a minimum review count.

## Team sample (pipeline/sample.py, 0.3% of products, every review for each one)

Files: folder `reviews_sample/` (22 pieces, part-00 to part-21, 92 MB) in the shared Drive folder `BigData-Project/sample/`.
Download the whole folder (Drive gives a zip), unzip it, and read the folder as one table.
Same 21 columns as the full clean data. Open it with `pd.read_parquet("reviews_sample")` (the folder name, not one file).

| Department | Reviews | Products | 1-2 star share |
|---|---|---|---|
| Beauty_and_Personal_Care | 69,367 | 3,047 | 16.8% |
| Clothing_Shoes_and_Jewelry | 206,512 | 21,532 | 14.4% |
| Electronics | 106,108 | 4,798 | 17.6% |
| Home_and_Kitchen | 159,598 | 11,208 | 15.7% |
| Toys_and_Games | 48,787 | 2,735 | 17.2% |
| All_Beauty (practice set) | 4,006 | 322 | 13.3% |
| **Total** | **594,378** | | |

Dates: 2000-01-02 to 2023-09-12. All_Beauty is the practice department; filter it out
(`df[df.department != "All_Beauty"]`) when reporting results for the five main departments.

## MapReduce word count (mapreduce/, run Dec 4, 2026 on NYU Dataproc)

| Step | Result |
|---|---|
| Spark export of 1-2 star reviews (5 departments) | 33,667,332 bad reviews, about 19 min |
| Hadoop Streaming word + phrase count (20 reducers) | 293 seconds |
| Output | top 50 words and top 50 two-word phrases per department, with the share of bad reviews that mention each (`top_words.tsv`) |

Bad reviews per department: Home_and_Kitchen 10,428,688; Clothing_Shoes_and_Jewelry 9,294,165;
Electronics 7,518,641; Beauty_and_Personal_Care 4,061,828; Toys_and_Games 2,364,010.

Full output: `docs/results/top_words.tsv`. Readable version with starting keyword lists for the
complaint classifier: `docs/word_lists.md` (also in Drive `BigData-Project/results/`).

## Speed test: raw JSON vs Parquet (pipeline/speed_test.py, Dec 4, 2026)

Question asked each time: reviews, 1-2 star reviews and average rating per department.

| Test | Data | Time |
|---|---|---|
| 1. Raw gzipped JSON | Toys_and_Games (16.3M reviews) | 118.4 s |
| 2. Clean Parquet | Toys_and_Games (16.1M reviews) | 17.6 s |
| 3. Clean Parquet | All 5 departments (214.9M reviews) | 95.5 s |

- Parquet is about 7x faster than raw JSON on the same department.
- Parquet answers for all five departments (13x more reviews) faster than raw JSON answers for one.
- Why: a .jsonl.gz file cannot be split, so one CPU core must unzip and parse the whole file.
  Parquet is many column files, so all cores work at once and only the rating column is read.
- The raw JSON count is a little higher (16,260,406 vs 16,061,332) because it still has the
  empty and duplicate reviews that cleaning removed.

Chart: `docs/charts/full_speed_test.png`. Raw output: `docs/results/speed_test.txt`.

## Storage sizes on HDFS (hdfs dfs -du, Dec 4, 2026)

| Department | Raw gzipped JSON | Clean Parquet |
|---|---|---|
| Home_and_Kitchen | 10.5 GB | 17.4 GB |
| Clothing_Shoes_and_Jewelry | 10.4 GB | 15.4 GB |
| Electronics | 7.3 GB | 12.6 GB |
| Beauty_and_Personal_Care | 3.4 GB | 6.0 GB |
| Toys_and_Games | 2.4 GB | 4.1 GB |
| All_Beauty (practice) | 128 MB | 177 MB |
| **Total** | **34.1 GB** | **55.7 GB** |

The clean Parquet is about 1.6x **bigger** than the raw files, not smaller. Parquet was chosen for speed,
not size. Why it is bigger:

- The raw files use gzip, which squeezes text hard. Spark's Parquet uses snappy by default, which is
  faster to read but compresses less.
- The join copies the product columns (product_title, store, main_category, price) onto every review
  instead of storing them once per product.
- New columns were added: review_id (a 64-character code), review_ts, review_date, year, month,
  is_negative, text_len and trust_score. review_id is random-looking, so it hardly compresses.

If space mattered, we could write with zstd or gzip compression, keep product details in a separate
table, and use a shorter review_id. None of this is needed for the project: we have 1.4 TB free.

Chart: `docs/charts/full_storage_size.png`. Raw output: `docs/results/sizes.txt`.
