"""
Keyword rules for the complaint classifier (Tanisha's part, classify/).

One function does everything for a single review:

    label_review(text, department, title=None) -> dict with
        complaint_type, owner, failure_days, failure_bucket, failed_part

Plain Python only (re), so the same code runs in pandas on the sample and inside
Spark (mapInPandas / UDF) on the cluster.

Agreed rules:
  * Only 1-2 star reviews are labelled. Everything else counts as "none".
  * Types, most serious first:
      safety > defect > fake > expired > not_as_described > fit > packaging
      > shipping > price > other
  * Beauty: "didn't work for my hair" (product did nothing) = other.
    Only real failures are defect, plus electric devices that "didn't work".
  * "break out" in Beauty = skin reaction = safety.
  * "poor quality" / "cheap" alone are vague -> other.
  * "not worth it", "don't buy", "not recommend"... alone -> other.
  * "arrived broken" / "came broken" = shipping (amazon).
"""
import html
import re

# --------------------------------------------------------------------------
# Complaint types
# --------------------------------------------------------------------------
PRIORITY = ["safety", "defect", "fake", "expired", "not_as_described",
            "fit", "packaging", "shipping", "price", "other"]

OWNER = {
    "defect": "vendor", "safety": "vendor", "fake": "vendor",
    "expired": "vendor", "not_as_described": "vendor", "fit": "vendor",
    "price": "vendor", "shipping": "amazon", "packaging": "amazon",
    "other": None,
}

FAILURE_TYPES = {"defect", "safety"}   # only these get failure_days / part


# The 10 departments added for the full run use the rule set that agreed best with a
# blind reference labeling of 120 sampled 1-2 star reviews each (see classify/README.md).
EXTRA_DEPARTMENTS = {
    "health_and_household": "beauty",
    "tools_and_home_improvement": "home",
    "cell_phones_and_accessories": "electronics",
}


def dept_key(department):
    """Map the department file name to a short key."""
    d = (department or "").lower()
    if d in EXTRA_DEPARTMENTS:
        return EXTRA_DEPARTMENTS[d]
    if "beauty" in d:
        return "beauty"
    if "electronic" in d:
        return "electronics"
    if "clothing" in d or "shoe" in d or "jewel" in d:
        return "clothing"
    if "toy" in d or "game" in d:
        return "toys"
    if "home" in d or "kitchen" in d:
        return "home"
    return "other"


def _rx(*patterns):
    return re.compile(r"(?:" + "|".join(patterns) + r")", re.I)


# Small words that undo a keyword just before it ("not broken", "no rash").
NEG = r"(?<!\bnot )(?<!\bno )(?<!\bnever )(?<!n't )(?<!\bwithout )"

# --------------------------------------------------------------------------
# Step 1: phrases that must be handled BEFORE the generic defect words, then
# blanked out so they don't also count as defect.
# --------------------------------------------------------------------------
SHIPPING_DAMAGE = _rx(
    r"\b(?:arrived|came|showed up|delivered|received it|got it)\s+(?:(?!off\b)\w+\s+){0,2}?(?:broken|broke|cracked|shattered|smashed|damaged|in pieces|exploded)\b",
    r"\bbroken (?:when|upon|on) (?:it )?(?:arrived|arrival|delivery)\b",
    r"\bdamaged in (?:shipping|transit)\b",
    # "received broken", "opened the box and it was cracked" (not "... and it broke after a week")
    r"\b(?:received|recieved|opened (?:the |my )?(?:box|package|packaging))(?: it| them| this| these| mine| the (?:box|package))?(?: and)?(?: it(?:'s| is| was)| they were| was| were| to find (?:it|them))? (?:\w+ ){0,2}?(?:already )?(?:broken|broke|cracked|damaged|shattered|smashed|in pieces)\b"
    r"(?! (?:after|within|the (?:first|second|next)|on the (?:first|second)|in (?:a|an|one|two|\d)|when i|while|as soon))",
    # "broken when received", "cracked in transit"
    r"\b(?:broken|broke|cracked|damaged|shattered|smashed) (?:when|upon|on|before|in|during|at) (?:i |we |it |they )?(?:received|recieved|receipt|got (?:it|them|here)|opened|delivery|delivered|shipping|shipment|transit|arrival|arrived)\b",
    # "they sent it to me already broken"
    r"\b(?:sent|shipped|delivered) (?:it |them |this )?(?:to me )?(?:already )?(?:broken|broke|cracked|damaged|shattered|smashed|in pieces)\b",
)
PACKAGING = _rx(
    r"\bbox (?:was |came |arrived )?(?:crushed|smashed|damaged|torn|ripped|open(?:ed)?)\b",
    r"\b(?:crushed|damaged|torn|opened|open) (?:box|package|packaging)\b",
    r"\bpackage (?:was |had been |came )?(?:opened|tampered|damaged|crushed|ripped)\b",
    r"\b(?:leaked|spilled|spilt) (?:all )?(?:over |in |inside |into )?(?:the |my )?(?:box|package|packaging|bag|envelope)\b",
    r"\bseal (?:was |had been )?(?:broken|open|opened|missing)\b",
    r"\b(?:broken|no) seal\b",
    r"\btampered\b",
    r"\b(?:poorly|badly) packaged\b",
    r"\bpackaging (?:was|is) (?:terrible|horrible|awful|poor|bad|damaged)\b",
    r"\bno (?:protective )?packaging\b",
)
# Skin reactions phrased with "break/broke out" (Beauty) - handled as safety.
BREAKOUT = _rx(
    r"\bbr(?:eak|oke|eaking)\s+(?:me|you|us|my (?:face|skin|daughter|son|wife|kid)|him|her)\s+out\b",
    r"\bbr(?:eak|oke|eaking|eaks) ?outs?\b",
)
# "break out" that is not a reaction to this product: acne the product was meant
# to treat ("didn't work on my breakouts"), comb teeth that "break out",
# "does not make me break out".
BREAKOUT_SKIP = _rx(
    r"\b(?:on|for|treat\w*|help\w*(?: with)?|clear\w*(?: up)?|heal\w*|prevent\w*|reduce\w*|get rid of) (?:my |the |any |those |these |a )?(?:\w+ )?br(?:eak ?outs?|eaking out)\b",
    r"\b(?:teeth|bristles|stones?|pieces?) (?:\w+ ){0,3}?br(?:eak|oke|eaking) out\b",
    r"\b(?:did|does|do)(?:n'?t| not) (?:cause|make|give)\b[^.!?]{0,25}br(?:eak|oke)",
)
# Electronics "burned out" = defect, not a burn.
BURNED_OUT = _rx(r"\b(?:burn(?:ed|t|s)? out|burnt-out)\b")

# --------------------------------------------------------------------------
# Step 2: keyword lists per type (from Muzammil's word-list doc + extras)
# --------------------------------------------------------------------------
SAFETY = _rx(
    NEG + r"\brash(?:es)?\b(?![- ]?(?:guards?|vests?|shirts?|cream|ointment))(?<!diaper rash)",   # "rash guard" is a shirt
    NEG + r"\bhives\b",
    r"\ballergic\b",
    r"\b(?:skin|allergic|allergy|bad|severe|terrible) reaction\b",
    r"\birritation\b",
    r"\birritat(?:ed|es|ing) (?:my|the|her|his|our) (?:skin|eyes?|scalp|face|throat|nose|lips?|gums?)\b",
    r"\bchemical burns?\b", r"\bburning sensation\b", r"\b(?:burnt|burning|burned) (?:plastic )?smell\b",
    r"\bit burn(?:s|ed)\b(?! out)",
    r"\bburn(?:ed|t|s|ing)? (?:me|myself|(?:my|his|her|our) (?:skin|face|scalp|hands?|fingers?|eyes?|lips?|arms?|legs?|neck|mouth|tongue|baby|son|daughter|kids?|dog)|the skin|skin|scalp)\b",
    r"\b(?:caught|catch|catches|on) fire\b", r"\bfire hazard\b",
    r"\bburst into flames\b",
    r"\b(?:smok(?:e|ed|ing)) (?:came|coming|was coming|poured)\b",
    r"\b(?:started|began|starts) (?:to )?smok(?:e|ing)\b",
    r"\bsmoking (?:from|out)\b",
    r"\bexplod(?:ed|es|ing)\b", r"\bexplosion\b",
    # melting only counts as safety around electrics (candle wax / a worn brush melting is not a hazard)
    r"\b(?:charger|plug|outlet|cord|wires?|batter(?:y|ies)|adapter|cable|power strip|socket|port)s? (?:\w+ ){0,3}?melt(?:ed|ing|s)?\b",
    r"\bmelt(?:ed|ing|s)? (?:the |my |our )?(?:outlet|plug|cord|charger|wires?|socket|cable)\b",
    r"\bstab(?:s|bed|bing)? (?:you|me|my|him|her|into)\b", r"\bnot safe\b",
    r"\bmade (?:me|us|my \w+|him|her) (?:sick|dizzy|nauseous|throw up|vomit)\b", r"\bgave (?:me|us|my \w+) (?:a )?(?:headaches?|migraines?)\b",
    # not "this shocked me to no end" (surprise)
    r"\b(?:electric(?:al)? )?shock(?:ed)? (?:me|my|him|her)\b(?!\s*(?:self\b|to no end|that\b|how\b|at how|to (?:see|find|hear|learn)))", r"\belectrocut",
    r"\bsharp (?:edges?|points?|pieces?|corners?)\b",
    # not "cut me out of it", "would rather cut my feet off"
    r"(?<!rather )(?<!have to )(?<!had to )\bcut (?:me(?! (?:out|outta|off|fast|short|loose|some slack))|myself|(?:my|his|her|their) (?:finger|fingers|hand|hands|skin|face|lip|lips|leg|legs|foot|feet|mouth|gums?|thumb|arm|baby|son|daughter))\b",
    r"\bsliced (?:my|me)\b",
    r"\bchok(?:e|ing) hazard\b", r"\bchok(?:ed|ing) on\b",
    r"\bhazard(?:ous)?\b", r"\bunsafe\b", r"\bdangerous\b",
    r"\btoo hot to (?:touch|hold)\b",
    r"(?<!non )(?<!non-)(?<!non)\b(?:poison(?:ous|ed)?|toxic)\b(?! (?:smell|smells|odou?r|scent|stuff|chemicals? smell))",
)
# Phrases that contain a safety word but are not a hazard to a person.
# They are blanked out before the safety lists run.
SAFETY_SKIP = _rx(
    # Fire TV / Fire tablet, "my feet are on fire" (comfort), "smells like something is on fire"
    r"\bon fire ?(?:tv|tablets?|sticks?|hd|kindle|cube|phone|os|7|8|10)\b",
    r"\b(?:feet|foot|heels?|toes|legs?|calves|thighs|crotch|berries|groin|arches|soles|knees|back|shoulders) (?:\w+ ){0,5}?on fire\b",
    r"\b(?:smell\w*|put \w+) (?:\w+ ){0,4}?on fire\b",
    # "not safe for the dishwasher / my camera", "occupational hazard", "hazardous waste" as an insult
    r"\bnot safe (?:for|to) (?:(?:use|put|wear|go|take) (?:in|on|with|out) )?(?:the |my |your |a |an )?(?:artwork|cameras?|water|dishwasher|microwave|laptops?|phones?|macbook|ipad|tablets?|public|work|washer|dryer|oven|freezer|electronics|equipment|gear|lens(?:es)?|device)\b",
    r"\b(?:occupational|moral) hazard\b", r"\bhazard[- ]free\b", r"\bhazard(?:ous)? (?:pay|waste|lights?)\b",
    r"\bdangerous\W? goods\b", r"\bunsafe\W? (?:because|due to) (?:\w+ ){0,4}?(?:security|patch|update)",
    # "I was hoping for sharp edges" (the product is too blunt)
    r"\b(?:hoping for|wanted|want|expected|need(?:ed)?|get|cover) (?:a |an |the |any |very )*sharp (?:edges?|points?|pieces?|corners?)\b",
    # figurative toxic / poison
    r"\btoxic (?:relationship|conditions|environment|waste|polish|people|workplace)\b", r"\bpoison ivy\b", r"\brat poison\b",
)
# "it burns the toast", "it burned really fast" (candle): food and candles, not a person.
_BURN_THING = (r"edges?|toast|bread|bagels?|slices?|food|rice|pizza|popcorn|cookies|everything|through|right through|normally|"
               r"faster|quick\w*|slow\w*|evenly|unevenly|clean|nicely|hole|batteries|hard drive|wires?|motor|one side|on one side")
IT_BURNS_THING = _rx(r"\bit burn(?:s|ed) (?:the |my |our |their |these |those |a )?(?:" + _BURN_THING
                     + r"|really|fast|too|down|away|for|from|well|up|off)\b")
# Beauty: "it burns really bad / too much / for hours" is skin, so the loose words are left out.
IT_BURNS_THING_BEAUTY = _rx(r"\bit burn(?:s|ed) (?:the |my |our |their |these |those |a )?(?:" + _BURN_THING + r")\b")
# "exploded" meaning burst or leaked (sprinkler, glow stick, bottle in the bag), not a blast.
# Kept as safety when a battery or charger is in the same sentence.
EXPLODED_BURST = _rx(
    r"\b(?:arrived|came|were|all|been|bottle|tube|can|container|lid|bag|hose|sprinkler|base|trampoline|thing|toy|pool|balloons?|markers?|pens?|sticks?|seam|foot|feet|styrofoam|box|package)\s+(?:\w+\s+){0,2}?explod(?:ed|es|ing)\b",
    r"\bexploded? (?:all over|everywhere|in (?:the|transit|shipping)|into (?:\d|two|three|pieces)|on the way|during|while inflating|easily|open|styrofoam)\b",
)
EXPLODED_REAL = _rx(r"\bbatter(?:y|ies)\b", r"\bcharger\b", r"\bpower bank\b")
# "smells toxic", "toxic plastic smell": a smell complaint (other), not a poisoning.
TOXIC_WORD = _rx(r"poison(?:ous|ed)?|toxic")
SMELL_WORD = _rx(r"\b(?:smell\w*|stench|stink\w*|stunk|odou?r|scent|fumes?|reek\w*)")
# Outside Beauty/Clothing a bare "irritation" is annoyance unless a body word is near.
BODY_WORD = _rx(r"skin|itch|redness|\bred\b|rash|eyes?\b|throat|lung|cough|scalp|wrist|\bears?\b|face|hands?\b|sweat|allerg|respirat|breath|sinus|nose|bumps|burn")
# "doesn't work with my Mac / for my model" is compatibility (not_as_described), not a failure.
_NOT = r"(?:does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|wo ?n[o']?t|would ?n[o']?t|does not|did not|do not|will not|would not)"
_NOT_WORK = r"\b" + _NOT + r" (?:fully |even |properly |always |really )?(?:work|function) "
NOT_WORK_WITH = (_NOT_WORK + r"(?:(?:with (?:my|the|a|an|mac|macos|windows|ios|android|iphone|ipad|samsung|\w+ ?os|any|all|newer|older|new|old)"
                 r"|on (?:my|mac|windows|the new)"
                 r"|for (?:my|the|a) (?:\w+ )?(?:series|model|phone|iphone|tv|car|laptop|mac|macbook|ipad|tablet|printer|camera))\b|with \d)")
NOT_WORK_WITH_RX = _rx(NOT_WORK_WITH)   # not used for Beauty: "didn't work on my hair" is 'no effect' -> other
# "did not work for me / work out / as expected": did not suit me, nothing failed.
# Used for Clothing, Home and Beauty only (in Electronics and Toys it is often a real fault).
NOT_WORK_FOR_ME = _rx(_NOT_WORK + r"(?:for (?:me|us|him|her|that)\b|out\b(?! of)(?! (?:our |ot )?(?:the )?box)|as (?:expected|advertised|described|intended)\b|like (?:i|it should|a|the|my|other)\b)")
# Phrases that contain a defect word but where nothing failed.
# They are blanked out before the defect lists run.
DEFECT_SKIP = _rx(
    NOT_WORK_WITH,
    # shoes: "break them in", "after breaking in" (not "broke in half", "broke in 2 weeks")
    r"\bbr(?:eak|oke|eaking|oken|eaks) (?:(?:them|these|those|the (?:shoes|boots|leather)|my (?:shoes|boots)) )in\b(?! (?:half|two|2|three|pieces|a (?:week|month|day)|\d|less|under))",
    r"\bbr(?:eak|eaking)[- ]in\b(?! (?:half|two|2|three|pieces|the (?:middle|center)|a (?:week|month|day)|\d|less|under|several|many|multiple|some))",
    # holes in the box or the wall, "tore open the bag", "drill a hole in"
    r"\b(?:holes?|tears?|rips?) (?:in|on) (?:the |my |our |a )?(?:box|package|packaging|bag|envelope|wall|plastic (?:bag|wrap)|wrapper)\b",
    r"\btore (?:open|off the|my skin|into|it open|the (?:box|package|bag|plastic|wrapper))\b",
    r"\b(?:put|puts|make|makes|made|drill\w*|punch\w*|cut|cuts|plugs into the) (?:a |\w+ )?holes? (?:in|on)\b",
    # "when I bent over": the person bent, not the product
    r"\b(?:i|she|he|we|you)(?: just| finally| accidentally)? bent\b",
    # only feared, or about the old item: "if it didn't work I could return it",
    # "afraid it would break", "to replace one that broke"
    r"\b(?:unless|whether) (?:it|they|this|these|that|one) (?:did ?n[o']?t|does ?n[o']?t|do ?n[o']?t|did not|does not) (?:work|fit)\b",
    r"\bif (?:it|they|this|these|that) (?:did ?n[o']?t|does ?n[o']?t|do ?n[o']?t|did not|does not) (?:work|fit)(?: out)?,? (?:i|it|we|you)(?:'ll| will| would| could| can|'d)\b",
    r"\b(?:afraid|worried|scared|fear|concerned) (?:that )?(?:it|they|this|these) (?:would|will|might|may|could) (?:\w+ ){0,3}?(?:br(?:eak|oken)|crack|rip|tear|fall apart|snap)\b",
    r"\b(?:replace|replacing|replacement for) (?:the |an? |my |our )?(?:\w+ ){0,3}?(?:that|which|one) (?:had |got |was |i )?br(?:oke|oken)\b",
    # the failure is about the previous / another product
    r"\b(?:my|our) (?:old|previous|last|other) (?:\w+ )?(?:one |unit )?(?:died|broke|quit|gave out)\b",
    r"\b(?:my|our) \w+ (?:died|broke|quit|gave out)\b[^.!?]{0,40}[.!?,]? ?(?:so i |i )?(?:bought|ordered|got|purchased) this\b",
    r"\bwhen (?:a|my|our) (?:\w+ ){0,3}?(?:laptop|computer|pc|phone|tv|printer|machine|vacuum) (?:recently |finally |suddenly )?(?:died|broke)\b(?: on me)?",
    r"\bunlike (?:the |my |other )?[^.!?]{0,30}\b(?:come|came|comes) undone\b",
)
# Beauty only: cream that "pilled" (texture), a product that "breaks my hair" (not a broken product).
DEFECT_SKIP_BEAUTY = _rx(
    r"\bpill(?:ed|ing)\b",
    r"\bbr(?:eak|eaks|oke|eaking) (?:off )?(?:the |my |your |de |her )(?:hair|ends)\b(?! (?:ties?|bands?|clips?|brush|dryer))",
    r"\b(?:my|the|her|your) hair (?:is |was |still |started |kept )*br(?:eaking|oke|eaks)\b",
    r"\bhair br(?:eakage|eaking)\b",
)
# "doesn't last": in Beauty this is how long a scent or colour lasts (other) unless it is
# a device or a tool; elsewhere only when a scent word comes just before it.
NOT_LAST = _rx(r"(?:does ?n[o']?t|did ?n[o']?t|not) last")
LAST_TOOL = _rx(r"\b(?:scissors?|tweezers?|clips?|bands?|elastic|brush|comb|mirror|bottle|pump|sprayer|wig|lashes|glue|zipper|bag)\b")
LAST_SCENT = _rx(r"\b(?:scent|smell|fragrance|perfume|cologne|aroma)")
# Body parts that a product cannot "fall off" as a defect (it is fit) or "break" as a defect.
_OFF_BODY = r"(?! (?:of )?(?:my|your|his|her|the) (?:ears?(?! loop)|face|feet|foot|shoulders?|heels?|nose)\b)"
DEFECT = _rx(
    r"\bstopped (?:working|charging|turning on|heating|spinning|pumping|blowing|holding)\b",
    r"\bquit (?:working|charging|on me)\b",
    r"\bnot working\b", r"\bno longer (?:works|working|turns on|charges|holds)\b",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|wo ?n[o']?t|would ?n[o']?t|does not|did not|will not|would not) (?:work|function|turn on|power on|charge|hold (?:a )?charge|pair(?! (?:well|nicely) with)|connect|heat up|spin|start)\b",
    r"\bnever (?:worked|turned on|charged|powered on)\b",
    r"\bnot (?:charg(?:e|ing)|hold(?:ing)? (?:a )?charge|turn(?:ing)? on|power(?:ing)? on)\b",
    # not "broke my heart", "broke my leg" (the product did not break)
    NEG + r"\bbr(?:oke|oken|eaks?|eaking)\b(?! (?:me|my|him|her)?\s*out)(?! (?:my|his|her|your|their) (?:\w+ )?(?:heart|ankle|foot|wrist|arm|leg|toe|toes|hip|neck|nose|tooth|teeth|finger|rib|bone|hair|nails?)\b)",
    r"\bexplod(?:ed|es|ing)\b",      # burst; a real blast is caught by SAFETY first
    r"\b(?:fell|falls|falling|came|coming|comes) apart\b",
    r"\bsnapped\b", NEG + r"\bcrack(?:ed|s|ing)?\b",
    NEG + r"\bleak(?:s|ed|ing|y)?\b",
    r"\bdefective\b", r"\bmalfunction", r"\bfaulty\b", r"\bdud\b",
    r"\b(?:was|is|went|arrived|came|already|completely|battery) dead\b",
    r"\bdead on arrival\b", r"\bDOA\b",
    r"\b(?:it|unit|battery|motor|charger|one|they|both|mine|toy|thing|device|light) died\b",
    r"\b(?:ripped|tore|torn|frayed|unravel(?:ed|ing)|pilled|pilling)\b",
    r"\b(?:holes?|tears?|rips?) (?:in|after|on)\b",
    r"\b(?:seams?|stitch(?:ing|es)?) (?:came|come|split|ripped|undone|unraveled|fell|apart|loose)\b",
    r"\bpeel(?:ed|ing|s)? off\b", r"\bpeeling\b", r"\bflak(?:ing|ed) off\b",
    r"\brust(?:ed|y|ing)?\b", r"\btarnish(?:ed|es|ing)?\b",
    r"\bfaded? after\b",
    r"\bbent\b", r"\bwarp(?:s|ed|ing)\b",
    r"\bmissing (?:pieces?|parts?|screws?|hardware)\b",
    r"\bpieces? (?:were|was|are|is) missing\b",
    # "not sturdy" alone is a vague quality word like "flimsy" -> other, so it is not listed here
    r"\b(?:does ?n[o']?t|did ?n[o']?t|not) (?:last|durable|hold up|stay (?:on|closed|together|lit|charged))\b",
    r"\bfalls? off\b" + _OFF_BODY, r"\bfell off\b" + _OFF_BODY, r"\bcame off\b", r"\bcomes off\b",
    r"\bjam(?:med|s)\b", r"\b(?:gets?|got|getting|keeps? getting) stuck\b",
    r"\boverheat(?:s|ed|ing)?\b",
    r"\bshort(?:ed)? out\b", r"\bglitch",
    r"\bbattery (?:life )?(?:is|was) (?:terrible|horrible|awful|bad|poor)\b",
    r"\bwon'?t (?:stay|zip|close|lock|latch)\b",
    r"\b(?:can'?t|cannot|won'?t|wo n't|does ?n[o']?t|did ?n[o']?t|not|never|unable to) (?:\w+ ){0,3}?(?:stay charged|hold (?:a |the )?(?:charge|seal|air|pressure|temperature))\b",
    r"\b(?:dead|drained) batter(?:y|ies)\b", r"\bbatter(?:y|ies) (?:only |just )?(?:lasted|died|dies|drains?|drained)\b",
    r"\bkeeps? (?:disconnecting|dropping|restarting|rebooting|freezing|crashing|turning off|shutting (?:off|down)|cutting out|falling off|coming off|coming apart|breaking)\b",
    r"\berror (?:messages?|codes?)\b", r"\bfreez(?:es|ing)\b", r"\bcrash(?:es|ing)\b",
    r"\bshuts? (?:off|down) (?:on its own|randomly|by itself|after)\b", r"\b(?:have|had) to (?:reset|restart|reboot)\b",
    r"\b(?:put|sewn|assembled|made|printed) (?:together )?(?:backwards|upside down|inside out|crooked)\b",
    r"\bshr(?:ank|unk|inks|inking)\b", r"\bshrink (?:in|after)\b",
    r"\b(?:bleeds?|bled) (?:dye|colou?r|onto|on to|all over)\b", r"\b(?:colou?rs?|dyes?) (?:bled|bleeds?|ran|runs?|rubbed off|came off|comes? off|faded|fades?)\b",
    r"\b(?:stitching|seams?|sewing) (?:is|was|were|are) (?:so |very |really )?(?:bad|poor|terrible|horrible|awful|crooked|loose|uneven|sloppy|coming)\b",
    r"\bloose threads\b", r"\bdoes ?n[o']?t (?:seal|close|latch|lock|stay closed|stay shut)\b",
    # parts missing from the product's own box ("missing both handles", "the cape was missing")
    r"(?<!package )(?<!order )(?<!item )(?<!box )(?<!shipment )(?<!delivery )\b(?:was|were|is|are|came|come) missing\b",
    r"\bmissing (?:both|the|its|one|two|three|some|several|all|a|an) (?:\w+ )?(?:handles?|pieces?|parts?|screws?|bolts?|caps?|lids?|straps?|chains?|cape|legs?|wheels?|buttons?|batter(?:y|ies)|cords?|cables?|charger|remote|instructions|hardware|glass|beads?|stones?|feet|arms?)\b",
    r"\b(?:lost|loses|losing) (?:its|their|the|a|all|some) (?:\w+ ){0,2}?(?:scraper|bristles|handle|wheels?|buttons?|straps?|pieces?|parts?|stones?|screws?|grip|seal|shape|elasticity|stretch)\b",
    r"\b(?:would|will|does|did|wo|do)(?:n'?t| not) (?:fully |even |properly |always |really )?(?:engage|retract|extend|recline|adjust|lock|latch|work|connect|pair(?! (?:well|nicely) with)|charge|turn on|power on)\b",
    r"\b(?:screen|display|picture|backlight|light|lights|power|sound|audio|speaker)s? (?:went|goes|going|has gone|have gone) (?:out|black|dead|blank)\b",
    r"\b(?:keeps?|kept) (?:turning|switching|cutting|shutting|going) (?:on and off|off and on|off|out)\b",
    r"\bshuts? (?:everything|itself|it|the whole thing|all) (?:off|down)\b",
    r"\b(?:did ?n[o']?t|does ?n[o']?t|wo ?n[o']?t|will not|did not|does not|not|never) light(?:s|ed)? up\b",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|wo ?n[o']?t|will not|does not|did not|not|never|can'?t|cannot) (?:keep|keeping) (?:good |accurate |correct |the )?time\b",
    r"\blos(?:es|t|ing) (?:about |around |over |almost |nearly )?(?:\w+ ){0,2}?(?:minutes?|seconds?|hours?) (?:a|per|each|every) (?:day|week|night)\b",
    r"\bstops? and starts?\b", r"\b(?:shedding|sheds (?:everywhere|a lot|like))\b",
    r"\b(?:threads?|threading|seams?|stitching|soles?|layers?|glue) (?:is |are |was |were |has |have |had )?(?:separat\w*|coming apart|come apart|unravel\w*|coming undone|come undone)\b",
    r"\b(?:inconsistent|wrong|inaccurate|incorrect) (?:readings?|temperatures?|measurements?|results?)\b",
    # --- added after the Dec 2026 audit of changed labels ---
    r"\bnever (?:was|were) able to (?:charge|turn on|power on)\b",
    r"\b(?:lid|button|latch) (?:does ?n[o']?t|did ?n[o']?t|won'?t|does not|will not) (?:pop|open|close|shut)(?: up)?\b",
    r"\b(?:has|have|had) (?:now |since )failed\b", r"\b(?:wheels?|motor|pump|switch|battery|zipper) fail(?:s|ed)\b",
    # comb teeth / bristles / stones that break, fall or come out
    r"\b(?:teeth|tooth|bristles?|tines?|prongs?|pins?|stones?|rhinestones?|gems?)\b[^.!?]{0,30}\b(?:br(?:eak|oke|eaking)|f(?:all|ell|alling)|c(?:ome|ame|oming)|popp?(?:ed|ing)?) (?:out|off)\b",
    r"\b(?:does|did|do)[.!]+ ?not[.!]+ ?work\b",            # "DOES. NOT. WORK."
    r"\bno (?:front|back|side|left|right) (?:piece|panel)\b", r"\b(?:two|2) (?:right|left|back|front) (?:sides?|pieces?|panels?)\b",
    r"\b(?:was|is|started) tearing (?:off|apart)\b", r"\ba (?:rip|tear|hole) formed\b",
    r"\bdead (?:sd|usb|hdmi|card|port|reader|pixel|unit)\b",
    r"\b(?:would ?n[o']?t|would not|wo ?n[o']?t|will not) (?:even )?seal\b",
    r"\bonly \d+ (?:or \d+ )?of the \w+ would (?:even )?(?:seal|work|inflate|light)\b",
    r"\b(?:swollen|swelled|bulging|puffed up) (?:\w+ ){0,2}?batter(?:y|ies)\b", r"\bbatter(?:y|ies) (?:\w+ ){0,3}?(?:swollen|swelled|swelling up|bulging|puffed up)\b",
)
# Defect words that in Beauty usually mean "product did nothing".
NOT_WORK = _rx(
    r"\bnot working\b",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|does not|did not|do not) work\b",
    r"\b(?:does|did|do)(?: ?n[o']?t| not) really work\b",     # "doesn't really work for me"
    r"\bnever worked\b", r"\bno longer works?\b",
    r"\b(?:does|did|do)[.!]+ ?not[.!]+ ?work\b",
)
ELECTRIC_DEVICE = _rx(
    r"\b(?:dryer|blow ?dryer|straightener|flat ?iron|curling (?:iron|wand)|curler|trimmer|clippers?|shaver|razor|epilator|"
    r"tooth ?brush|water ?flosser|massager|device|machine|appliance|battery|batteries|charger|charging|charge|plug|cord|"
    r"turn on|turns on|power|button|motor|usb|electric|diffuser|humidifier|vibrat\w*)\b"
)
FAKE = _rx(
    NEG + r"\b(?:fake|counterfeit|knock ?-?offs?|bootleg)\b(?! (?:flowers?|plants?|grass|food|nails?|(?:eye)?lashes|tree|leaves|candles?|fur|leather|snow|blood|money|reviews?|tan|succulents?|greenery|ivy|fruit|eggs?|brands?|looking|wicker|wood|plastic))(?<!looks fake)(?<!look fake)",
    r"\bnot (?:genuine|authentic|the real (?:thing|product|brand|one)|real (?:brand|product))\b",
    r"\b(?:imitation|replica)\b",
    r"\bnot (?:the |an? )?original\b", r"\boff[- ]brand\b", r"\bgeneric (?:version|copy|brand) (?:instead|not)\b",
    r"\b(?:not|isn'?t|wasn'?t) (?:the )?real\b(?! (?:hair|leather|wood|silver|gold|metal|cotton|silk|human|time|problem|issue|reason|deal))",
    r"\b(?:fake|counterfeit) (?:product|item|version|copy)\b",
    r"\bnot the actual (?:product|item|brand)\b",
)
FAKE_REVIEWS = _rx(r"\bfake reviews?\b", r"\breviews? (?:are|were|must be) fake\b")
# A warranty / return window / subscription that expired is not an expired product.
EXPIRED_NOT_PRODUCT = _rx(r"\b(?:warrant|return|refund|exchange|window|period|deadline|subscription|membership|plans?\b|insurance|coverage|"
                          r"protection|licen[sc]e|trial\b|guarantee|policy|coupon|cards?\b|armor)")
