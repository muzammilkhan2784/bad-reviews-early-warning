# Word lists from the bad reviews (for the complaint classifier)

Made by the MapReduce job in `mapreduce/` on the NYU cluster: it read all **33.7 million** 1-2 star reviews in the five departments and counted which words and two-word phrases they use. The number next to each term is the **share of that department's bad reviews that mention it** (each review counts once).

Full results (top 50 words + top 50 phrases per department, with counts): `docs/results/top_words.tsv`.

## 1. Suggested starting keyword lists

These come straight from the top terms below. Add department-specific words as you go.

| Complaint type | Who fixes it | Starting keywords (seen in the real top terms) |
|---|---|---|
| defect | vendor | stopped working, not working, doesn't work, didn't work, quit working, never worked, broke, broke within, fell apart, falling apart, coming apart, zipper broke, not charge, not hold, not stay, doesn't last, not durable, not sturdy, missing pieces, missing parts |
| safety | vendor | rash, burn, burned, allergic, reaction, broke me out, irritation, fire, smoke, melted, sharp, cut, choking, hazard (rare: not in the top 50, but these are the most important to catch) |
| fake | vendor + amazon | fake, counterfeit, not genuine, not authentic, knock off, not the real |
| expired | vendor | expired, expiration, old stock, dried out, separated |
| shipping | amazon | arrived broken, came broken, arrived late, never arrived, wrong item, not come, missing (when the whole order is missing) |
| packaging | amazon | box crushed, damaged box, leaked in the box, spilled, opened package |
| price | vendor | overpriced, too expensive, dollar store, not worth the price |
| fit | vendor | runs small, run small, too small, too big, tight, wrong size, size chart, not fit, doesn't fit, didn't fit, not true to size |
| not as described | vendor | not as pictured, picture, looks cheap, cheap looking, cheap material, thin material, not compatible, different color |

## 2. Watch out for these

- **"Unhappy" phrases are not a complaint type.** The top phrases in every department are *not worth, not buy, not recommend, don't waste, don't buy, buyer beware, stay away*. They say the person is unhappy, not *what* went wrong. A review with only these should be `other`.
- **Context phrases are not complaints:** *first time, year old, christmas gift, every time, no matter, brand new* (Toys: "my 5 year old").
- **"break out" in Beauty** is a skin reaction (safety), not a broken product (defect).
- **"poor quality" / "cheap"** are vague. Count them as defect only if the review also says what failed; otherwise `other`.
- **Timing words** for failure_days: *months, days, day, first use, first day, within minutes, right away, no longer, last long* (Electronics: "months" is in 9.4% of bad reviews).
- **Parts** for failed_part: Electronics *battery, screen, charge, power, sound, camera, case, sd card, hard drive*; Home *plastic, handle, lid, water*; Clothing *zipper, fabric, material*; Toys *pieces, batteries*; Beauty *bottle, pump, scent*.

## 3. What stands out per department

### Electronics (7,518,641 bad reviews)

Dominated by things that stop working: *not work* (7.0%), *stopped working* (5.0%), *doesn't work*, *didn't work*. Parts: sound, battery, screen, charging.

| # | Top phrases | % | Top words | % |
|---|---|---|---|---|
| 1 | not work | 7.0 | work | 22.3 |
| 2 | stopped working | 5.0 | good | 12.4 |
| 3 | not buy | 4.0 | quality | 10.5 |
| 4 | doesn't work | 3.9 | money | 10.4 |
| 5 | not worth | 3.1 | working | 10.3 |
| 6 | didn't work | 3.0 | now | 9.7 |
| 7 | don't buy | 2.7 | months | 9.4 |
| 8 | not recommend | 2.5 | great | 9.1 |
| 9 | sound quality | 2.2 | worked | 8.6 |
| 10 | not fit | 2.1 | first | 8.2 |
| 11 | don't waste | 2.0 | return | 7.8 |
| 12 | customer service | 2.0 | sound | 7.5 |
| 13 | no longer | 1.9 | tried | 7.1 |
| 14 | poor quality | 1.6 | works | 6.8 |
| 15 | not sure | 1.4 | waste | 6.4 |
| 16 | battery life | 1.4 | new | 6.3 |
| 17 | not good | 1.4 | stopped | 6.3 |
| 18 | not working | 1.2 | better | 6.3 |
| 19 | worked great | 1.2 | bad | 6.3 |
| 20 | don't know | 1.1 | star | 6.2 |
| 21 | every time | 1.1 | amazon | 6.1 |
| 22 | first time | 1.0 | disappointed | 5.9 |
| 23 | worked fine | 1.0 | fit | 5.9 |
| 24 | tech support | 0.9 | phone | 5.8 |
| 25 | don't work | 0.9 | another | 5.7 |

