"""Rule-based "What to fix" cards: no LLM, no API key, runs offline in seconds.

seller_cards.py can have an LLM write each card. This module is the version anyone can
run without one, and the fallback for any card the LLM gets wrong. It builds the card
from the product's own numbers plus two things made here:

  1. A phrase finder. Among the product's defect and safety reviews it counts the words
     and short phrases (1-3 words) that show up far more often than in the defect and
     safety reviews of other products in the same department ("shrunk", "leaked",
     "non stick coating"). Plain counting, no model.
  2. A step library. Steps are picked by rules: when the product tends to fail (first
     week, first 3 months, ...) picks the "find the cause" step, the failed part picks
     what to test, and the rest of the complaints (safety, fit, "not as described",
     shipping) pick a third step.

The quote is the sentence from one of the product's most helpful complaint reviews that
best matches the top part and phrases, copied word for word.
"""
import math
import re
from collections import Counter, defaultdict

import rules
from symptoms import SAFETY, SYMPTOMS, has, label

# ---------------------------------------------------------------- phrase finder

STOP = set("""a about above after again against all almost also am an and any are around as at be because been before
being below between both but by can cannot could did do does doing done down during each else even ever every few for from
further get gets getting got had has have having he her here hers him his how however i if in into is it its itself just
let lets like made make makes many may me might more most much must my myself no nor not now of off on once one only or
other our out over own per put quite rather really same see seem seemed she should since so some still such than that
the their them then there these they this those though through thus to too under until up upon us very was way we well
were what when where which while who whom why will with within without would yet you your yours ive im id dont didnt
doesnt isnt wasnt cant couldnt wont wouldnt arent werent havent hasnt hadnt thats theres itll youre theyre amazon product
products item items bought buy buying purchase purchased ordered order received receive return returned returning refund
money waste star stars review reviews thing things two three first second last new great good bad better best worst big
little lot lots use used using time times day days week weeks month months year years ago bit far already took take
anyway although someone something anything everything nothing model models version unit units set pack pair color colors
brand company seller sellers customer service warranty replacement replaced replace exchange support kids son daughter
husband wife gift christmas birthday love loved cute nice pretty beautiful happy shipping shipped delivery arrived package
instructions price work works worked working disappointed disappointing material box""".split())

# Words that describe a failure. Phrases with one of them rank higher, and only they are
# used inside a step ("test sample units for the problem buyers call 'leaked'").
FAILURE = re.compile(
    r"^(crack|broke|break|split|peel|leak|shrunk|shrink|tangl|rust|loose|fell|fall|stop|die|dead|overheat|hot|burn|"
    r"smell|tear|tore|rip|hole|fad|flicker|reboot|restart|disconnect|drop|snap|bent|bend|wobbl|stuck|jam|fray|"
    r"unravel|pill|chip|scratch|discolor|stain|mold|melt|warp|bubbl|dent|squeak|nois|buzz|static|fail|quit|short|"
    r"spark|fire|smok|shock|sharp|chok|missing|defect|faulty|flimsy|thin|weak|slipp|sticky|itch|irritat|rash|dim|"
    r"blink|lag|freez|frozen|glitch|wore|worn|unstitch|detach|separat|clog|drip|splinter|flak|lump|mushy|bled|bleed|shed|deflat|fogg|itch|red$|green$|"
    r"swollen|blister|crumbl|dented|ripp|torn|unravel|unglu|unusable|beep)")


NOT_WORKING = re.compile(r"\b(?:not|n't|never|stopped|quit)\s+(?:work|turn|charg|connect|pair|hold|fit|stay)", re.I)


def stem(t):
    for suf in ("ing", "es", "ed", "s"):
        if t.endswith(suf) and len(t) - len(suf) >= 3:
            return t[: -len(suf)]
    return t


def tokens(s):
    s = (s or "").lower().replace("’", "'")
    return [t.replace("'", "") for t in re.findall(r"[a-z][a-z']+", s)]


def is_failure_phrase(phrase):
    return any(FAILURE.match(w) for w in phrase.split())