EXPIRED_BEAUTY = _rx(r"\b(?:was|had|has|is|came|arrived) separated\b", r"\bseparated (?:in|when)\b",
                     r"\b(?:started to |began to )?separat(?:e|ed|es|ing) into\b")
EXPIRED = _rx(
    r"(?<!policy has )(?<!window has )(?<!warranty has )(?<!window )(?<!policy )(?<!warranty )(?<!subscription )(?<!coupon )(?<!card )\bexpir(?:ed|es|ation|y)\b(?! (?:policy|window|warranty))", r"\bbest (?:by|before)\b",
    r"\bold (?:stock|product|batch|inventory)\b",
    r"\b(?:was|were|came|arrived|is|are) (?:all |completely |totally )?dried (?:out|up)\b",

    r"\brancid\b", r"\bmoldy\b",
)
NOT_AS_DESCRIBED = _rx(
    r"\bnot (?:as|like (?:the|in the)) (?:pictured|described|advertised|shown|pictures?|photos?|images?|listed)\b",
    r"\blooks? nothing like\b", r"\bnothing like (?:the |what (?:was|is) )?(?:pictured|picture|photo|image|described|advertised)",
    r"\b(?:different|differs) (?:from|than) (?:the )?(?:pictures?|photos?|images?|description|listing|advertised)\b",
    r"\bmisleading\b", r"\bfalse(?:ly)? advertis", r"\bmisrepresent",
    # not "I have these in a different color", "wanted a different color"
    r"(?<!in a )(?<!wanted a )(?<!want a )(?<!get a )(?<!got a )(?<!try a )(?<!tried a )(?<!ordered a )(?<!order a )(?<!buy a )(?<!bought a )(?<!for a )(?<!each a )(?<!choose a )(?<!chose a )\bdifferent colou?r\b",
    r"\bcolou?r (?:is|was) (?:off|different|wrong|not)\b", r"\bwrong colou?r\b",
    # "looks cheap", "cheap material", "flimsy plastic" are vague quality words -> other (agreed rule),
    # so only the "fake looking" forms stay here. See-through has its own line below.
    r"\bfake[- ]looking\b", r"\blooks? (?:very |really |so )?fake\b",
    r"\bnot (?:compatible|the same as)\b", r"\bincompatible\b",
    # ("doesn't work with my Mac" also counts here, see NOT_WORK_WITH_RX in classify)
    r"\bdoes ?n[o']?t (?:match|look like)\b",
    r"\b(?:way |much |a lot |so )?smaller than (?:\w+ ){0,4}?(?:expected|pictured|picture|photo|image|it looks|shown|advertised|described|listed)\b",
    r"\bnot what (?:was|is) (?:pictured|advertised|described|shown)\b",
    r"\bnothing like (?:\w+ ){0,3}?(?:pictured|picture|pictures|photos?|images?|described|description|advertised|ad|listing)\b",
    # not "I thought I would post these photos", not "thought the picture quality was good" (TV screen)
    r"\b(?:expect(?:ed|ing)|thought|assumed|deceived|fooled)\b(?! (?:to|I would|I'd|I should|I'll|I will|i could|a) (?:take|post|share|add|upload|include|attach|show))[^.!?]{0,40}\b(?:pic|pics|picture|pictures|photo|photos|image|images)\b(?! quality)",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|is ?n[o']?t|was ?n[o']?t|not|nothing|never)\b[^.!?]{0,25}\b(?:look|looks|looked|like|shown|show|shows|showed|pictured)\b[^.!?]{0,20}\b(?:pic|pics|picture|pictures|photo|photos|image|images)\b",
    r"\b(?:pic|pics|picture|pictures|photo|photos|image|images) (?:\w+ ){0,3}?(?:is|are|was|were|looks?|looked) (?:\w+ ){0,2}?(?:different|nothing like|misleading|brighter|darker|bigger|larger|nicer|deceiving)\b",
    r"(?<!looks can be )(?<!look can be )(?<!appearances can be )\bdecei(?:ved|ving|ves)\b|\bdecepti(?:ve|on)\b",   # not the saying "looks can be deceiving"
    r"\b(?:does ?n[o']?t|did ?n[o']?t|is ?n[o']?t|was ?n[o']?t|are ?n[o']?t|were ?n[o']?t|not|no|never)\b[^.!?]{0,40}\bas (?:stated|advertised|described|listed|shown|pictured|claimed|promised)\b",
    r"\b(?:it|listing|description|ad|box|label|packaging|product|title|seller|picture) (?:said|says|claimed|claims|promised|promises|states|stated) (?:it |they )?(?:does|do|would|will|can|could|is|was|were|are) (?!not)",
    # ("feels like plastic / cardboard" was here; it is comfort or quality -> other)
    r"\bnot the same colou?r\b", r"\bcolou?rs? (?:did ?n[o']?t|do ?n[o']?t|does ?n[o']?t|did not|do not|does not) match\b",
    r"\b(?:colou?r|shade|shading)s? (?:is|was|are|were) (?:much |way |too |pretty |very |a lot |a bit |so )?(?:darker|lighter|off|different|wrong)\b",
    r"\b(?:different|not the same|darker|lighter|smaller|cheaper|worse|uglier)\b[^.!?]{0,25}\bin person\b",
    r"\bsee[- ]?(?:through|thru|though)\b", r"\bpaper[- ]thin\b", r"\bthin as (?:paper|tissue)",
    # "the fabric is transparent", not "transparent envelope / plastic coating"
    r"\b(?:fabric|material|shirt|top|dress|pants|leggings|skirt|blouse|white|it'?s|is|are|was|were|almost|completely|totally|basically|nearly|and|also|too|so|very|extremely|pretty|quite|super|being|less|more) (?:\w+ )?transparent\b(?! (?:plastic|coating|envelope|film|tape|case|cover|bag|box|lid|refills?))",
    r"\bnot (?:100% |really |even )?(?:real|human) (?:hair|leather|wood|silver|gold|metal|cotton|silk)\b",
    r"\blisting (?:said|says|states|stated|claimed|shows|showed)\b",
    r"\bas (?:they|it|the (?:ad|listing|description)) (?:said|says|claimed|claims|advertised|stated)\b",
    # "only received 1 of 4", not "only got 2 uses", "would only get one star"
    # "the sleeves in the picture is NOT the sleeves on the product", "poor description", "is not listed"
    r"\bin the (?:picture|photo|image)s? (?:is|are|was|were) not\b", r"\b(?:picture|photo)s? (?:is|are) not (?:the|what)\b",
    r"\b(?:poor|bad|misleading|incomplete) (?:product )?description\b", r"\b(?:is|was|are) not (?:listed|mentioned|stated|disclosed) (?:anywhere )?(?:in|among|on|under) (?:the |their |its )?(?:\w+ )?(?:description|listing|compatib\w+|title|ad|specs?|details|page|tvs?|devices?|models?)\b",
    r"(?<!can )(?<!could )(?<!would )(?<!will )\b(?:only|just) (?:got|get|received|came with|comes with) (?:one|1|half|two|2)\b(?![- ]?(?:\d+[- ])?(?:or (?:two|three|2|3) )?(?:full |good |more |short )?(?:uses?|months?|weeks?|days?|years?|hours?|minutes?|seconds?|wears?|wash(?:es)?|times?|stars?|nights?|charges?|from|of (?:my|the|them) (?:to|screens?|monitors?))\b)",
)
FIT = _rx(
    r"\bruns? (?:very |really |extremely |super |way )?(?:small|large|big|narrow|short|long)\b",
    r"(?<!not )\b(?:too|to) (?:small|big|large|tight|short|narrow|wide)\b",
    # "to loose" is often a misspelling of "to lose" ("started to loose signal")
    r"(?<!not )\btoo loose\b", r"(?<!not )\bto loose\b(?! (?:power|signal|connection|connectivity|circulation|charge|sound|sync|time|data|air|its|it|the|a|my|their|all)\b)",
    # "too long" about time is not a size problem: "took too long to arrive", "waited too long to return",
    # "not too long ago", "left it on too long", "to long press". "way too long" alone stays (sleeves).
    r"(?<!took )(?<!takes )(?<!take )(?<!taking )(?<!taken )(?<!waited )(?<!wait )(?<!waiting )(?<!lasted )(?<!last )(?<!lasts )(?<!not )"
    r"(?<!shelf )(?<!say )(?<!says )(?<!wear )(?<!left it )(?<!kept it )(?<!had it )(?<!it on )(?<!them on )"
    r"(?<!took way )(?<!takes way )(?<!take way )(?<!taking way )(?<!waited way )(?<!wait way )"
    r"\b(?:too|to) long\b(?! (?:to (?:return|get|arrive|ship|charge|assemble|heat|warm|dry|send|respond|deliver|set|put|cook|boil|load|"
    r"connect|boot|start|come|receive|exchange|request|try|use|figure|install|work|make|process|absorb|sink)|ago|press|before|after|of a|time|a time)\b)",
    # not the game "I Spy Dig In", "dig into the settings"
    r"\bdigs? in(?:to)?\b(?! (?:cards?|game|the (?:coffee|settings|menus?|manual|dirt|sand|box|details|code)|(?:to )?(?:find|figure|see)|and (?:find|eat|enjoy)))",
    r"\b(?:can'?t|cannot|unable to|could ?n'?t|hard to) (?:click|press|push|reach|access|use) (?:the )?(?:\w+ )?buttons?\b",
    # ("very / so tight" is only in FIT_CLOTHING: elsewhere it is skin that "feels very tight", a stiff lid...)
    r"\btight (?:fit|fitting)\b", r"\bfits? tight\b",
    r"\bwrong size\b", r"\bsize chart\b",
    r"\bsizing\b(?! (?:is|was|seems|seemed) (?:good|fine|great|ok|okay|perfect|accurate|right|true|correct|spot on|as expected))",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|not|does not|did not|won'?t) fit\b",
    r"\bnot true to size\b", r"\bsize (?:up|down)\b", r"\b(?:order|ordered|go) (?:a |one |half a |1/2 )?size (?:or two )?(?:up|down|bigger|larger|smaller)\b",
    r"\b(?:true|half) size\b", r"\bsize (?:guide|is off|was off|is wrong|runs)\b", r"\bruns (?:smaller|larger|bigger)\b",

    r"\b(?:bigger|smaller|shorter|longer|tighter|looser|wider|narrower) than (?:expected|normal|usual|i expected|anticipated|the size chart)\b",
    r"\bfit (?:is|was) (?:off|terrible|awful|weird|bad)\b",
)
SHIPPING = _rx(
    r"\bnever (?:arrived|received|came(?! (?:out|off|on|back|up|down|close|clean|apart|loose|together|with|to (?:temp|life)|in handy))|got (?:it(?! (?:all|off|to|on|out|right|done|working|open|clean)\b)|the|my|this))\b",
    r"\b(?:did ?n[o']?t|did not|have not|haven'?t|never) (?:receive|arrive|get (?:it(?! (?:all|off|to|on|out|right|done|working|open|clean)\b)|my order|my package|the package|the order))\b",
    r"\bnot (?:received|delivered|arrived)\b",
    r"\b(?:arrived|came|delivered|delivery|shipping) (?:\w+ )?(?:late|weeks? late|days? late)\b",
    r"\blate (?:delivery|arrival|shipment)\b", r"\b(?:shipping|delivery) (?:took|was slow|was late)\b",
    r"\b(?:took|takes|taking) (?:way |far |much )?to+ long (?:to (?:ship|arrive|get here|be delivered|deliver|receive|come)|shipping)\b",
    # late delivery phrased with "too long" / "forever"
    r"\b(?:took|takes|taking) (?:way |far |over |more than |almost )?(?:too+ long|forever|\w+ (?:weeks?|months?)) to (?:get (?:here|to me|it(?! (?:on|off|to|in|out|up|working|right|open|together|set|clean|hot))|my (?:order|package))|receive|arrive|ship|be delivered)\b",
    r"\b(?:had to )?wait(?:ed)? (?:way |far )?too? long\b(?! to (?:return|send|exchange))(?= .{0,60}?(?:receive|arriv|deliver|ship|get it))",
    r"\b(?:too+ |to )+long to (?:get(?=[.!,]|$)|arrive|receive|ship)\b",
    r"\blost in (?:the )?(?:mail|transit)\b", r"\bpackage (?:was )?(?:lost|stolen|missing)\b(?! (?:the|a|an|both|its|one|two|some|all))",
    r"\bwrong (?:item|product|one|thing|model|order)\b",
    r"\b(?:sent|shipped|received|got) (?:me )?(?:the |a )?wrong\b",
    r"\bnot what I ordered\b",
    r"\b(?:package|order|box|shipment|delivery) (?:was |came )?missing (?:an? |one |two |some |several )?(?:\w+ )?(?:items?|products?|things?|parts of (?:my|the) order)\b",
    r"\bused (?:item|product)\b", r"\b(?:clearly|obviously|already|previously) (?:been )?used\b",
    r"\bsomeone(?: else)?'?s? (?:had )?used\b", r"\b(?:returned|open(?:ed)?[- ]box) item\b",
)
PRICE = _rx(
    r"\bover ?-?priced\b", r"\btoo (?:expensive|pricey|much money)\b",
    r"\bdollar (?:store|tree)\b",
    r"\bnot worth (?:the |that |this )?(?:price|cost|\$)",
    r"\brip ?-?off\b", r"\bprice (?:went up|gouging|increase|hike)\b",
    r"\bcheaper (?:at|in|on|elsewhere|in store)\b", r"\bcould have (?:bought|gotten) .{0,20}for less\b",
)

TYPE_PATTERNS = {
    "safety": SAFETY, "defect": DEFECT, "fake": FAKE, "expired": EXPIRED,
    "not_as_described": NOT_AS_DESCRIBED, "fit": FIT, "packaging": PACKAGING,
    "shipping": SHIPPING, "price": PRICE,
}

