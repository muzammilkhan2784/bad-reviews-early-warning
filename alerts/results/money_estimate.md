# Money estimate (rough)

What fixing a flagged product at alert time could save in **returns** over the 90 days after the alert (`alerts/money.py`, data/reviews_clean).

| | Median | 80% range |
|---|---|---|
| Extra bad reviews vs matched products (measured) | 1.3 | 0.7 - 1.9 |
| Returns avoided per product | 4 | 2 - 8 |
| Money saved per flagged product | $41 | $17 - $91 |
| **Money saved per year, 5 departments** (17,667 flagged products) | **$716K** | **$289K - $1.6M** |

**How:** extra bad reviews x share a fix prevents x share of the 90 days after the fix lands / share of unhappy buyers who write a review x share who return x the product's price x cost of a return.

**Monte Carlo:** the calculation is repeated 20,000 times, each time with random values for the uncertain inputs within their ranges below. The median is the middle result; the 80% range leaves out the most extreme 10% at each end.

| Input | Low | Central | High | Source |
|---|---|---|---|---|
| Extra bad reviews per product | 0.7 | 1.3 | 1.9 | Measured: control vs treatment, matched on rating too (143 products; range = 80%) |
| Share of the extra bad reviews a fix prevents | 25% | 50% | 100% | Assumption (no source) |
| Days from the alert until fixed units reach buyers | 60 days | 30 days | 14 days | Assumption (no source) |
| Share of unhappy buyers who write a review | 10% | 5% | 2% | No source found; surveys overstate it |
| Share of unhappy buyers who return the item | 30% | 50% | 70% | Assumption (no source) |
| Cost of one return as a share of the item price | 20% | 27% | 30% | Optoro 27%, Pitney Bowes 21% (both quoted by Eightx); 30% is our own |

Prices are each product's own (missing: department median). Flagged products per year: 53 first alerts in 2022, scaled up from the sample (0.003 of products).

**Biggest drivers of the range:** extra bad reviews x price, share of unhappy buyers who write a review, share of the extra bad reviews a fix prevents. The measured one will narrow on the full data; the others need outside information.

**Not included:** lost sales from the lower rating, problems lasting past 90 days (on the sample the 1-2 star share doesn't fade by itself), safety costs, and the cost of the fix.

Sources: [NRF / Appriss Retail 2023](https://nrf.com/research/2023-consumer-returns-retail-industry), [Eightx](https://eightx.co/blog/average-ecommerce-returns-processing-cost-per-item-by-vertical-2026), [Shopify](https://www.shopify.com/blog/ecommerce-returns), [ShopperApproved 2021](https://results.shopperapproved.com/blog/ecommerce-psychology-of-product-reviews-survey-2021).
