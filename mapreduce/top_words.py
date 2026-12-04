#!/usr/bin/env python3
"""Turn the MapReduce output into the top terms per department.

Reads  : <department>|<kind>|<term> TAB <count>   (from stdin)
Writes : top_words.tsv with columns
         department, kind, rank, term, bad_reviews, share_of_bad_reviews

share_of_bad_reviews = how many bad reviews in that department mention the term.

Usage:  hdfs dfs -cat <mr_output>/part-* | python3 top_words.py top_words.tsv [top_n]
"""
import heapq
import io
import sys
from collections import defaultdict

out_path = sys.argv[1] if len(sys.argv) > 1 else "top_words.tsv"
top_n = int(sys.argv[2]) if len(sys.argv) > 2 else 50

n_reviews = {}
heaps = defaultdict(list)          # (dept, kind) -> min-heap of (count, term)

stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
for line in stdin:
    key, _, value = line.rstrip("\n").rpartition("\t")
    try:
        count = int(value)
        dept, kind, term = key.split("|", 2)
    except ValueError:
        continue
    if kind == "_n":
        n_reviews[dept] = count
        continue
    h = heaps[(dept, kind)]
    if len(h) < top_n:
        heapq.heappush(h, (count, term))
    elif count > h[0][0]:
        heapq.heapreplace(h, (count, term))

with open(out_path, "w", encoding="utf-8") as f:
    f.write("department\tkind\trank\tterm\tbad_reviews\tshare_of_bad_reviews\n")
    for (dept, kind) in sorted(heaps):
        total = n_reviews.get(dept, 0)
        ranked = sorted(heaps[(dept, kind)], key=lambda x: (-x[0], x[1]))
        for rank, (count, term) in enumerate(ranked, 1):
            share = f"{count / total:.4f}" if total else ""
            f.write(f"{dept}\t{kind}\t{rank}\t{term}\t{count}\t{share}\n")

for dept in sorted(n_reviews):
    print(f"RESULT {dept}: {n_reviews[dept]:,} bad reviews counted")
print(f"RESULT wrote {out_path}")