# --------------------------------------------------------------------------
# Step 2b: extra patterns found by reading reviews the lists above left as 'other'
# (Dec 2026). Each one was tested on the 93k bad reviews in the team sample and kept
# only if a second read of 40 fresh hits was right >= 85% of the time for defect and
# safety, >= 75% for the other types. None of them was tuned on the hand labels.
# (type, department or None for all, regex)
# --------------------------------------------------------------------------
EXTRA_PATTERNS = [
    ('safety', None,
     '\\b(?:smell\\w*|scent\\w*|fragranc\\w*|odou?rs?|fumes?|stinks?|stank|stench|perfum\\w*|cologne|chemicals?|off-?gass?ing|nause\\w*|dizz\\w*|sick)\\b[^\\n]{0,200}?(?:\\b(?:caus(?:es|ed|ing)|gives?|giving|got|get|getting|having|had|have|triggers?|triggered) (?:me |you )?(?:a |an |terrible |bad |severe |horrible |massive |instant |the worst |such a |major |huge ){0,3}(?:headaches?|migraines?)\\b|\\b(?:headaches?|migraines?) (?:after|from|every time|when(?:ever)? i)\\b)|(?:\\b(?:caus(?:es|ed|ing)|gives?|giving|got|get|getting|having|had|have|triggers?|triggered) (?:me |you )?(?:a |an |terrible |bad |severe |horrible |massive |instant |the worst |such a |major |huge ){0,3}(?:headaches?|migraines?)\\b|\\b(?:headaches?|migraines?) (?:after|from|every time|when(?:ever)? i)\\b)(?=[^\\n]{0,200}?\\b(?:smell\\w*|scent\\w*|fragranc\\w*|odou?rs?|fumes?|stinks?|stank|stench|perfum\\w*|cologne|chemicals?|off-?gass?ing|nause\\w*|dizz\\w*|sick)\\b)'),  # gives me a headache; Having terrible headaches after using it
    ('safety', None,
     '\\birritat(?:ed|es|ing) (?:my|the|her|his|our) (?:\\w+ )?(?:ears?|earlobes?|piercings?|neck|fingers?|ankles?|underarms?|armpits?|thighs?|nipples?|nose|chest)\\b|\\b(?:ears?|earlobes?|piercings?|fingers?|neck|wrists?|skin|lobes?) (?:\\w+ ){0,2}?(?:itch(?:y|ed|ing|es)?|swelled|swollen|swell(?:ed|ing|s)? up|infected|turned red|red and)\\b|\\b(?:made|makes|making) (?:my|her|his) (?:\\w+ )?(?:ears?|skin|neck|fingers?|wrists?|scalp|face|eyes?|feet|legs?|body|arms?) (?:itch|itchy|swell|burn|red|sore|bleed|break out)\\b|\\bwelts?\\b|\\b(?:red|itchy) bumps\\b|\\b(?:a|horrible|bad|nasty|chemical|friction) burn on\\b|\\b(?:nickel|metal|latex) allerg\\w+|\\bbroke (?:me |my (?:skin|neck|ears?|wrist|arms?|legs?|chest|back|body) )out\\b|\\bbroke out (?:in|into|with) (?:a |an )?(?:\\w+ )?(?:rash|hives|bumps|welts|spots|blisters|sores|pimples|acne)\\b'),  # severely irritated my ears; made my skin swell up
    ('safety', None,
     '(?<!ipad )(?<!phone )(?<!tablet )(?<!kindle )(?<!case )(?<!it )\\b(?:slipp?ed|tripped|skipped) and (?:fell|hit|hurt|broke|busted|landed|cracked|sprained|twisted)\\b|\\b(?:caus(?:e|es|ed|ing)|ma(?:de|kes?|king)) (?:me|him|her|you|my (?:son|daughter|baby|kid|child|mom|mother|husband|wife|toddler|grandson|granddaughter|dad|father)) (?:to )?(?:fall|slip|trip)\\b(?! (?:out|in love|asleep|apart|off))|\\bfell (?:hard|flat on (?:my|his|her)|down the stairs|from the stairs|on (?:my|his|her) (?:face|back|butt|head|knees?))\\b|\\bslipp?ed on (?:the |a |an |some )?(?:stairs|steps|floor|ice|tile|wet|rocks?|water|deck|pavement|sidewalk|hardwood|wood|kitchen|snow)\\b|(?<!it )(?<!phone )(?<!ipad )\\b(?:nearly|almost) (?:fell|slipped|broke my (?:neck|ankle|leg|arm|wrist))\\b(?! (?:off|out|apart|over)\\b)|\\bfall risk\\b|(?<!almost )(?<!nearly )\\b(?:sprained|twisted|rolled) (?:my|his|her) (?:ankle|foot|wrist|knee)\\b(?![^.!?]{0,40}\\b(?:trying|attempt\\w*) to (?:put|get|pull|take))|\\b(?:took|take|rushed|went|trip) (?:\\w+ ){0,3}?to the (?:ER|emergency room|hospital)\\b|\\burgent care\\b'),  # I slipped and fell while wearing it; caused my daughter to trip
    ('safety', None,
     '\\b(?:sliced|slices|scraped|scrapes|gouged?|gouges|punctured?|tore up|tears up|rubbed raw|cut up|cuts up|cut open|cuts open|ripped up|shredded) (?:the )?(?:backs? of |tops? of |sides? of |bottoms? of )?(?:my|his|her|your|their|our) (?:\\w+ )?(?:feet|foot|heels?|ankles?|toes?|skin|ears?|earlobes?|neck|wrists?|legs?|fingers?|hands?|arms?|thighs?|shoulders?|underarms?|armpits?|nose|head|scalp)\\b|\\bdrew blood\\b|\\b(?:feet|foot|heels?|ankles?|toes?|earlobes?|skin|fingers?|hands?|nose|scalp|gums|lips?) (?:were |was |are |is |started |began |start |ended up |kept )?bleeding\\b|\\b(?:her|his|my|their) ears? (?:were |was |are |is |started |began )?bleeding\\b|\\b(?:made|making|makes|caused|left) (?:me|my \\w+|him|her) bleed(?:ing)?\\b|\\b(?:open|bleeding) (?:sores?|wounds?)\\b|\\b(?:wore|rubb(?:ed|ing|s)|peeled|took|ripped) (?:the |my |her |his )?skin (?:off|raw)\\b'),  # cut up the back of my feet; made my nose bleed
    ('safety', None,
     '(?<!sinus )(?<!yeast )(?<!fear of having an )(?<!she had an )\\binfect(?:ion|ions|ed)\\b'),  # my daughter's ears got infected; caused a major infection
    ('safety', None,
     '\\blead poisoning\\b'),  # (Dec 2026 audit: Prop-65 / "known to cause cancer" label wording removed, no harm = other)
    ('safety', 'Beauty_and_Personal_Care',
     '(?<!\\bi )\\b(?:itch(?:y|ing|es|ed|iness)?)\\b'),  # made my scalp extremely itchy; Made me itch
    ('safety', 'Beauty_and_Personal_Care',
     '\\b(?:stings?|stung|stinging)\\b(?! like the salon)|\\b(?:eyes?|skin|face|scalp|lips?|eyelids?) (?:are |is |was |were |started |began |got |became |felt |feels? )?(?:burning|on fire|swollen|swelled|swelling|puffy)\\b|\\bswollen\\b|\\bswell(?:ed|ing)? up\\b'),  # my eyes are burning; stings my face
    ('safety', 'Beauty_and_Personal_Care',
     '\\b(?:sores|blisters?|blistered|blistering|welts?|scabs|(?:eye|skin|nail|ear|scalp|yeast|staph|fungal|bacterial) infections?|infected|fungus|inflamed|inflammation|styes?|hives|lesions?(?! in rats)|chemical burn)\\b(?! thumb)'),  # my new tat blistered; get an eye infection after using it
    ('safety', 'Beauty_and_Personal_Care',
     '\\b(?:gave|gives|giving|caused|causes|causing|triggered|triggers|developed|left) (?:me |my \\w+ |you )?(?:\\w+ ){0,3}?(?:acne|pimples?|zits|bumps|cysts?|cystic|sores?|blisters?|welts|fungus|infections?|scabs?|redness|swelling)\\b'),  # gave me acne; Caused sores on my scalp
    ('safety', 'Beauty_and_Personal_Care',
     '\\b(?:made|makes|left|leaves|turned|turns|caused|causes|causing) my (?:skin|face|eyes?|eyelids?|eye lids|scalp|cheeks|neck|lips|forehead|hands|legs|arms|underarms|armpits) (?:\\w+ ){0,3}?red\\b|\\bpeeled my (?:skin|face|lips)\\b|\\b(?:gave|gives|left|leaving|leaves|caused|causes|got) (?:me )?(?:\\w+ ){0,3}?razor (?:bumps|burn)\\b|\\b(?:my|her|his) (?:skin|face|eyelids?|eye lids|scalp|neck|cheeks|forehead|underarms|armpits) (?:was|were|is|are|became|got|turned|went) (?:very |so |bright |all |really |extremely |beet )?red\\b'),  # Made my skin red and itchy; Gave me very bad razor bumps
    ('defect', None,
     '(?<!\\bi )\\b(?:worked|lasted|functioned) (?:great |fine |well |perfectly |ok |okay |good |like a charm )?(?:for )?(?:only |just |exactly |about |less than |maybe |all of |a total of |barely |not even )*(?:\\d+|a|an|one|two|three|four|five|six|a few|a couple(?: of)?|couple|several) (?:uses?|times?|days?|weeks?|months?|washes|minutes|hours|years?)\\b(?! (?:to|trying|getting|installing|setting)\\b)'),  # Lasted 3 months; Worked great for about a week
    ('defect', None,
     "\\b(?<!will )(?<!going to )(?<!gonna )(?<!might )(?<!may )(?<!could )(?<!about to )(?<!ready to )(?<!'ll )(?:fall|fallen|falling|come) apart\\b|\\b(?<!smell )(?<!odor )(?:fallen|falling|coming|popped|pops|popping|snapp?ing|breaking) off\\b(?! (?:in clumps|them\\b))"),  # These pieces fall apart upon one dressing; the pom-poms had fallen off
    ('defect', None,
     '\\b(?:only )?work(?:ed|s) (?:great |fine |well |good |ok |okay |perfectly )?(?:for |about |only |like |maybe |a total of )*(?:\\d+|a|an|one|two|three|four|five|six|a few|a couple(?: of)?|couple(?: of)?|few|several) (?:seconds?|minutes?|mins?|hours?|days?|weeks?|months?)\\b(?! to)|\\b(?:only )?worked (?:once|twice|one time|\\d+ times|a few times|a couple(?: of)? times|two times|three times)\\b|\\bonly works? (?:once|twice|sometimes|half the time|when it wants)\\b'),  # Worked for 2 days then it won't get off the ground; only worked for a week
    ('defect', None,
     '\\b(?:started|starting|began|beginning|begun) (?:to )?(?:chip|peel|unravel|fray|rip|tear|leak|rust|fall(?:ing)? apart|com(?:e|ing) apart|fall(?:ing)? off|com(?:e|ing) off|split|crack|bend|sag|crumbl|flak|shed|pill|disintegrat|deteriorat|separat|com(?:e|ing) (?:undone|loose|unglued|out)|wobbl|fail|malfunction|smok|spark|flatten|warp|discolor|fad)\\w*'),  # threads started to unravel; paint started chipping
    ('defect', None,
     '(?<!\\bi )(?<!\\bwe )\\b(?:only |just )?worked (?:great |fine |well |good |ok(?:ay)? |perfectly |properly |as expected )?(?:for )?(?:only |just |about |around |maybe |less than |not even |all of |exactly |roughly |approximately )*(?:for )?(?:a|an|one|two|three|four|five|six|seven|eight|nine|ten|\\d+|couple|few|several)(?: of)? ?(?:seconds?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|uses?|times?)\\b(?! (?:ago|now|later|straight|to|trying|getting|installing|setting)\\b)'),  # Worked for about a week; Only worked three weeks
    ('defect', None,
     '(?<!\\bI )(?<!\\bwe )(?<!\\byou )\\b(?:start(?:ed|s|ing)?|began|begun|beginning) (?:to )?(?:rip|tear|fray|split|peel|crack|come apart|fall apart|unravel|leak|rust|separate|come off|fall off|come undone|come loose|shed|pill)(?:ping|ing)?\\b(?! (?:hairs?|my hair|out my|people))|\\b(?:is|are|was|were|already|keeps?|kept) ripping\\b(?! (?:hairs?|my hair|out|people|me|us|you|it|them|off))|\\b(?:frays|unraveling|unravell?s)\\b|\\b(?:is|are|was|were|already|started|began) fraying\\b|\\bsplit (?:open|apart|in half|in two|at the seams?|along)\\b'),  # started to rip; seams ripping
    ('defect', None,
     '(?<!scent )(?<!smell )(?<!fragrance )(?<!would have )(?<!truly )(?<!one )(?<!that )\\b(?:only |just |barely )?lasted (?:me )?(?:only |just |about |around |for |maybe |less than |not even |all of |a total of |under |exactly |approximately |roughly )*(?:(?:a|an|one|two|three|four|five|six|seven|eight|nine|ten|\\d+|couple|few|several)(?: of| or \\w+)?(?: full)? ?(?:seconds?|minutes?|mins?|hours?|hrs?|days?|weeks?|wks?|months?|mos?|uses?|wash(?:es)?|charges?|wears?)|(?:a|one|1|two|2)(?: full)? (?:years?|yrs?))\\b(?! longer)'),  # Only lasted 4 months; Lasted 2 weeks
    ('defect', None,
     '\\b(?:got |came |come |comes |became |becoming |keeps? |kept |has |have |had |is |was |were |are |already )(?:detached|unglued)\\b|\\bunglued\\b|\\bdetached from\\b|\\b(?:came|comes|coming|come) (?:loose|undone|unglued|unstitched)\\b|\\b(?:popped|popping) (?:off|open|apart)\\b|\\bpops (?:off|open|apart)\\b'),  # Detached from handle; sole came loose
    ('defect', None,
     '\\b(?:stop|stops|stoped) (?:working|functioning|responding|playing|charging|connecting|recording|printing|operating)\\b|\\b(?:quits?|ceased) (?:working|functioning|playing|responding|running)\\b|\\bstopped (?:functioning|responding|playing|connecting|recording|reading|operating|running|powering|lighting|receiving|tracking|syncing|pairing|recognizing|transmitting|printing|cooling|rotating|moving|vibrating|flying)\\b'),  # Stop working after 3 months; it just stops working
    ('defect', None,
     '\\b(?:fell|falls?|came|comes?|popped|pops|broke|snapped) (?:right|completely|straight|clean|totally) off\\b(?! (?:of )?(?:my|your|his|her|their|the) (?:feet|foot|shoulders?|face|head|heels?|hands?|wrists?|fingers?|ears?|hair|skin|nails?|body|legs?|waist|hips?))|\\b(?:falling|coming|popping) (?:right |completely )?off\\b(?! (?:of )?(?:as|my|your|his|her|their|the) (?:feet|foot|shoulders?|face|head|heels?|hands?|wrists?|fingers?|ears?|hair|skin|nails?|body|legs?|waist|hips?)?\\b)'),  # pearls are falling off; knob came right off
    ('defect', None,
     '\\b(?<!to )(?<!can )(?<!will )(?:pop(?:ped|s|ping) (?:off|out|open|apart|the first|after|as soon|immediately|within|before|when|on the|right away|instantly)|pop (?:off|open|apart))\\b|\\b(?:it|they|them|seam|seams|pool|ball|balloons?|one|all|most|half) (?:of them )?(?:just |already |all )?popped\\b'),  # Pool Popped on first use; button popped off before I put on
    ('defect', None,
     '\\b(?:stitch(?:ing|es)?|threads?|seams?|hems?|soles?|glue|straps?|heels?|buttons?|snaps?|zippers?|clasps?|lining|elastic|stones?|rhinestones?|gems?|diamonds?|crystals?|beads?|pearls?|sequins?|glitter|feathers?|fur|stuffing|buckles?|handles?|bows?|charms?|pendants?|chains?|backs?|posts?|pins?|stems?|crowns?|hands?|lens(?:es)?|insoles?|laces?|tongue|coating|plating|paint|print|logo|decal|letters|lettering) (?:\\w+ ){0,3}?(?:came out|coming out|come out|comes out|fell out|falling out|falls out|fall out|coming off|falling off|come off|came loose|coming loose|come loose|came undone|come undone|coming undone|came unglued|coming unglued|came unstitched|coming unstitched|came detached|detached)\\b'),  # stone fell out; stitching started coming undone
    ('defect', None,
     "\\bsewn? (?:in |on |up |together )?(?:\\w+ )?(?:backwards?|crooked|wrong|incorrectly|unevenly|haphazardly|shut|improperly|lopsided|off[- ]?center)\\b|\\b(?:not|n't) (?:sewn|stitched|glued) (?:\\w+ )?(?:correctly|properly|right|straight|well|together|on)\\b|\\boff[- ]cent(?:er|re)(?:ed)?\\b|\\bnot centered\\b|\\bmisprint(?:ed|s)\\b|\\bunfinished (?:edges?|seams?|hems?|stitching|sleeves?|bottom|rim)\\b|\\b(?:edges?|seams?|hems?|neckline|sleeves?|stitching) (?:\\w+ ){0,3}?(?:unfinished|not finished)\\b|\\bun(?:stitched|hemmed|sewn)\\b|\\bnot (?:stitched|hemmed|sewn)\\b|\\bmis-?aligned\\b|\\bnot aligned\\b"),  # snaps were sewn in backwards; logo not centered
    ('defect', None,
     '\\bfailed (?:after|within|in|on|me|completely)\\b|\\b(?:has|have|already|just|completely|it|they|unit|motor|pump|one|element|switch|thermostat|seal|compressor) failed\\b(?! (?:to (?!work|function|charge|turn|heat|start|power)|big|miserably at))|\\b(?:is|are|was|were|started|began|already) failing\\b'),  # failed after three months; has failed completely
    ('defect', None,
     '\\b(?:failed|fails|failing|failure) (?:after|within|in (?:less|under|about|just|only|a|\\d)|on me|completely|right|just|\\d+ (?:days?|weeks?|months?|years?)|to (?:power|turn on|work|function|charge|boot|start|mount|operate|hold a charge))\\b|\\b(?:started|began|starting|beginning) (?:to fail|failing|to act up|acting up|to malfunction|shorting|to short)\\b|\\b(?:unit|cable|cables|drive|drives|ports?|hub|card|device|motor|battery|adapter|charger|speaker|side|connection|screen|display|pump|switch|button|remote|supply|mechanism|bulb|lamp|sensor) (?:has |have |had |just |also |finally |completely |totally |already )?(?:failed|fails)\\b(?! to (?:mention|deliver|impress|meet|live|provide|include|read the|notice|see|realize|understand))'),  # Failed after 2 weeks; Drive failed
    ('defect', None,
     "\\b(?:(?<!super )(?<!its )(?<!it's )deflat(?:es|ed|ing)(?! state)(?!/)|los(?:e|es|t|ing) (?:all )?(?:the |its |their )?air|(?:wo ?n[o']?t|would ?n[o']?t|does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|will not|would not|does not|did not|do not|could ?n[o']?t|could not|ca ?n[o']?t|cannot|never) (?:even )?(?:stay inflated|inflate(?! to)|hold (?:any )?air))\\b|\\b(?<!paper )(?<!plastic )(?<!damaged )(?:has|had|have|having|with|got|develop(?:ed|ing|s)?|found|noticed|there's|there (?:is|was)|ruptured|formed|appeared) (?:already )?(?:a |an |two |three |several |multiple |many |some )?(?:huge |big |large |small |tiny |little |pin(?:-| )?(?:sized )?)?holes?\\b(?! in| on| after| punch| saw| for| to| design| pattern)"),  # already has a hole; deflated almost immediately
    ('defect', None,
     "\\b(?:then|and|just|suddenly|already|it's|simply|completely|finally) (?:it |they )?(?:just |completely )?(?:died|quit(?! (?:letting|wearing|using|buying|making|selling|trying|smoking))|conked out|crapped out|gave out|went kaput)\\b|\\b(?:has|have) (?:just |already |completely )?died\\b|\\bdied (?:after|within|in (?:less|under|\\d|a|two|three)|on me)\\b"),  # then died; Died after 6 months
    ('defect', None,
     '(?<!eyes )(?<!eye )\\b(?:start(?:s|ed|ing)?|began|begun|beginning|already|is|are|was|were|keeps?|kept) (?:to )?(?:rip(?:ping)?|tear(?:ing)?)\\b(?! (?:it|your|my|the|hairs?|open|out|them|a|an|up|off|this|that|his|her|their|all|people|us|me|you|apart the|down)\\b)|\\b(?:has|had|have|with|got) (?:a |an )?(?:huge |big |small |large )?rip\\b|\\b(?:tears?|tore|rips?|ripping|tearing) (?:very |so |really |too |quite |super |extremely )?(?:easy|easily)\\b|\\brip(?:s|ping) (?:at|along|on|in|around|near|by) (?:the|a|multiple|several|both)\\b|\\b(?:they|it|seams?|fabric|material|straps?|stitching) rips?\\b(?! (?:it|your|my|the|hairs?|open|out|them|a|an|up|off|this|that|his|her|their|all|people|us|me|you|every)\\b)'),  # started ripping within a month; rips easily
    ('defect', None,
     '\\b(?<!if it )stop(?:s|ped)? (?:working|firing|flying|moving|spinning|lighting|playing|talking|responding|shooting|rolling|singing|functioning|blowing|charging|lighting up)\\b'),  # stop working after one month; the music completely stopped playing
    ('defect', None,
     '\\b(?:died|dies|die) (?:on me |completely |out )?(?:after|within|in (?:less|under|about|just|only|a|\\d)|less than|just|right|a (?:few|couple|week|month|day|year)|\\d+ (?:days?|weeks?|months?|hours?|minutes?))\\b|\\b(?:just|suddenly|completely|then|already|finally) died\\b|\\b(?:ports?|cables?|cords?|drives?|hub|speakers?|subwoofer|headphones?|earbuds?|ear ?buds?|mouse|keyboard|screen|remote|camera|fan|card|cards|adapter|tv|laptop|tablet|phone|player|radio|mic|microphone|side|pair|set|sd|pump|bulbs?|lights?|switch|sensor|controller|watch) (?:has |have |had |just |also |finally |suddenly |completely )?(?:died|dies)\\b'),  # Died after 6 months; Then died
    ('defect', None,
     '\\bwork(?:ed|s) (?:great |fine |well |good |ok(?:ay)? |perfectly )?(?:once|one time|twice|until|(?:for )?(?:a|an) (?:very |really )?(?:short|little|brief) (?:time|while|period)|for (?:a|about a) (?:while|bit|minute|second|day|week|month|year)|at first (?:but|then|and then))\\b'),  # Worked once; Worked great until
    ('defect', None,
     '(?<!smell )(?<!odor )(?<!flavor )(?<!scent )\\b(?:already|started|starting|start|began|beginning|is|are|was|were|been|keeps?|kept) (?:already |now |all |slowly |just |literally )?(?:falling|coming) off\\b(?! (?:of )?(?:my|your|his|her|their|our|the shoulders?|easily|as)\\b)|\\b(?:has|have|had) (?:already |all |now )?(?:fallen|come) off\\b'),  # soles are falling off; coating started coming off
    ('defect', None,
     '(?<!damaged )\\b(?:developed|got|getting|gets|has|had|have|found|noticed|there (?:is|was|were|are)|already|with|came with|causing|caused|made|makes|make) (?:a |an |\\d+ |two |three |several |multiple |many |some )?(?:huge |big |small |tiny |little |large )?holes?\\b(?! (?:for|to|punched|so|that are|are (?:too|so)|were (?:too|so)|drilled|cut))|\\bholes? (?:showed up|right |already |started |appeared|formed|developed|being|everywhere|galore|all over|at the (?:seam|toe|heel|crotch|knee))'),  # has two holes; developed holes
    ('defect', None,
     '\\bleakage\\b|\\bunravel(?:s|led)\\b|\\bdisintegrat(?:es|ed|ing)\\b|\\bcrumbl(?:e|es|ed|ing)\\b(?! up)|\\bsplit(?:s|ting)? (?:open|apart|down the|at the|right down|along)\\b|\\bstripped (?:out|screws?|threads?)\\b|\\b(?:soles?|heels?|it|these|battery|motor|fabric|material|elastic|straps?|bristles|pads?|both) wore out\\b|\\bwore out (?:in|after|within|quickly|fast|very quickly|so fast|so quickly|too fast)\\b'),  # sole completely disintegrated; split along the seam
    ('defect', None,
     '(?<!birth )(?<!got a )(?<!gotten a )(?<!received a )(?<!maybe )(?<!free from )(?<!versus a )(?<!verses a )(?<!free of )(?<!from )(?<!any )(?<!lists the )\\bdefects?\\b|\\bdefecto\\b'),  # manufacturing defect; arrived with defects
    ('defect', None,
     "\\b(?:keeps?|kept|constantly|continually|continuously|always|frequently|randomly|repeatedly|regularly|often|intermittently) (?:\\w+ )?(?:cut(?:s|ting)? (?:out|off|in and out)|drop(?:s|ped|ping)? (?:the |its |my |bluetooth |bt |wifi |wi-fi |internet |signal |connection |out|off)|disconnect(?:s|ed|ing)?|los(?:es|ing|t|e) (?:the |its |my )?(?:bluetooth |bt |wifi |wi-fi |internet )?(?:signal|connection|sync|pairing|power))\\b|\\b(?:cut(?:s|ting)?|go(?:es|ing)?|fad(?:es|ing)|drop(?:s|ped|ping)?) in (?:and|&|n) out\\b|\\b(?:cuts|cutting) (?:out|off) (?:all the time|constantly|every|frequently|randomly|often|regularly|a lot|after|when|while|if|even|intermittently)\\b|\\b(?:drops?|dropping|dropped|loses|losing|lose|lost) (?:the |its |it's |my |their )?(?:bluetooth |bt |wifi |wi-fi |internet |network |usb |signal |wireless )?(?:connection|connectivity|signal|pairing)\\b|\\bdisconnects (?:every|all the time|constantly|after|randomly|frequently|itself|on its own|from|when|within|intermittently|often|a lot)\\b|\\b(?:connection|signal|bluetooth|wifi|wi-fi|sound|audio|picture) (?:keeps? |kept |constantly |always )?(?:drops|dropping|dropped|cuts out|cutting out|cut out|comes and goes|goes in and out)\\b"),  # loses connection; audio cut in and out
    ('defect', None,
     '\\b(?:split|splitting|splits) (?:open|apart|at the|in (?:half|two)|along|on the|right)\\b|\\bdelaminat\\w+|(?<!will )(?<!would )(?<!than )(?<!styrofoam )\\bdisintegrat(?:ed|es|ing)\\b|\\b(?:fell|falling|came|coming|comes|falls) to pieces\\b|\\bcollapsed\\b|\\bburst (?:apart|open)\\b|\\b(?:sole|soles|seam|seams|shoe|shoes|tire|speaker|speakers|side|sides|toe|heel|crotch|fuse|motor|end|bottom) (?:\\w+ ){0,2}?blew out\\b|\\bunglued\\b|\\bdry[- ]rot\\w*'),  # split along seam on the first wear; soles have delaminated
    ('defect', None,
     "\\b(?:got|gets|getting|became|become|is|are|was|were|has|have|all|so|already|completely|they|it|elastic|neck|neckline|waist|waistband|band|and) (?:all |so |completely |really |very |already |too |now )?stretched out\\b|\\bstretches out\\b|\\bstretch(?:ed)? out (?:so much|quickly|fast|after|within|too (?:much|fast|quick|easily)|easily|and (?:don'?t|won'?t|will not|do not|are|is|now|fall|sag)|of shape|by the end)\\b|\\blo(?:st|ses?|sing|osing|ose) (?:\\w+ ){0,2}?(?:shape|elastic|elasticity|stretchiness)\\b"),  # elastic stretched out after first wear; loses elasticity after two days
    ('defect', None,
     '\\b(?:colou?rs?|gold|silver|plating|plated|coating|finish|paint|print|layer|dye|suede|lettering|logo|design|decal|ink|black|rose gold|chrome|enamel) (?:(?!not\\b)\\w+ ){0,3}?(?:rubb(?:ed|ing|s) off|wor(?:e|n) off|wear(?:s|ing) off|wearing away|wor[en] away|chipp(?:ed|ing)|chips|coming off|washed (?:off|away)|washes (?:off|away)|fading|scratch(?:ed|es|ing) off|scrap(?:ed|es|ing) off)\\b'),  # plating wore off; print began rubbing off
    ('defect', None,
     '\\b(?:screws?|bolts?|threads?|holes?|heads?|gears?) (?:\\w+ ){0,3}?stripped\\b|\\bstripped (?:out|screws?|threads?|gears?)\\b|\\b(?:dulled|went dull|worn out after|wore out (?:after|in|within|quickly|fast)|dry rott?(?:ed|ing)?|disintegrat(?:es|ed|ing)|unglued|delaminat\\w+)\\b'),  # 4 screws out of every hub was stripped; the sole came unglued
    ('defect', None,
     '\\b(?:no (?:prend(?:e|i[oó])|enciende|carga)|se (?:rompi[oó]|romp(?:e|en)|da[ñn][oó]|despeg[oó]|descompuso)|defectuos[oa]s?|dej[oó] de funcionar)\\b'),  # No funcion?; se rompi? al mes de uso
    ('defect', None,
     '\\bonly lasted (?:only |about |maybe |less than |just |for |barely |not even |all of |a total of )*(?:\\d+|a|an|one|two|three|four|five|six|a few|a couple(?: of)?|couple(?: of)?|several) (?:days?|weeks?|months?|uses?|washes|wash|wears?|wearings?)\\b|\\blasted (?:only|less than|barely|not even|all of) (?:about |a total of )?(?:\\d+|a|an|one|two|three|four|five|six|a few|a couple(?: of)?|couple(?: of)?|several) (?:days?|weeks?|months?|uses?|washes|wash|wears?|wearings?)\\b|\\blasted (?:about |maybe |just |for )*(?:\\d+|a|an|one|two|three|four|five|six|a few|a couple(?: of)?|couple(?: of)?|several) (?:days?|weeks?|months?|uses?|washes|wash|wears?|wearings?) (?:before|then|and then|until|and (?:died|quit|stopped|broke))\\b'),  # Only lasted 4 months; lasted not even a week
    ('defect', None,
     '\\b(?:sheds|shedded|shedd?s)\\b|(?<!storage )(?<!garden )(?<!tool )(?<!the )(?<!a )(?<!my )(?<!protected )(?<!/)(?<!garage or )\\bshed\\b(?! (?:light|some light|unevenly|a tear|tears|pounds|weight|skin|door|roof))|\\b(?:the|this|wig|weft|bundle) hair (?:\\w+ ){0,2}?(?:fell|falls|falling|comes|came|coming) out\\b|\\bhair (?:falls|fell|is falling|was falling|comes|came|coming) out (?:like crazy|rapidly|a lot|so much|everywhere|of the (?:wig|weft|cap|lace|track))\\b'),  # sheds way too much; The hair falls out like crazy
    ('defect', None,
     '\\b(?:dej[oó] de (?:funcionar|cargar|trabajar|encender|prender)|(?:no|ya no|nunca) (?:funcion[aoó]|enciende|prende|prendi[oó]|encendi[oó]|carga|carg[oó])\\b(?! (?:con|en|para|como)\\b)|se (?:rompi[oó]|da[ñn][oó]|descompuso|quebr[oó]|despeg[oó]|parti[oó])|defectuos[oa]s?)'),  # No funciona; dej? de funcionar
    ('defect', None,
     '\\bripping\\b(?! (?:off|the|it|them|out|up|cuticle|my|me|you|people|hair))|\\brips (?:easily|easy|very|so)\\b|\\bunravel(?:s|led|ling)\\b|\\bfraying\\b|\\bfrays\\b|\\bthreadbare (?:spot|after|in|on)\\b'),  # already ripping at the seam; fraying after a few uses
    ('defect', None,
     '\\b(?:crumbled(?! up)|crumbling|disintegrat(?:es|ed|ing)|deteriorat(?:ed|ing)(?! quality)|fell to pieces|falling to pieces|unglued|delaminat\\w+)\\b'),  # crumbled in my hands; sole disintegrated
    ('defect', None,
     '\\b(?:popp(?:ed|ing)|pops) (?:right |completely |entirely |straight )?(?:off|apart|loose)\\b|\\b(?:buttons?|snaps?|rivets?|seams?|zippers?|straps?|wires?|underwires?|lens(?:es)?|stones?|clasps?|handles?|clips?|stitch(?:ing|es)?|eyelets?|grommets?|springs?|pins?|screws?|pieces?|hinges?) (?:\\w+ ){0,3}?(?:popp(?:ed|ing)|pops) (?:right |completely )?(?:out|open)\\b'),  # button popped off; underwire has popped out
    ('defect', None,
     '\\bloose (?:connection|wire|wires|wiring|solder)\\b|\\b(?:comes?|came|coming|become|became|becomes|worked (?:itself )?) loose\\b'),  # came loose; Loose connection
    ('defect', None,
     "\\b(?:wo ?n[o']?t|would ?n[o']?t|does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|will not|would not|does not|did not|do not|could ?n[o']?t|could not|ca ?n[o']?t|cannot|never) (?:even )?stay(?:s|ed)? (?:together|closed|shut|locked|attached|connected|inflated|lit|assembled|snapped|charged|open)\\b"),  # would not stay locked; don't stay together
    ('defect', None,
     '\\b(?:then|just|and|already|completely|suddenly|totally) (?:it )?died\\b|\\bdies (?:immediately|quickly|after|within|in|fast|so fast|right away)\\b|\\bbatter(?:y|ies) (?:\\w+ )?(?:die|dead)\\b'),  # worked for a day and then died; just died
    ('defect', None,
     '(?<!going to )(?<!ended up )\\b(?:splitting(?! (?:the|video|audio|output|signal|hdmi|a|an|it|up|headaches?|my))|splintering|splinter(?:s|ed)|split (?:in (?:half|two)|open|apart|at|along))\\b'),  # wood was already dried out and splintering; sole split in half
    ('defect', None,
     '\\b(?:worked|works) (?:only |just |exactly )?(?:once|one time|twice|1 time)\\b|\\bonly worked (?:once|one|for|\\d|a |the first)|\\bonly works (?:once|for (?:a|\\d|one|two|about))\\b'),  # Worked once then nothing; Only worked twice
    ('defect', None,
     '\\b(?:wires?|springs?|rods?|nails?|screws?|staples?|stuffing|filling|beads|feathers|threads?) (?:\\w+ ){0,2}?(?:sticking|poking|coming|popping|popped|poked|came|falling|fell|leaking) (?:out|through|loose)\\b'),  # wires are coming out of Futon; Feathers poking through
    ('defect', None,
     '\\b(?:popped|popping) (?:off|apart|out of place|loose)\\b'),  # they popped off frequently; the clasp POPPED OFF
    ('defect', None,
     "\\b(?:does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|wo ?n[o']?t|would ?n[o']?t|will not|does not|did not|do not|never|would not) (?:stay|stayed|stays) (?:connected|attached|together|inflated|upright|assembled|locked|shut|closed|open)\\b"),  # they don't stay connected; would not stay inflated
    ('defect', None,
     '\\b(?:came|coming|became|got) (?:undone|unglued|unstitched|unsewn|unraveled|detached|unhooked)\\b|\\b(?:come|comes) (?:unglued|unstitched|unsewn|unraveled|detached)\\b|\\b(?:start(?:ed|ing|s)?|began|beginning) to come undone\\b'),  # hem came undone after first wash; stitching coming undone
    ('defect', None,
     '(?<!corn )(?<!potato )(?<!poker )\\bchip(?:s|ped) (?:off|easily|easy|quickly|quick|fast|faster|within|after|super|so|very|right|the next|in (?:a|one|two|\\d+|less)|way|too|constantly|badly|and peel)\\b|(?<!from )(?<!them from )(?<!stop )(?<!prevent )\\bchipping\\b(?! on the corner)|\\b(?:started|began|starts|begins|start|begin) (?:to )?chip\\b'),  # Polish chipped within a few days; paint started chipping
    ('defect', None,
     '\\b(?:only|just) (?:one|two|three|four|five|six|half|a few|a couple|some|\\d+)(?: (?:out )?of (?:the |them|those|these )?(?:\\w+)?)? ?(?:actually |really |even )?work(?:ed|s)?\\b|\\b(?:none|neither|not one) of (?:them|these|those|the \\w+|the)(?: \\w+)? (?:have |has |had |would |will )?(?:actually |even |ever )?work(?:ed|s)?\\b(?! for me)|\\b(?:\\d+|one|two|three|half) (?:out )?of (?:the )?(?:\\d+|two|three|four|five|six|ten) (?:\\w+ )?work(?:ed|s)?\\b|\\bnone (?:actually |even |ever )?work(?:ed|s)?\\b(?! for me| to )'),  # Only one out of the three worked; None of them work
    ('defect', None,
     "\\b(?:pumps?|sprayers?|spray nozzle|nozzles?|atomizer|dispensers?|spray (?:top|head|bottle|can|pump)|trigger) (?:\\w+ ){0,3}?(?:does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|does not|did not|do not|wo ?n[o']?t|would ?n[o']?t|will not|would not|never|stopped|no longer|can no longer|cannot|can ?n[o']?t|could ?n[o']?t|fails?|failed|refuse[sd]?) (?:to )?(?:even )?(?:work|works|worked|spray|pump|dispense|function|working|come out|push|press)\\b|\\b(?:wo ?n[o']?t|would ?n[o']?t|does ?n[o']?t|did ?n[o']?t|will not|would not|does not|did not|stopped|never) (?:even )?(?:spray|pump|dispense|spraying|pumping|dispensing|sprayed|pumped)\\b(?! (?:my|the same|correctly|where|evenly|it on|this on|on my|well|very|as|far|like|a fine|enough|much))|\\b(?:nozzles?|sprayers?|spray (?:top|head|can|bottle|tip|nozzle)|pumps?|cans?|applicator tip|dispensers?) (?:\\w+ ){0,2}?(?:clog(?:s|ged)?|(?:gets?|got|keeps? getting|kept getting|is|was|were|are|became|becomes|always|keeps?|kept) clog(?:ged|ging))\\b"),  # Pump doesn't work; Won't spray
    ('defect', None,
     "(?<!birth )(?<!free )\\b(?:manufactur\\w+(?:'s)?|product|quality|design|major|many|multiple|several|visible|obvious|other|same|some|a|had|have|has|with|of|to|due to|received a|too many|sharp) defects?\\b(?!\\?| in the box)"),  # Manufacturing defect; 3 of 10 plates arrived with defects
    ('defect', None,
     '\\b(?:neither|none|only one|only 1|only half|only (?:two|three|2|3)) (?:one )?(?:of (?:them|these|the \\w+) )?(?:work(?:ed|s)?|lights? up|lit up)\\b(?! (?:for me|well|on my|for my|with my|as))|\\b\\d (?:out )?of (?:the )?(?:\\d|two|three|four|six) work(?:ed|s)?\\b'),  # Had 2 neither worked; none of them work
    ('defect', None,
     '\\b(?:came|come|comes|coming) (?:undone|unglued|unstitched|unsewn|unstuck|unhooked|detached|untwisted)\\b'),  # hem came undone; sole came unglued
    ('defect', None,
     '\\bunravel(?:s|led|ling)?\\b(?! (?:my|them|it|the|your)\\b)|(?<!meant to )(?<!supposed to )\\bfray(?:s|ing)?\\b'),  # began to unravel; already fraying around the edges
    ('defect', None,
     '\\bno (?:screws|hardware|bolts|lid)\\b(?!/| to)|\\b(?:parts|pieces|screws|hardware|bolts|legs|lids?) missing\\b|\\b(?:arrived|came|shipped|sent|received) (?:\\w+ ){0,3}?(?:without|with no|missing) (?:the |any |a |its )?(?:\\w+ )?(?:screws?|hardware|bolts?|lids?|legs?|parts?|pieces?|insert|handles?|cord|charger|remote|cartridges?|bottle)\\b'),  # Parts missing; No hardware!
    ('defect', None,
     '\\b(?:wore|worn|wears|wear|wearing) (?:out|through|thin|away) (?:so |very |too |really |way |pretty |extremely |super )?(?:quick|quickly|fast|easily|rapidly|in (?:less|under|a|one|two|three|just|only|no|\\d)|after (?:only|just|a|one|two|three|\\d|less|few)|within|already|prematurely|too soon)\\b|\\balready (?:worn|wearing|wore) (?:out|through|thin|away)\\b|\\b(?:ruined|destroyed|unwearable) after\\b|\\b(?:wore|worn) (?:a |an )?holes? (?:in|through)\\b|\\b(?:toe|toes|finger|thumb|heel) (?:went|poked|poking|goes|came|comes) (?:right |straight )?(?:through|thru)\\b'),  # wore out in less than a month; sole wears out quickly
    ('defect', None,
     "(?<!use )(?<!using )(?<!with )(?<!used )(?<!and )\\b(?:no|zero) (?:steam|heat|suction)\\b(?! (?:protect|damage|styl|setting|required|needed|control|tool|leak|curl|wave|rollers|source|or ))|\\b(?:does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|wo ?n[o']?t|would ?n[o']?t|does not|did not|will not|would not|never) (?:even )?(?:(?:get|gets|got) (?:hot|warm)|(?:heat|heats|heated|warm|warms|warmed) up|produce (?:any )?heat)\\b(?! enough)|\\b(?:does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|wo ?n[o']?t|would ?n[o']?t|does not|did not|will not|would not|never) (?:even )?(?:suction|suck)\\b(?! (?:out|well|actually|to the|as))"),  # put out no steam whatsoever; never heat up again
    ('defect', None,
     '\\b(?:bristles?|stones?|gems?|rhinestones?|blades?|batter(?:y|ies)|screws?|magnets?|mirror|glass|teeth|tines?|pins?|beads?|lashes|wefts?|tracks?|clips?|handle|head|lens|lenses|pieces?|parts?|insert|puff|sponge|brush head|tip|tips|crystals?|diamonds?|pearls?) (?:back )?(?:has |have |had |keeps? |kept |started (?:to )?|will |would |constantly |already |just |all |always )*(?:fell|fall|falls|falling|came|come|comes|coming) (?:right |straight )?out\\b(?! (?:of the box|clean|great|good|nice|fine|well|perfect|beautiful|looking))'),  # bristles fell out; stone fell out
    ('defect', None,
     "\\bflicker(?:s|ed|ing)?\\b(?<!fire is flickering)|\\b(?:bulbs?|lights?|leds?) (?:\\w+ ){0,2}?(?:went|goes|gone|burn(?:ed|t)|blew|blown) out\\b|\\b(?:bulbs?|lights?|leds?) (?:have |has |had )?(?:dimmed|gone dark|gone dim|stopped)\\b|\\b(?:lights?|leds?|bulbs?|music|sound|recording|heat|steamer|motor|timer|sensor|screen|display|fan|features?|jets?|settings?|speeds?|switch|mister|misting|suction|light up|heating|vibration|massage|bubbles) (?:\\w+ ){0,2}?(?:does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|does not|did not|do not|never|no longer|wo ?n[o']?t|stopped|quit) (?:even )?work(?:s|ed|ing)?\\b"),  # screen flickers; half of the leds don't work
    ('defect', None,
     "\\bdeflat(?:es|ed)\\b(?! state)(?<!came deflated)(?<!super deflated)(?<!arrived deflated)|(?<!or )(?<!and )\\bdeflating\\b|\\b(?:won'?t|wo n't|does ?n[o']?t|did ?n[o']?t|would ?n[o']?t|does not|did not|would not|will not) (?:stay inflated|hold air|inflate)\\b|\\b(?:loses|lost|losing) air\\b"),  # deflated after 10mins; would not stay inflated
    ('defect', None,
     '\\bmissing (?:\\d+|a few|several|many|half|most|multiple|a lot|lots|90%|\\d+%) (?:of (?:the |its )?)?(?:\\w+ )?(?:pieces?|parts?|cards?|stickers?|blocks?|tiles?|figures?|magnets?|balls?|darts?|wheels?|screws?|items?|packs?|markers?|crayons?|beads?)\\b|\\b(?:parts?|pieces?|cards?|stickers?|screws?|wheels?|instructions?|batter(?:y|ies)) (?:are |were |was |is )?missing\\b|\\bmissing (?:stickers?|cards?|instructions?|wheels?|blocks?|tiles?|magnets?|darts?|balls?|accessories)\\b'),  # missing 2 pieces; Parts missing
    ('defect', None,
     "\\bmissing (?:\\w+ )?(?:caps?|lids?|straps?|clips?|pumps?|nozzles?|sprayers?|brush(?:es)?|applicators?|attachments?|charger|cords?|plugs?|tips?|heads?|combs?|guards?|bits?|adapter|wand|mirror|tops?|covers?|tweezers|scissors|cables?|remote|manual|accessories)\\b|\\b(?:came|arrived|delivered|shipped|sent|received|was sent) without (?:a |an |the |any |its |it's )?(?:\\w+ )?(?:caps?|lids?|straps?|clips?|pumps?|nozzles?|sprayers?|brush(?:es)?|applicators?|attachments?|charger|cords?|plugs?|tips?|heads?|combs?|guards?|bits?|adapter|wand|tops?|covers?)\\b|\\b(?:did ?n[o']?t|did not) come with (?:a |an |the |any )(?:\\w+ )?(?:caps?|lids?|straps?|clips?|pumps?|nozzles?|sprayers?|brush(?:es)?|applicators?|attachments?|charger|cords?|plugs?|combs?|guards?|adapter)\\b|\\bno (?:caps?|lids?|straps?|clips|pump|nozzle|sprayer|applicator|charger|cord|plug|adapter) (?:included|in the (?:box|package)|came|was included)\\b"),  # Missing cap; Came without lash applicator
    ('defect', None,
     '\\b(?:just|then|finally|both|it|and|completely|suddenly) quit\\b(?! (?:using|buying|trying|my|your|the|smoking|playing|making|selling|doing|wearing|taking|ordering|letting|well|after trying|and))|\\bquit (?:after|within|in (?:less|under|a|\\d))\\b'),  # then quit; it quit
    ('defect', None,
     "\\b(?:only )?(?:one|1|two|2|three|3|four|4|some|half|none|both|several|most|all|neither|\\d+) of (?:the |them|these |those |my )?(?:\\w+ )?(?:did ?n[o']?t|does ?n[o']?t|do ?n[o']?t|did not|do not|does not|wo ?n[o']?t|will not|would ?n[o']?t|never) (?:even )?work(?:ed)?\\b|\\bonly (?:one|1|two|2|three|3|half|some|a few) (?:of (?:the |them|these |those )?)?(?:\\w+ )?(?:work|works|worked)\\b"),  # Only one side worked; only 1 pump works
    ('defect', None,
     "\\b(?:did ?n[o']?t|did not) (?:even )?come with (?:all |any |the |a |an |its )*(?:\\w+ )?(?:parts?|pieces?|screws?|hardware|nozzle|wheels?|axle|stickers?|charger|cable|cord|remote|controller|lid|cap|handle|stand|base)\\b|\\b(?:came|arrived|showed up|shipped) without (?:the |a |an |any |its )?(?:\\w+ )?(?:parts?|pieces?|screws?|hardware|nozzle|wheels?|axle|stickers?|charger|cable|cord|remote|controller|lid|cap|handle|stand|base)\\b"),  # showed up without the back axle; didn't come with all the pieces
    ('defect', None,
     "\\b(?:wo ?n'?t|would ?n'?t|will not|would not|does ?n'?t|did ?n'?t|does not|did not|can ?not|can'?t|could ?n'?t|could not|no longer|never|refuses? to|unable to|fail(?:s|ed)? to) (?:\\w+ ){0,2}?(?:take|accept|keep|maintain|retain) (?:a |the |any |its )?charge\\b|\\b(?:lost|loses|losing) (?:the |its |their )?ability to (?:charge|connect|hold)\\b|\\b(?:would|will|could|can) no longer (?:charge|turn on|power on|work|connect|pair|play|function|hold)\\b|\\bno longer (?:function(?:s|ing|al)?|recogni[sz]ed|detect(?:s|ed)|connects?|pairs?|play(?:s|ing)?|respond(?:s|ing)?(?! to (?:e-?mails?|messages|calls|inquiries|customers?|my|our))|charg(?:es|ing)|powers? on|power(?:s|ing) up|operational|usable|works properly|reads?|record(?:s|ing)?|light(?:s|ing)? up|stay(?:s|ing)? (?:on|connected|charged))\\b"),  # Won't take a charge; would no longer charge
    ('defect', None,
     '\\bstopped (?:emitting|spraying|misting|steaming|vibrating|rotating|cutting|lighting|responding|functioning|dispensing|turning|running|producing|making (?:steam|mist|bubbles|noise|sound)|playing|connecting|moving|oscillating|pulsing|sucking|suctioning|shaving|trimming|buzzing)\\b'),  # Stopped emitting mist after 15 months; screen stopped responding
    ('defect', None,
     '\\bonly (?:one|1|two|2|three|3|half|some) (?:of (?:the|them|\\w+) )?(?:\\w+ )?(?:ports?|sides?|ear ?buds?|ear ?pieces?|ears?|speakers?|channels?|headphones?|usb|outlets?|lights?|bulbs?|buttons?|cameras?|ones?|plugs?|slots?|bays?|cables?|chargers?|controllers?|units?|pair|of them|of the \\w+) (?:\\w+ )?(?:work(?:s|ed|ing)?|function(?:s|ed|ing)?|play(?:s|ed)?|charg(?:es|ed)|lights? up|lit up|operational|connect(?:s|ed)?|turn(?:s|ed)? on)\\b|\\bone (?:side|ear|ear ?bud|earpiece|speaker|channel|port|of the (?:\\w+ )?(?:ports?|speakers?|ear ?buds?|sides?|lights?|cameras?|cables?|units?)|of them|headphone) (?:\\w+ )?(?:went out|stopped|quit|died|failed|no longer|is dead|was dead|has no sound|went dead|goes out|blew|is blown|cuts? out)\\b'),  # Only one side worked; Only two ports worked
    ('defect', None,
     '\\b(?:they|it|these|those|shirts?|sheets?|pants|socks|jeans|then|do|does|did) shrink\\b(?! ?-?(?:wrap|plastic|caps?|capsules?|film|them|it|the)\\b)|(?<!expected )(?<!expecting )(?<!for )(?<!of )\\bshrinkage\\b|\\bshrunken (?:down|after|in)\\b|\\bshrink (?:a lot|badly|like crazy|so much|way too much|to (?:half|nothing|a child|too|where)|beyond|at every|every time|when washed|in the wash)\\b|^shrink\\b'),  # they shrink; These shrink to half their size
    ('defect', None,
     '\\b(?:came|arrived|shipped|sent) (?:with no|without) (?:a |an |the |any )?(?:\\w+ )?(?:screws?|cables?|cords?|charger|remote|batter(?:y|ies)|hardware|adapter|parts?|pieces?|screen protector|stylus|power (?:cord|supply|adapter)|mount|bracket|nuts?|bolts?|washers?|lid|cap|cover|strap|ear ?tips?|tips)\\b|\\bno (?:\\w+ )?(?:screws?|cables?|cord|charger|remote|hardware|adapter|power (?:cord|supply|adapter)|nuts?|bolts?|washers?|fuse kit|stylus|ear ?tips?) (?:was |were )?(?:included|in the (?:box|package)|came with|provided|supplied|enclosed)\\b'),  # Came with no screws; arrived without the part
    ('defect', None,
     "\\bmissing (?:the |a |an |one |two |some |all |\\d+ )?(?:\\w+ ){0,3}?(?:pieces?|parts?|screws?|bolts?|hardware)\\b|\\b(?:did ?n[o']?t|did not) (?:come with|include|have) all (?:of )?(?:the )?(?:screws?|hardware|parts|pieces|bolts)\\b"),  # missing 2 pieces; did not come with all the pieces
    ('defect', None,
     '\\bshrunken\\b(?! head)|\\b(?:they|these|it|sheets|which|that|do|did|does) shrinks?\\b(?! (?:wrap|them|the|it))|\\b(?:major|some|significant|lots of|the|much) shrinkage\\b|^shrinks?\\b(?![- ]?wrap)'),  # Both sets have severely shrunken; These shrink at every wash
    ('defect', None,
     "\\b(?:wo ?n[o']?t|would ?n[o']?t|does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|will not|would not|does not|did not|do not|could ?n[o']?t|could not|ca ?n[o']?t|cannot|never) (?:even )?(?:(?:fly|hover)(?! (?:well|the same|right|very|as|like|far|high|straight|good|great|that))|take off(?! (?:my|the|any|all|water|make))|lift off|get off the ground|gain altitude|inflate(?! to)|blow (?:any )?bubbles|make (?:any )?(?:sounds?|bubbles|music))\\b"),  # Will not fly; would not inflate
    ('defect', None,
     '\\b(?<!or )(?<!bottom )(?:collapsed|caved in)\\b(?! (?:position|great|well|nicely|easily|flat|state|size|for))|\\b(?:keeps?|kept) collapsing\\b|\\bcollapses (?:all|every|when|as soon|under|during|easily)\\b'),  # Keeps collapsing everytime they touch it; the crib collapsed
    ('defect', None,
     '\\b(?:screws?|threads?|holes?|bolts?|gears?|heads?) (?:\\w+ ){0,3}?stripped\\b|\\bstripped (?:screws?|threads?|gears?|holes?|the (?:screws?|threads?|gears?))\\b|\\bstripped out\\b(?! (?:all|every|everything|the|of|any|most|some)\\b)'),  # screws stripped; hole was already stripped
    ('defect', None,
     '\\b(?:shuts?|shutting|shut|turns?|turning|turned|powers?|powering|powered) (?:itself )?(?:off|down) (?:abruptly|unexpectedly|constantly|all the time|by itself|on its own|randomly|for no reason|intermittently|in the middle|at random|suddenly|spontaneously|repeatedly|frequently|every (?:few|couple|\\d+) (?:seconds|minutes|hours))\\b|(?<!\\bI )\\b(?:randomly|constantly|suddenly|abruptly|unexpectedly|repeatedly|spontaneously|started) (?:shut(?:s|ting)?|turn(?:s|ing|ed)?|power(?:s|ing|ed)?) (?:itself )?(?:off|down)\\b(?! the)'),  # turns off all the time; Randomly shuts off
    ('defect', None,
     '(?<!old )(?<!previous )(?<!last )\\b(?:\\w+ )(?<!old )(?<!ones )(?<!one )crapped out\\b|\\bconked out\\b|\\b(?:motor|battery|it|charger|pump|unit|they) (?:just |finally |completely )?gave out\\b|\\bwent kaput\\b|\\bkaput\\b|\\bpooped out\\b|\\bfizzled out\\b'),  # it crapped out; Conked out after 1.5 years
    ('defect', 'Clothing_Shoes_and_Jewelry',
     '\\bturn(?:ed|s|ing)? (?:my |her |his |your |our |the )?(?:\\w+ )?(?:fingers?|skin|neck|ears?|earlobes?|wrists?|toes?|hands?|arms?|ankles?|feet|foot|nose|lobes?) (?:\\w+ )?(?:green|black|blue|gr[ae]y|purple|orange|brown)\\b|\\b(?:fingers?|skin|neck|ears?|wrists?|toes?|ankles?) (?:\\w+ )?turn(?:ed|s|ing)? (?:\\w+ )?(?:green|black|blue|gr[ae]y)\\b|\\bturn(?:ed|s|ing) (?:green|black|copper|brass|colou?rs?|dark|brown|yellow|pink|gr[ae]y|silver|orange)\\b|\\bgreen (?:finger|fingers|skin|neck|ring around|mark|marks)\\b'),  # turned my finger green; turned black
    ('defect', 'Clothing_Shoes_and_Jewelry',
     "\\b(?:stopped|stops|quit|stop) (?:running|ticking|keeping time|moving|after)\\b|\\b(?:does ?n[o']?t|did ?n[o']?t|wo ?n[o']?t|would ?n[o']?t|will not|does not|did not) (?:run|tick|keep time)\\b(?! (?:true|small|large|big|as|that|like|too))|\\b(?:gains?|gained|gaining|loses?|losing) time\\b|\\b(?:runs?|running|ran) (?:too )?(?:fast|slow|behind|ahead)\\b|\\bfogged up\\b|\\bcondensation (?:in|inside|under|on the inside|ring|behind|within)\\b|\\b(?:has|had|have|gets?|got|with) (?:lots of |a lot of |some )?condensation\\b|\\bmoisture (?:inside|under|got)\\b|\\b(?:date|second hand|minute hand|hour hand|hands|stopwatch|chronograph|alarm|crown|stem|bezel) (?:\\w+ ){0,3}?(?:stopped|stuck|fell off|fell out|does ?n'?t (?:change|move|work)|would ?n'?t (?:change|move|work)|wo ?n'?t (?:change|move|work)|came off|is loose|came loose)\\b"),  # stopped running; loses time
    ('defect', 'Clothing_Shoes_and_Jewelry',
     '\\b(?:lint|fuzz|fuzzy|fabric|pill) ?-?balls?\\b|\\bfuzzballs?\\b|\\b(?:little|tiny|small) (?:fuzz |fuzzy |lint |fabric )?balls\\b|\\bball(?:s|ing) up\\b|\\bbobbl(?:es|ed|ing)\\b|\\bpills (?:easily|up|after|badly|terribly|like|immediately|quickly|all over|a lot)\\b|\\b(?:covered in|full of|has|have|had|got|gets?|tiny|little|of|lint|fabric|material|and) pills\\b'),  # covered in pills; lint balls all over it
    ('defect', 'Clothing_Shoes_and_Jewelry',
     '\\b(?:they|these|it|shirts?|pants|jeans|socks|did|does|do|really|definitely) shrinks?\\b(?! if\\b)|(?:^|[.!?] )shrinks?\\b|\\bshrinks? (?:a lot|like crazy|to (?:nothing|half|unwearable|where)|when washed|after (?:one|a|the first|1) wash|so much|badly|up|significantly|considerably|lengthwise)\\b|\\bshrinkage (?:is|was) (?:terrible|significant|horrible|bad|awful|unreal|real|ridiculous)\\b|\\b(?:look out for|beware of|lots of|major|significant|terrible|massive|bad) shrinkage\\b'),  # They shrink a lot; These shrink to half their size
    ('defect', 'Clothing_Shoes_and_Jewelry',
     '\\b(?:were|are|was|is) (?:two|2) different siz(?:e|es|ed)\\b|\\b(?:one|1) (?:shoe|boot|sock|leg|sleeve|side|strap|cup|earring|glove|slipper|sandal|foot|arm|pant leg) (?:is|was|being|seems|seemed) (?:much |way |noticeably |significantly |slightly |visibly |clearly |a (?:lot|bit|little|size|half size|full size) )?(?:bigger|larger|smaller|longer|shorter|wider|tighter|narrower|higher|lower|looser) than (?:the )?other\\b'),  # One leg is longer than the other; one shoe was bigger than the other
    ('defect', 'Electronics',
     '\\b(?:works?|worked|working) (?:only )?(?:some ?times|some of the time|half (?:of )?the time|part ?time|part of the time|intermittently|when it wants|when it feels like|on and off|off and on|sporadically|occasionally|randomly|once in a ?while|every now and then|\\d+% of the time)\\b|\\b(?:sometimes|only sometimes|intermittently|rarely|barely|hardly|seldom) (?:works|worked)\\b|\\bintermittent(?:ly)?\\b'),  # Works some of the time; intermittent connection
    ('defect', 'Electronics',
     '\\b(?:lines?|stripes?|dead pixels?) (?:\\w+ ){0,4}?(?:across|down|through|on|in|along) (?:\\w+ ){0,3}?(?:screen|display|picture|panel|monitor|tv)\\b|\\bdead pixels?\\b|\\b(?:black|blank|blue) screen\\b(?! (?:protector|needs))|\\bscreen (?:is|was|went|goes|stays|turned|turns|stayed|just) (?:just |completely |totally )?(?:black|blank|dark|white|blue|green|pink|purple)\\b|\\bflicker(?:s|ed|ing)?\\b'),  # line across the screen; dead pixels
    ('defect', 'Electronics',
     "\\b(?:wo ?n'?t|would ?n'?t|will not|would not|does ?n'?t|did ?n'?t|does not|did not|wont|doesnt|didnt) (?:even |properly |fully |always )?(?:mount(?! flush)|eject|burn|focus|print|scan|scroll|track|transmit|display|show up(?! in (?:my |the )?(?:play|app|search))|power up(?! (?:the|my|a) \\w+)|come on|stay on(?! (?:top|my|the))|stay connected|stay paired|hold (?:a |its |the |their )?(?:position|connection|signal)|shut off|output|transfer)\\b"),  # Would not eject; won't burn
    ('defect', 'Electronics',
     "\\b(?:does ?n'?t|did ?n'?t|do ?n'?t|wo ?n'?t|would ?n'?t|will not|does not|did not|do not|would not|never|no longer|doesnt|dont|didnt|wont) (?:even |really |fully |properly )?(?:stick|adhere)\\b(?! together| out\\b)|\\b(?:adhesive|glue|sticky tape|suction cups?|suction) (?:\\w+ ){0,3}?(?:is|was|are|were) (?:\\w+ )?(?:weak|useless|worthless|terrible|poor|bad|not strong|awful|horrible|a joke|non-?existent)\\b"),  # Doesn't stick; Would NOT adhere to my tablet
    ('defect', 'Electronics',
     '\\b(?:crapped out|conked out|pooped out|gave out|gives out|giving out|went (?:dead|bad|kaput|haywire|out on me|out after|out within|out completely|out in (?:less|a|\\d|about))|bricked|kaput|blew out|blown (?:speaker|fuse)|fried (?:after|within|itself)|(?:got|is|was|are|were) fried)\\b'),  # crapped out within 6 months; Bricked in 11 months
    ('defect', 'Electronics',
     '\\b(?:non[- ]?functional|non[- ]?functioning|non[- ]?working|inoperative|inoperable|not functioning)\\b|\\bunresponsive (?:screen|buttons?|touch|keys?|remote|display)|\\b(?:screen|buttons?|touch ?screen|keys?|remote|display|touchpad|trackpad) (?:\\w+ ){0,3}?unresponsive\\b'),  # Non functional; First one was inoperative
    ('defect', 'Electronics',
     '\\bskip(?:s|ped|ping)\\b(?! (?:out|on this|this|it|past|a|the|over|that|these|those|all))'),  # Needle skips; skips letters
    ('defect', 'Electronics',
     '\\b(?:gets?|got|getting|runs?|running|ran|became|becomes) (?:very |really |extremely |so |super |too |way too |incredibly |crazy |insanely |scary |dangerously |burning |boiling |quite |pretty |alarmingly |ridiculously )+hot\\b'),  # GETS VERY VERY HOT; got very hot and failed
    ('defect', 'Electronics',
     '\\b(?:dead|stuck|burnt|bad) pixels?\\b|\\blines? (?:across|down|through|on) the (?:screen|display)\\b'),  # dead pixels; lines across the screen
    ('defect', 'Home_and_Kitchen',
     "\\bstripped\\b|\\b(?:did ?n[o']?t|do ?n[o']?t|does ?n[o']?t|wo ?n[o']?t|would ?n[o']?t|not|never) (?:line up|lined up|align|aligned)\\b|\\bmis-?aligned\\b|\\bholes (?:\\w+ ){0,3}?(?:wrong|off|missing)\\b"),  # holes don't line up; Screws were stripped
    ('defect', 'Home_and_Kitchen',
     '\\b(?:chipping(?! away at)|chips? off|chips easily)\\b'),  # paint started chipping; Letters chip off
    ('defect', 'Home_and_Kitchen',
     '\\b(?:thermometer|scale|readings?|temperatures?|temps?|weights?|gauge|timer|clock|time|hygrometer|humidity) (?:\\w+ ){0,4}?(?:inaccurate|not (?:at all )?accurate|all over the place|way off|off by)\\b|\\b(?:inaccurate|not accurate)[^.!?]{0,40}\\b(?:thermometer|scale|readings?|temperature|temp)\\b|\\boff by (?:over |about |at least |almost |as much as )?\\d+ (?:degrees|lbs?|pounds|grams|ounces|oz|minutes)\\b'),  # readings are all over the place; thermometer was off by over 2 degrees
    ('defect', 'Toys_and_Games',
     '\\b(?:burst(?:ed|s)?|busted|bust(?:s|ing)? (?:open|apart|off)|blew (?:out|apart|open))\\b(?! (?:up )?(?:box|cardboard|package|packaging))'),  # Busted on second use; the seam burst at the bottom
    ('fake', None,
     "\\b(?:not sure|unsure|don'?t (?:think|believe)|do not (?:think|believe)|doubt|question(?:ing|able|s)?|not convinced|wonder(?:ing)? (?:if|whether)|suspect|suspicious|skeptical|hard to believe) [^.!?]{0,35}\\b(?:authentic|genuine|real(?: thing| product| deal| one| stuff)?|original|legit(?:imate)?|authenticity)\\b(?! (?:silver|gold|leather|fur|hair|wood|diamonds?|pearls?|stones?|metal|cotton|silk|human|reviews?|silicone|titanium|kids|of some))|\\bfalsificad[oa]\\b|(?<!\\by )\\b(?:perfume|producto|es|product[oa]?) falso\\b|\\bfalso, falso\\b|\\b(?:inauthentic|unauthentic|phony|phoney|knockoffs|forgery|forged)\\b(?![ -](?:looking|look|smell|feel|wood|leather))|\\b(?:can'?t|cannot|could ?n[o']?t) be (?:the )?(?:real|authentic|genuine)\\b(?! (?:silver|gold|leather|fur|hair|wood|diamonds?|pearls?|stones?|metal|cotton|silk|human|as))|\\bis this (?:even )?(?:real|authentic|legit|genuine)\\b(?! (?:silver|gold|leather|fur|hair|wood|silicone|metal|cotton|silk))|\\bnot (?:a |an )?(?:real|authentic|genuine|true) (?:(?!to\\b)\\w+ )?(?:product|perfume|cologne|fragrance|brand|item|version|deal|stuff)\\b|\\b(?:does ?n[o']?t|did ?n[o']?t|does not|did not|not|no where|nowhere|isn'?t|wasn'?t) (?:\\w+ ){0,2}?smell(?:s|ed)? (?:\\w+ ){0,3}?(?:like|as) (?:the )?(?:real|original|authentic|genuine|actual|true|one (?:I|in|from|at|you|they|sold|my)|ones? (?:I|in|from|at|you|they|sold)|store|what I (?:bought|buy|get|got|purchased|have)|it should|it(?:'s| is) supposed|it used to|department|same as)\\b|\\bnot the same (?:scent|smell|fragrance|perfume|cologne) (?:as|that|I|you|sold|they|from|in)\\b|\\bsmells? nothing like (?:the )?(?:real|original|authentic|genuine|actual|one (?:I|in|from|at)|ones? (?:I|in|from|at)|what I|it should|it used to)\\b|\\b(?:not|n[o']t) (?:\\w+ )?smell (?:\\w+ ){0,3}?like the real\\b"),  # Not sure if this is the real thing; doesn't smell like the original
    ('expired', 'Beauty_and_Personal_Care',
     "\\b(?:already|completely|totally|all|being|almost|half|partially|partly|mostly|pretty much|bone|practically|nearly|came|arrived|was|were|is|are|it's|its|they're|seems?|seemed|looks?|looked) (?:\\w+ )?(?:dried|dry)(?: out| up)\\b(?! (?:my|your|the|her|his|our|me|skin|hair|face|lips|scalp|hands|nails|quick|fast))|\\bdried[- ](?:out|up) (?:mascara|polish|liner|eyeliner|product|glue|gel|pen|marker|tube|bottle|wipes?|pads?|ink|paint|formula|cream|lotion|mess|junk|crap|garbage)\\b|(?<!once the )(?<!after the )(?<!when the )(?<!until the )(?<!once )(?<!after )(?<!when )(?<!until )(?<!thought )\\b(?:mascara|polish|liner|eyeliner|glue|gel|pen|marker|tube|wipes?|pads?|ink|paint|wand|product|it|one|ones|all|both|bottle|stuff) (?:was|were|is|are|came|arrived|had|has|being) (?:\\w+ )?(?:so |very |completely |totally |bone |all |already |almost |pretty |really |super |practically |nearly )?(?:dry\\b(?! (?:skin|hair|time|shampoo|scalp|and (?:itchy|flaky|brittle|frizzy)))|dried\\b(?! (?:out |up )?(?:my|your|the|her|his|our|me|skin|hair|face|lips|scalp|hands|nails|quick|fast|clear|down|sticky|matte|weird|patchy|streaky|it))|hard as|rock hard|solid\\b|hardened|solidified)"),  # It's all dried up inside; Mascara was completely dry
    ('expired', 'Beauty_and_Personal_Care',
     "\\b(?:it|product|bottle|batch|this|stuff|they|these|box|package|tube|one|jar)(?:'s| is| was| were| are| must be| looks| looked| seems| seemed) (?:like )?(?:it(?:'s| is| was) )?(?:over |almost |about |at least |nearly |like |probably |more than )?(?:\\d+|two|three|four|five|six|seven|eight|ten|several|a few|many) (?:years?|yrs?) old\\b|\\b(?:manufactured|made|produced|dated|date of|batch code|stamped|expiration|mfg|manufacture date|production date)\\b[^.!?]{0,40}\\b(?:19[89]\\d|20[012]\\d)\\b|\\b(?:been )?sitting (?:on (?:a|the|some) shel(?:f|ves)|in (?:a|the|some|their) warehouse|around) (?:for|too long|a long|way too|since)\\b|(?<!\\bmy )(?<!\\bin an )(?<!\\bthe )(?<!\\bfrom an )\\bold (?:bottle|tube|item|merchandise|supply|batch|stock|product)\\b|\\b(?:is|was|are|were|must be|seems?|its|it's|sent (?:me )?(?:an? )?)(?: very| really| so| too| extremely| just| super)? old\\b(?!, worn)(?! (?:fashion|school|lady|man|woman|spice|enough|and (?:wise|gray|grey)|age|people|person|skin|formula|version|style|one|ones|packaging|use|used|bottle (?:was|is)|[a-z]+ (?:I|we) (?:had|have|used)))(?<!spots are too old)"),  # I think it's old; batch code says it's almost 8 years old
    ('expired', 'Beauty_and_Personal_Care',
     "\\b(?:shampoo|conditioner|product|polish|glue|gel|cream|lotion|powder|oil|it|liquid|latex|wax|balm|stick|mascara|bottle|jar|tube|one) (?:\\w+ ){0,3}?(?:rock[- ]hard|hard as a (?:rock|brick))\\b(?! too fast| too quick| fast| quickly)|\\b(?:went|came in|arrived|came|turned) (?:rock[- ]hard|hard as a (?:rock|brick))\\b|\\bsolidified\\b|\\b(?:had|has|was|is|were|came|arrived) (?:all |completely |totally |already )?hardened\\b|\\b(?:is|was|were|smell(?:s|ed)?|had|has|seems?|seemed|tasted?|old,) spoiled\\b|\\b(?:has |had |have |it |must have |already |maybe |probably |product |bottle |it's |its )(?:gone|went|goes|turned) (?:very |really )?(?:bad|rancid)\\b|\\bout[- ]of[- ]date\\b|\\bpast (?:its|it's|the|their) (?:prime|date|shelf life|use by)\\b|\\bcurdled\\b|\\b(?:smell(?:s|ed)?|smelt) (?:like (?:it (?:was|is|has|had) |its |it's )?)?(?:so |very |really )?(?:old|stale|spoiled|musty|mildew(?:y|ed)?|mold|moldy|gone bad)\\b(?! [a-z])|\\bstale (?:smell|scent|odor|product)\\b|\\bmold (?:growing|began|grew|grows|inside|in the|on the|spots?|started|forming)\\b|\\b(?:black|green|has|had|with|of|grow|grew|growing) mold\\b|\\bmildew\\b"),  # liquid latex came solidified; smells old
    ('not_as_described', None,
     "\\b(?:brighter|darker|lighter|shorter|thinner|smaller|different|longer|bigger|thicker|duller|paler|redder|pinker|more (?:orange|red|yellow|pink|purple|brown|blonde|black)) th[ae]n (?:\\w+ ){0,3}?(?:pictured?|pictures?|photos?|shown|images?|pics?|advertised|described|listing|description|online|website|screen|ad|the bottle|the box|box shows|swatch|model)\\b|(?<!should be )(?<!be )(?<!politely )(?<!best )\\b(?:advertised|described|listed|labeled|labelled|marketed|billed) as\\b(?! (?:an? )?\\$\\d)|\\bcolou?rs? (?:is |was |are |were )(?:so |way |far |totally |completely |very |really |a bit |a little |slightly |quite )?(?:far )?(?:off|inaccurate|not accurate|not right|not correct|incorrect|not true|not close|nowhere near|nothing like|not what)\\b|\\bcolou?rs? (?:so |way |far |totally |completely )?(?:inaccurate|incorrect|nowhere near|nothing like)\\b|\\b(?:was ?n[o']?t|was not|is ?n[o']?t|is not|not) the (?:colou?r|shade|scent|style|length|one) (?:that )?(?:I |we )?(?:ordered|chose|picked|selected|wanted|expected|shown|pictured|advertised|in the)\\b|\\b(?:pictures?|photos?|images?|pics?|description|listing|title|ad) (?:\\w+ ){0,2}?(?:do ?n[o']?t|do not|does ?n[o']?t|does not|did ?n[o']?t|did not) (?:match|show|represent|reflect|say|mention|state|tell)\\b|\\bnot what (?:the |is in the |was in the |it shows in the |you see in the )?(?:picture|photo|image|pic|description|listing|ad)s? (?:shows?|showed|says|said|states?|portrays?|depicts?)?\\b|\\bnot (?:at all )?(?:how|what) (?:it(?:'s| is| was) |its )?(?:pictured|shown|advertised|described|depicted|portrayed)\\b|\\bpictures? (?:is|are|was|were) (?:\\w+ )?(?:false|fake|wrong|inaccurate|not accurate|a lie|lying|not true)\\b|\\b(?:inaccurate|incorrect|wrong|false|deceitful|untrue) (?:product )?(?:description|information|info|advertis\\w+|listing|picture|photo|image|claims?)\\b|\\bfalse (?:claims?|statements?|info|information|description)\\b"),  # Advertised as unscented lotion; darker than pictured
    ('not_as_described', None,
     '\\b(?:description|ad|advertisement|package|box|listing) (?:clearly |specifically |also )?(?:says|said|states|stated|claims|claimed|reads|shows|showed|indicates|indicated)\\b(?! (?:handle with care|fragile|this side up))|\\bnot (?:as )?advertized\\b|(?<!re-)(?<!\\bif this were )(?<!\\bif it were )(?<!\\bif this was )(?<!\\bif it was )\\b(?:advertised|listed|sold|marketed) as\\b(?! (?:new|is|a set|brand[- ]?new|use?able|(?:an? )?\\$\\d))'),  # Description said 3 sheets; advertised as matte black
    ('not_as_described', None,
     "(?<!is a )(?<!are a )(?<!your )(?<!you're )\\b(?:not|isn'?t|aren'?t|wasn'?t|weren'?t|is no|are no|no way (?:this|it|these) (?:is|are|can be)|anything but|doubt (?:it|this|these|they)(?:'s| is| are)?|supposed to be) (?!enough)(?:(?!or\\b|and\\b|smells?\\b|feels?\\b|well\\b)\\w+ ){0,2}?(?:cotton|leather|silver|gold|wool|metal|silk|denim|linen|suede|cashmere|fleece|waterproof|water[- ]?proof|water[- ]resistant|glitter|sterling|stainless|polarized|lined|padded|high[- ]?waisted|wide[- ]?(?:width|calf|shaft)|non[- ]?slip|slip[- ]?resistant|insulated)\\b(?! (?:enough|well\\b|properly|blend\\b|mascara|eyeliner|makeup))|\\b(?:said|says|stated|states|description|advertised as|listed as|claims?|labeled|labelled|ad for this said) (?:\\w+ ){0,3}?(?:cotton|leather|silver|gold|wool|metal|silk|denim|linen|suede|cashmere|fleece|waterproof|water[- ]?proof|water[- ]resistant|glitter|sterling|stainless|polarized|lined|padded|high[- ]?waisted|wide[- ]?(?:width|calf|shaft)|non[- ]?slip|slip[- ]?resistant|insulated)\\b[^.!?]{0,40}\\b(?:but|however|instead|actually|not|tag|label)\\b"),  # NOT cashmere; These socks are NOT cotton
    ('not_as_described', None,
     "\\b(?:looks?|looked) (?:much |way |so much |a lot |far |really |very )?(?:better|nicer|cuter|different|bigger|larger|longer|great|good|cute|nice|amazing|beautiful) (?:in|on) (?:the |their |a )?(?:picture|pictures|photo|photos|pic|pics|image|online|on ?line|model|website|site|screen|ad|listing)\\b|\\b(?:cuter|nicer|better|prettier) (?:online|on ?line|in (?:the )?(?:picture|pictures|photo|photos|pics?))\\b|\\b(?:smaller|shorter|thinner|lighter|darker|brighter|duller|bigger|larger|longer|thicker|heavier) than (?:stated|advertized|advertised|described|the pictures?|the photos?|pictured|shown|it (?:looks|appears|says|said)|what (?:is|was) (?:shown|stated|pictured|advertised)|they (?:look|appear|say)|the description)\\b|\\b(?:picture|photo|image|description)s? (?:is|are|was|were) (?:not (?:true|accurate|correct|right)|inaccurate|wrong|incorrect|false|a lie|way off)\\b|\\b(?:incorrect|inaccurate|false|wrong) (?:product )?description\\b|\\b(?:not|nothing) (?:\\w+ ){0,2}?like advertised\\b|\\bnot (?:the )?(?:ones?|same|item|product|shirt|dress|colou?r|shoes?|style|pattern|design) (?:\\w+ )?(?:as |that (?:is|was) )?(?:in|on|from) the (?:picture|photo|image|listing|ad|website)\\b|\\b(?:picture|photo|image)s? (?:does|do|did)(?: not|n'?t) (?:show|look|match|do)\\b|\\b(?:compared to|not as (?:\\w+ )?as (?:in |on )?) ?the (?:picture|pictures|photo|photos)\\b|\\b(?:on|in) (?:the )?(?:picture|photo|model|website|screen|site)s? (?:it |they )?(?:looks?|looked|appears?|appeared|shows?|showed) (?:\\w+ ){0,3}?(?:but|however)\\b|\\bdid ?n[o']?t have the advertised\\b|\\bfalse (?:product )?(?:description|claims?)\\b"),  # Looks better online; darker than pictured
    ('not_as_described', None,
     "\\b(?:ordered|order|bought|wanted|expected|chose|selected|picked|purchased|supposed to be) (?:a |an |the |in )?(?:\\w+ )?(?:white|black|red|blue|green|pink|purple|gr[ae]y|navy|beige|brown|yellow|orange|ivory|cream|tan|khaki|burgundy|teal|silver|gold|maroon|peach|coral|garnet|rose|olive|nude|turquoise|lavender|mint|charcoal|mustard|wine)\\b[^.!?]{0,40}?\\b(?:got|received|came|arrived|sent|but|is|was|looks)\\b[^.!?]{0,25}?\\b(?:white|black|red|blue|green|pink|purple|gr[ae]y|navy|beige|brown|yellow|orange|ivory|cream|tan|khaki|burgundy|teal|silver|gold|maroon|peach|coral|garnet|rose|olive|nude|turquoise|lavender|mint|charcoal|mustard|wine)\\b|\\b(?:is|are|was|were|it's|looks?) more (?:of|like) (?:a |an )?(?:\\w+ )?(?:white|black|red|blue|green|pink|purple|gr[ae]y|navy|beige|brown|yellow|orange|ivory|cream|tan|khaki|burgundy|teal|silver|gold|maroon|peach|coral|garnet|rose|olive|nude|turquoise|lavender|mint|charcoal|mustard|wine)\\b|\\b(?:is|are|was|were|it's|definitely|these are|they are|this is) not (?:a |an |completely |really |true |at all |even )?(?:white|black|red|blue|green|pink|purple|gr[ae]y|navy|beige|brown|yellow|orange|ivory|cream|tan|khaki|burgundy|teal|silver|gold|maroon|peach|coral|garnet|rose|olive|nude|turquoise|lavender|mint|charcoal|mustard|wine)\\b(?! (?:hair|skin|people))|\\bnot (?:white|black|red|blue|green|pink|purple|gr[ae]y|navy|beige|brown|yellow|orange|ivory|cream|tan|khaki|burgundy|teal|silver|gold|maroon|peach|coral|garnet|rose|olive|nude|turquoise|lavender|mint|charcoal|mustard|wine)(?: at all)?[.!,]|\\bcolou?rs? (?:\\w+ ){0,3}?(?:not (?:even close|the same|what|as|like|true|accurate|right)|nothing like|way off|different (?:than|from)|duller|dull compared|brighter than|darker than|lighter than|wasn'?t what|isn'?t what|states|stated)\\b|\\b(?:shades?|way|much|lot|far) (?:brighter|darker|lighter|duller) than\\b|\\bcolou?r(?:s)? (?:in|on|of) (?:the )?(?:picture|photo|image|screen|website)s? (?:is|are|was|were|looks?|looked)\\b"),  # Orange NOT red; ordered yellow I received green
    ('not_as_described', None,
     "(?<!\\bbut )\\bnot (?:the |what |one |all |item |as |even |anything |what's |whats )?(?:\\w+ ){0,2}?(?:pictured|shown|advertised|advertized|adverstised|displayed|represented|depicted)\\b|\\b(?:different|differs) (?:than|from) (?:the |what(?:'s| is| was) )?(?:photograph|pic|pics|shown|pictured|ad|website|box|what)\\b|\\b(?:smaller|shorter|thinner|bigger|larger) then (?:shown|pictured|advertised|described|it look)\\b|\\blooks? (?:much |way |a lot |so much |far )?(?:bigger|larger|better|nicer) (?:in|on) (?:the )?(?:pic|pics|photo|photos|picture|pictures|image|images|ad|box|website)\\b|\\b(?:much |way |a lot |far )?small(?:er)? than (?:it )?look(?:s|ed)\\b|\\b(?:do ?n[o']?t|do not|did ?n[o']?t|did not) (?:even )?(?:look|match|resemble) (?:like |anything like |at all like )?(?:the |what(?:'s| is| was) |anything )?(?:in the |on the )?(?:pic|pics|picture|pictures|photo|photos|photograph|image|images|shown|pictured|box|advertised|advertisement|ad|website|description|displayed)\\b"),  # not the owl pictured; Not what advertised
    ('not_as_described', None,
     "\\b(?:not|n't) (?:real |actual |solid |genuine |made of |made from |100% |really |even |a )*(?:wood|wooden|porcelain|linen|cotton|glass|metal|stainless steel|stainless|ceramic|leather|bamboo|silicone|copper|cast iron|marble|crystal|velvet|silk|wool|memory foam|brass|bronze|granite|stone)\\b(?! (?:safe|friendly|utensils))"),  # It's not wood; This Easter tablecloth is NOT linen
    ('not_as_described', None,
     '\\b(?:only|just) (?:received|got|came with|sent|shipped|includes|included|contains|contained|comes with) (?:me )?(?:(?!an\\b)\\w+ )?(?:\\d+|one|three|four|five|six|eight|ten|half)\\b(?!\\.\\d)(?! (?:runs?|uses?|wears?|days?|weeks?|months?|hours?|stars?|wide)\\b)|\\b(?:was|were) only sent (?:\\d+|one|two|three|four|five|six)\\b|\\bshorted me\\b|\\bonly (?:\\d+|one|two|three|four|five|six) (?:\\w+ ){0,2}?(?:came|arrived|in (?:the )?(?:package|box|pack))\\b|\\b(?:received|got|arrived with|came with) only (?:\\d+|one|two|three|four|five|six)\\b'),  # only received 19 plates; Only 2 in the package
    ('not_as_described', None,
     '\\b(?:ordered|paid for|pay for|purchased|bought|supposed to (?:get|receive|be|come with|have)|should have (?:been|received|gotten|come with)|was to (?:get|receive)) [^.!?]{0,30}\\b(?:but |and )?(?:(?:only |just )(?:received|got|came with|sent|get|arrived with|was sent|were sent) |(?:received|got|came with|sent|get|arrived with|was sent|were sent) (?:only |just ))(?:one|1|two|2|three|3|four|4|five|5|six|6|half|\\d+|a single|a few)\\b|\\b(?:received|got|was sent|came with|sent me|get) (?:only|just) (?:three|3|four|4|five|5|six|6|\\d+|a single)\\b|\\bonly (?:received|got|came with|sent(?: me)?) (?:three|3|four|4|five|5|six|6|\\d+|a single|part|some)\\b|\\b(?:received|got|came with|sent me|sent) (?:three|3|four|4|five|5|six|6|\\d+) (?:\\w+ )?(?:instead of|not|out of|of the) (?:the )?(?:three|3|four|4|five|5|six|6|ten|twelve|\\d+)\\b|\\bshorted (?:me|us)\\b'),  # Only received 3 of 6 items; only received 50 pcs
    ('not_as_described', None,
     "\\b(?:suppose|supposed) to (?:come with|include|have)\\b(?! (?:a (?:money|warranty)|been|it|them|this|these|arrived|come|received)\\b)|\\b(?:is|was|were|are|it's|its) (?:suppose|supposed) to be (?:a |an )?(?:\\d|size|red|white|black|blue|gr[ae]y|green|pink|purple|yellow|orange|brown|gold|silver|clear|stainless|cotton|wood|metal|leather|glass|waterproof|water ?proof|non-?stick|black ?out|king|queen|twin|full|large|small|medium|long|set|pack|pair|two|three|four|six)"),  # it's supposed to be grey; supposed to come with 6
    ('not_as_described', None,
     "\\b(?:advertis(?:ed|es|ing|ement)|description|listing|title|product page|specs?) (?:\\w+ ){0,3}?(?:is|was|are|were|claims?|claimed|says?|said|states?|stated|should be) (?:\\w+ ){0,2}?(?:wrong|incorrect|inaccurate|false|a lie|lies|lying|not accurate|not true|untrue|bogus|changed|corrected|updated|fixed)\\b|\\b(?:despite|contrary to|unlike) (?:the |what the |their |its )?(?:advertis\\w+|description|listing|claims?|title|ad|picture|photos?)\\b|\\b(?:advertised|described|listed|marketed|billed|labeled|labelled|shown|pictured) as (?:\\w+ ){0,8}?(?:but|however|yet|not|isn'?t|aren'?t|wasn'?t|when|only)\\b|\\bnot (?:as|what was) (?:announced|promised|claimed|stated|specified|represented|depicted)\\b"),  # Description is wrong; advertised as waterproof it is not
    ('not_as_described', None,
     '\\b(?<!which )only (?:received|recieved|got|contains?|contained|came with|comes with|includes?|included|sent(?: me)?) (?:\\d+|three|four|five|six|seven|eight|nine|ten)\\b(?! ?(?:%|stars?|days?|weeks?|months?|years?|hours?|minutes?|uses?|times?))|\\b(?:received|recieved|got|came with|comes with|sent) (?:only )?\\d+ (?!stars?\\b|to work\\b)(?:\\w+ ){0,2}?(?:instead of|not|rather than|out of) (?:the )?\\d+\\b'),  # Only received 6 after paying for 10; only got 3 Instead of 4
    ('not_as_described', None,
     '\\b(?:only|just) (?:got|get|received|came with|comes with|contained|contains|sent(?: me)?) (?:a single|three|four|five|six|seven|eight|nine|ten|[3-9]|\\d\\d+)\\b(?! ?%| percent| channels?| stations?)'),  # Only received 3 of 6; only got 6 screen protectors
    ('not_as_described', None,
     "\\b(?:do ?n'?t|do not|did ?n'?t|did not|does ?n'?t|does not|didnt|dont|doesnt) (?:even |really |quite |exactly )?(?:match|look (?:anything |at all |a thing )?like|resemble) (?:the |what |what'?s |its |it'?s |their |in the |on the |any of the |up (?:to|with) the )?(?:\\w+ ){0,3}?(?:pic|pics|pictures?|pictured|photos?|images?|description|described|listing|advertised|advertisement|ad|website|shown|online|display|design|model|sample)\\b"),  # didn't match the photo; don't look like the picture
    ('beauty_fill', 'Beauty_and_Personal_Care',
     '\\b(?:half|1/2|partially|barely|quarter|1/4|1/3|3/4|three quarters|2/3|two thirds|not even half|only half|less than half|only partially|not completely|not all the way|hardly) (?:full|filled|empty)\\b|\\bfilled (?:only )?(?:half|halfway|1/2|part ?way|partially)\\b|(?<!till the )(?<!until the )(?<!til the )\\b(?:came|arrived|showed up|received an?|bottle|tube|container|can|box|package|one) (?:was |were |is |came |arrived )?(?:opened and |completely |totally |practically |nearly |almost |basically |literally |virtually |freaking |mostly )?empty\\b(?! (?:promises?|claims?|the|it|out|my|your|stomach|after|within|in (?:a|one|two|\\d+)|so fast|fast|quick|quickly|space))|\\b(?:jar|it) (?:was|came|arrived) (?:completely |totally |practically |nearly |almost |basically |literally |virtually |mostly )?empty\\b(?! (?:after|within|in (?:a|one|two|\\d+)|so fast|fast|quick|quickly))(?<!until it was empty)|\\bjar is (?:almost|nearly|practically|basically|half|mostly) empty\\b|\\bit is (?:practically|basically|virtually|completely) empty\\b|\\bnothing (?:was |is )?(?:in|inside) (?:it|the (?:bottle|tube|jar|container|box|package|can))\\b'),  # Bottle was half full; Came empty
    ('not_as_described', 'Electronics',
     '\\bnot (?:really |actually |truly |even |at all )?(?:waterproof|water[- ]?resistant|weather[- ]?proof|wireless|universal|backlit|anti[- ]?glare|noise[- ]?cancell?ing|rechargeable|4k|1080p|shielded|magnetic|dimmable|usb[- ]?c|a fast charger|fast charging|touch ?screen|hd)\\b'),  # NOT Waterproof; Not anti-glare
    ('not_as_described', 'Home_and_Kitchen',
     '\\b(?:smaller|shorter|thinner|narrower) th[ae]n (?:\\w+ ){0,3}?(?:thought|anticipated|imagined|it says|stated|says|described|advertised|listed|claimed|they claim|it looked|it appears|appears)\\b|\\bnot (?:the )?(?:size|length|width|dimensions?|measurements?|height|weight|thickness) (?:\\w+ ){0,2}?(?:stated|listed|advertised|described|claimed|claim|says|shown)\\b'),  # much smaller than I thought; Not the size advertised
    ('fit', None,
     "\\b(?<!pieces )(?<!piece )(?<!parts )(?<!batteries )(?<!battery )(?:do ?n[o']?t|do not|would ?n[o']?t|would not|could ?n[o']?t|ca ?n[o']?t|cannot|wo n't|will not|barely|hardly|never) (?:even )?fits?\\b(?! together| in the wrong| into each| in multiple| well together| many| much| a lot| anything)|\\b(?:none|not one|neither) (?:of (?:\\w+ ){1,3})?(?:would |will |could )?fits?\\b(?! together| in\\b| into| right| properly| correctly)|\\bnot (?:big|large|wide|long|small|tall|deep) enough\\b(?! to (?:push|support|hold up))|\\bpoor fit\\b|\\bfits? (?:\\w+ )?poorly\\b"),  # Puzzles don't fit; none of my puzzles would fit
    ('fit', 'Clothing_Shoes_and_Jewelry',
     "\\bfits? (?:more )?like an? (?:\\w+ )?(?:small|medium|large|x+l|xs|\\d+x?|child|kid|toddler|junior|tent|sack|bag|dress|crop|sausage)\\b|\\bmore like an? (?:\\w+ )?(?:small|medium|xs|x+l|size \\d+|\\d+x)\\b|\\b(?:would|might|could|may|will|it|they|these|that) fit(?:s|ted)? (?:my |a |an )(?:\\w+ )?(?:child|kid|toddler|\\d+ ?-?(?:year|yr)|daughter|son|granddaughter|grandson|niece|nephew|doll|barbie|teen|teenager|baby|infant)\\b|\\b(?:ill[- ]?fitting|poor(?:ly)? fit(?:ting)?|terrible fit|horrible fit|bad fit|awful fit|weird fit|odd fit|strange fit|not a (?:good|great) fit|bad(?:ly)? fitting|(?:did ?n'?t|do ?n'?t|not happy with|hate|hated|dislike[d]?) (?:like )?(?:the |how it |how they |the way (?:it|they) )fit(?:s|ted)?|fit (?:is|was) (?:not|way|very|so|too|horrible|strange|odd|poor)|fits? (?:weird|odd|funny|strange|horribl[ey]|terribl[ey]|awful|poorly|bad|badly|wrong|awkward)(?:ly)?)\\b"),  # fits like a small; Horrible fit
    ('fit', 'Clothing_Shoes_and_Jewelry',
     "\\b(?:ran|run|running|fits?|fitted|sized|cut|come|came|comes) (?:a (?:little|bit|tad|lot) |a little bit |very |way |really |much |so |super |extremely |quite |pretty |kinda |kind of |somewhat |too |to |slightly |rather |on the |more |extra |at least (?:\\w+ )?(?:sizes? )?)*(?:small|smaller|large|larger|big|bigger|tight|tighter|snug|loose|looser|narrow|narrower|baggy|short|shorter|huge|tiny|oversized|boxy)\\b(?<!came loose)(?<!come loose)(?<!comes loose)|\\b(?:do ?n[o']?t|doesnt|didnt|dont|would ?n[o']?t|would not|could ?n[o']?t|can'?t|cannot|never|barely|hardly) (?:even |really |quite )?(?:fit|fits|get (?:it|them|these|this|my \\w+|(?:my|his|her) \\w+ \\w+) (?:on|in|into|over|up|around|through|past|zipped|buttoned|closed))\\b"),  # Ran small; They don't fit
    ('fit', 'Clothing_Shoes_and_Jewelry',
     "\\b(?:tight|snug|loose|narrow|baggy|short|long|big|small|large|wide|huge|roomy) (?:in|around|across|at|on|through|thru) (?:the |my )?(?:waist|hips?|chest|bust|shoulders?|arms?|sleeves?|legs?|thighs?|calf|calves|ankles?|toes?|toe box|heels?|neck|crotch|butt|stomach|belly|middle|top|bottom|torso|length|width|arch|foot|feet|wrists?|cups?|band|rise|inseam|straps?|shaft|bust area|chest area|midsection|armpits?|arm ?holes?|neckline|collar)\\b|\\b(?:waist|hips?|chest|bust|shoulders?|arms?|sleeves?|legs?|thighs?|calf|calves|ankles?|toes?|toe box|heels?|neck|crotch|butt|stomach|belly|middle|top|bottom|torso|length|width|arch|foot|feet|wrists?|cups?|band|rise|inseam|straps?|shaft|bust area|chest area|midsection|armpits?|arm ?holes?|neckline|collar) (?:is|are|was|were|area is|area was) (?:way |very |so |too |really |a (?:bit|little) |much |extremely |super |kinda |huge|tiny)?(?:short|long|tight|loose|narrow|wide|big|small|huge|large|baggy|tiny)\\b|\\b(?:not|isn'?t|aren'?t) (?:long|wide|big|large|tall|roomy|deep) enough\\b|\\b(?:too|very|so|way) (?:low|high)[- ]?(?:cut|waisted|rise)\\b"),  # snug in the chest; neck is tight
    ('fit', 'Clothing_Shoes_and_Jewelry',
     "\\b(?:order(?:ed)?|buy|bought|get|got|go|went|need(?:ed)?|purchase[d]?|should have (?:ordered|gotten|bought|taken)|taken) (?:a |an |one |two |three |1 |2 |3 |at least (?:one |two |1 |2 |a ))?(?:full |whole |half )?sizes? (?:larger|bigger|smaller)\\b|\\b(?:\\d|one|two|three|a|half a|several|couple) sizes? (?:too |to )?(?:small|smaller|big|bigger|large|larger)\\b|\\bsiz(?:e|es|ed|ing) (?:is|are|was|were|runs?|ran) (?:way |very |too |so |a (?:bit|little) )?(?:off|small|smaller|large|larger|big|wrong|incorrect|inaccurate)\\b|\\bsiz(?:e|es|ing) (?:is|are|was|were|is not|isn'?t|aren'?t|not) (?:not )?(?:correct|true|accurate|right|usa?)\\b(?<!is correct)(?<!is true)(?<!is accurate)(?<!is right)(?<!was correct)(?<!was true)(?<!was accurate)(?<!was right)(?<!are correct)(?<!are true)(?<!are accurate)(?<!are right)|\\bnot (?:the )?(?:correct|right|true|accurate|usa?|american) siz(?:e|es|ing)\\b|\\b(?:mis-?sized|not sized|sized (?:wrong|incorrectly|for)|(?:asian|chinese|china|junior|juniors|kids?|child(?:ren)?'?s?) siz(?:e|es|ed|ing))\\b|\\b(?:normally|usually|typically|always) (?:wear|take|am|buy|get|order) (?:a |an |size )?(?:size )?(?:\\w+ )?(?:and|but|so|,)"),  # Size not accurate; 2 sizes smaller than average
    ('fit', 'Clothing_Shoes_and_Jewelry',
     "\\b(?:is|are|was|were|it's|they're|its|these things are|things are) (?:way |so |just |absolutely |freaking |really |very )?(?:huge|humongous|enormous|gigantic|massive|ginormous)\\b|\\b(?:wa{2,}y+|way{2,}|so{3,}|to{3,}) +(?:too+ +)?(?:small|big|large|tight|short|long)\\b|\\b(?:way|far|much) +too{2,} +(?:small|big|large|tight|short|long)\\b|\\bto  +(?:small|big|large|tight|short|long)\\b|\\btoo  +(?:small|big|large|tight|short|long)\\b"),  # It's huge; sooooooo small
    ('packaging', None,
     "\\b(?:came|arrived|received|showed up|delivered|shipped|got it) (?:(?!and\\b)\\w+ ){0,2}?(?:unsealed(?! seams?| edges?)|not sealed|un-sealed|already opened?|opened|open\\b(?! (?:to|and close|the|up|it|box))|unwrapped|with no seal|without (?:a |any |the )?(?:safety )?seal|unboxed|with no box|without (?:a |the )?box)\\b|\\b(?:box|package|bag|bottle|jar|container|item|product|it|lid|cap|tube|one|packaging) (?:was|were|had been|came|arrived) (?:already |previously |clearly |not only )?(?:opened|open|unsealed)\\b(?! (?:to|and close|the|up|it|by me|box|for|(?:in|at|on) the (?:back|sides?|front|chest|bottom|top)))|\\b(?:was ?n[o']?t|was not|is ?n[o']?t|were ?n[o']?t|were not|not|never) (?:even )?(?:factory )?sealed\\b(?! (?:well|tight|properly|correctly))|\\b(?:safety |protective |factory |inner |foil )?seal (?:\\w+ ){0,2}?(?:was|were|is|had been|been) (?:\\w+ )?(?:broken|missing|open|opened|removed|punctured|peeled|off|gone|tampered|not there|not intact)\\b|\\b(?:missing|without|lacked|lacking|did ?n[o']?t have|had no|has no|there was no|there is no|there's no|came with no) (?:a |an |any |the |its )?(?:safety |protective |factory |inner |foil |plastic )?seal\\b|\\b(?:boxe?s?|package|packaging|container|carton|bag|envelope) (?:\\w+ ){0,2}?(?:was|were|is|came|arrived|looked|got) (?:\\w+ ){0,2}?(?:beat up|beaten up|busted|dented|smashed|squished|squashed|wet|soaked|ripped open|torn open|destroyed|mangled|banged up|in (?:bad|poor|terrible|rough) (?:shape|condition))\\b|\\b(?:poor|bad|terrible|horrible|awful|lousy|shoddy|inadequate|insufficient) packaging\\b|\\b(?:packaged|packed|wrapped) (?:very |so |really |extremely )?(?:poorly|badly|terribly|horribly)\\b|\\bnot (?:packaged|packed|wrapped) (?:well|properly|securely|correctly)\\b|\\bno bubble wrap\\b"),  # Came opened; received the box unsealed
    ('packaging', None,
     "(?<!\\bin )(?<!\\bin the )(?<!\\bof the )(?<!manufactures )(?<!manufacturer's )\\b(?:box|package|packaging|boxes)(?! spring) (?:(?!not\\b|after\\b)\\w+ ){0,3}?(?:beat(?:en)? up|dented|messed up|in bad shape|in rough shape|destroyed|mangled|banged up|damaged|smashed|crushed)\\b"),  # Box was so messed up; Package came beat up
    ('shipping', None,
     "\\b(?:came|arrived|received|recieved|sent(?: me)?|got|looked|clearly|obviously|definitely|appears?|appeared) (?:a |an |already |clearly |obviously |previously |definitely |pre-?|to be |to have been |like (?:it|they) (?:was|were|had been|have been) )*(?:used|pre-?owned|second ?hand|returned|re-?packaged|re-?sold|previously worn|already worn)\\b(?! (?:to|it|them|for|once|twice|by me|in|on|with|a|the|this|these|my|out|as|only|one|two|three|\\d|at|around|about|under|over|maybe|several|many|a few|every|daily|all))(?<!got returned)(?<!received returned)(?<!recieved returned)|\\b(?:not|isn'?t|wasn'?t|weren'?t|aren'?t) (?:brand[- ])?new\\b|\\b(?:someone|somebody) (?:else )?(?:had |has )?(?:already )?(?:worn|returned|wore|used)\\b|(?<!would )(?<!n't )(?<!not )(?<!never )\\b(?:(?:had|has|have) (?:clearly |obviously |already |previously |definitely )?been (?:worn|used|opened)|had (?:clearly |obviously |already |previously |definitely )?been returned)\\b(?! (?:to|for|once|twice|in|on|with|much|a|an|only|by me|about|maybe|\\d|one|two|three|several|many|every))|(?<!\\bi )(?<!\\bwe )\\bpreviously (?:worn|returned|used|opened|owned)\\b|\\bsomeone else'?s\\b(?! (?:design|idea|review|problem|fault))|\\bused (?:shoes?|shirt|pair|boots?|watch|dress|pants|socks|merchandise|goods|clothes|clothing)\\b|\\bas if (?:it|they) (?:was|were|had been) (?:used|worn|returned)\\b"),  # Product came used; had already been worn
    ('shipping', None,
     '\\bordered\\b(?! and (?:received|got)\\b)[^.!?]{0,40}?\\b(?:but|and|yet|only to|instead)\\b[^.!?]{0,15}?\\b(?:received|recieved|got|was sent|they sent|were sent|sent me)\\b(?! (?:wet|hot|cold|worse|stuck|sick|home|at the same|(?:it|them) (?:on|at|right|today|yesterday|within|\\d|,|not)|on|within|the same|both)\\b)|\\b(?:received|recieved|got|sent(?: me)?|was sent|were sent) (?:a |an |the |two |2 )?(?:completely |totally |entirely )?(?:different|incorrect|random) (?:item|product|size|sizes|colou?r|colou?rs|style|one|thing|shirt|dress|shoe|shoes|pair|brand|model|earrings?|pants?)\\b|\\bmissing (?:\\d+|two|three|four|five)\\b|\\b(?:only|just) (?:received|recieved|contained?|sent) (?:\\d+|one|two|three|half|a single)\\b(?! (?:star|problem|issue|complaint|thing|chance|week|month|day|year|wear|use))|\\bwrong (?:size|colou?r|shoe|shoes|shirt|style|dress|pair|sizes) (?:was |were )?(?:sent|shipped|delivered|received)\\b|\\b(?:sent|shipped|received|got|delivered|mailed) (?:me |us )?(?:the |a |an )?(?:wrong|incorrect)\\b(?! (?:time|info|information|tracking))|\\bincompleto\\b|\\b(?:two|2|both) (?:left|right) (?:shoes?|feet|foot|boots?|gloves?|sandals?|slippers?|ones)\\b|\\b(?:no|without) (?:the )?(?:shirt|top|bottoms?|belt|pants|hat|shorts|skirt|necklace|earrings?|socks|mask|gloves) (?:included|came|was|were|in the)\\b|\\bwrong delivery\\b|\\bme (?:lo |la |los |las )?(?:enviaron|mandaron)\\b|\\bnot (?:the|what) (?:\\w+ )?(?:i|we) ordered\\b|\\border (?:was|is) (?:not complete|incomplete|wrong|incorrect)\\b'),  # Ordered small and received XXL; Only received 6 pcs
    ('shipping', None,
     '\\b(?:took|takes|taking|taken) (?:forever|so long|too long|way too long|a long time|(?:over |almost |about |more than |nearly |like )?(?:\\d+|a|an|one|two|three|four|five|six|several|a few|a couple(?: of)?) (?:weeks?|months?|days)) to (?:arrive|come(?! up)|came|ship|be delivered|deliver|get here|get to me|receive)\\b|\\b(?:arrived|came|received|recieved|delivered)(?: it| them| this)? (?:with (?:a |an |some |several |lots of |multiple |various |\\w+ )?(?:stains?|snags?|dirt|marks?|spots?|scratch(?:es)?|scuffs?|mold|mildew|pulls?)|stained|dirty|filthy|scratched|soiled|damp|wet|moldy|scuffed|chipped|dented|banged up|crushed|smashed|smooshed|squished|in (?:bad|poor|terrible|horrible|used) (?:condition|shape))\\b|\\b(?:stain|stains|stained|dirty|scuffed|scratched|chipped|dusty|snags?) (?:when|upon|on) (?:it |they |i )?(?:arriv\\w+|receiv\\w+|opened|delivery|got)\\b|\\b(?:had|has|with) (?:a |an |some |several |multiple |various |yellow |dark |brown |black |\\w+ )?(?:stains?|dirt|scuffs?|scuff marks?) (?:on|all over)\\b|\\bslow (?:shipping|delivery)\\b|\\b(?:shipping|delivery) (?:was|is|were) (?:very |so |really |extremely |super |too |way too )?(?:slow|long|late|terrible|horrible|awful|delayed)\\b'),  # came with a stain; Arrived dirty
    ('shipping', None,
     "\\bsomeone(?: else)?'?s? (?:return|returned)\\b|\\b(?:previous(?:ly)?|prior|an obvious|obviously a|clearly a|customer|somebody'?s?) return(?:ed)?\\b(?! (?:policy|window|label|it|this|them|for|the|and|my|or))|\\bwas a return\\b(?! for me)|\\b(?:looked|looks|appears?|appeared|seems?|seemed|came|arrived|received) (?:like it (?:was|had been|has been) |to (?:be|have been) |it )?(?:already |previously |clearly |obviously |definitely |pre[- ]?|half[- ]|partially |partly |slightly |gently |heavily )?used\\b(?! (?:to|it|this|them|these|for|by|with|on|as|in|the|a|my|up|once|twice|every|only|just|according|correctly|properly|daily|regularly|sparingly|alone|together|after|when|if|since|at|and (?:it|i|then)|too|so much|very|quickly|all|more|less|per|much))|\\b(?:had (?:already |previously |clearly |obviously |definitely )?|(?:has|have) (?:previously |clearly |obviously |definitely ))been used\\b(?! (?:to|for|by me|much|once|twice|a few|only|in|on|with|as|more|very|that))|\\b(?:was|is|were) (?:already |previously |clearly |obviously |definitely |pre[- ]?|partially |partly |heavily )used\\b|\\bhalf (?:gone|used)\\b|\\b(?:package|parcel|order|delivery|item|box|it|mine|they|shipment) (?:\\w+ ){0,2}?(?:was|got|were|been) stolen\\b|\\bstole my (?:package|order|box|item)\\b|\\b(?:i |we )?(?:did ?n[o']?t|did not) order(?:ed)? (?:this|that|these|it)\\b(?! (?:from|again|for|because|on|in|at))|\\bno (?:lo )?recib[ií]\\b|\\bnunca lleg[oó]\\b|\\bno (?:me )?(?:ha )?llegad?[oó]\\b"),  # Received someone else's return; looked used
    ('shipping', None,
     "\\b(?:looks?|looked|appears?|appeared|seems?|seemed) (?:to be |to have been |like (?:it |they )?(?:was |were |had been |has been |have been |is |are )?|very |pretty |really |already |previously )*(?:used|second ?hand|pre-?owned|re-?packaged|returned)\\b(?! (?:to|for|in|on|with|by|as)\\b)|\\b(?:sent|sold|shipped|gave|got|received|given|sending|selling) (?:me |us |you )?(?:a |an |the )?(?:used(?! (?:to|for|it|in|on|by|with|the|this|my|a)\\b)|returned|second ?hand|pre-?owned|re-?packaged|previously (?:owned|opened|used)) \\w+|\\b(?:was|is|were) (?:not|n't) (?:brand )?new\\b(?! (?:technology|tech|to|idea|concept))|\\b(?:wasn'?t|isn'?t|weren'?t) (?:brand )?new\\b(?! (?:technology|tech|to|idea|concept))|\\bsomeone(?: else)?'?s? return(?:ed)?\\b|\\bsold as new\\b"),  # Looks used; received a used one
    ('shipping', None,
     '\\b(?:damaged|broken|cracked|dented|chipped|scratched|bent|scuffed) (?:on|upon|at|when|during|in) (?:arrival|delivery|arrived|received|receipt|shipping|shipment|transit)\\b|\\b(?:arrived|came|received (?:it|them|this)?|showed up|delivered|shipped|come) (?:\\w+ ){0,3}?(?:dented|scratched|chipped|scuffed|scraped|damaged|dirty|stained)\\b'),  # damaged upon arrival; came dented on one side
    ('shipping', None,
     '(?<!though )(?<!because )(?<!after )(?<!since )(?<!when )(?<!once )(?<!if )\\b(?:looks?|looked|appears?|seems?|got|received|sent(?: me)?|came|arrived|it was|they were|this is|is clearly|was clearly|were clearly) (?:a |an |like (?:it |they )?(?:was|were|had been|has been|have been) |to have been )?used\\b(?! (?:to|for|it|this|them|in|on|with|as|by|once|twice|the|my|a|only|just|and i|at|every|daily|very|when|before|after|more|less|much|properly|correctly|up|again|many|several|two|three|\\d))|\\bhad (?:clearly |obviously |definitely |already )?been used\\b(?! (?:to|for|in|on|with|as|by|once|twice|only|just|\\d))'),  # Bought new got used; looked used
    ('shipping', None,
     '\\b(?:received|recieved|shipped|sent|delivered) (?:(?!not\\b)\\w+ ){0,2}?damaged\\b|\\bdamaged (?:product|item|goods|merchandise)\\b|\\b(?:look(?:s|ed)?|seem(?:s|ed)?(?: to be)?|appear(?:s|ed)?(?: to be)?) (?:like (?:it|they) (?:was|were|had been) )?used\\b|\\bsecond[- ]hand (?:item|product|goods)\\b|\\bre-?sealed\\b|\\b(?:must have been|clearly|obviously|definitely) a (?:return|returned item)\\b|\\bsent (?:me )?(?:a |the )?(?:completely |totally )?different\\b'),  # this product was shipped damaged; Looked used
    ('shipping', None,
     '\\bordered (?!and (?:received|got)\\b)(?:\\w+ ){0,5}?(?:and |but )?(?:got|received|was sent|they sent|were sent|it came|what came|what arrived)\\b'),  # Ordered a full size and got a twin size; ordered brown wood and received a white plastic c
    ('shipping', None,
     "\\b(?:did ?n[o']?t|did not|have ?n[o']?t|never|have not|didnt|havent|still have ?n'?t) (?:even |ever |yet )?(?:got|get|gotten|receive|received|recieve|recieved) (?:the |this |my |any |these |an? )(?:item|items|product|products|order|package|parcel|shipment|delivery|shoes?|shirts?|dress|watch|ring|necklace|purchase|merchandise)\\b|\\bno recib[ií]\\b|\\bnunca (?:me )?(?:lleg[oó]|recib[ií])\\b|\\bno (?:me )?lleg[oó]\\b(?! (?:mis expectativas|como|sellado|bien|a tiempo))|\\b(?:was|were|is|are|product) not receive[dr]?\\b|\\bwhere is my (?:order|package|item|product|stuff|shipment|purchase)\\b|\\b(?:was|were|it|they|item|order|package|product) never (?:showed up|shipped|delivered)\\b|\\bnever shipped\\b|\\b(?:says|said|shows|marked|listed)(?: it was| as)? delivered\\b|\\bdon'?t think it ever came\\b|\\bnever (?:came(?! (?:out|off|on|back|up|down|close|clean|apart|loose|together|with|to (?:temp|life)|in handy))|arrived|showed up)\\b"),  # I did not get the item; No recib? mi pedido
    ('shipping', None,
     '\\b(?:received|arrived|came|delivered|got here|showed up|shipped) (?:it |them )?(?:\\w+ )?(?:late|after the (?:date|event|party|holiday))\\b|\\b(?:delay(?:ed)? (?:in )?(?:receiving|delivery|shipping|shipment|getting)|slow (?:delivery|shipping|delivering|to (?:ship|arrive|deliver))|took (?:forever|too long|so long|weeks|months|over \\w+ (?:weeks|months)|a (?:long time|month)) to (?:arrive|get here|ship|be delivered|deliver|receive|come))\\b|\\b(?:received|got|sent|shipped) (?:me )?an? empty (?:box|package|envelope|bag|container|case)\\b|(?<!thought the )(?<!like the )\\b(?:box|package|envelope|bag|container) (?:was|came|arrived) empty\\b|\\bempty (?:box|package|envelope)\\b'),  # Received an empty box; took forever to arrive
    ('shipping', None,
     '\\b(?:received|was sent|were sent|sent me|shipped me|they sent|i was shipped)\\b[^.!?]{0,45}\\binstead\\b(?! of (?:the )?(?:\\d+|one|two|three|four|five|six|ten|twelve|a dozen)\\b)(?! of (?:using|buying|getting|going|the usual|my usual|none|zero|one star|1 star|like|giving))|\\b(?:delivered|sent|shipped) to (?:the |a )?(?:wrong|another|different|someone else|my neighbor)\\b|\\bwrong (?:address|house|shade|colou?r|flavor|kind|type|style|brand|version)\\b(?! (?:for|on) (?:me|my))'),  # received the conditioner instead; was sent an orbeez peace sign instead
    ('shipping', None,
     '(?<!thought the )(?<!thought )\\b(?:empty (?:package|box|envelope)\\b|(?:package|box|envelope) (?:was |arrived |came )?(?:totally |completely )?empty\\b)'),  # EMPTY PACKAGE!; Box arrived EMPTY
    ('price', None,
     "\\bnot (?:really |even |at all )?worth (?:the |that |this |it for the )?(?:price|cost|\\$|\\d+(?![\\d\\- ]*(?:hours?|hrs?|minutes?|mins?|days?|weeks?|stars?|coats?|trips?))|dollars?)|\\b(?:price|cost) (?:is|was) (?:a (?:little|bit) |way |too |very |so |much too )?(?:high|steep|much|ridiculous|outrageous)\\b(?! (?:cheaper|lower|better|less|more|higher))|(?<!expecting )\\b(?:too|way too|to|still too|is too) much (?:money )?for (?:what|a|an|the|this|such|these|something)\\b(?![^.!?]{0,40}\\bto handle\\b)|(?<!ok )(?<!okay )(?<!good )(?<!fine )(?<!much )\\bfor (?:the|this|that) price\\b(?![^.!?]{0,25}(?:should ?n[o']?t|can ?n[o']?t|could ?n[o']?t|would ?n[o']?t) (?:expect|complain))[^.!?]{0,40}\\b(?:expect(?:ed)?|better|more)\\b|\\b(?:pricey|expensive|costly) for (?:what|the|such|a)\\b|\\bwouldn'?t pay (?:more than )?\\$?\\d+|\\bhigh(?:ly)? priced\\b"),  # price was a little high; For the price I was expecting more
    ('price', None,
     "\\b(?:paid|pay|paying|charg\\w+|spent) (?:way |far |much )?too much\\b(?! (?:attention|time))|\\b(?:way |far |much )?too much (?:money )?for (?:what|this|such)\\b|\\bnot (?:even )?worth (?:\\$ ?\\d+|\\d+ ?(?:dollars|bucks|\\$))|\\bhigh(?:ly)? priced\\b|\\bprice (?:is|was) (?:too |way too |very |so |a bit |much too )?(?:high|ridiculous|outrageous|crazy|insane|steep)\\b|\\b(?:too|very|way too|so) pricey\\b|\\bpricey for\\b|\\b(?:expensive|costly|a lot of money) for (?:what|the|a|such|something|how)\\b|\\b(?:to+|way to+) expensive\\b|\\bfor the (?:price|money|cost)[, ]+(?:i |you |we |it )?(?:would |should |'d )?(?:expect|think)"),  # paid too much; price is too high for the size
    ('price', None,
     "\\b(?:was ?n'?t|is ?n'?t|are ?n'?t|were ?n'?t|not|hardly|barely) worth (?:the |that |this |its |it'?s |their |my |over |about |even )*(?:\\w+ )?(?:price|cost|\\$ ?\\d+|\\d+ (?:dollars|bucks))\\b|\\bprice (?:is |was )?(?:too|to|way too|way to|so|very|extremely) (?:high|much|hight|steep)\\b|\\b(?:pricey|pricy|expensive) for (?:what|such|a|the|how)\\b|\\bover ?-?charging\\b"),  # wasn't worth the price; price is too high
    ('price', None,
     '\\b(?:paid|pay|paying|charged?|charging) (?:way |far |much |waaay )?to+ much\\b(?! attention)|(?<!quality )(?<!value )\\bover[- ]price\\b|\\b(?:expensive|pricey|pricy|costly) for (?:what|a|the|such|how|this|just|one|something)\\b(?! customers)|\\bto+ (?:much|high) (?:of a price|for (?:what|this|such))\\b|\\bnot worth \\$?\\d+(?![\\d\\- ]*(?:hours?|hrs?|minutes?|mins?|days?|weeks?|stars?|coats?|trips?))|\\bnot worth (?:even )?half\\b|\\bprice (?:is|was) (?:way |far |much )?(?:too|to) (?:high|much|steep|expensive)\\b|\\bprice (?:is|was) (?:ridiculous|outrageous|absurd)\\b'),  # I paid to much for this item; Very expensive for what it is
    # ---- added after the Dec 2026 audit of changed labels ----
    ('defect', 'Electronics',
     "\\brefus(?:es|ed) to (?:charge|turn on|power on|connect|pair|work|boot)\\b|\\b(?:would ?n[o']?t|wo ?n[o']?t|does ?n[o']?t|did ?n[o']?t) (?:allow|let) (?:the |my )?(?:cable|plug|cord|connector) (?:to )?(?:plug|go|fit) in\\b|\\b(?:connector|port|jack) (?:was|is) (?:improperly|incorrectly|badly) (?:positioned|aligned|soldered|installed)\\b|\\b(?:it )?burn(?:ed|t|s) (?:out )?(?:my|the|our) (?:hard ?drive|drive|motherboard|board|battery|port)\\b"),  # refuses to charge; It burned my hard drive
    ('defect', 'Electronics',
     "\\b(?:will|would|wo|does|did) ?n[o']?t (?:take|accept|hold) (?:a )?(?:re)?charge\\b|\\b(?:will|would) not (?:take|accept) (?:a )?(?:re)?charge\\b|\\b(?:sound|audio|music) (?:only )?(?:comes?|came|plays?|works?) (?:out of|through|in|from) (?:only )?one (?:ear|side|speaker)\\b|\\bonly (?:came|comes|works?) (?:out of|through|in) one (?:ear|side)\\b|\\b(?:counts?|goes|went|reads?) backwards?\\b"),  # would not take a recharge; only came through one ear
    ('defect', 'Home_and_Kitchen',
     "\\b(?:will|would|wo|does|did) ?n[o']?t (?:take|accept|hold) (?:a )?(?:re)?charge\\b|\\b(?:will|would) not (?:take|accept) (?:a )?(?:re)?charge\\b|\\b(?:counts?|reads?) backwards?\\b|\\b(?:start(?:s|ed)? to |began to )?melt(?:s|ed|ing)? (?:the )?(?:coating|handle|lining|palm)\\b|\\bburn(?:ed|t|s) (?:right )?through (?:it|the \\w+)\\b"),  # counts backward; start to melt the coating
    ('defect', 'Clothing_Shoes_and_Jewelry',
     '\\b\\d+ (?:mins?|minutes|hours?) (?:slow|fast|behind)\\b'),  # watch is 5 mins slow
    ('fit', 'Clothing_Shoes_and_Jewelry',
     "\\bsize (?:was|is|were) (?:not|n't|nowhere) (?:even )?close\\b|\\bsize was ?n't (?:even )?close\\b|\\b(?:felt|feels) like an? (?:x*-?small|medium|large|x+l|size \\d+|kids?|child)\\b|\\bsize (?:is|was|runs) (?:much |way |a lot )?(?:smaller|bigger|larger) than\\b|\\bso (?:wide|big|loose|large) (?:that )?i (?:can ?not|can'?t|could ?n'?t) keep them on\\b"),  # Size was not even close; felt like a Medium
]


