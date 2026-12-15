"""What buyers say went wrong, counted with word patterns (no AI).

rule_cards.py uses this for the "What to fix" card. Each symptom has the words that show
it, how to say it after "Buyers most often say it ...", and the two actions that fit it:
what to test, and what to change. A symptom counts once per review, and "does not leak"
does not count as a leak.
"""
import re
from collections import Counter

SAFETY = {"hot", "shock", "skin", "sharp", "small_parts", "falls"}
GENERIC = {"dead", "no_effect", "breaks", "apart"}     # true of many products, so a specific symptom wins a near tie
ELECTRICAL = {"connection", "charge", "sound", "display", "reboot", "shock"}
WASHABLE = {"shrinks", "pills"}

# code: (after "it ...", pattern, what to test, what to change)
SYMPTOMS = {
    "hot": ("overheated, smoked or burned",
            r"overheat\w*|caught fire|on fire|smok(?:e|ed|ing)\b|sparks?\b|sparked|melt(?:ed|s|ing)\b|burn(?:ed|t|ing) (?:smell|up|out|my|me|through)|too hot|extremely hot|burnt plastic",
            "its temperature after several hours of continuous use, and whether it shuts off safely",
            "Stop selling the affected batch until returned units are checked for overheating, and tell buyers to unplug any unit that gets hot."),
    "shock": ("gave an electric shock",
              r"(?:electric(?:al)? |got |gets? |been )shock(?:ed|s)?|shocked me|electrocut\w*|exposed wir\w*",
              "its insulation and wiring for exposed or loose contacts",
              "Stop selling the affected batch until the wiring is checked, and tell buyers to unplug it."),
    "skin": ("caused a rash, itching or burning skin",
             r"rash(?:es)?\b|itch(?:y|ing|ed|es)?\b|hives|allergic|(?:skin|eye|scalp) irritation|irritat(?:ed|es|ing) (?:to )?(?:my|her|his|the|your) (?:\w+ )?(?:skin|eyes?|scalp|face|ears?|neck|legs?|arms?|feet|foot)|broke (?:me|my \w+) out|(?:face|skin|neck|chest|scalp|back|arms?|legs?|i|she|he) broke out|break(?:ing)? (?:me )?out|breakouts?|blister(?:s|ed)?|burn(?:ed|s|t|ing)? (?:my|her|his|the) (?:skin|face|eyes?|scalp|lips?|arms?|legs?|neck)|(?:skin|face|eyes|scalp) (?:is |was |are |were )?(?:burn(?:ed|ing|s)|red|raw|swollen)",
             "the current batch for skin irritation with a patch test, and compare its ingredients or materials with an older batch",
             "List every ingredient or material on the page and tell buyers to patch test first."),
    "sharp": ("has sharp edges or splinters",
              r"sharp (?:edge|corner|metal|plastic|piece|point|part|wire)s?|splinter\w*|jagged|cut (?:my|his|her) (?:finger|hand|foot|leg|lip|skin)s?",
              "its edges by hand on a sample from current stock, and smooth any that cut or splinter",
              "Add an edge check to the final inspection."),
    "small_parts": ("has small parts that come off",
                    r"chok(?:e|ed|ing)\b|swallow(?:ed|ing)?|small (?:parts?|pieces?) (?:came|come|fell|fall|broke)",
                    "the small parts with a pull test, since a child could swallow one that comes off",
                    "Pause sales for young children until the small parts pass a pull test."),
    "falls": ("slipped or made someone fall",
              r"slipp(?:ed|ery|ing|s)\b|slid\b|(?:almost|nearly) (?:fell|slipped)|fell (?:down|over|in the|on (?:my|the|her|his))|tipp(?:ed|ing|y) ?(?:over)?|not safe|unsafe",
              "its grip and balance on wet and dry surfaces with a full adult weight",
              "Stop calling it non-slip or stable until it passes a grip and balance test, and warn buyers."),
    "leaks": ("leaks", r"leak(?:s|ed|ing|y|age)?\b|drip(?:s|ped|ping)\b|water (?:came|comes|gets|got) (?:in|out|through)|seep(?:s|ed|ing)?",
              "it for leaks by filling it, closing it, and leaving it on its side overnight",
              "Check the seal and the joints where water gets out, and change the seal if it does not close tightly."),
    "shrinks": ("shrank in the wash", r"shr(?:ink|inks|ank|unk|inking|inkage)\b",
                "a washed sample: measure it before and after one wash and dry done by the care label",
                "Pre-shrink the fabric, or tell buyers on the page how much it shrinks and which size to pick."),
    "fades": ("faded or bled color", r"fad(?:ed|es|ing)\b|discolor\w*|colou?rs? (?:bled|bleeds?|ran|runs?|came off|comes off|rubbed)|(?:bled|bleeds?) (?:all|on|onto|in)|dye (?:came|comes|got|ran)",
              "whether the color holds after several washes and after rubbing with a damp white cloth",
              "Change the dye or finish, and add washing instructions until then."),
    "pills": ("pilled, shed or left lint", r"pill(?:ed|s|ing)\b|shed(?:s|ding)?\b|lint (?:all|every)|fuzz(?:y|ies)? (?:all|every)",
              "the fabric for shedding and pilling after several washes", "Use a tighter weave or a pre-wash so it stops shedding."),
    "peels": ("peeled, flaked or chipped", r"peel(?:s|ed|ing)?\b|flak(?:es|ed|ing)\b|chip(?:s|ped|ping)\b|(?:coating|paint|finish|print|lettering|glitter) (?:came|comes|coming|wore|wears|rubbed|fell|falls|is coming) off|bubbl(?:ed|ing) up",
              "how well the surface layer holds after washing, heat and rubbing", "Fix how the surface layer is bonded before the next batch is made."),
    "rust": ("rusted", r"rust(?:s|ed|ing|y)?\b|corrod\w*", "it for rust by leaving a sample wet for several days",
             "Use a rust-resistant metal or a better protective layer, and stop calling it rust proof until it passes."),
    "tarnish": ("tarnished or left color on the skin", r"tarnish\w*|turn(?:ed|s|ing)? (?:my |her |his )?(?:\w+ )?(?:green|black)|(?:finger|neck|wrist|skin|ear)s? (?:is |was |are |were )?(?:turned |turning )?green",
                "the plating by wearing a sample for two weeks, including water and sweat", "Use thicker plating, and say on the page what metal is underneath."),
    "holes": ("ripped, frayed or had holes", r"\brip(?:s|ped|ping)?\b|\btor(?:e|n)\b|tear(?:s|ing)? (?:easily|apart|at|in|up)|fray(?:s|ed|ing)?|unravel\w*|\bholes? in\b|got (?:a )?holes?|seams? (?:came|come|split|ripped|popped|are coming|is coming)|stitch(?:es|ing)? (?:came|come|is coming|coming|broke|undone)",
              "the seams and thin spots by pulling on them, then again after several washes", "Reinforce the seams and the spots that tear, and use stronger thread."),
    "missing": ("came with parts missing", r"missing (?:\w+ ){0,3}(?:parts?|pieces?|screws?|hardware|caps?|lids?|instructions|cords?|cables?|buttons?|arms?|legs?)|(?:parts?|pieces?|screws?|hardware|cap|lid|one|it|set|box) (?:\w+ )?(?:was|were|is|are) missing|missing from",
                "a sample of packed boxes by counting every part against the parts list",
                "Weigh or count each box before it is sealed, and send the missing part to buyers who report one."),
    "charge": ("would not charge or hold a charge", r"(?:not|n't|never|stopped|won't|wont|no longer|quit) (?:\w+ )?(?:charg(?:e|es|ing)|hold (?:a |its )?charge)|batter(?:y|ies) (?:\w+ )?(?:dies|died|dead|drain\w*|does ?n.?t|do ?n.?t|wo n't|lasts? (?:only|less|maybe|about))|drains? (?:the |my )?batter|dead batter(?:y|ies)|goes through batteries",
               "how long it runs on a full charge or fresh batteries, and whether it still charges after many cycles",
               "Check the battery supplier and the charging contacts, and state the real run time on the page."),
    "connection": ("would not connect or kept dropping the connection", r"(?:not|n't|never|won't|wont|stopped|quit) (?:\w+ )?(?:connect(?:ing)?|pair(?:ing)?|sync(?:ing)?|recogni[sz]e\w*)|(?:keeps?|kept|constantly) (?:disconnect|dropping|losing|cutting)\w*|disconnect(?:s|ed|ing)|(?:drops?|lost|loses) (?:the )?(?:connection|signal)|no signal|not (?:recogni[sz]ed|detected)",
                   "connecting it to the devices named on the page and keeping it connected for several hours",
                   "Remove any device it fails with from the page, and add clear setup steps to the box."),
    "sound": ("had no sound, static or poor sound", r"no (?:sound|audio)|static\b|crackl\w*|distort\w*|buzzing|(?:sound|audio) (?:quality )?(?:is |was )?(?:terrible|awful|horrible|poor|bad|muffled|tinny|cuts?|went|stopped)|(?:one|left|right) (?:side|ear|speaker|earbud|bud) (?:\w+ )?(?:stopped|died|went|quit|does ?n.?t|not)",
              "the sound on both sides at low and high volume for several hours", "Check the speaker wiring and contacts on the units that come back."),
    "display": ("had a bad picture or dark screen", r"dead pixels?|flicker\w*|(?:black|blank|blue|white|dark) screen|screen (?:\w+ )?(?:went|goes|turned|black|blank|died|cracked|flickers?|stopped)|lines? (?:on|across|down|through) (?:the |my )?(?:screen|picture|display)|no picture",
                "the screen for lines, dark spots and flicker after it has been on for several hours", "Check the panel and its cable connection on the units that come back."),
    "reboot": ("froze, crashed or kept restarting", r"reboot\w*|restart(?:s|ed|ing)\b|freez(?:es|ing)\b|froze\b|crash(?:es|ed|ing)\b|lock(?:s|ed) up|glitch\w*",
               "the latest software on new units, including the first update, until it runs for several days without a restart",
               "Hold back any software update that causes restarts, and post a fix for buyers who already have it."),
    "clogs": ("clogged or would not spray", r"clog(?:s|ged|ging)?\b|(?:pump|sprayer?|nozzle|dispenser) (?:\w+ )?(?:does ?n.?t|did ?n.?t|not|stopped|broke|wo n't|never|quit)|(?:not|n't|won't|wont) (?:spray|pump|dispense)",
              "the pump or nozzle until a full container is empty", "Use a wider nozzle or a stronger pump."),
    "jams": ("jammed or got stuck", r"jam(?:s|med|ming)\b|(?:gets?|got|getting|is|was|keeps getting) stuck|sticks? (?:and|when|every)", "whether it gets stuck through many full uses with a normal load", "Change the shape or the clearance where it gets stuck."),
    "air": ("would not hold air", r"deflat\w*|(?:lost|loses|losing|hold|holding|keep) air|air leak\w*|(?:not|n't|won't) (?:stay )?inflat\w*|goes flat|went flat",
            "it for air leaks by leaving it inflated overnight", "Check the valve and the seams where the air gets out, and add a patch kit."),
    "stays": ("would not stay in place", r"(?:not|n't|won't|wont|never) (?:\w+ )?(?:stay|stick|adhere|hold) (?:on|up|in|put|to|in place|down|closed|shut)|(?:slips?|slid|slides?|falls?|fell|falling) (?:off|down|out)\b|no adhesive",
              "whether it stays in place through a full day of normal use", "Use a stronger grip, adhesive or clasp, and show on the page what it fits or sticks to."),
    "smell": ("smells bad", r"(?:smell|odor|odour|stink|stench|stinks|reek)\w*", "a sealed unit from current stock for smell when it is opened", "Air it out before packing, or change the material or ingredient that smells."),
    "mold": ("had mold", r"\bmou?ld(?:y|ed)?\b|mildew", "stock and storage for damp, and whether it dries out fully after use", "Pull any moldy stock, and change the spots that trap water."),
    "noise": ("got noisy", r"(?:loud|grinding|squeak\w*|rattl\w*|squeal\w*|clicking|humming|screech\w*) ?(?:noise|sound)?|very noisy|so noisy|makes? (?:a )?(?:\w+ )?noise",
              "its noise level when new and after many hours of use", "Check the part that rubs or comes loose, and tighten or replace it."),
    "apart": ("came apart or came loose", r"(?:fell|falls?|falling|came|comes|coming|come) (?:apart|loose|undone|unglued|unscrewed)|wobbl\w*|glue (?:\w+ )?(?:came|let|did|not|fail)|(?:handle|wheel|leg|arm|knob|strap|button|top|lid|head|clasp)s? (?:\w+ )?(?:came|fell|falls|comes|popped) off",
              "its joints, screws and glue by loading and pulling them many times", "Strengthen the joint that comes apart, with better glue, longer screws or a thicker part."),
    "breaks": ("cracked or broke", r"crack(?:s|ed|ing)?\b|snapped|broke\b(?! (?:me |my \w+ |him |her |them )?out)|broken\b(?! (?:out|skin|nails?|heart|english))|breaks?\b(?! (?:me |my \w+ |you )?out)|breaking\b(?! (?:me |my \w+ )?out)|shatter\w*|split\b|bent\b|collapsed",
               "the spot that breaks with more weight and use than a buyer would give it", "Make the spot that breaks thicker or use a stronger material."),
    "dead": ("stopped working or would not turn on", r"(?:stop|stops|stopped|quit|quits|ceased) (?:\w+ )?(?:work\w*|function\w*|running|turning)|(?:not|n't|never|won't|wont|no longer) (?:\w+ )?(?:turn on|power on|work(?:s|ed|ing)?|start)|dead on arrival|\bdoa\b|\bdied\b|(?:is|was|went|completely) dead\b",
             "that it turns on and keeps running for several hours, on a sample from current stock",
             "Open up the returned units to find what stops them, and turn on every unit before it is packed."),
    # The same words about a product with nothing to turn on (gel beads, a hair tie).
    "no_effect": ("did not work", r"(?:stop|stops|stopped|quit|quits) (?:\w+ )?work\w*|(?:not|n't|never|no longer) (?:\w+ )?work(?:s|ed|ing)?\b",
                  "it exactly the way the page and the instructions show, and check that it does what they promise",
                  "Fix the instructions or the claims on the page that buyers could not get to work."),
}
COMPILED = {k: re.compile(rf"\b(?:{v[1]})", re.I) for k, v in SYMPTOMS.items()}
NEGATED = re.compile(r"(?:\bno|\bnot|\bnever|n't|\bwithout|\bdoesnt|\bdidnt|\bwont|\bzero|\bisnt)(?:\s+\w+){0,2}\s*$", re.I)