def _grams(text, banned):
    """The 1-3 word phrases in one review (no phrase starts or ends with a filler word)."""
    out = set()
    for piece in re.split(r"[.!?;:,()\n\"]+", text or ""):
        w = tokens(piece)
        for n in (1, 2, 3):
            for i in range(len(w) - n + 1):
                g = w[i:i + n]
                if g[0] in STOP or g[-1] in STOP or len(g[0]) < 3 or len(g[-1]) < 3:
                    continue
                if all(stem(x) in banned or x in STOP for x in g):   # just the product's own name
                    continue
                out.add(" ".join(g))
    return out


def complaint_phrases(reviews, titles, keep=3, min_lift=3.0):
    """reviews: iterable of (parent_asin, department, title, text) for defect/safety reviews.
    titles: {parent_asin: product title + store}, whose words are not news on the product's card.
    Returns {parent_asin: {"read": n_reviews, "phrases": [{"phrase", "reviews"}, ...]}}."""
    banned = {a: {stem(t) for t in tokens(x)} for a, x in titles.items()}
    docs, dept = defaultdict(list), {}
    for asin, department, title, text in reviews:
        docs[asin].append(_grams((title or "") + ". " + (text or ""), banned.get(asin, set())))
        dept[asin] = department
    dept_df, dept_n = defaultdict(Counter), Counter()
    for asin, ds in docs.items():
        for g in ds:
            dept_df[dept[asin]].update(g)
        dept_n[dept[asin]] += len(ds)

    out = {}
    for asin in titles:
        ds = docs.get(asin) or []
        n = len(ds)
        if not n:
            continue
        own = Counter()
        for g in ds:
            own.update(g)
        other_df, other_n = dept_df[dept[asin]], dept_n[dept[asin]] - n
        cand = []
        for g, c in own.items():
            if c < max(3, 0.08 * n):
                continue
            lift = (c / n) / ((other_df[g] - c + 1) / (other_n + 2))   # vs the rest of the department
            if lift < min_lift:
                continue
            words = g.count(" ") + 1
            score = c * math.log(lift) * (1 + 0.35 * (words - 1)) * (2 if is_failure_phrase(g) else 1)
            cand.append((score, g, c))
        cand.sort(key=lambda x: (-x[0], x[1]))
        picked = []
        for _, g, c in cand:
            stems = {stem(w) for w in g.split()} - STOP
            if any(stems & {stem(w) for w in p["phrase"].split()} for p in picked):
                continue   # "leak" after "leaked", "chairs" after "chair split"
            picked.append({"phrase": g, "reviews": c})
            if len(picked) == keep:
                break
        out[asin] = {"read": n, "phrases": picked}
    return out


# ---------------------------------------------------------------- step library

BUCKET_TEXT = {"dead_on_arrival": "in the first week", "early": "within 3 months",
               "durability": "between 3 months and 2 years", "wear_out": "after more than 2 years"}
VAGUE_PARTS = {"pieces", "plastic"}
SHOWN_AS = {"power": "power supply"}    # names that read badly in a sentence ("check the power")