def _compile_extra():
    groups = {}
    for ctype, dept, pattern in EXTRA_PATTERNS:
        groups.setdefault((ctype, dept_key(dept) if dept else None), []).append(pattern)
    return [(ctype, dk, _rx(*pats)) for (ctype, dk), pats in groups.items()]


EXTRA = _compile_extra()
# Beauty fill level ("half empty", "bottle was empty"); see classify(), shipping step
BEAUTY_FILL = [rx for ctype, dk, rx in EXTRA if ctype == "beauty_fill"][0]
# Same patterns, looked up by type: {type: [(department key or None, regex), ...]}
EXTRA_BY_TYPE = {}
for _ctype, _dk, _extra_rx in EXTRA:
    EXTRA_BY_TYPE.setdefault(_ctype, []).append((_dk, _extra_rx))

# --------------------------------------------------------------------------
# failure_days: "after 2 weeks" -> 14
# --------------------------------------------------------------------------
NUM_WORDS = {
    "a": 1, "an": 1, "one": 1, "single": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "fifteen": 15, "eighteen": 18, "twenty": 20,
    "thirty": 30, "couple": 2, "a couple": 2, "a couple of": 2, "couple of": 2,
    "few": 3, "a few": 3, "several": 4, "half a": 0.5, "a half": 0.5,
}
UNIT_DAYS = {"minute": 0, "hour": 0, "day": 1, "night": 1, "week": 7,
             "month": 30, "year": 365, "yr": 365, "mo": 30}