### Home & Kitchen (10,428,688 bad reviews)

Quality and breakage: *poor quality* (2.7%), *stopped working* (2.4%), *arrived broken*, *fell apart*, *not sturdy*, *cheap plastic*.

| # | Top phrases | % | Top words | % |
|---|---|---|---|---|
| 1 | not worth | 4.3 | money | 10.3 |
| 2 | not buy | 3.7 | quality | 9.7 |
| 3 | not recommend | 2.9 | good | 9.2 |
| 4 | poor quality | 2.7 | disappointed | 9.0 |
| 5 | don't buy | 2.5 | work | 9.0 |
| 6 | not work | 2.4 | first | 7.7 |
| 7 | stopped working | 2.4 | cheap | 7.5 |
| 8 | don't waste | 2.2 | return | 7.3 |
| 9 | doesn't work | 1.7 | now | 6.7 |
| 10 | first time | 1.5 | great | 6.6 |
| 11 | not fit | 1.4 | small | 6.6 |
| 12 | not good | 1.3 | waste | 6.4 |
| 13 | not sure | 1.2 | months | 6.1 |
| 14 | customer service | 1.2 | put | 6.1 |
| 15 | didn't work | 1.1 | came | 5.6 |
| 16 | not happy | 1.1 | broke | 5.5 |
| 17 | no longer | 1.0 | worth | 5.4 |
| 18 | put together | 0.9 | recommend | 4.9 |
| 19 | definitely not | 0.9 | broken | 4.8 |
| 20 | not stay | 0.8 | poor | 4.7 |
| 21 | don't know | 0.8 | looks | 4.7 |
| 22 | every time | 0.8 | plastic | 4.6 |
| 23 | first use | 0.8 | better | 4.6 |
| 24 | not sturdy | 0.7 | star | 4.6 |
| 25 | worked great | 0.7 | fit | 4.5 |

### Clothing, Shoes & Jewelry (9,294,165 bad reviews)

Mostly fit and material, not breakage: the words *small* (16.4%), *size* (15.2%), *fit* (14.4%); *runs small*, *cheap material*, *thin material*, *zipper broke*.

| # | Top phrases | % | Top words | % |
|---|---|---|---|---|
| 1 | poor quality | 3.4 | small | 16.4 |
| 2 | not worth | 2.7 | size | 15.2 |
| 3 | not buy | 2.2 | fit | 14.4 |
| 4 | not recommend | 1.9 | quality | 11.8 |
| 5 | not fit | 1.6 | wear | 9.9 |
| 6 | don't buy | 1.6 | cheap | 9.0 |
| 7 | first time | 1.5 | material | 8.8 |
| 8 | runs small | 1.4 | ordered | 8.4 |
| 9 | not good | 1.3 | disappointed | 8.1 |
| 10 | don't waste | 1.2 | good | 7.9 |
| 11 | not true | 1.1 | return | 6.9 |
| 12 | fell apart | 1.1 | look | 6.3 |
| 13 | year old | 1.0 | big | 6.0 |
| 14 | not sure | 1.0 | first | 5.9 |
| 15 | good quality | 0.9 | money | 5.8 |
| 16 | cheap material | 0.9 | shoes | 5.7 |
| 17 | not happy | 0.9 | looks | 5.5 |
| 18 | definitely not | 0.9 | large | 5.1 |
| 19 | not comfortable | 0.9 | poor | 5.1 |
| 20 | falling apart | 0.8 | great | 5.1 |
| 21 | didn't fit | 0.8 | cute | 5.0 |
| 22 | cheap looking | 0.7 | returned | 4.9 |
| 23 | low quality | 0.7 | thin | 4.9 |
| 24 | don't know | 0.7 | color | 4.8 |
| 25 | bad quality | 0.6 | shirt | 4.6 |

