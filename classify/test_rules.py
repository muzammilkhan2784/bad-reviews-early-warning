"""Quick checks for rules.py. Run:  python test_rules.py"""
from rules import label_review, extract_failure_days, failure_bucket

B, E, C, H, T = ("Beauty_and_Personal_Care", "Electronics", "Clothing_Shoes_and_Jewelry",
                 "Home_and_Kitchen", "Toys_and_Games")

CASES = [
    # (text, department, expected complaint_type)
    ("This cream made my skin break out terribly.", B, "safety"),
    ("Broke me out in a rash after one use.", B, "safety"),
    ("Didn't work for my hair at all, waste of money.", B, "other"),
    ("The hair dryer didn't work, wouldn't even turn on.", B, "defect"),
    ("The pump broke after a week.", B, "defect"),
    ("Not worth it. Don't buy.", H, "other"),
    ("Poor quality, cheap.", H, "other"),
    ("Poor quality, the handle broke after 2 weeks.", H, "defect"),
    ("Stopped working after 3 months.", E, "defect"),
    ("Arrived broken, glass was shattered.", H, "shipping"),
    ("Arrived broken. The replacement also stopped working after a month.", H, "defect"),
    ("Box was crushed and the bottle leaked all over the box.", B, "packaging"),
    ("This is a fake, not the real brand at all.", B, "fake"),
    ("The fake flowers look nothing like the picture.", H, "not_as_described"),
    ("Product was expired when it arrived.", B, "expired"),
    ("Runs very small, order a size up.", C, "fit"),
    ("Not as pictured, color is off.", C, "not_as_described"),
    ("Never arrived. Package was lost.", E, "shipping"),
    ("Sent me the wrong item.", E, "shipping"),
    ("Way overpriced, you can get it at the dollar store.", T, "price"),
    ("Charger caught fire and melted the outlet. Stopped working too.", E, "safety"),
    ("Missing pieces, my 5 year old was so sad.", T, "defect"),
    # --- Dec 2026 audit of changed labels (v3) ---
    ('Had to apply 3 different times and still the color lasted only a few days.', B, "other"),
    ('It DOES NOT WORK. I waited over 6 hours to shower and it came right off.', B, "other"),
    ('Have worn for 24 hours and already the color at the tips is chipping.', B, "other"),
    ('The hair dryer lasted only 2 weeks.', B, "defect"),
    ('The box that the doll came in was badly damaged. It was scratched and busted open at the corner.', T, "shipping"),   # audit wanted packaging
    ('No BOX. Product was damaged. Product was damaged with a hole.', E, "other"),   # audit wanted shipping
    ('New items should be free from defects. The boxes as pictured have tears on them.', T, "other"),
    ('Skin tight! Cotton not soft! I bought two. Neither one worked.', C, "other"),
    ('Anytime I plugged this into my laptop, it caused my bluetooth mouse to stop working.', E, "other"),
    ('What a mess the dough makes. Feels funny, and crumbles a lot. She does have fun with it.', T, "other"),
    ('Plastered on the product box is the cancer risk notification so I decided to return it without even opening it.', H, "other"),
    ("I itched my skin and it's under my nails now.", B, "other"),
    ("It didn't do anything for my scabbing or the itching and burning.", B, "other"),
    ('This shampoo made my scalp extremely itchy.', B, "safety"),
    ('It is a reddish brown color and it turned my face red even when I put just a little on.', B, "other"),
    ("This top wouldn't fit my 6 year old granddaughter. I think I actually sprained my wrist in an attempt to put it on.", C, "fit"),
    ('It has a toxic plasticky smell. I returned it because it was legitimately making me nauseous.', H, "safety"),
    ('It burned my hard drive.', E, "defect"),
    ('Anything hot you grab will start to melt the coating on the palm.', H, "defect"),
    ('This product is straight garbage!! The teeth began to break out on the first use.', B, "defect"),
    ('XXL hat was too small and just popped right off my head.', C, "fit"),
    ('Runs extremely large. It was falling off my shoulders.', C, "fit"),
    ('They were really small and kept falling off.', C, "fit"),
    ('The button fell off after one wear.', C, "defect"),
    ('My Tchibo died within a year. Bought this as a replacement and it is too small.', H, "fit"),
    ('I thought about cutting it shorter but not sure if it will unravel.', C, "other"),
    ('These run small and they shrink a bit on your foot and cramp up your toes.', C, "fit"),
    ('Arrived dirty, used and received two different sizes.', C, "shipping"),
    ("Chipped way faster than I'm used to with Sally Hansen.", B, "other"),
    ("It didn't come with a strap like it shows, this one was misleading.", C, "not_as_described"),
    ("If you're not a person who has a dedicated workbench/garage/shed, with power tools, skip it.", H, "other"),
    ('I will only be able to wear them a couple of times before they turn my ears black or green.', C, "other"),
    ("I don't expect it to last more then 3 washings before it disintegrates.", C, "other"),
    ('It lasted two washes before it disintegrated.', C, "defect"),
    ('The internet signal strength was hit or miss.', E, "other"),
    ("Didn't work out our the box. The shaver out of the box never was able to charge.", B, "defect"),
    ("I have only used it a few times and now it doesn't work anymore.", B, "defect"),
    ('Burns easily does not clean up. Pan warps.', H, "defect"),
    ('UPDATE. Forward wheels have now failed.', T, "defect"),
    ("I barely used the product and now it doesn't work with my computer.", E, "defect"),
    ('Does not work with my Mac.', E, "not_as_described"),
    ('Broken in transit. The length did not fit some of the longer kitchen stuff.', H, "shipping"),
    ("Didn't work for me. I tried but rotis never came out good.", H, "other"),
    ('Two of the bowls cracked within two uses and one arrived cracked.', H, "defect"),
    ('It came all cracked up, the mirror was cracked and the top was chipped off.', H, "shipping"),
    ('When i opened it and started separating the pieces, i noticed the wrong faces.', T, "other"),
    ('Be sure you like whatever you draw on yourself because it aint coming off!', B, "other"),
    ('This thing is ridiculous! Worked 8 hours to install pictures.', E, "other"),
    ("I ordered this mug in Nov., was supposed to have it Dec 10th, it's now the 14th.", H, "other"),
    ('Empty container. When I received it the bottle was completely empty.', B, "shipping"),
    ('Bottle half empty!!! For the price, NOT WORTH IT.', B, "other"),
    ('Does not smell like leather! There is a chemical smell.', C, "other"),
    ('Sizes bigger than they say. I got a size 0 and fit like a size 2.', C, "fit"),
    ('None of the pieces fit together at all.', H, "other"),
    ("It just won't open wide enough. Not wide enough.", B, "other"),
    ('The sleeves in the picture is NOT the sleeves on the product.', C, "not_as_described"),
    ('Way too small. Shirt advertised as XL. Any other XL tee fits me.', C, "fit"),
    ('Advertised as 100% cotton but it is polyester.', C, "not_as_described"),
    ("I think I just received an 8 since the bottom doesn't say 8W.", C, "other"),
    ('They also are not padded well and rub the heel.', C, "other"),
    ('Bronze candlestick as advertized. They are not bronze but dark almost black in color.', H, "not_as_described"),
    ('Size was not even close. I ordered XL and it felt like a Medium.', C, "fit"),
    ('Coming back to find it refuses to charge anything.', E, "defect"),
    ('Had to wait way to long. Took over TWO weeks to receive. Missed the shower.', H, "shipping"),
    ('Will not accept recharge. It would not take a recharge.', E, "defect"),
    ('Super thin fabric. Sizing is good xlg for size 14-16. Fabric quite thin.', C, "other"),
    ('Width was normal, length was fine (I ordered a size 9) not warm and my feet got wet.', C, "other"),
    ('The batteries barely fit in battery space. Instructions virtually incomprehensible.', H, "other"),
    ("I got used to things being much slower. Now the remote doesn't seem to be working anymore.", E, "other"),
    ('Does not sharpen. Wish i can return it even though it was used.', H, "other"),
    ('Idk laptop was stolen. Battery went with it.', E, "other"),
    ('Ordered and received 2. Quality subpar.', H, "other"),
    ('2 of the 12 balloons came with unsealed seams.', H, "other"),
    ('It was open in the back and the sides so it had an uncomfortable exposure.', C, "other"),
    ('SECOND TURNTABLE. DOES. NOT. WORK. AGAIN. The box looked like it had been opened before.', E, "defect"),
    ('The interference was too much for the RF remote to handle.', E, "other"),
    ("It's not worth the 2-3 hours needed to apply this.", B, "other"),
    ("Pretty crappy, but for the price you shouldn't expect much more.", E, "other"),
    ('It gets rock hard too fast. There is no time to manipulate the formula.', B, "other"),
    ('Nice product but leaves an odor once the product has dried.', B, "other"),
    ('Unless you want something cheap and phony looking.', H, "other"),
    ("So sorry I trusted some of the reviews. They can't be real, stay away!", C, "other"),
    ('I got a allergy reaction.', B, "safety"),
    ('If this were sold as a tinted sunscreen I would get it.', B, "other"),
    ('Product arrived damaged and half empty, with the serum coating the outside of the bottle.', B, "shipping"),
    ('Not as pictured, color is off.', C, "not_as_described"),
    ('One side stopped working after a week.', E, "defect"),
    ('The paint started chipping after a week.', H, "defect"),
    ('The handle came off the brush.', B, "defect"),
    ("The bulb burned out within a week.", H, "defect"),
    ("I have not had any rash, but it smells bad.", B, "other"),
    ("Zipper broke the first time I wore it.", C, "defect"),
    ("This product is irritating to use, so slow.", H, "other"),
    # --- false-positive fixes (Dec 2026) ---
    # safety words that are not a hazard to a person
    ("They had a strong toxic cleaning smell.", H, "other"),
    ("The fumes are toxic and made me sick.", H, "safety"),
    ("The whole trampoline sprinkler exploded on day one.", T, "defect"),
    ("The battery exploded while charging.", E, "safety"),
    ("It arrived exploded and opened, completely unusable.", B, "shipping"),
    ("Bought to stream on Fire TV but the app is slow.", E, "other"),
    ("My feet feel like they are on fire, so uncomfortable.", C, "other"),
    ("The charger caught on fire.", E, "safety"),
    ("Great toaster except it burns the edges of our toast.", H, "other"),
    ("It burns really bad when I put it on.", B, "safety"),
    ("The irritation of an unreliable remote is too much.", E, "other"),
    ("Caused irritation on my skin.", E, "safety"),
    ("Pure junk, not safe for artwork.", H, "other"),
    ("Occupational hazard has left me with a few dead watches.", E, "other"),
    ("Got this as a rash guard but I do not like the colour.", C, "other"),
    ("This shocked me to no end, so ugly.", H, "other"),
    ("I was hoping for sharp edges on this but they are dull.", H, "other"),
    ("It does not break me out like some other products but it does nothing.", B, "other"),
    ("It didn't help on my breakouts.", B, "other"),
    ("It will break you out badly.", B, "safety"),
    # defect words where nothing failed
    ("The scent does not last like it used to.", B, "other"),
    ("The scissors did not last 2 months.", B, "defect"),
    ("This mascara doesn't really work for me.", B, "other"),
    ("Does not work with my iPhone.", E, "not_as_described"),
    ("These shoes did not work for me.", C, "other"),
    ("Did not work for me, it only worked now and then.", E, "defect"),
    ("Not sturdy at all. Cheaply made.", H, "other"),
    ("One star. Received broken.", H, "shipping"),
    ("Opened it and it broke on the first use.", H, "defect"),
    ("I thought I would be able to break them in but they are still stiff.", C, "other"),
    ("It broke in half.", C, "defect"),
    ("Shame on me for not reading all the reviews.", E, "other"),
    ("It lit up but no picture or sound.", E, "defect"),
    ("There was a huge tear in the box.", H, "other"),
    ("When I bent over they loosened up.", C, "other"),
    ("It breaks my heart to give it a bad rating.", C, "other"),
    ("I bought this to replace one that broke.", H, "other"),
    ("The color doesn't pair well with my other items.", H, "other"),
    ("It left a sticky finish that pilled.", B, "other"),
    ("TV arrived damaged, lines going through the screen.", E, "shipping"),
    # expired warranty / return window is not an expired product
    ("It has rattled since day one and the warranty is long expired.", H, "other"),
    ("The return period had expired.", E, "other"),
    # not_as_described: quality words alone are 'other'
    ("Cheap plastic. Very flimsy.", T, "other"),
    ("Looks cheap. You get what you pay for.", H, "other"),
    ("The sheets feel like cardboard.", H, "other"),
    ("It has very small print on the screen.", E, "other"),
    ("Every tiny bubble shows.", E, "other"),
    ("This is tiny.", H, "not_as_described"),
    ("I have these pants in a different color and love those.", C, "other"),
    ("If I could it would only get one star.", H, "other"),
    ("It came with a transparent envelope.", B, "other"),
    # fit: time, not size
    ("I waited too long to return it.", H, "other"),
    ("Took to long to ship.", H, "shipping"),
    ("The sleeves are way too long.", C, "fit"),
    ("My tv started to loose signal on and off.", E, "other"),
    ("Leaves my skin feeling very tight and dry.", B, "other"),
    ("The pieces do not fit together well.", T, "other"),
    ("Fine for a very short period.", C, "other"),
]