_NUM = r"(?P<num>\d+(?:\.\d+)?|half a|a couple(?: of)?|couple(?: of)?|a few|few|several|an?|one|single|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|eighteen|twenty|thirty)"
_UNIT = r"(?P<unit>minute|hour|day|night|week|month|year|yr|mo)s?"
_LEAD = r"(?P<lead>after|within|in|only|just|lasted|last(?:s|ed)? (?:only |about |maybe |less than |barely )?|less than|under|about|around|nearly|almost|over|barely|for|took|bought (?:it|them|this)|had (?:it|them|this)|owned (?:it|them))"
DURATION = re.compile(
    r"\b" + _LEAD + r"\s+(?:about |around |only |just |maybe |less than |over |almost |nearly |roughly |like |the first )?" + _NUM + r"\s*-?\s*" + _UNIT + r"\b"
    r"|\b" + _NUM.replace("num", "num2") + r"\s*-?\s*" + _UNIT.replace("unit", "unit2") + r"\s+(?:later|after|in|into|of (?:use|using|wear|wearing|ownership)|ago)\b",
    re.I)
DURATION_IGNORE = re.compile(
    r"warrant|return|refund|shipping|deliver|ship|arriv|prime|trial|guarantee|policy|battery life|per |every |a day|each |times? a|brand|customer|loyal",
    re.I)