NO_APOSTROPHE = re.compile(r"\b(do|does|did|wo|ca|is|was|are|would|could|has|have)nt\b", re.I)


def normal(text):
    """"doesn't" and "doesnt" both become "does n't", so one pattern covers every negation."""
    text = NO_APOSTROPHE.sub(r"\1 n't", (text or "").replace("\u2019", "'"))
    return re.sub(r"(?<=[a-z])n't\b", " n't", text, flags=re.I)


def label(code):
    return SYMPTOMS[code][0]


def has(code, text):
    """True when the text shows the symptom and does not deny it."""
    text = normal(text)
    for m in COMPILED[code].finditer(text):
        if not NEGATED.search(text[max(0, m.start() - 30):m.start()]):
            return True
    return False


def count_symptoms(texts):
    """{symptom: number of reviews that describe it}"""
    out = Counter()
    for t in texts:
        out.update(c for c in SYMPTOMS if has(c, t))
    return out


def fits(code, electrical, textile, safety_first=False):
    if code == "falls":           # "slippery" alone is only a hazard when safety is the main complaint
        return safety_first
    if code in ELECTRICAL or code == "dead":
        return electrical
    if code == "no_effect":
        return not electrical
    if code in WASHABLE:
        return textile
    return True


def rank_symptoms(counts, n_read, electrical, textile, safety_first=False):
    """The symptoms worth naming, strongest first: at least 3 reviews, or 2 that are a quarter of them."""
    keep = [(c, n) for c, n in counts.items() if fits(c, electrical, textile, safety_first) and (n >= 3 or (n >= 2 and n >= 0.25 * n_read))]
    return sorted(keep, key=lambda x: (not (safety_first and x[0] in SAFETY), -x[1] * (1 if x[0] in GENERIC else 1.4), x[0]))
