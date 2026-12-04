# First look at the data (EDA findings)

Charts are in `docs/charts/`. Made by `eda/first_look.py`.

## Key findings

1. **The data is big and skewed.** 215 million clean reviews across 14.5 million products.
   Home & Kitchen and Clothing alone hold 61% of all reviews.
2. **Bad reviews are the minority.** Only 14 to 17% of reviews have 1 or 2 stars, and most
   reviews are 5 stars. Real product-quality complaints are a smaller slice still, so this
   is a rare-event problem, which is why we flag products early (the watch list).
3. **Most products have very few reviews.** In the sample, 71% of
   products (average across departments) have 5 reviews or fewer, while a small group of
   products with 100+ reviews holds most of the reviews. An alert needs a minimum review
   count, or a single angry review would trigger it.
4. **Bad reviews are becoming more common.** The share of 1-2 star reviews went from
   11.5% in 2015 to 19.6% in 2022 across the five departments.
5. **Most reviews are recent and verified.** Most reviews were written from 2018 on, and
   93% are verified purchases (average across departments),
   so the trust score mostly separates reviews by helpful votes and length.

## Full data (NYU cluster, all reviews)

| Department | raw reviews | clean reviews | products | reviews per product | 1-2 star % | clean time (min) |
|---|---|---|---|---|---|---|
| Electronics | 43,886,944 | 43,368,326 | 1,609,131 | 27.0 | 17.3 | 41.3 |
| Home & Kitchen | 67,409,944 | 66,600,981 | 3,730,628 | 17.9 | 15.7 | 60.0 |
| Clothing, Shoes & Jewelry | 66,033,346 | 65,245,442 | 7,212,948 | 9.0 | 14.2 | 50.1 |
| Beauty & Personal Care | 23,911,390 | 23,632,807 | 1,028,126 | 23.0 | 17.2 | 16.3 |
| Toys & Games | 16,260,406 | 16,061,332 | 889,856 | 18.0 | 14.7 | 11.1 |

## Sample: review details

| Department | reviews | products | verified_% | has_helpful_vote_% | median_text_chars | price_known_% | median_price_$ | mean_trust |
|---|---|---|---|---|---|---|---|---|
| Electronics | 106,108 | 4,798 | 92.5 | 22.1 | 123 | 51.2 | $25.99 | 0.61 |
| Home & Kitchen | 159,598 | 11,208 | 93.4 | 24.2 | 104 | 66.3 | $24.99 | 0.61 |
| Clothing, Shoes & Jewelry | 206,512 | 21,532 | 94.5 | 19.0 | 91 | 70.8 | $24.99 | 0.60 |
| Beauty & Personal Care | 69,367 | 3,047 | 91.4 | 28.2 | 110 | 73.7 | $14.99 | 0.60 |
| Toys & Games | 48,787 | 2,735 | 91.7 | 22.2 | 100 | 64.2 | $21.00 | 0.59 |

## Sample: reviews per product

| Department | median reviews per product | % with 1 review | % with 5 or fewer | % with 100+ |
|---|---|---|---|---|
| Electronics | 3.0 | 33.7 | 65.5 | 4.0 |
| Home & Kitchen | 2.0 | 39.2 | 72.2 | 2.2 |
| Clothing, Shoes & Jewelry | 1.0 | 53.3 | 84.3 | 1.2 |
| Beauty & Personal Care | 3.0 | 35.4 | 68.1 | 3.5 |
| Toys & Games | 3.0 | 31.8 | 65.7 | 3.5 |

## Sample: share of 1-2 star reviews by year (%)

| Year | Electronics | Home & Kitchen | Clothing, Shoes & Jewelry | Beauty & Personal Care | Toys & Games |
|---|---|---|---|---|---|
| 2012 | 15.1 | 17.4 | 12.5 | 14.9 | 12.7 |
| 2013 | 12.3 | 15.3 | 10.6 | 15.1 | 9.8 |
| 2014 | 14.7 | 13.6 | 11.3 | 12.8 | 10.0 |
| 2015 | 13.5 | 12.5 | 10.5 | 10.0 | 9.3 |
| 2016 | 12.6 | 12.8 | 10.9 | 12.4 | 12.5 |
| 2017 | 15.8 | 15.0 | 12.6 | 13.4 | 16.1 |
| 2018 | 18.6 | 14.7 | 13.0 | 18.2 | 16.4 |
| 2019 | 16.0 | 13.4 | 13.1 | 16.2 | 14.2 |
| 2020 | 18.9 | 15.0 | 14.2 | 16.2 | 19.1 |
| 2021 | 22.3 | 17.7 | 17.3 | 19.4 | 22.3 |
| 2022 | 22.3 | 18.6 | 18.3 | 19.9 | 22.6 |
| 2023 | 19.4 | 17.5 | 17.8 | 18.3 | 21.8 |