AGE_OF_PERSON = re.compile(r"\b(?:year|yr|month)s?[- ]old\b", re.I)
INSTANT = [
    (re.compile(r"\b(?:dead on arrival|DOA|out of the box|right away|immediately|never (?:worked|turned on|charged|powered on)|"
                r"first (?:use|time (?:I|we|my|using)|try|charge)|after (?:one|1|a single) (?:use|try|wash)|"
                r"within (?:minutes|hours|seconds)|same day|didn'?t (?:work|turn on) at all|"
                r"(?:wo|do|does|did)n'?t (?:even )?turn on)\b", re.I), 0),
    (re.compile(r"\b(?:the )?(?:next|second) day\b|\bfirst day\b|\bovernight\b", re.I), 1),
    (re.compile(r"\bfirst (?:week|few days|wash|washing)\b|\bafter (?:a|one|the first) wash", re.I), 7),
    (re.compile(r"\bfirst (?:month|few weeks)\b", re.I), 30),
    (re.compile(r"\bfirst year\b", re.I), 365),
    (re.compile(r"\ba year and a half\b", re.I), 545),
]


def _to_number(s):
    s = s.lower().strip()
    if s in NUM_WORDS:
        return NUM_WORDS[s]
    try:
        return float(s)
    except ValueError:
        return None