### Beauty & Personal Care (4,061,828 bad reviews)

Hair, skin and smell: the words *hair* (15.4%), *smell* (6.6%), *skin* (6.4%); *sensitive skin*, *doesn't last*, *first use*.

| # | Top phrases | % | Top words | % |
|---|---|---|---|---|
| 1 | not worth | 3.7 | hair | 15.4 |
| 2 | not buy | 3.4 | work | 11.2 |
| 3 | not work | 3.2 | money | 10.8 |
| 4 | not recommend | 2.6 | good | 10.7 |
| 5 | doesn't work | 2.5 | disappointed | 7.9 |
| 6 | don't waste | 2.3 | waste | 7.3 |
| 7 | don't buy | 2.2 | smell | 6.6 |
| 8 | didn't work | 1.9 | skin | 6.4 |
| 9 | not good | 1.9 | great | 6.1 |
| 10 | not sure | 1.6 | first | 5.9 |
| 11 | first time | 1.4 | color | 5.7 |
| 12 | don't know | 1.2 | bad | 5.4 |
| 13 | poor quality | 1.2 | quality | 5.1 |
| 14 | stopped working | 1.1 | tried | 5.1 |
| 15 | not happy | 0.9 | star | 4.9 |
| 16 | sensitive skin | 0.9 | better | 4.9 |
| 17 | definitely not | 0.9 | recommend | 4.7 |
| 18 | not purchase | 0.8 | dry | 4.7 |
| 19 | nail polish | 0.7 | return | 4.7 |
| 20 | doesn't last | 0.7 | worth | 4.7 |
| 21 | not stay | 0.6 | now | 4.6 |
| 22 | no longer | 0.6 | bottle | 4.6 |
| 23 | no matter | 0.6 | smells | 4.4 |
| 24 | not impressed | 0.6 | came | 4.3 |
| 25 | not last | 0.6 | received | 4.3 |

### Toys & Games (2,364,010 bad reviews)

Missing parts and breakage: *missing pieces* (1.3%), *missing parts*, *broke within*, *within minutes*, *cheap plastic*, *dollar store*.

| # | Top phrases | % | Top words | % |
|---|---|---|---|---|
| 1 | not worth | 5.6 | money | 11.8 |
| 2 | year old | 4.4 | disappointed | 11.5 |
| 3 | not buy | 3.4 | work | 9.8 |
| 4 | poor quality | 2.9 | quality | 9.8 |
| 5 | not work | 2.7 | box | 7.8 |
| 6 | not recommend | 2.5 | small | 7.5 |
| 7 | don't waste | 2.4 | cheap | 7.4 |
| 8 | don't buy | 2.4 | good | 7.3 |
| 9 | doesn't work | 2.0 | pieces | 7.3 |
| 10 | didn't work | 1.7 | waste | 7.1 |
| 11 | stopped working | 1.6 | worth | 6.9 |
| 12 | missing pieces | 1.3 | broke | 6.8 |
| 13 | put together | 1.2 | came | 6.7 |
| 14 | first time | 1.2 | old | 6.7 |
| 15 | not good | 1.1 | first | 6.7 |
| 16 | not sure | 1.0 | toy | 6.2 |
| 17 | not happy | 1.0 | put | 5.6 |
| 18 | definitely not | 0.9 | great | 5.5 |
| 19 | not stay | 0.9 | return | 5.5 |
| 20 | fell apart | 0.9 | missing | 5.4 |
| 21 | broke within | 0.8 | year | 5.4 |
| 22 | christmas gift | 0.8 | together | 5.3 |
| 23 | not fit | 0.8 | kids | 5.1 |
| 24 | first day | 0.8 | gift | 5.0 |
| 25 | yr old | 0.7 | broken | 5.0 |