DAYS = [
    ("Stopped working after 2 weeks.", 14),
    ("It died within a month", 30),
    ("Lasted about six months then quit.", 180),
    ("Broke after a couple of days", 2),
    ("Never worked out of the box", 0),
    ("Worked great for 2 years then the motor died", 730),
    ("Battery lasts only 2 hours on a charge", None),
    ("My 5 year old broke it", None),
    ("Returned it within the 30 day return window", None),
    ("Bought it a year ago and it broke", 365),
    ("Broke on the first day", 1),
]


def main():
    bad = 0
    for text, dept, exp in CASES:
        got = label_review(text, dept)["complaint_type"]
        ok = got == exp
        bad += not ok
        print(("OK  " if ok else "FAIL"), f"{exp:17s} {got:17s} {text}")
    print()
    for text, exp in DAYS:
        got = extract_failure_days(text)
        ok = got == exp
        bad += not ok
        print(("OK  " if ok else "FAIL"), f"{str(exp):5s} {str(got):5s} {failure_bucket(got):16s} {text}")
    print()
    r = label_review("Poor quality, the handle broke after 2 weeks.", H)
    print(r)
    assert r["failed_part"] == "handle" and r["failure_bucket"] == "early", r
    print("\n%d failures" % bad)
    return bad


if __name__ == "__main__":
    raise SystemExit(main())