def extract_failure_days(text):
    """Return days until failure (int) or None."""
    if not text:
        return None
    t = text
    best = None
    for m in DURATION.finditer(t):
        window = t[max(0, m.start() - 25): m.end() + 25]
        if DURATION_IGNORE.search(window):
            continue
        if AGE_OF_PERSON.search(t[m.start(): m.end() + 6]):
            continue
        num = m.group("num") or m.group("num2")
        u = (m.group("unit") or m.group("unit2")).lower()
        lead = (m.group("lead") or "").lower()
        before = t[max(0, m.start() - 15): m.start()].lower() + " " + lead
        if u in ("minute", "hour") and ("last" in before or lead == "for"):
            continue                       # "battery lasts 2 hours" is battery life, not a failure
        n = _to_number(num)
        if n is None:
            continue
        best = (m.start(), int(round(n * UNIT_DAYS[u])))
        break
    inst = None
    for rx, days in INSTANT:
        m = rx.search(t)
        if m and (inst is None or m.start() < inst[0]):
            inst = (m.start(), days)
    cands = [c for c in (best, inst) if c is not None]
    if not cands:
        return None
    return min(cands)[1]


def failure_bucket(days):
    if days is None:
        return "unknown"
    if days < 7:
        return "dead_on_arrival"
    if days < 90:
        return "early"
    if days <= 730:
        return "durability"
    return "wear_out"


# --------------------------------------------------------------------------
# failed_part: canonical part name -> regex. Department lists come first.
# --------------------------------------------------------------------------
P = lambda *w: re.compile(r"\b(?:" + "|".join(w) + r")\b", re.I)
PARTS = {
    "electronics": [
        ("battery", P("batter(?:y|ies)", "battery life")),
        ("charging_port", P("charging port", "usb port", "port", "micro ?usb", "usb-?c", "lightning port")),
        ("charger", P("charger", "charging cable", "charging case", "adapter", "power supply", "power brick")),
        ("cable", P("cables?", "cords?", "wires?", "connector")),
        ("screen", P("screen", "display", "lcd", "touch ?screen", "monitor")),
        ("audio", P("sound", "audio", "speakers?", "volume", "static", "crackl\\w*", "bass")),
        ("microphone", P("mic", "microphone")),
        ("earbud", P("ear ?buds?", "left (?:ear|side|bud)", "right (?:ear|side|bud)", "ear ?pieces?")),
        ("headband", P("headband", "ear ?cups?", "ear ?pads?")),
        ("connectivity", P("bluetooth", "wi-?fi", "pairing", "connection", "signal", "reception")),
        ("camera", P("camera", "lens")),
        ("button", P("buttons?", "power button", "keys?", "keyboard", "switch")),
        ("storage", P("sd card", "hard drive", "ssd", "drive", "memory", "flash drive")),
        ("hinge", P("hinges?")),
        ("case", P("case", "cover", "housing", "shell")),
        ("remote", P("remote")),
        ("fan", P("fans?")),
        ("light", P("bulbs?", "leds?", "lights?")),
        ("power", P("power", "turn on")),
    ],
    "home": [
        ("handle", P("handles?", "knob")),
        ("lid", P("lids?", "cap", "top")),
        ("seal", P("seals?", "gaskets?", "o-?ring")),
        ("pump", P("pump", "sprayer", "dispenser")),
        ("motor", P("motor")),
        ("blade", P("blades?")),
        ("coating", P("coating", "non-?stick", "teflon", "finish", "enamel", "paint")),
        ("heating_element", P("heating element", "heater", "thermostat", "element")),
        ("switch", P("switch", "buttons?", "dial", "control panel")),
        ("cord", P("cords?", "plug", "cable")),
        ("zipper", P("zippers?", "zips?")),
        ("seam", P("seams?", "stitch(?:ing|es)?")),
        ("glass", P("glass", "carafe")),
        ("hinge", P("hinges?")),
        ("valve", P("valve", "spout", "nozzle", "hose")),
        ("filter", P("filters?")),
        ("leg", P("legs?", "feet", "wheels?", "casters?")),
        ("frame", P("frame", "base", "stand", "shelf", "shelves", "drawers?")),
        ("hardware", P("screws?", "bolts?", "hooks?", "brackets?", "suction cups?", "adhesive")),
        ("battery", P("batter(?:y|ies)")),
        ("fabric", P("fabric", "material", "foam", "filling", "stuffing")),
        ("plastic", P("plastic")),
    ],
    "clothing": [
        ("zipper", P("zippers?", "zips?")),
        ("seam", P("seams?", "stitch(?:ing|es)?", "threads?", "hem")),
        ("sole", P("soles?", "outsole", "insoles?", "heel cap")),
        ("heel", P("heels?")),
        ("strap", P("straps?", "band", "bands", "watch ?band")),
        ("buckle", P("buckles?", "clasps?", "hooks?", "snaps?", "velcro", "closure")),
        ("button", P("buttons?")),
        ("elastic", P("elastic", "waistband", "waist band")),
        ("lace", P("laces?", "shoelaces?")),
        ("stone", P("stones?", "gems?", "rhinestones?", "crystals?")),
        ("plating", P("plating", "plated", "gold color", "finish", "tarnish\\w*", "green")),
        ("chain", P("chains?", "links?")),
        ("lining", P("lining", "pockets?", "hood")),
        ("fabric", P("fabric", "material", "cloth", "knit", "leather")),
        ("battery", P("batter(?:y|ies)")),
        ("watch", P("watch face", "crown", "watch")),
    ],
    "toys": [
        ("pieces", P("pieces?", "parts?")),
        ("battery", P("batter(?:y|ies)", "battery (?:cover|compartment)")),
        ("charger", P("charger", "charging", "usb")),
        ("remote", P("remote", "controller")),
        ("motor", P("motor")),
        ("propeller", P("propellers?", "rotors?", "blades?")),
        ("wheel", P("wheels?", "tires?", "axles?")),
        ("limb", P("arms?", "legs?", "head", "hands?", "feet")),
        ("button", P("buttons?", "switch")),
        ("sound", P("sound", "speaker", "music")),
        ("light", P("lights?", "leds?")),
        ("string", P("strings?", "rope")),
        ("track", P("track", "rail")),
        ("magnet", P("magnets?")),
        ("seam", P("seams?", "stitch(?:ing|es)?", "stuffing")),
        ("plastic", P("plastic")),
    ],
    "beauty": [
        ("pump", P("pump", "dispenser", "sprayer", "spray nozzle", "nozzle", "atomizer", "spray")),
        ("cap", P("cap", "lid", "top")),
        ("bottle", P("bottle", "tube", "jar", "container", "compact")),
        ("applicator", P("applicator", "wand", "sponge", "puff")),
        ("brush", P("brush(?: head)?", "bristles?", "comb")),
        ("blade", P("blades?", "cutter", "foil")),
        ("battery", P("batter(?:y|ies)")),
        ("charger", P("charger", "charging", "charge")),
        ("cord", P("cords?", "plug", "cable")),
        ("heating", P("heat(?:ing)? plates?", "plates?", "heating element", "barrel")),
        ("motor", P("motor", "fan")),
        ("switch", P("switch", "buttons?")),
        ("mirror", P("mirror")),
        ("handle", P("handle")),
    ],
}
GENERIC_PARTS = [
    ("battery", P("batter(?:y|ies)")), ("handle", P("handles?")), ("zipper", P("zippers?")),
    ("lid", P("lids?")), ("pump", P("pump")), ("motor", P("motor")), ("cord", P("cords?", "plug")),
    ("button", P("buttons?")), ("screen", P("screen")), ("strap", P("straps?")),
    ("seam", P("seams?", "stitch(?:ing|es)?")), ("hinge", P("hinges?")), ("wheel", P("wheels?")),
    ("charger", P("charger")), ("blade", P("blades?")), ("pieces", P("pieces?", "parts?")),
]


def find_failed_part(text, department, anchors, max_dist=120):
    """Part named closest to where the failure is described (anchors = spans)."""
    if not text:
        return None
    lists = PARTS.get(dept_key(department), []) + GENERIC_PARTS
    best = None
    for name, rx in lists:
        for m in rx.finditer(text):
            if anchors:
                d = min(min(abs(m.start() - a), abs(m.start() - b)) for a, b in anchors)
            else:
                d = m.start()
            if best is None or d < best[0]:
                best = (d, name)
    if best is None:
        return None
    if anchors and best[0] > max_dist:   # too far from the failure to trust
        return None
    return best[1]


# --------------------------------------------------------------------------
# Main entry point
# --------------------------------------------------------------------------
ARRIVAL_DAMAGE_WORD = re.compile(r"broken|crack(?:ed|s)?|shattered|chipped|dented|bent|smashed|exploded", re.I)
# Screen faults that are part of the same arrival damage ("arrived damaged, lines through the screen")
ARRIVAL_SCREEN_FAULT = re.compile(r"dead pixels?|\b(?:lines?|stripes?)\b.*\b(?:screen|display|panel|tv|monitor|picture)\b", re.I)

# Clothing only: "really baggy", "super small" (elsewhere "super small" is about the listing, not size)
FIT_CLOTHING = _rx(r"\b(?:very|really|way|kind of|super|extremely|so) (?:short|long|loose|baggy|large|big|small|snug|tight)\b(?! (?:time|while|wait|delay|battery|amount|period|distance|term|life|lived|span|to (?:arrive|get|ship|come)))")
# Toys only: puzzle "pieces do not fit (together)" is badly cut pieces, not a size problem
NOT_FIT = _rx(r"(?:does ?n[o']?t|did ?n[o']?t|not|does not|did not|won'?t) fit")
PIECES_BEFORE = re.compile(r"(?:pieces?|parts)(?: that)?(?: do| does| did| will| would)? $", re.I)
TOGETHER_AFTER = re.compile(r" (?:together|correctly|properly|evenly|snug|well)\b", re.I)

# Electronics/toys only: "video not playing", "no sound", "doesn't read the SD card"
# (not "not reading the reviews", "kids won't play with it", "no power cord", "no picture on the box")
_NOT_REVIEWS = r"(?! (?:the |all |any |other |more |these |those |through )*(?:reviews?|instructions|description|fine print|manual|directions|comments|label))"
_NOT_PLAY_WITH = r"(?! (?:with|well with|nice))"
DEFECT_DEVICE = _rx(
    r"\b(?:not|n't|wo ?n[o']?t|does ?n[o']?t|did ?n[o']?t|does not|did not|will not|would not) (?:play" + _NOT_PLAY_WITH + r"|playing" + _NOT_PLAY_WITH
    + r"|read" + _NOT_REVIEWS + r"|reading" + _NOT_REVIEWS + r"|recogni[sz]e|detect|record|load|boot|sync|respond|responding)\b",
    r"\bno (?:sounds?(?! (?:source|card|proof))|audio(?! (?:jack|port|cable|out|input|output))"
    r"|picture(?! (?:of|to|on|for|included|instructions|in the|or (?!sound|audio|video|display|signal)))"
    r"|signal|power(?! (?:cord|cable|adapter|supply|button|brick|strip|outlet|source|switch|plug))|display)\b",
)
# Wigs / extensions only: tangling and matting is a product failure (for shampoo it is not)
TANGLE = _rx(r"\b(?:tangl(?:es|ed|ing|y)|matt(?:ed|ing)|matting)\b")
WIG = _rx(r"\b(?:wigs?|extensions?|hair ?pieces?|bundles?|weave|ponytails?|braids?|synthetic|unit|lace front)\b")
# Outside Clothing, "very small" is about the listing, not about size
# (not "very small print", "tiny bubbles", "my tiny house": the small thing must be the product)
SMALL_NOT_CLOTHING = _rx(
    r"\b(?:very|really|way|super|extremely|so|incredibly|ridiculously) (?:small|tiny)\b"
    r"(?! (?:print|font|text|letters?|lettering|writing|type|instructions?|instruction manual|manual|pieces?|parts?|screws?|holes?|bubbles?|amounts?|areas?|"
    r"head|heads|cans|cars|hands?|children|child|kids?|spaces?|rooms?|budget|package|packet|person|people|apartment|kitchen|bathroom|portions?|percentage|"
    r"number|opening|leak|crack|scratch|scratches|dent|chip|tear|spot|stain|fee|price|font size|dogs?|cats?|babies|baby|toddlers?|fraction|margin|"
    r"difference|issue|problem|detail|fingers|wrists?|feet|foot|ears?|face|nose)\b)",
    r"(?:^|[.!?,] ?)(?:tiny|miniature)\b(?! (?:bit|amount|little))",
    r"\b(?:is|are|was|were|it'?s|its|they'?re|they are|that'?s|there|looks?|but|and|n|how|this|these|too|to|flimsy|cheap|stupid) (?:tiny|miniature)\b(?! (?:bit|amount|little|\w+ (?:is|are|was|were)\b))",
    r"\b(?:tiny|miniature) (?:size|version|thing|product|item|one|ones|piece of)\b",
)


def _blank(text, spans):
    if not spans:
        return text
    chars = list(text)
    for a, b in spans:
        for i in range(a, b):
            chars[i] = " "
    return "".join(chars)


_NEG_WORD = re.compile(r"\b(?:not|no|never|without|nor|zero|any|ain'?t)\b|n't\b|n’t\b", re.I)
_CLAUSE_BREAK = re.compile(r"[.,;:!?()]|\bbut\b|\band\b|\bthen\b|\bhowever\b", re.I)


def _negated(text, start, matched):
    """True for 'no rash', 'have not had any rash', 'didn't break'."""
    if _NEG_WORD.search(matched):          # 'doesn't work' carries its own negation
        return False
    before = text[max(0, start - 40): start]
    cut = list(_CLAUSE_BREAK.finditer(before))
    if cut:
        before = before[cut[-1].end():]
    words = before.split()[-4:]
    return bool(_NEG_WORD.search(" ".join(words)))


NEGATABLE = {"safety", "defect", "fake", "expired"}

_SENTENCE_END = re.compile(r"[.!?\n]")


def _sentence(text, start, end):
    """The sentence around text[start:end]."""
    a = max(text.rfind(c, 0, start) for c in ".!?\n") + 1
    m = _SENTENCE_END.search(text, end)
    return text[a: m.start() if m else len(text)]


def _spans(rx, text):
    return [m.span() for m in rx.finditer(text)]


def _safety_view(rest, dk):
    """Text for the safety lists: phrases that are not a hazard to a person are blanked."""
    cut = _spans(SAFETY_SKIP, rest)
    cut += _spans(IT_BURNS_THING_BEAUTY if dk == "beauty" else IT_BURNS_THING, rest)
    for m in EXPLODED_BURST.finditer(rest):
        if not EXPLODED_REAL.search(_sentence(rest, m.start(), m.end())):
            cut.append(m.span())           # burst sprinkler, not a battery
    return _blank(rest, cut)


def _defect_view(rest, dk):
    """Text for the defect lists: phrases where nothing failed are blanked."""
    cut = []
    for m in DEFECT_SKIP.finditer(rest):
        # "now it doesn't work with my computer", "a different adapter worked immediately": the unit failed
        if NOT_WORK_WITH_RX.fullmatch(m.group(0)) and (
                _NOW_BEFORE.search(rest[max(0, m.start() - 20): m.start()]) or _SUBSTITUTE_WORKED.search(rest)):
            continue
        cut.append(m.span())
    if dk in ("clothing", "home", "beauty"):
        cut += _spans(NOT_WORK_FOR_ME, rest)
    if dk == "beauty":
        cut += _spans(DEFECT_SKIP_BEAUTY, rest)
    return _blank(rest, cut)


def _toxic_smell(text, m):
    """'smells toxic', 'toxic plastic smell': a smell word in the same sentence."""
    if not TOXIC_WORD.fullmatch(m.group(0)):
        return False
    if HARM_WORD.search(text):
        return False                       # "toxic smell ... making me nauseous" stays safety
    return bool(SMELL_WORD.search(_sentence(text, m.start(), m.end())))


