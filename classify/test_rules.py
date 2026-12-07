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
    ("The bulb burned out within a week.", H, "defect"),
    ("I have not had any rash, but it smells bad.", B, "other"),
    ("Zipper broke the first time I wore it.", C, "defect"),
    ("This product is irritating to use, so slow.", H, "other"),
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