# What the factory should test, by failed part (codes from rules.PARTS).
PART_TEST = {
    "battery": "how long the battery holds a charge after many full charge cycles",
    "charger": "the charger under full load for several hours and after many plug-ins",
    "charging_port": "the charging port after many plug-ins and with the cables buyers commonly use",
    "cable": "the cable after repeated bending at both ends and many plug-ins",
    "cord": "the cord after repeated bending where it meets the body and the plug",
    "power": "turning the unit on and off many times and running it for several hours",
    "switch": "the switch after thousands of presses",
    "button": "every button after thousands of presses",
    "remote": "the remote's buttons and range after thousands of presses",
    "screen": "the screen for dead pixels, lines and flicker after several hours on",
    "connectivity": "pairing and staying connected with common phones and routers for several hours",
    "audio": "the sound at high volume for several hours",
    "sound": "the sound at high volume for several hours",
    "microphone": "the microphone on calls with common phones",
    "earbud": "both earbuds charging and working after a week of daily use",
    "camera": "the camera image, focus and night mode after setup",
    "light": "the lights at full brightness for several hours",
    "storage": "reading and writing large files until the storage fails",
    "watch": "the watch's battery, strap and timekeeping after a week of wear",
    "motor": "the motor running long cycles until it overheats, jams or slows down",
    "pump": "the pump running long cycles until it loses pressure or jams",
    "fan": "the fan running long cycles until it gets noisy or slows down",
    "blade": "the blade's sharpness and mounting after repeated use",
    "propeller": "the propellers and their mounts after repeated crashes and landings",
    "valve": "the valve for leaks after many open and close cycles",
    "seal": "the seal for leaks by filling, closing and shaking sample units",
    "lid": "how the lid closes and seals after many open and close cycles",
    "cap": "the cap for leaks and cracking after many open and close cycles",
    "bottle": "the bottle for leaks and cracks by filling, closing and dropping sample units",
    "filter": "how long the filter lasts under normal use",
    "fabric": "the fabric after several washes and a few weeks of wear",
    "lining": "the lining after several washes and a few weeks of wear",
    "seam": "the seams' stitching under pulling and after several washes",
    "zipper": "the zipper after hundreds of open and close cycles",
    "strap": "the strap and where it is attached under pulling and daily use",
    "buckle": "the buckle after hundreds of open and close cycles",
    "elastic": "the elastic after several washes and repeated stretching",
    "lace": "the laces after repeated tying and a few weeks of wear",
    "sole": "the sole's glue and material after a few weeks of walking",
    "heel": "the heel's glue and mounting after a few weeks of walking",
    "plating": "the plating for tarnish and wear after a few weeks of normal wear",
    "stone": "how firmly the stones are set after normal wear",
    "chain": "the chain and clasp under pulling and normal wear",
    "magnet": "how firmly the magnets are held in after repeated use",
    "case": "the case for cracks by dropping it and by putting it on and taking it off many times",
    "hardware": "the screws, bolts and fittings for a proper fit, and whether they hold when pulled hard",
    "plastic": "the plastic for cracks with more weight and force than normal use",
    "coating": "the coating after washing and normal use",
    "glass": "the glass for cracks after normal handling and temperature changes",
    "brush": "the brush after repeated use and cleaning",
    "applicator": "the applicator after repeated use",
    "string": "the strings under normal pulling and repeated use",
}
# A part label can be wrong for the product ("lid" on a pillowcase, "watch" on a straw hat).
# These checks drop a part that does not fit what the title says the product is.
TEXTILE = re.compile(r"\b(?:pillow ?cases?|pillows?|sheets?|blankets?|throws?|towels?|curtains?|rugs?|door mats?|socks?|shirts?|"
                     r"t-?shirts?|dress(?:es)?|pants|leggings|shorts|hats?|beanies?|gloves?|scarf|scarves|jackets?|hoodies?|"
                     r"pajamas?|underwear|bras?|robes?|aprons?|quilts?|comforters?|duvets?|suits?|sweaters?|skirts?|masks?|"
                     r"headbands?|tablecloths?)\b", re.I)
HAS_POWER = re.compile(r"\b(?:led|lights?|lamp|battery|batteries|rechargeable|cordless|electric\w*|electronic|heated|heater|"
                       r"bluetooth|wireless|wi-?fi|usb|digital|solar|powered|motor\w*|charger|charging|remote|rc|smart|"
                       r"talking|musical|sound|watch(?:es)?|clocks?|toy|massager|shaver|trimmer|dryer|fan|blender|vacuum|dehumidifier|humidifier|heater|purifier|kettle|toaster)\b", re.I)
HAS_SCREEN = re.compile(r"\b(?:tvs?|television|monitor|display|lcd|oled|led|tablet|ipad|kindle|phone|iphone|galaxy|laptop|"
                        r"notebook|chromebook|computer|camera|camcorder|digital|touch ?screen|watch(?:es)?|dvd|player|gps|"
                        r"projector|handheld|console|android|macbook|scale|thermometer|printer|recorder|radio|e-?reader)\b", re.I)
HARD_GOODS = re.compile(r"\b(?:bottles?|jars?|caddy|racks?|shelf|shelves|holders?|hooks?|dispensers?|organizers?|bins?|"
                        r"boxes|hangers?|stands?|machines?|steamers?|irons?|presses|splatter|stainless|glass|wood(?:en)?)\b", re.I)
TEXTILE_PARTS = {"sole", "heel", "fabric", "seam", "zipper", "lining", "elastic", "strap", "buckle", "button", "lace", "plating", "stone",
                 "pieces", "string", "coating"}
POWER_PARTS = {"battery", "charger", "charging_port", "power", "motor", "light", "audio", "sound", "connectivity",
               "microphone", "camera", "storage", "remote"}


