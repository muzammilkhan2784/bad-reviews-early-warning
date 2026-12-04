#!/usr/bin/env python3
"""Hadoop Streaming mapper: which words and two-word phrases appear in bad reviews.

Input line : <department> TAB <review title + text>
Output line: <department>|<kind>|<term> TAB <count>
    kind = word   -> a single word
    kind = phrase -> two words in a row
    kind = _n     -> term "_reviews", counts the reviews themselves

Each term is counted at most once per review, so the final number means
"how many bad reviews mention this", not "how many times it was typed".
Counts are added up inside the mapper first (in-mapper combining), which
cuts the data sent to the reducers by a large factor.
"""
import io
import re
import sys

STOP = set("""
a about above after again against all also am an and any are aren't as at be because been before
being below between both but by can could couldn't did do does doing down during each few for from
further get got had has have having he her here hers herself him himself his how i i'd i'll i'm i've
if in into is it it's its itself just let's me more most much my myself of off on once only or other
our ours ourselves out over own same she should so some such than that that's the their theirs them
themselves then there there's these they they'd they'll they're they've this those through to too
under until up us very was we we'd we'll we're we've were what what's when where which while who
whom why will with would you you'd you'll you're you've your yours yourself yourselves
one two even really still back way since though well like just also get got go going make made
im ive dont didnt doesnt wasnt isnt cant wont
""".split())
# Negations are deliberately NOT stop words: "doesn't work" and "not worth" matter.

# Skipped as single words only (still used inside phrases): they appear in
# almost every review and say nothing about what went wrong.
WORD_SKIP = set("""
not no never don't doesn't didn't won't wouldn't isn't wasn't can't couldn't
product products item items buy bought use used using time purchase purchased
""".split())

TOKEN = re.compile(r"[a-z]+(?:'[a-z]+)?")
HTML = re.compile(r"<[^>]*>|&[a-z#0-9]+;")   # review text contains <br /> tags and &quot; etc.
FLUSH_AT = 200_000

counts = {}


def flush():
    out = sys.stdout
    for key, value in counts.items():
        out.write(f"{key}\t{value}\n")
    counts.clear()


def add(key):
    counts[key] = counts.get(key, 0) + 1


stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
for line in stdin:
    dept, _, text = line.rstrip("\n").partition("\t")
    if not dept or not text:
        continue
    tokens = TOKEN.findall(HTML.sub(" ", text.lower()).replace("’", "'"))
    terms = set()
    for t in tokens:
        if len(t) > 2 and t not in STOP and t not in WORD_SKIP:
            terms.add(f"{dept}|word|{t}")
    for a, b in zip(tokens, tokens[1:]):
        if a not in STOP and b not in STOP and len(a) > 1 and len(b) > 1:
            terms.add(f"{dept}|phrase|{a} {b}")
    for key in terms:
        add(key)
    add(f"{dept}|_n|_reviews")
    if len(counts) >= FLUSH_AT:
        flush()

flush()
