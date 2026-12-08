"""Deterministic synthetic rows following all four schemas in docs/columns.md."""
from collections import defaultdict, deque
from datetime import date, datetime, time, timedelta
from random import Random

PRODUCTS = {
    "Electronics": [
        ("Aster Audio", "Trailwave Wireless Earbuds T20", "charging port"),
        ("Fable Tech", "PocketCharge Power Bank P10", "battery"),
        ("Cinder Sound", "StudioCast USB Microphone M4", "cable"),
        ("Luma Devices", "BeamCam Indoor Camera C1", "lens"),
    ],
    "Home_and_Kitchen": [
        ("Northline Home", "Summit Electric Kettle K12", "handle"),
        ("Oak & Stone", "PrepPro Glass Blender B6", "lid"),
        ("Hemlock Home", "Pourwell Coffee Carafe C4", "seal"),
        ("Meridian Kitchen", "Switchcraft Hand Mixer M2", "motor"),
    ],
    "Clothing_Shoes_and_Jewelry": [
        ("Field Standard", "Alpine Rain Jacket J8", "zipper"),
        ("Harbor Walk", "Ridge Canvas Sneakers S5", "sole"),
        ("Orbit Goods", "Daily Carry Backpack B3", "strap"),
        ("Common Thread", "Everyday Stretch Jeans D2", "seam"),
    ],
    "Toys_and_Games": [
        ("Juniper Play", "Orbit Remote Control Rover R7", "wheel"),
        ("Little Lantern", "BuildTown Magnetic Tiles T8", "magnets"),
        ("Good Day Games", "Raceway Track Set T2", "connector"),
        ("Fable Toys", "Hopalong Plush Rabbit P5", "seam"),
    ],
    "Beauty_and_Personal_Care": [
        ("Vela Beauty", "Glow Daily Face Serum S3", "pump"),
        ("Daybreak Care", "FreshFoam Facial Cleanser F8", "cap"),
        ("Reed Botanics", "SoftSkin Hand Cream H2", "tube"),
        ("Elm & Air", "SilkFlow Hair Dryer D4", "motor"),
    ],
}
START = date(2022, 7, 1)
END = date(2023, 9, 13)
TIMINGS = [(2, "dead_on_arrival"), (28, "early"), (180, "durability"), (755, "wear_out"), (None, "unknown")]

SCHEMAS = {
    "reviews_clean": """review_id VARCHAR, parent_asin VARCHAR, asin VARCHAR, user_id VARCHAR,
        department VARCHAR, main_category VARCHAR, product_title VARCHAR, store VARCHAR, price DOUBLE,
        rating INTEGER, is_negative BOOLEAN, title VARCHAR, text VARCHAR, text_len INTEGER,
        review_date DATE, review_ts TIMESTAMP, year INTEGER, month INTEGER,
        verified_purchase BOOLEAN, helpful_vote BIGINT, trust_score DOUBLE""",
    "reviews_labeled": """review_id VARCHAR, complaint_type VARCHAR, owner VARCHAR,
        failure_days INTEGER, failure_bucket VARCHAR, failed_part VARCHAR""",
    "product_daily": """parent_asin VARCHAR, department VARCHAR, date DATE, n_reviews_30d BIGINT,
        n_problem_30d BIGINT, problem_share_30d DOUBLE, on_watchlist BOOLEAN, alert BOOLEAN, alert_date DATE""",
    "action_cards": """parent_asin VARCHAR, owner VARCHAR, main_problem VARCHAR,
        failed_part VARCHAR, failure_bucket VARCHAR, recommendation VARCHAR""",
}


def rows():
    rng = Random(6513)
    tables = defaultdict(list)
    for dept_index, (department, products) in enumerate(PRODUCTS.items()):
        for product_index, (store, name, part) in enumerate(products):
            asin = f"DEMO{dept_index:02d}{product_index:04d}"
            first_alert = None
            on_watchlist = False
            active = False
            window = deque(maxlen=30)
            for offset in range((END - START).days + 1):
                day = START + timedelta(days=offset)
                surge = product_index == 0 and 378 + dept_index * 8 <= offset < 412 + dept_index * 8
                n_reviews = 0
                n_problems = 0
                if rng.random() < (0.88 if surge else 0.42):
                    n_reviews = rng.choice([1, 2, 3] if surge else [1, 1, 2])
                for index in range(n_reviews):
                    pick = rng.random()
                    threshold = 0.48 if surge else (0.032 + dept_index * 0.014)
                    problem = pick < threshold
                    rating = rng.choice([1, 1, 2] if problem else [1, 2, 3, 4, 5, 5, 5])
                    complaint = "defect" if problem and pick < threshold * 0.9 else "safety" if problem else "shipping"
                    rid = f"{asin}-{offset:03d}-{index}"
                    days, bucket = rng.choices(TIMINGS, weights=[24, 39 - dept_index * 3, 22 + dept_index * 2, 4, 18])[0]
                    if problem:
                        title = f"{part.capitalize()} failed"
                        text = rng.choice([
                            f"The {part} became loose and stopped working. The {name} is unusable now.",
                            f"My {name} suddenly quit. The failure seems to come from the {part}.",
                            f"I had to replace it because the {part} broke during ordinary use.",
                        ])
                        if complaint == "safety":
                            text = f"The {part} felt unusually hot during normal use, so I stopped using it."
                        if days is not None:
                            text = f"It failed after {days} days. {text}"
                    elif rating <= 2:
                        title, text = "Delivery problem", "The package arrived several days late."
                    else:
                        title, text = "As expected", "It worked as expected when I tried it."
                    tables["reviews_clean"].append((
                        rid, asin, asin, f"demo-{offset}-{index}", department, department, name, store,
                        25.0 + dept_index * 10 + product_index * 4, rating, rating <= 2, title, text,
                        len(text), day, datetime.combine(day, time(12, index)), day.year, day.month,
                        True, rng.randrange(15), 0.75,
                    ))
                    if rating <= 2:
                        tables["reviews_labeled"].append((
                            rid, complaint, "vendor" if problem else "amazon",
                            days if problem else None, bucket if problem else None, part if problem else None,
                        ))
                    n_problems += int(problem)
                window.append((n_reviews, n_problems))
                total = sum(n for n, _ in window)
                problems = sum(p for _, p in window)
                share = problems / total if total else 0
                on_watchlist = on_watchlist or problems > 0
                if surge and total >= 5 and problems >= 3 and share >= 0.20:
                    active = True
                    first_alert = first_alert or day
                if active and share < 0.12:
                    active = False
                tables["product_daily"].append((
                    asin, department, day, total, problems, share, on_watchlist, active, first_alert,
                ))
            if first_alert:
                tables["action_cards"].append((
                    asin, "vendor", "defect", part, "early",
                    f"Inspect the {part} on returned units and add a repeated-use test before the next batch ships.",
                ))
    return tables


def load_demo(sql):
    data = rows()
    for name, schema in SCHEMAS.items():
        sql.execute(f"CREATE TABLE {name} ({schema})")
        placeholders = ", ".join("?" for _ in schema.split(","))
        sql.executemany(f"INSERT INTO {name} VALUES ({placeholders})", data[name])
