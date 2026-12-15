# Speaker script

Final presentation, 12 to 13 minutes. The same text is in the speaker notes of the slides.

| Slide | Title | Speaker | Time |
|---|---|---|---|
| 1 | Before the Bad Reviews Pile Up | Muzammil | 0:30 |
| 2 | Star ratings react slowly | Muzammil | 1:00 |
| 3 | The data: 215 million reviews | Muzammil | 1:00 |
| 4 | How the system fits together | Muzammil | 0:45 |
| 5 | What is the complaint about, and who fixes it | Tanisha | 1:15 |
| 6 | How good is the classifier | Tanisha | 1:15 |
| 7 | From one bad review to an alert | Quincy | 1:00 |
| 8 | Do the alerts come early | Quincy | 1:15 |
| 9 | What happens if nobody acts | Quincy | 1:00 |
| 10 | The same rule, running live | Muzammil | 1:00 |
| 11 | The dashboard: where to look | Rohit | 1:00 |
| 12 | The dashboard: what to fix | Rohit | 1:15 |
| 13 | What we learned and what is next | Muzammil | 1:00 |
| 14 | Thank you | All | 0:15 |

## Slide 1: Before the Bad Reviews Pile Up (Muzammil, 0:30)

Hi everyone. We are Muzammil, Tanisha, Quincy and Rohit.

Our project is called Before the Bad Reviews Pile Up.

The idea is simple. We read Amazon reviews and catch products that are starting to go bad, before the star rating shows it.

## Slide 2: Star ratings react slowly (Muzammil, 1:00)

Here is the problem. A star rating is an average of every review a product ever got.

So when a product starts to break, the rating barely moves at first. Hundreds of old good reviews hide the new bad ones.

This is a real product from our data, an iPad case. The blue line on top is the share of reviews that report a defect. It jumps in April 2020.

The black line below is the rating shoppers see. It only falls by 0.3 stars about three months later. 27 more bad reviews came in between.

That gap is what we go after. The text of the reviews knows first.

## Slide 3: The data: 215 million reviews (Muzammil, 1:00)

We used the Amazon Reviews 2023 dataset, five departments: Electronics, Home and Kitchen, Clothing, Toys, and Beauty.

That is 34 gigabytes of raw JSON, 217 million reviews and 14 million products.

I cleaned it with Spark on the NYU Dataproc cluster. We dropped about 1 percent: empty text, bad dates, and exact duplicates. That left 215 million clean reviews.

We saved the clean data as Parquet, split by department and year. The same question that took 118 seconds on raw JSON takes 18 seconds on Parquet, about 7 times faster.

One note. The results you will see today are from our team sample, which is 0.3 percent of the products with every review for each one. The full run uses the same code.

## Slide 4: How the system fits together (Muzammil, 0:45)

This is the whole system in one picture.

Raw reviews land in HDFS. Spark cleans them. A MapReduce job counts the words in 34 million bad reviews, and those words feed the classifier.

The classifier says what each complaint is about. The alert job watches each product over time.

Kafka and Spark Streaming run the same alert rule live. Results go to MongoDB and Milvus, and the dashboard reads from there.

Each of us owns one part. Tanisha will start with the classifier.

## Slide 5: What is the complaint about, and who fixes it (Tanisha, 1:15)

Thanks. Not every bad review is a product problem. A late package is Amazon's problem. A broken zipper is the seller's problem.

So for every 1 and 2 star review we answer two questions. What is the complaint about? And who should fix it?

We have ten complaint types. The two that matter most are defect and safety. Those are real quality problems, and only those can raise an alert.

We started from the MapReduce word counts and built word lists for each type. If a review fits more than one type, the most serious one wins.

On the sample, 34 percent of bad reviews are defects and about 2 percent are safety. A bit over a third are 'other', like 'not worth it', and we leave those out on purpose.

## Slide 6: How good is the classifier (Tanisha, 1:15)

To test it, two of us labelled 300 reviews by hand. On the 30 reviews we both labelled, we agreed 83 percent of the time.

We compared four methods: the word lists, a Spark ML model, a model trained on the hand labels, and a hybrid.

Our first word lists put almost half of the bad reviews in 'other'. So we read samples of those, added the phrases the lists missed, and removed the wrong matches. The score on test reviews we never tuned on went from 0.59 to 0.72.

Now the word lists and the hybrid are about level. Across all ten types they get 6 in 10 reviews exactly right. That sounds low, but ten classes is hard and many reviews are vague.

What matters for alerts is one question: is this a quality problem or not. There the precision is 79 percent. So when we say defect or safety, we are right about four times out of five.

