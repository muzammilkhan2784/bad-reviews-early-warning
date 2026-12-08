// Headline results, copied by hand so the story pages load instantly.
// Backtest numbers: alerts/results/backtest_summary.csv, row "defect+safety, 30 days".
//   problem-share alert: flagged_products 362, hit_rate_% 19.8 (95% CI 15.9-24.5), lift_vs_random 1.78,
//   median_lead_days 82, median_rating_at_flag 4.0; star-only rule median_rating_at_flag 3.74;
//   random eligible day hit_rate_% 11.1 (1,478 products); already_dropped_when_flagged_% 45.0.
// Settings: alerts/results/backtest_settings.txt (rating fall = 0.3 stars within 365 days, data_end 2023-09-12).
export const backtest = {
  flagged: 362,
  withFullYear: 328,
  hitRate: 19.8,
  hitRateCi: '15.9–24.5',
  randomRate: 11.1,
  randomProducts: 1478,
  alreadyDroppedPct: 45,
  lift: 1.78,
  medianLeadDays: 82,
  ratingAtFlag: 4.0,
  starOnlyRatingAtFlag: 3.74,
  dropStars: 0.3,
  horizonDays: 365,
  dataEnd: '2023-09-12',
};

// The alert rule (alerts/config.py AlertConfig). The live page reads the same values from /api/live.
export const rule = { window_days: 30, ratio: 2, min_reviews: 10, min_problems: 3 };

// Word-list check against hand labels: README.md "Classifier" row and
// classify/results/model_comparison.csv ("test rows, random", A word lists, quality precision/recall).
export const classifierCheck = { precision: 0.79, recall: 0.66, handLabelled: 135 };

// Repair notes written for flagged products: classify/results/action_cards.csv.
export const actionCardCount = 25;

// Complaint mix of all 1-2 star reviews: classify/results/complaint_types.csv.
// owner: who can fix it (amazon = Amazon, vendor = the seller or brand).
export const complaintTypes = [
  { id: 'defect', n: 31895, pct: 34.1, owner: 'vendor', name: 'It broke', plain: 'Stopped working, broke, or arrived not working.' },
  { id: 'fit', n: 10740, pct: 11.5, owner: 'vendor', name: 'Wrong size', plain: 'Too big, too small, or does not fit what it should.' },
  { id: 'not_as_described', n: 8397, pct: 9.0, owner: 'vendor', name: 'Not as described', plain: 'Different from the listing, photos or title.' },
  { id: 'shipping', n: 2511, pct: 2.7, owner: 'amazon', name: 'Delivery', plain: 'Late, lost, or damaged on the way.' },
  { id: 'safety', n: 1553, pct: 1.7, owner: 'vendor', name: "It's unsafe", plain: 'Burned, shocked, smoked, cut, or caused a reaction.' },
  { id: 'price', n: 1165, pct: 1.2, owner: 'vendor', name: 'Price', plain: 'Not worth the money, or the price changed.' },
  { id: 'fake', n: 789, pct: 0.8, owner: 'vendor', name: 'Fake', plain: 'Seems counterfeit or not the real brand.' },
  { id: 'packaging', n: 424, pct: 0.5, owner: 'amazon', name: 'Packaging', plain: 'Box or wrapping was poor, open, or crushed.' },
  { id: 'expired', n: 330, pct: 0.4, owner: 'vendor', name: 'Expired', plain: 'Past its use-by date when it arrived.' },
  { id: 'other', n: 35748, pct: 38.2, owner: null, name: 'Everything else', plain: 'Matched none of the word lists, often plain dislike.' },
];
export const badReviewCount = complaintTypes.reduce((sum, t) => sum + t.n, 0);

// Recall check: README.md "Recall check" row (api/recalls.py against the CPSC recall list).
export const recallCheck = { recalls: 2506, years: '2015–2023' };
// Our own reading of the three matched titles against the recall notice
// (the 2018 recall covers 5th-generation ThinkPad X1 Carbon laptops made in 2016–2017).
export const recalledModel = '5th-generation X1 Carbon, made 2016–17';
export const recallReview = {
  B00K6ZIRMC: 'Model 20A7 is a 2nd-generation X1 Carbon (2014), not the recalled one.',
  B01EJSX7MG: 'An X1 Tablet, not the X1 Carbon laptop named in the recall.',
  B0BTKZL3ZJ: 'A 9th-generation model from 2021, years after the 2018 recall.',
};

// The product used as the worked example on the overview page.
export const exampleAsin = 'B07XC3NMS2';