def _annoyance(text, m, dk):
    """Bare 'irritation' in Electronics/Toys/Home with no body word within 80 characters."""
    if dk not in ("electronics", "toys", "home") or m.group(0).lower() != "irritation":
        return False
    return not BODY_WORD.search(text[max(0, m.start() - 80): m.end() + 80])


def _wear_time(text, m, dk, electric):
    """'doesn't last' about a scent (any department) or about a Beauty product that is not a device or tool."""
    if not NOT_LAST.fullmatch(m.group(0)):
        return False
    if LAST_SCENT.search(text[max(0, m.start() - 70): m.start()]):
        return True
    return dk == "beauty" and not electric and not LAST_TOOL.search(text[max(0, m.start() - 80): m.start()])


def _policy_expired(text, m):
    """'expired' with warranty / return window / subscription earlier in the same sentence (60 characters)."""
    if not m.group(0).lower().startswith("expir"):
        return False
    before = text[max(0, m.start() - 60): m.start()]
    cut = max(before.rfind(c) for c in ".!?")
    return bool(EXPIRED_NOT_PRODUCT.search(before[cut + 1:]))


def _quoted_claim(text, start):
    """True when the negation before text[start] sits inside a quoted claim: '"Won't cause breakouts" is BS'."""
    before = text[max(0, start - 60): start]
    negs = list(_NEG_WORD.finditer(before))
    if not negs:
        return False
    a = negs[-1].start()
    return '"' in before[max(0, a - 20): a]


# --------------------------------------------------------------------------
# Dec 2026 audit of changed labels: context checks on single hits.
# They are applied to hits of the base lists and of EXTRA_PATTERNS alike.
# --------------------------------------------------------------------------
# a physical effect next to "toxic smell" keeps it safety ("making me nauseous")
HARM_WORD = _rx(r"nause\w*|\b(?:made|makes|making) (?:me|us|my \w+) (?:sick|ill|dizzy)|\bheadaches?\b|\bmigraines?\b|vomit\w*|threw up|\basthma|"
                r"\b(?:nose|eyes?|throat|lungs?) (?:was |were |are |is )?(?:burn\w*|sting\w*|water\w*)|\bcough\w*|hard to breathe")
# Beauty "itch": the itch the product was bought for, or a wig that is itchy to wear (comfort)
_ITCH_TREATED = re.compile(r"\b(?:for|help\w*(?: with)?|reliev\w+|sooth\w+|stop\w*|treat\w*|calm\w*|eas(?:e|es|ed|ing)|rid of|anti)[ -]"
                           r"(?:my |the |that |any |an? )?(?:\w+ )?(?:(?:or|and) )?(?:my |the )?$", re.I)
_WIG_ITCH = re.compile(r"\b(?:wigs?|lace front|hair ?pieces?|weave)\b", re.I)
# "turned my face red": the colour of a bronzer / powder / tanner, not a reaction
_TINT = re.compile(r"colou?r|shade|tint|bronz|\btan(?:ner)?\b|powder|pigment", re.I)
_REACTION = re.compile(r"itch|burn|swollen|swell|rash|sting|stung|hives|irritat|allerg", re.I)


def _safety_ok(text, m, dk):
    g = m.group(0).lower()
    if dk == "beauty":
        if g.startswith("itch") and (_WIG_ITCH.search(text) or _ITCH_TREATED.search(text[max(0, m.start() - 45): m.start()])):
            return False
        if "turn" in g and g.endswith("red") and _TINT.search(text[max(0, m.start() - 80): m.end() + 80]) \
                and not _REACTION.search(text):
            return False
    return True


# Beauty: how long colour / polish / tanner stays on is wear time (other), unless a tool or device part is named
_BEAUTY_WEAR = re.compile(r"\blasted\b|\b(?:came|comes?|coming) (?:right |completely )?off\b|chip|\bfad(?:ing|ed|es?)\b|flak|separat|"
                          r"wor[en] off|wears? off|rubb\w+ off", re.I)
_BEAUTY_PART = _rx(LAST_TOOL.pattern,
                   r"\b(?:handles?|lids?|caps?|heads?|blades?|bristles|nozzles?|wheels?|magnets?|straps?|buttons?|plates?|wand|applicator|"
                   r"case|hinges?|screws?|labels?|stickers?|sponge|teeth|stones?|gems?|rhinestones?|rubber|grip|coating|logo|lettering|"
                   r"numbers|print(?:ing)?|finish|plating|chrome)\b")
# only predicted: "not sure if it will unravel", "don't expect it to last before it disintegrates"
_HYPO = re.compile(r"\b(?:will (?:probably|likely|only|eventually)|(?:don'?t|do not|wouldn'?t) expect|looks? like (?:it|they) (?:could|would|will|might)|"
                   r"looked like (?:it|they) (?:could|would|might)|not sure if|if (?:it|they) will|would probably)\b"
                   r"|\b(?:it|they) (?:might|may|could) (?!be\b|have\b)(?:\w+ ){0,3}$", re.I)
_HYPO_BEFORE = re.compile(r"\bbefore (?:it|they) $", re.I)
_FUTURE = re.compile(r"\b(?:will|won'?t|expect|going to|would|probably)\b|'ll\b", re.I)
_HARD_BREAK = re.compile(r"[.;:!?()]|\bbut\b|\bhowever\b", re.I)
# the box, not the product, is "busted" / "has tears" / "disintegrated"
_BOXY_HIT = re.compile(r"bust|\bholes?\b|\btears?\b|\brips?\b|\bdefects?\b|disintegrat|crumbl|\b(?:ripped|torn|tore)\b", re.I)
_BOX_SUBJECT = re.compile(r"(?<!\bof )(?<!\bin )(?<!\bfrom )(?<!\binside )(?<!\binto )(?<!\bopened )(?<!\bopen )(?<!\bof the )(?<!\bin the )"
                          r"(?<!\bfrom the )(?<!\binside the )(?<!\binto the )(?<!\bopened the )(?<!\bopen the )(?<!\bof its )(?<!\bin its )"
                          r"\b(?:box(?:es)?|packag(?:e|es|ing)|carton|envelope|styrofoam|wrapper)\b"
                          r"(?:(?! but\b| however\b| and (?:the|it|they|my)\b)[^.!?,]){0,60}$", re.I)
_BOX_DAMAGED = re.compile(r"\b(?:box(?:es)?|packag(?:e|es|ing)|carton|envelope)\b[^.!?]{0,60}\b(?:damaged|crushed|torn|tears|beat|dented|smashed|"
                          r"ripped|bad shape|destroyed|mangled)\b", re.I)
_PRONOUN_START = re.compile(r"\s*(?:it|they|which|and)\b", re.I)
# arrived damaged: these words describe the same arrival damage unless a time-of-use marker is in the sentence
_ARRIVAL_SAME = re.compile(r"chipp(?:ed|ing)|detached|fell out|falling out|crumbl\w+|disintegrat\w+|splintered|unglued|coming off|c[ao]me apart|"
                           r"fall(?:ing)? apart|popp(?:ed|ing) (?:off|out)", re.I)
_USE_MARK = re.compile(r"\b(?:after|within|worked for|then|now|later|since|used|using|first (?:use|time|wash|wear)|"
                       r"(?:\d+|one|two|three|a few|a couple(?: of)?) (?:uses?|days?|weeks?|months?|wash(?:es)?|times?))\b", re.I)
_USE_AFTER = re.compile(r"[^.!?]{0,25}?\b(?:within|after|in|on) (?:the |my |only |just |about |less than )?(?:\w+ )?"
                        r"(?:\d+|one|two|three|a few|a couple(?: of)?|first|second) (?:uses?|days?|weeks?|months?|wash(?:es)?|times?)\b", re.I)
# "falls off my shoulders", "too small and popped right off my head": fit, nothing failed
_OFF_HIT = re.compile(r"\b(?:f[ae]ll(?:s|ing|en)?|popp?(?:ed|s|ing)?|c[ao]m(?:e|es|ing)|slid(?:es|ing)?|slipp?(?:ed|ing|s)?) "
                      r"(?:right |completely |straight )?(?:off|out)$", re.I)
_OFF_BODY_AFTER = re.compile(r" (?:of )?(?:(?:my|your|his|her|their|our|the) (?:\w+ )?(?:ears?(?! loop)|face|feet|foot|shoulders?|heels?|nose|head|"
                             r"hips?|waist|toes?)|me)\b", re.I)
_WHOLE_ITEM = re.compile(r"(?:^|[.!?,] ?|\b(?:it|they|them|these|this|that|which|and|but|just|always|constantly|shoes?|socks?|hat|mask) )"
                         r"(?:(?:is|are|was|were|keeps?|kept|just|always|would|will|already) ){0,2}$", re.I)
_OFF_END = re.compile(r"\s*(?:[.,!;]|$| and\b| when\b| while\b| at\b| my\b| your\b| me\b| every| all\b| constantly| easily)", re.I)
_STICKY = re.compile(r"stick|stuck|adhes|suction|glue|magnet", re.I)
_OUT_OF_CONTAINER = re.compile(r" of (?:the|a|its|their) (?:vases?|box|bag|package|water|jar)\b", re.I)
_PART_NOUN = re.compile(r"\b(?:buttons?|straps?|wheels?|handles?|soles?|pearls?|glitter|paint|stones?|clasps?|heels?|buckles?|charms?|beads?|"
                        r"sequins?|zippers?|snaps?|gems?|rhinestones?|bows?|pom\w*|letters?|logo|print|lining|coating|knobs?|lids?|caps?|legs?|"
                        r"pieces?|parts?|backs?|posts?|hooks?|clips?|tassels?|fringe|threads?|stitch\w*|seams?|hems?|pendants?|chains?|links?|"
                        r"pins?|band|crystals?|diamonds?|insoles?|laces?|bottoms?|stickers?|decals?|labels?|tags?|feathers?|fur|trim|elastic|"
                        r"velcro|hair|adhesive|glue|tape|suction|magnets?|screws?|covers?|lens(?:es)?)\b", re.I)
# "caused my bluetooth mouse to stop working": another device, not this product
_OTHER_SUBJECT = re.compile(r"\b(?:caus(?:es|ed|ing)|ma(?:de|kes|king)) (?:my|the|our|your) (?:\w+ ){1,3}(?:to )?$", re.I)
_ON_YOUR = re.compile(r"(?: \w+){0,3} on your\b", re.I)
_DOUGH = re.compile(r"\b(?:dough|sand|clay|slime|putty|chalk|foam)\b", re.I)
_OFF_CENTER = re.compile(r"off[- ]cent|not centered", re.I)
# "didn't come with a strap like it shows": listing mismatch, not a missing part
_COME_WITH = re.compile(r"come with|without|with no", re.I)
_AS_PICTURED = re.compile(r"[^.!?]{0,50}\b(?:like it shows|as (?:pictured|shown|advertised|described|listed)|like (?:in )?the (?:picture|photo))", re.I)
_I_BEFORE = re.compile(r"\b(?:i|we) (?:\w+ )?$", re.I)
_OBJECT_AFTER = re.compile(r" (?:the|them|it|my)\b", re.I)
# "neither one worked" about clothes means "did not suit"
_FEW_WORK = re.compile(r"(?:only|just|none|neither|not one|\d+|one|two|three|half)\b.*\bwork(?:ed|s)?", re.I)
_CLOTHING_DEVICE = re.compile(r"\b(?:watch(?:es)?|batter(?:y|ies)|lights?|leds?|clasps?|zippers?|lighters?|flashlights?|clocks?|heated|usb|"
                              r"backs?|snaps?|buttons?|buckles?|hooks?|velcro|magnets?)\b", re.I)
# "doesn't work with my computer" stays a failure when it worked before or another unit works
_NOW_BEFORE = re.compile(r"\b(?:now|no longer|anymore|suddenly)[ ,]+(?:it |they )?$", re.I)
_SUBSTITUTE_WORKED = re.compile(r"\b(?:another|a different|a new|the replacement|picked one up)\b[^.]{0,60}\b(?:worked|works|connected) "
                                r"(?:immediately|fine|perfectly|right away|instantly)\b", re.I)
_ANYMORE_AFTER = re.compile(r" (?:any ?more|any longer)\b", re.I)


def _hypothetical(text, start):
    before = text[max(0, start - 45): start]
    cut = list(_HARD_BREAK.finditer(before))
    if cut:
        before = before[cut[-1].end():]
    if _HYPO.search(before):
        return True
    if _HYPO_BEFORE.search(before):
        a = max(text.rfind(c, 0, start) for c in ".!?\n") + 1
        return bool(_FUTURE.search(text[a: start]))
    return False


def _box_subject(text, m):
    if not _BOXY_HIT.search(m.group(0)):
        return False
    a = max(text.rfind(c, 0, m.start()) for c in ".!?\n") + 1
    cur = text[a: m.start()]
    if _BOX_SUBJECT.search(cur):
        return True
    if a > 1 and _PRONOUN_START.match(cur):
        pa = max(text.rfind(c, 0, a - 1) for c in ".!?\n") + 1
        return bool(_BOX_DAMAGED.search(text[pa: a]))
    return False


def _defect_ok(text, m, dk, arrival_damage, electric):
    """False for a defect hit that the Dec 2026 audit showed is not a failure of this product."""
    g = m.group(0).lower()
    s, e = m.span()
    if dk == "beauty" and not electric and _BEAUTY_WEAR.search(g) and not _BEAUTY_PART.search(text[max(0, s - 100): e + 60]):
        return False
    if not _NEG_WORD.search(g) and _hypothetical(text, s):
        return False
    if _box_subject(text, m):
        return False
    sent = _sentence(text, s, e)
    if arrival_damage and _ARRIVAL_SAME.search(g) and not _USE_MARK.search(sent):
        return False
    if _OFF_HIT.search(g):
        if _OFF_BODY_AFTER.match(text, e) or _OUT_OF_CONTAINER.match(text, e):
            return False
        # only when the whole item is the subject ("it comes off", "kept falling off"), not "eyelets are falling off"
        if not _PART_NOUN.search(text[max(0, s - 60): e]) and _WHOLE_ITEM.search(text[max(0, s - 25): s]) \
                and _OFF_END.match(text, e) and not _STICKY.search(text):
            a = max(text.rfind(c, 0, s) for c in ".!?\n") + 1
            pa = max(text.rfind(c, 0, max(0, a - 1)) for c in ".!?\n") + 1 if a > 1 else 0
            if FIT.search(text[pa: s]) or FIT.search(sent) or (dk == "clothing" and FIT_CLOTHING.search(text[pa: s])):
                return False
    if g.startswith(("stop", "quit")) and _OTHER_SUBJECT.search(text[max(0, s - 60): s]):
        return False
    if "shrink" in g and _ON_YOUR.match(text, e):
        return False
    if dk == "toys" and "crumbl" in g and _DOUGH.search(text[max(0, s - 150): e + 40]):
        return False
    if dk == "electronics" and _OFF_CENTER.search(g):
        return False
    if _COME_WITH.search(g) and _AS_PICTURED.match(text, e):
        return False
    if "separat" in g and g.startswith(("start", "beg")) and (_I_BEFORE.search(text[max(0, s - 12): s]) or _OBJECT_AFTER.match(text, e)):
        return False
    if _FEW_WORK.fullmatch(g):
        if dk == "clothing" and not _CLOTHING_DEVICE.search(text):
            return False
        if dk == "beauty" and not electric:
            return False
    return True


# Clothing: "advertised as XL", "supposed to be size 40", "smaller than it says" is a sizing complaint -> fit
SIZE_CLAIM = re.compile(r"\b(?:advertised|sold|labell?ed|listed|marked|described|marketed) as (?:an? )?(?:size |sz )?"
                        r"(?:\d{1,2}(?:\.5)?\w?\b(?!\d*%| ?(?:pack|pc|pcs|pieces?|count|ct|inch|in\b|cm|mm|oz|k\b|karat|carat))|x{0,3}-?(?:s|m|l|xl)\b|small|medium|large|extra|plus|one size|true to size)"
                        r"|\bsupposed to be (?:a |an )?(?:size\b|\d|small\b|medium\b|large\b)"
                        r"|\b(?:bigger|smaller|larger|shorter|longer|tighter) than (?:(?:it|they) (?:says?|said)|stated|listed|the size)", re.I)
# an explicit wrong-item statement is shipping even when a picture / colour phrase is also there
WRONG_ITEM = _rx(r"(?<!thought i was sent the )(?<!thought it was the )\bwrong item\b(?! (?:info|description))",
                 r"(?<!thought i was )(?<!thought they )\b(?:sent|shipped|received|got) (?:me )?(?:the |a )?(?:complete(?:ly)? |totally )?wrong (?:item|product|thing|one)\b")
_REVIEWS_BEFORE = re.compile(r"\breviews?\b", re.I)
_SOLID_OIL = re.compile(r"\b(?:coconut|babassu|shea|cocoa) (?:oil|butter)\b", re.I)
# Beauty "half empty" / "bottle was empty": shipping when the review is about how it arrived, else other
FILL_CUE = _rx(r"\b(?:arriv\w+|receiv\w+|reciev\w+|came|got|leak\w*|spill\w*|deliver\w+|open(?:ed)?|used|damaged|broken|smashed|shipp\w+|"
               r"package|mail|order(?:ed)?|sent|today)\b")
_LISTING_WORD = re.compile(r"advertis|describ|descript|listing|listed|stated|claim|mislead|decei|false|compatib|says|said|supposed|represent", re.I)


def classify(text, department):
    """Return (complaint_type, failure_spans)."""
    dk = dept_key(department)
    found = {}
    spans = {}

    # Pre-pass: phrases that would otherwise be mistaken for defect.
    pre = []
    for name, rx in (("shipping", SHIPPING_DAMAGE), ("packaging", PACKAGING)):
        for m in rx.finditer(text):
            if _negated(text, m.start(), m.group(0)):      # "didn't open package"
                continue
            found[name] = True
            pre.append(m.span())
    arrival_damage = found.get("shipping", False)   # only SHIPPING_DAMAGE can have set it so far
    if dk == "beauty" and EXPIRED_BEAUTY.search(text):
        found["expired"] = True
    if dk == "beauty":
        skip = [m.span() for m in BREAKOUT_SKIP.finditer(text)]
        for m in BREAKOUT.finditer(text):
            if any(a < m.end() and m.start() < b for a, b in skip):
                continue                                   # "didn't work on my breakouts"
            if _negated(text, m.start(), m.group(0)) and not _quoted_claim(text, m.start()):
                continue                                   # "did not break me out"
            found["safety"] = True
            spans.setdefault("safety", []).append(m.span())
            pre.append(m.span())
    for m in BURNED_OUT.finditer(text):
        found["defect"] = True
        spans.setdefault("defect", []).append(m.span())
        pre.append(m.span())
    rest = _blank(text, pre)

    # Go through the types from most to least serious and stop at the first one
    # that matches. The most serious match wins anyway, so the less serious
    # lists never need to run (this is only a speed-up, the label is the same).
    electric = dk == "beauty" and bool(ELECTRIC_DEVICE.search(text))   # only Beauty needs it

    def keep(name, m, src):
        """Context checks from the Dec 2026 audit (same for base lists and EXTRA)."""
        if name == "safety":
            return _safety_ok(src, m, dk)
        if name == "defect":
            return _defect_ok(text, m, dk, arrival_damage, electric)
        g = m.group(0).lower()
        if name == "fake":            # "the reviews can't be real"
            return not (g.endswith("real") and _REVIEWS_BEFORE.search(src[max(0, m.start() - 60): m.start()]))
        if name == "expired":         # coconut oil is solid anyway
            return not ("hard" in g and _SOLID_OIL.search(text))
        if name == "not_as_described" and dk == "clothing" and SIZE_CLAIM.search(src[m.start(): m.end() + 25]):
            found["fit"] = True       # a size claim is a sizing complaint
            return False
        if name == "fit" and dk == "beauty" and g.endswith("wide enough"):
            return False              # nail clipper "not wide enough": hard to use
        return True

    for name in PRIORITY[:-1]:
        hit = found.get(name, False)
        sp = spans.get(name, [])
        # src = the text this type looks at (phrases that only look like the type are blanked)
        src = rest
        if name == "fake":
            # Fake reviews are about reviews, not counterfeit goods.
            src = _blank(rest, [m.span() for m in FAKE_REVIEWS.finditer(rest)])
        elif name == "safety":
            src = _safety_view(rest, dk)
        elif name == "defect":
            src = _defect_view(rest, dk)

        ms = [] if name == "packaging" else list(TYPE_PATTERNS[name].finditer(src))
        if ms and name == "safety":
            # "smells toxic" is a smell complaint; "the irritation of a bad remote" is annoyance
            ms = [m for m in ms if not _toxic_smell(rest, m) and not _annoyance(rest, m, dk)]
        if ms and name == "defect" and arrival_damage:
            # arrived damaged: "broken"/"cracked" words describe the same arrival damage
            # ("cracked within two uses" next to it is a separate in-use failure and stays)
            ms = [m for m in ms if (not ARRIVAL_DAMAGE_WORD.fullmatch(m.group(0)) or _USE_AFTER.match(src, m.end()))
                  and not ARRIVAL_SCREEN_FAULT.search(m.group(0))]
        if ms and name == "defect":
            if dk == "beauty" and not electric:
                # Drop "didn't work" hits unless it's an electric device
                # (kept: "now it doesn't work anymore" - it worked, then stopped).
                ms = [m for m in ms if not NOT_WORK.fullmatch(m.group(0)) or _ANYMORE_AFTER.match(src, m.end())
                      or _NOW_BEFORE.search(src[max(0, m.start() - 20): m.start()])]
            # "scent doesn't last" is wear time, not a failure
            ms = [m for m in ms if not _wear_time(src, m, dk, electric)]
        if ms and name == "expired":
            ms = [m for m in ms if not _policy_expired(src, m)]      # "warranty had expired"
        if ms and name == "fit" and dk == "toys":
            # puzzle "pieces do not fit together": badly cut, not a size problem
            ms = [m for m in ms if not (NOT_FIT.fullmatch(m.group(0)) and (
                PIECES_BEFORE.search(src[max(0, m.start() - 30): m.start()]) or TOGETHER_AFTER.match(src, m.end())))]
        if ms and name in NEGATABLE:
            ms = [m for m in ms if not _negated(src, m.start(), m.group(0))]
        if ms and name == "safety" and dk == "beauty":
            ms = [m for m in ms if not m.group(0).lower().startswith("melt")]   # lip balm melted in heat
        if ms:
            ms = [m for m in ms if keep(name, m, src)]
        if ms:
            hit = True
            sp.extend(m.span() for m in ms)

        if name == "fit" and dk == "clothing" and FIT_CLOTHING.search(rest):
            hit = True
        if name == "not_as_described" and dk != "clothing" and SMALL_NOT_CLOTHING.search(rest):
            hit = True
        if name == "not_as_described" and dk != "beauty" and NOT_WORK_WITH_RX.search(rest):
            hit = True                                     # compatibility complaint
        if name == "defect":
            if TANGLE.search(rest) and WIG.search(rest):
                hit = True
            if dk in ("electronics", "toys"):
                ms = [m for m in DEFECT_DEVICE.finditer(src) if not _negated(src, m.start(), m.group(0))]
                if ms:
                    hit = True
                    sp.extend(m.span() for m in ms)

        for edk, rx in EXTRA_BY_TYPE.get(name, ()):
            if edk and edk != dk:
                continue
            ms = list(rx.finditer(src))
            if ms and name == "defect" and arrival_damage:
                ms = [m for m in ms if not ARRIVAL_SCREEN_FAULT.search(m.group(0))]
            if ms and name in NEGATABLE:
                ms = [m for m in ms if not _negated(src, m.start(), m.group(0))]
            if ms:
                ms = [m for m in ms if keep(name, m, src)]
            if ms:
                hit = True
                sp.extend(m.span() for m in ms)

        if name == "fit" and hit and arrival_damage and dk != "clothing" and len(sp) <= 1 and (not sp or sp[0][0] > pre[0][0]):
            hit = False               # "Broken in transit ... did not fit some": the complaint is the arrival damage

        if name == "not_as_described" and hit and sp and WRONG_ITEM.search(rest) \
                and not any(_LISTING_WORD.search(rest[a:b]) for a, b in sp) \
                and not (dk != "beauty" and NOT_WORK_WITH_RX.search(rest)):
            hit = False               # "wrong item sent" + only a picture / colour phrase -> shipping

        if name == "shipping" and dk == "beauty" and not hit:
            if BEAUTY_FILL.search(rest) and FILL_CUE.search(rest):
                hit = True

        if hit:
            return name, sp
    return "other", []


_TAGS = re.compile(r"<[^>]{1,20}>|\[\[VIDEOID:[^\]]*\]\]")


def normalize(text):
    """Undo HTML entities (&#34;), drop <br /> tags, straighten curly quotes."""
    if not text:
        return ""
    t = html.unescape(text)
    t = _TAGS.sub(" ", t)
    return t.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')


def label_review(text, department, title=None):
    full = normalize(text)
    if title:
        full = f"{normalize(title)}. {full}"
    ctype, anchors = classify(full, department)
    out = {"complaint_type": ctype, "owner": OWNER.get(ctype),
           "failure_days": None, "failure_bucket": None, "failed_part": None}
    if ctype in FAILURE_TYPES:
        days = extract_failure_days(full)
        out["failure_days"] = days
        out["failure_bucket"] = failure_bucket(days)
        # Safety is mostly skin reactions, so only keep a part named right next to it.
        out["failed_part"] = find_failed_part(full, department, anchors,
                                              max_dist=120 if ctype == "defect" else 40)
    return out


def explain(text, department, title=None):
    """Show which phrases matched each type (handy when hand-checking labels)."""
    full = normalize(text)
    if title:
        full = f"{normalize(title)}. {full}"
    hits = {}
    for name, rx in TYPE_PATTERNS.items():
        ms = [m.group(0) for m in rx.finditer(full)]
        if ms:
            hits[name] = ms
    for name, rx in (("shipping_damage", SHIPPING_DAMAGE), ("breakout", BREAKOUT), ("burned_out", BURNED_OUT)):
        ms = [m.group(0) for m in rx.finditer(full)]
        if ms:
            hits[name] = ms
    return {"label": label_review(text, department, title), "matched": hits}


def details_for_type(text, department, title, ctype):
    """Owner + failure columns for a complaint_type chosen elsewhere (e.g. by the model)."""
    full = normalize(text)
    if title:
        full = f"{normalize(title)}. {full}"
    out = {"complaint_type": ctype, "owner": OWNER.get(ctype),
           "failure_days": None, "failure_bucket": None, "failed_part": None}
    if ctype in FAILURE_TYPES:
        days = extract_failure_days(full)
        out["failure_days"] = days
        out["failure_bucket"] = failure_bucket(days)
        out["failed_part"] = find_failed_part(full, department, [])
    return out