We also pull out the part that failed and how long it lasted. Most failures happen in the first 90 days.

Now Quincy will show how we turn these labels into alerts.

## Slide 7: From one bad review to an alert (Quincy, 1:00)

Thanks Tanisha. One bad review should not set off an alarm. So we use two steps.

Step one is the watch list. A product goes on it after its first defect or safety review.

Step two is the alert. We look at the last 30 days. The product needs at least 10 reviews, at least 3 of them problems, and the problem share has to be twice its usual level.

Usual means the normal share for its department, or the product's own past share if that is higher.

We build this for every product with Spark window functions. Every row only uses reviews up to that day, so there is no looking ahead.

## Slide 8: Do the alerts come early (Quincy, 1:15)

The big question is: do the alerts come before the rating falls?

We replayed history in date order. For each flagged product we asked: does its rating fall by 0.3 stars within a year?

For our alert the answer is yes 20 percent of the time. For a random day it is 11 percent. So an alert is 1.8 times more likely than chance to be followed by a fall.

We also compared with a simple rule that only looks at stars. Our alert fires when the product still shows 4.0 stars. The star rule waits until 3.7. And our warning comes about four weeks earlier.

To be honest about it: most alerts are not followed by a fall. And on the small sample we cannot yet prove we beat the star rule on hit rate. An alert means look at this product now.

## Slide 9: What happens if nobody acts (Quincy, 1:00)

Next we compared flagged products with similar products that were not flagged. Same department, same price range, same number of reviews.

In the 90 days after the alert, flagged products keep getting almost twice the share of bad reviews. The problem does not go away by itself.

When we also match on rating, flagged products lose 0.06 stars in 90 days. The matched ones lose 0.01.

We also made a rough money estimate, only for returns. It comes to about 41 dollars per flagged product, or around 700 thousand dollars a year across the five departments.

That number rests on assumptions, and we list every one. The range is 300 thousand to 1.6 million.

Back to Muzammil for the live part.

## Slide 10: The same rule, running live (Muzammil, 1:00)

Everything so far was batch. But a real system has to react as reviews come in.

So I replay the reviews through Kafka in date order, sped up. One week of reviews goes by every second.

Spark Structured Streaming keeps a small state for each product: its last 30 days. It runs Tanisha's classifier on each new review and applies Quincy's rule.

In our test we replayed 17 thousand Beauty reviews. 32 alerts fired on 15 products.

We checked it two ways. The alerts match a plain Python run exactly. And the 15 products are the same 15 that the batch job flags. So live and batch agree.

Rohit will show you where all of this ends up.

## Slide 11: The dashboard: where to look (Rohit, 1:00)

Thanks. This is the dashboard. It is built with React and Plotly, with FastAPI and MongoDB behind it.

We built it like a short report, not a wall of boxes. The first page opens with the answer: after an alert the rating falls about 1 time in 5, on a random day about 1 in 9.

On the right, the heatmap shows each department month by month. Darker means more 'it broke' or 'it's unsafe' reviews that month. Electronics is the highest in most months.

Below it is the list of all 362 flagged products, and for each one what happened next: did the rating fall, or not.

## Slide 12: The dashboard: what to fix (Rohit, 1:15)

When you open a flagged product you see its story in one chart.

This is a TCL TV. The blue line on top is its average star rating over the last 30 days. The red line below is the share of reviews in the last 30 days that say it broke or is unsafe.

The dotted line is our alert, on 21 October 2019, when the overall rating was 3.83 stars. About 47 days later it had fallen to 3.53.

On the right is what to fix: the part that failed, here the screen, who should fix it, here the seller, and the steps to take, with a real buyer quote. Rules make this card from the product's own reviews.

Below that we show similar complaints. We turn reviews into vectors with MiniLM and search them in Milvus, so the seller can read the evidence.

We also check our alerts against official product recalls from the CPSC.

## Slide 13: What we learned and what is next (Muzammil, 1:00)

To wrap up. Review text does warn earlier than the star rating. Our alerts fire while products still show 4 stars.

The whole pipeline works end to end, from raw JSON to a live dashboard, and the batch and streaming paths give the same answer.

The limits. The numbers today are from a 0.3 percent sample, so the ranges are wide. The classifier is right about four times out of five on quality problems, not always. And on the sample we found only three possible recall matches, so that check needs the full data.

Next we run the alert jobs on all 215 million reviews, and add a trained model on top of the word lists.

## Slide 14: Thank you (All, 0:15)

Thank you. We are happy to take questions.