def is_textile(title):
    return bool(TEXTILE.search(title)) and not HARD_GOODS.search(title)


def is_electrical(title, department):
    return department == "Electronics" or bool(HAS_POWER.search(title))


def part_fits(code, title, department):
    """False when the part label cannot be right for this kind of product."""
    electronics = department == "Electronics"
    if code == "watch":
        return bool(re.search(r"\bwatch(?:es)?\b|\bclocks?\b|wristwatch", title, re.I))
    if code == "screen" and not electronics:
        return bool(HAS_SCREEN.search(title))
    if code in POWER_PARTS and is_textile(title) and not electronics:
        return bool(HAS_POWER.search(title))
    if is_textile(title) and not electronics and not HAS_POWER.search(title):
        return code in TEXTILE_PARTS
    return True


STRUCTURE = "the {part} for thin material, weak joints and loose screws under normal weight and use"


def _what_to_test(code, part, title, department, phrases):
    sewn = department in ("Clothing Shoes and Jewelry",) or is_textile(title) or re.search(r"\bbags?\b|backpack", title, re.I)
    if code == "pieces" and any(w.startswith("missing") for p in phrases for w in p["phrase"].split()):
        return "its packing line by counting the parts in a sample of boxes, since buyers report missing ones"
    if code in ("heel", "sole") and re.search(r"\bsocks?\b|tights|stockings|slipper socks", title, re.I):
        return f"the {part} for holes and thin spots after several washes and a few weeks of wear"
    if code == "seam" and not sewn:
        return "the seams and joints for gaps, splits and leaks"
    return PART_TEST.get(code, STRUCTURE).format(part=part)


def _sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]


def _pick_quote(packet, phrases, part_words, problems, symptoms=()):
    """The best sentence (20-200 chars) from the product's complaint reviews, copied exactly:
    it should describe a failure and use the product's top phrases or failed part."""
    best = None
    department = packet["facts"]["product"]["department"]
    for r in packet["reviews"]:
        typed = r.get("type") in problems
        for s in _sentences(r["text"]) + [r["title"]]:
            if not 20 <= len(s) <= 200 or "..." in s:
                continue
            low = s.lower()
            failing = NOT_WORKING.search(s) or any(FAILURE.match(w) for w in tokens(s))
            score = (sum(w for w, c in zip((5, 3), symptoms) if has(c, s)) + 2 * sum(1 for w in phrases if w in low) + sum(1 for w in part_words if w in low)
                     + (3 if failing else 0) + (2 if typed else 0) + (1 if 40 <= len(s) <= 160 else 0)
                     - (2 if "!!" in s else 0) + math.log1p(r.get("helpful") or 0) / 3)
            if not symptoms and not phrases and score > 0:   # nothing to match: ask the classifier instead
                score += 6 * (rules.label_review(s, department)["complaint_type"] in problems)
            if best is None or score > best[0]:
                best = (score, s, r)
    if best is None:
        return None, None, None
    return best[1], best[2]["label"], best[2]["id"]


def _thin_card(packet, f, n_bad, n_safety, problems):
    """Under 3 defect/safety reviews: say there is too little to go on instead of guessing a cause."""
    n = f["defect_or_safety_reviews"]
    steps = [f"Read the {'complaint' if n == 1 else 'complaints'} and check a few units from stock for the same problem.",
             "Wait for more reviews before changing the product: 3 or more are needed to name a cause."]
    if n_safety:
        steps[0] = "Treat the safety report as urgent: check units from stock for the hazard the buyer describes."
    quote, ref, qid = _pick_quote(packet, [], [], problems)
    return {"recommendation": f"Only {n} of its {n_bad} 1-2 star reviews {'reports' if n == 1 else 'report'} a defect or "
                              "safety problem, which is too few to say what is causing it.",
            "steps": steps, "quote": quote, "quote_review": ref, "quote_review_id": qid}


