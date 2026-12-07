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


def dept_key(department):
    """Map the department file name to a short key."""
    d = (department or "").lower()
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
    r"\b(?:arrived|came|showed up|delivered|received it|got it)\s+(?:\w+\s+){0,2}?(?:broken|broke|cracked|shattered|smashed|damaged|in pieces)\b",
    r"\bbroken (?:when|upon|on) (?:it )?(?:arrived|arrival|delivery)\b",
    r"\bdamaged in (?:shipping|transit)\b",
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
    r"\bbr(?:eak|oke|eaking)\s+(?:me|my (?:face|skin|daughter|son|wife|kid)|him|her)\s+out\b",
    r"\bbr(?:eak|oke|eaking|eaks) ?outs?\b",
)
# Electronics "burned out" = defect, not a burn.
BURNED_OUT = _rx(r"\b(?:burn(?:ed|t|s)? out|burnt-out)\b")

# --------------------------------------------------------------------------
# Step 2: keyword lists per type (from Muzammil's word-list doc + extras)
# --------------------------------------------------------------------------
SAFETY = _rx(
    NEG + r"\brash(?:es)?\b",
    NEG + r"\bhives\b",
    r"\ballergic\b",
    r"\b(?:skin|allergic|bad|severe|terrible) reaction\b",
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
    r"\b(?:electric(?:al)? )?shock(?:ed)? (?:me|my|him|her)\b", r"\belectrocut",
    r"\bsharp (?:edges?|points?|pieces?|corners?)\b",
    r"\bcut (?:me|myself|(?:my|his|her|their) (?:finger|fingers|hand|hands|skin|face|lip|lips|leg|legs|foot|feet|mouth|gums?|thumb|arm|baby|son|daughter))\b",
    r"\bsliced (?:my|me)\b",
    r"\bchok(?:e|ing) hazard\b", r"\bchok(?:ed|ing) on\b",
    r"\bhazard(?:ous)?\b", r"\bunsafe\b", r"\bdangerous\b",
    r"\btoo hot to (?:touch|hold)\b",
    r"(?<!non )(?<!non-)(?<!non)\b(?:poison(?:ous|ed)?|toxic)\b(?! (?:smell|smells|odou?r|scent|stuff|chemicals? smell))",
)
DEFECT = _rx(
    r"\bstopped (?:working|charging|turning on|heating|spinning|pumping|blowing|holding)\b",
    r"\bquit (?:working|charging|on me)\b",
    r"\bnot working\b", r"\bno longer (?:works|working|turns on|charges|holds)\b",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|wo ?n[o']?t|would ?n[o']?t|does not|did not|will not|would not) (?:work|function|turn on|power on|charge|hold (?:a )?charge|pair|connect|heat up|spin|start)\b",
    r"\bnever (?:worked|turned on|charged|powered on)\b",
    r"\bnot (?:charg(?:e|ing)|hold(?:ing)? (?:a )?charge|turn(?:ing)? on|power(?:ing)? on)\b",
    NEG + r"\bbr(?:oke|oken|eaks?|eaking)\b(?! (?:me|my|him|her)?\s*out)",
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
    r"\bbent\b", r"\bwarp(?:ed|ing)\b",
    r"\bmissing (?:pieces?|parts?|screws?|hardware)\b",
    r"\bpieces? (?:were|was|are|is) missing\b",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|not) (?:last|durable|sturdy|hold up|stay (?:on|closed|together|lit|charged))\b",
    r"\bfalls? off\b", r"\bfell off\b", r"\bcame off\b", r"\bcomes off\b",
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
    r"\b(?:would|will|does|did|wo|do)(?:n'?t| not) (?:fully |even |properly |always |really )?(?:engage|retract|extend|recline|adjust|lock|latch|work|connect|pair|charge|turn on|power on)\b",
    r"\b(?:screen|display|picture|backlight|light|lights|power|sound|audio|speaker)s? (?:went|goes|going|has gone|have gone) (?:out|black|dead|blank)\b",
    r"\b(?:keeps?|kept) (?:turning|switching|cutting|shutting|going) (?:on and off|off and on|off|out)\b",
    r"\bshuts? (?:everything|itself|it|the whole thing|all) (?:off|down)\b",
    r"\b(?:did ?n[o']?t|does ?n[o']?t|wo ?n[o']?t|will not|did not|does not|not|never) light(?:s|ed)? up\b",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|wo ?n[o']?t|will not|does not|did not|not|never|can'?t|cannot) (?:keep|keeping) (?:good |accurate |correct |the )?time\b",
    r"\blos(?:es|t|ing) (?:about |around |over |almost |nearly )?(?:\w+ ){0,2}?(?:minutes?|seconds?|hours?) (?:a|per|each|every) (?:day|week|night)\b",
    r"\bstops? and starts?\b", r"\b(?:shedding|sheds (?:everywhere|a lot|like))\b",
    r"\b(?:threads?|threading|seams?|stitching|soles?|layers?|glue) (?:is |are |was |were |has |have |had )?(?:separat\w*|coming apart|come apart|unravel\w*|coming undone|come undone)\b",
    r"\b(?:inconsistent|wrong|inaccurate|incorrect) (?:readings?|temperatures?|measurements?|results?)\b",
)
# Defect words that in Beauty usually mean "product did nothing".
NOT_WORK = _rx(
    r"\bnot working\b",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|do ?n[o']?t|does not|did not|do not) work\b",
    r"\bnever worked\b", r"\bno longer works?\b",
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
)
FAKE_REVIEWS = _rx(r"\bfake reviews?\b", r"\breviews? (?:are|were|must be) fake\b")
EXPIRED_BEAUTY = _rx(r"\b(?:was|had|has|is|came|arrived) separated\b", r"\bseparated (?:in|when)\b")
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
    r"\bdifferent colou?r\b", r"\bcolou?r (?:is|was) (?:off|different|wrong|not)\b", r"\bwrong colou?r\b",
    r"\b(?:cheap|cheaply|fake)[- ]looking\b", r"\blooks? (?:very |really |so )?fake\b", r"\blooks? (?:very |really |so )?cheap\b",
    r"\b(?:cheap|thin|flimsy|see[- ]through) (?:material|fabric|plastic)\b",
    r"\bnot (?:compatible|the same as)\b", r"\bincompatible\b",
    r"\bdoes ?n[o']?t (?:match|look like)\b",
    r"\b(?:way |much |a lot |so )?smaller than (?:\w+ ){0,4}?(?:expected|pictured|picture|photo|image|it looks|shown|advertised|described|listed)\b",
    r"\bnot what (?:was|is) (?:pictured|advertised|described|shown)\b",
    r"\bnothing like (?:\w+ ){0,3}?(?:pictured|picture|pictures|photos?|images?|described|description|advertised|ad|listing)\b",
    r"\b(?:expect(?:ed|ing)|thought|assumed|deceived|fooled)\b[^.!?]{0,40}\b(?:pic|pics|picture|pictures|photo|photos|image|images)\b",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|is ?n[o']?t|was ?n[o']?t|not|nothing|never)\b[^.!?]{0,25}\b(?:look|looks|looked|like|shown|show|shows|showed|pictured)\b[^.!?]{0,20}\b(?:pic|pics|picture|pictures|photo|photos|image|images)\b",
    r"\b(?:pic|pics|picture|pictures|photo|photos|image|images) (?:\w+ ){0,3}?(?:is|are|was|were|looks?|looked) (?:\w+ ){0,2}?(?:different|nothing like|misleading|brighter|darker|bigger|larger|nicer|deceiving)\b",
    r"\bdecei(?:ved|ving|ves)\b|\bdecepti(?:ve|on)\b",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|is ?n[o']?t|was ?n[o']?t|are ?n[o']?t|were ?n[o']?t|not|no|never)\b[^.!?]{0,40}\bas (?:stated|advertised|described|listed|shown|pictured|claimed|promised)\b",
    r"\b(?:it|listing|description|ad|box|label|packaging|product|title|seller|picture) (?:said|says|claimed|claims|promised|promises|states|stated) (?:it |they )?(?:does|do|would|will|can|could|is|was|were|are) (?!not)",
    r"\b(?:is|are|was|were|feels?|seems?|looks?) (?:more )?like (?:cheap |thin )?(?:aluminum|aluminium|plastic|paper|cardboard|tin|acrylic|coffee filters?|tissue|construction paper)\b",
    r"\bnot the same colou?r\b", r"\bcolou?rs? (?:did ?n[o']?t|do ?n[o']?t|does ?n[o']?t|did not|do not|does not) match\b",
    r"\b(?:colou?r|shade|shading)s? (?:is|was|are|were) (?:much |way |too |pretty |very |a lot |a bit |so )?(?:darker|lighter|off|different|wrong)\b",
    r"\b(?:different|not the same|darker|lighter|smaller|cheaper|worse|uglier)\b[^.!?]{0,25}\bin person\b",
    r"\bsee[- ]?(?:through|thru|though)\b", r"\btransparent\b", r"\bpaper[- ]thin\b", r"\bthin as (?:paper|tissue)",
    r"\bnot (?:100% |really |even )?(?:real|human) (?:hair|leather|wood|silver|gold|metal|cotton|silk)\b",
    r"\blisting (?:said|says|states|stated|claimed|shows|showed)\b",
    r"\bas (?:they|it|the (?:ad|listing|description)) (?:said|says|claimed|claims|advertised|stated)\b",
    r"\b(?:only|just) (?:got|get|received|came with|comes with) (?:one|1|half|two|2)\b",
)
FIT = _rx(
    r"\bruns? (?:very |really |extremely |super |way )?(?:small|large|big|narrow|short|long)\b",
    r"\b(?:too|to) (?:small|big|large|tight|loose|short|long|narrow|wide)\b",
    r"\bdigs? in(?:to)?\b",
    r"\b(?:can'?t|cannot|unable to|could ?n'?t|hard to) (?:click|press|push|reach|access|use) (?:the )?(?:\w+ )?buttons?\b",
    r"\b(?:very|so|really|way|super) tight\b", r"\btight (?:fit|fitting)\b", r"\bfits? tight\b",
    r"\bwrong size\b", r"\bsize chart\b", r"\bsizing\b",
    r"\b(?:does ?n[o']?t|did ?n[o']?t|not|does not|did not|won'?t) fit\b",
    r"\bnot true to size\b", r"\bsize (?:up|down)\b", r"\b(?:order|ordered|go) a size\b",
    r"\b(?:true|half) size\b", r"\bsize (?:guide|is off|was off|is wrong|runs)\b", r"\bruns (?:smaller|larger|bigger)\b",

    r"\b(?:bigger|smaller|shorter|longer|tighter|looser|wider|narrower) than (?:expected|normal|usual|i expected|anticipated|the size chart)\b",
    r"\bfit (?:is|was) (?:off|terrible|awful|weird|bad)\b",
)
SHIPPING = _rx(
    r"\bnever (?:arrived|received|came|got (?:it|the|my|this))\b",
    r"\b(?:did ?n[o']?t|did not|have not|haven'?t|never) (?:receive|arrive|get (?:it|my order|my package|the package|the order))\b",
    r"\bnot (?:received|delivered|arrived)\b",
    r"\b(?:arrived|came|delivered|delivery|shipping) (?:\w+ )?(?:late|weeks? late|days? late)\b",
    r"\blate (?:delivery|arrival|shipment)\b", r"\b(?:shipping|delivery) (?:took|was slow|was late)\b",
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
ARRIVAL_DAMAGE_WORD = re.compile(r"broken|crack(?:ed|s)?|shattered|chipped|dented|bent|smashed", re.I)

# Clothing only: "really baggy", "super small" (elsewhere "super small" is about the listing, not size)
FIT_CLOTHING = _rx(r"\b(?:very|really|way|kind of|super|extremely|so) (?:short|long|loose|baggy|large|big|small|snug|tight)\b(?! (?:time|while|wait|delay|battery))")

# Electronics/toys only: "video not playing", "no sound", "doesn't read the SD card"
DEFECT_DEVICE = _rx(
    r"\b(?:not|n't|wo ?n[o']?t|does ?n[o']?t|did ?n[o']?t|does not|did not|will not|would not) (?:play|playing|read|reading|recogni[sz]e|detect|record|load|boot|sync|respond|responding)\b",
    r"\bno (?:sounds?|audio|picture|signal|power|display)\b",
)
# Wigs / extensions only: tangling and matting is a product failure (for shampoo it is not)
TANGLE = _rx(r"\b(?:tangl(?:es|ed|ing|y)|matt(?:ed|ing)|matting)\b")
WIG = _rx(r"\b(?:wigs?|extensions?|hair ?pieces?|bundles?|weave|ponytails?|braids?|synthetic|unit|lace front)\b")
# Outside Clothing, "very small" is about the listing, not about size
SMALL_NOT_CLOTHING = _rx(r"\b(?:very|really|way|super|extremely|so|incredibly|ridiculously) (?:small|tiny)\b", r"\b(?:tiny|miniature)\b(?! (?:bit|amount|little))")


def _blank(text, spans):
    if not spans:
        return text
    chars = list(text)
    for a, b in spans:
        for i in range(a, b):
            chars[i] = " "
    return "".join(chars)


_NEG_WORD = re.compile(r"\b(?:not|no|never|without|nor|zero|any)\b|n't\b|n’t\b", re.I)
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
    if dk == "beauty" and EXPIRED_BEAUTY.search(text):
        found["expired"] = True
    if dk == "beauty":
        for m in BREAKOUT.finditer(text):
            found["safety"] = True
            spans.setdefault("safety", []).append(m.span())
            pre.append(m.span())
    for m in BURNED_OUT.finditer(text):
        found["defect"] = True
        spans.setdefault("defect", []).append(m.span())
        pre.append(m.span())
    rest = _blank(text, pre)

    # Fake reviews are about reviews, not counterfeit goods.
    rest_fake = _blank(rest, [m.span() for m in FAKE_REVIEWS.finditer(rest)])

    for name, rx in TYPE_PATTERNS.items():
        if name == "packaging":
            continue
        src = rest_fake if name == "fake" else rest
        ms = list(rx.finditer(src))
        if not ms:
            continue
        if name == "defect" and found.get("shipping") and SHIPPING_DAMAGE.search(text):
            # arrived damaged: "broken"/"cracked" words describe the same arrival damage
            ms = [m for m in ms if not ARRIVAL_DAMAGE_WORD.fullmatch(m.group(0))]
            if not ms:
                continue
        if name == "defect" and dk == "beauty":
            # Drop "didn't work" hits unless it's an electric device.
            if not ELECTRIC_DEVICE.search(text):
                ms = [m for m in ms if not NOT_WORK.fullmatch(m.group(0))]
                if not ms:
                    continue
        if name in NEGATABLE:
            ms = [m for m in ms if not _negated(src, m.start(), m.group(0))]
            if not ms:
                continue
        if name == "safety" and dk == "beauty":
            ms = [m for m in ms if not m.group(0).lower().startswith("melt")]   # lip balm melted in heat
            if not ms:
                continue
        found[name] = True
        spans.setdefault(name, []).extend(m.span() for m in ms)

    if dk == "clothing" and FIT_CLOTHING.search(rest):
        found["fit"] = True
    if dk != "clothing" and SMALL_NOT_CLOTHING.search(rest):
        found["not_as_described"] = True
    if TANGLE.search(rest) and WIG.search(rest):
        found["defect"] = True
    if dk in ("electronics", "toys"):
        ms = [m for m in DEFECT_DEVICE.finditer(rest) if not _negated(rest, m.start(), m.group(0))]
        if ms:
            found["defect"] = True
            spans.setdefault("defect", []).extend(m.span() for m in ms)

    for t in PRIORITY:
        if found.get(t):
            return t, spans.get(t, [])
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