def rule_card(packet, part_text, problems=("defect", "safety")):
    """A card built only from the packet. Every number in it comes from packet['facts']."""
    f = packet["facts"]
    meta = packet.get("_meta", {})
    counts = f["complaints_1_2_star"]
    n_bad = counts.get("total") or 0
    main, n_main, share = f["main_problem"], f["main_problem_reviews"], f["main_share_of_bad_pct"]
    n_safety = counts.get("safety", 0)
    by_name = {v: k for k, v in part_text.items()}
    all_parts = [dict(p, part=SHOWN_AS.get(p["part"], p["part"])) for p in f.get("failed_parts") or []]
    codes = meta.get("_part_codes") or [by_name.get(p["part"], p["part"].replace(" ", "_"))
                                         for p in f.get("failed_parts") or []]
    title, department = f["product"]["title"] or "", f["product"]["department"] or ""
    n_quality = f["defect_or_safety_reviews"]
    named = [(p, c) for p, c in zip(all_parts, codes)        # 3 reviews, or 2 that are a quarter of them
             if (p["reviews"] >= 3 or (p["reviews"] == 2 and n_quality <= 8)) and part_fits(c, title, department)]
    parts = [p for p, _ in named]
    # Steps aim at a part only when at least 3 reviews name it; a specific part beats "parts".
    strong = [i for i, (p, _) in enumerate(named) if p["reviews"] >= 3]
    specific = next((i for i in strong if named[i][1] not in VAGUE_PARTS), strong[0] if strong else None)
    part = parts[specific]["part"] if specific is not None else None
    code = named[specific][1] if part else None
    if code == "pieces" and f.get("symptoms"):      # "the parts" says nothing when the symptom is known
        part = code = None
    thing = f"the {part}" if part else "the product"
    part_stems = {stem(w) for p in parts[:2] for w in tokens(p["part"])}
    phrases = [p for p in f.get("complaint_phrases") or []             # "screen" says nothing new
               if not {stem(w) for w in p["phrase"].split()} <= part_stems
               and is_failure_phrase(p["phrase"])]                    # "school" is not a complaint
    symptoms = [x for x in f.get("symptoms") or [] if x["code"] in SYMPTOMS]
    top = symptoms[0]["code"] if symptoms else None
    timing = f.get("failure_timing") or {}
    dated = timing.get("reviews_that_say_when") or 0
    bucket = meta.get("_bucket")      # trusted only when at least 3 buyers say when and 2 agree
    if dated < 3 or not bucket or timing.get(BUCKET_TEXT[bucket], 0) < 2:
        bucket = None

    if f["defect_or_safety_reviews"] < 3:
        return _thin_card(packet, f, n_bad, n_safety, problems)

    # Recommendation: what goes wrong, how often, when.
    what = "a safety problem" if main == "safety" else "a defect"
    rec = [f"{n_main} of its {n_bad} 1-2 star reviews ({share}%) report {what}"]
    parts = [p for p, c in named if c != "pieces"]
    if parts:
        rec[0] += f", most often with the {parts[0]['part']} ({parts[0]['reviews']} reviews)"
        if len(parts) > 1:
            rec[0] += f" and the {parts[1]['part']} ({parts[1]['reviews']})"
    rec[0] += "."
    if symptoms:
        said = sorted(symptoms[:2], key=lambda x: -x["reviews"])
        rec.append(f"Buyers most often say it {label(said[0]['code'])} ({said[0]['reviews']} reviews)"
                   + (f" or {label(said[1]['code'])} ({said[1]['reviews']})." if len(said) > 1 else "."))
    elif phrases:
        said = f'"{phrases[0]["phrase"]}" ({phrases[0]["reviews"]} reviews)'
        if len(phrases) > 1:
            said += f' and "{phrases[1]["phrase"]}" ({phrases[1]["reviews"]})'
        rec.append(f"Its complaints keep mentioning {said}.")
    if bucket:
        med = timing.get("median_days_to_failure")
        typical = ("; the typical failure came right away" if med == 0
                   else f"; the typical failure came after about {med} day{'s' if med != 1 else ''}" if med is not None and med < 60
                   else f"; the typical failure came after about {timing.get('median_months_to_failure')} months"
                   if med else "")
        rec.append(f"Of the {dated} buyers who say when, {timing.get(BUCKET_TEXT[bucket], 0)} say it failed "
                   f"{BUCKET_TEXT[bucket]}{typical}.")
    if not bucket and f["alert"].get("usual_share_pct") is not None and f["alert"].get("problem_share_30d_pct") is not None:
        rec.append(f"The share of its reviews reporting a problem jumped from {f['alert']['usual_share_pct']}% "
                   f"to {f['alert']['problem_share_30d_pct']}% in the 30 days before the alert.")
    if len(rec) == 1:      # nothing stands out: say so rather than leave a bare count
        rec.append("The reviews describe different problems, and no single part or failure stands out.")

    # Step 1: where to look first (a safety problem first; otherwise by when it fails).
    nad, ship, pack = counts.get("not_as_described", 0), counts.get("shipping", 0), counts.get("packaging", 0)
    small, big = f.get("fit_small") or 0, f.get("fit_big") or 0
    sized = department.startswith("Clothing") or is_textile(title)
    look_for = f" for what buyers describe: it {label(top)}" if top and not part else ""
    steps = []
    if main == "safety" and top in SAFETY:
        steps.append(SYMPTOMS[top][3])
    elif main == "safety":
        steps.append("Deal with the safety risk first: check returned units for the hazard buyers describe"
                     + (f" with {thing}" if part else "") + " and pause the affected batch if it is confirmed.")
    elif bucket == "dead_on_arrival":
        steps.append(f"Check {thing if part else 'units'} straight from stock{look_for}. Most failures show up in the first "
                     "week, which points to a factory or packing fault.")
    elif bucket == "early":
        steps.append(f"Check {thing} on returned units{look_for}. Most failures show up within 3 months, which points "
                     "to weak material or assembly.")
    elif bucket == "durability":
        steps.append(f"Check how {thing} wears on returned units{look_for}. Most failures show up between 3 months "
                     "and 2 years, so it passes when new and wears out too early.")
    elif bucket == "wear_out":
        steps.append(f"Say on the page how long {thing} should last and match the warranty to it, since most failures "
                     "come after more than 2 years.")
    elif part:
        steps.append(f"Check {thing} on returned units first, since {named[specific][0]['reviews']} of the defect and "
                     "safety reviews name it.")
    elif top:
        steps.append(f"Check returned units{look_for}.")
    else:
        steps.append("Read the complaint reviews side by side with returned units: buyers describe different problems, "
                     "so sort the returns by what failed first.")

    # Step 2: what to test before the next batch: the named part, or the symptom.
    symptom_used = False
    if part and not (main == "safety" and top in SAFETY):
        steps.append(f"Before the next batch ships, have the factory test {_what_to_test(code, part, title, department, phrases)}.")
    elif top:
        steps.append(f"Before the next batch ships, test {SYMPTOMS[top][2]}.")
        symptom_used = main == "safety"
    else:
        steps.append("Before the next batch ships, use a sample the way the buyer quoted here did, and try to repeat the problem.")

    # Step 3: the other complaints, most serious first; otherwise what to change.
    if main != "safety" and n_safety >= 3:
        hazard = f.get("safety_symptom")
        steps.append(f"Look into the {n_safety} safety complaints right away"
                     + (f" (buyers say it {label(hazard)})" if hazard in SYMPTOMS else "")
                     + " and pause the batch if returned units confirm the hazard.")
    elif sized and small >= 3 and small >= 0.1 * n_bad and small >= 2 * big:
        steps.append(f"Update the size chart: {small} buyers say it runs small.")
    elif sized and big >= 3 and big >= 0.1 * n_bad and big >= 2 * small:
        steps.append(f"Update the size chart: {big} buyers say it runs big.")
    elif nad >= 3 and n_bad and nad / n_bad >= 0.15:
        steps.append(f"Fix the listing photos and description: {nad} of the bad reviews say the item is not "
                     "as described.")
    elif max(ship, pack) >= 3 and n_bad and max(ship, pack) / n_bad >= 0.15:
        steps.append(f"Improve the packaging: {max(ship, pack)} of the bad reviews are about "
                     + ("shipping." if ship >= pack else "packaging."))
    elif top and not symptom_used:
        steps.append(SYMPTOMS[top][3])
    elif len(symptoms) > 1:
        steps.append(SYMPTOMS[symptoms[1]["code"]][3])

    part_words = [p["part"].split("/")[0].lower() for p in parts[:2]] + (["piece"] if code == "pieces" else [])
    quote, ref, qid = _pick_quote(packet, [p["phrase"] for p in phrases], part_words, problems,
                                    [x["code"] for x in symptoms[:2]])
    return {"recommendation": " ".join(rec), "steps": steps, "quote": quote,
            "quote_review": ref, "quote_review_id": qid}
