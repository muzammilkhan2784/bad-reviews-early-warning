#!/usr/bin/env python3
"""Hadoop Streaming reducer: add up the counts for each key.

Input (sorted by key): <department>|<kind>|<term> TAB <count>
Output               : same format, one line per key.

Terms seen in fewer than MIN_COUNT bad reviews are dropped to keep the
output small (they could never reach a department's top 50 anyway).
"""
import io
import sys

MIN_COUNT = 20

stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
out = sys.stdout
current, total = None, 0


def emit(key, value):
    if value >= MIN_COUNT or key.endswith("|_n|_reviews"):
        out.write(f"{key}\t{value}\n")


for line in stdin:
    key, _, value = line.rstrip("\n").rpartition("\t")
    if not key:
        continue
    try:
        n = int(value)
    except ValueError:
        continue
    if key == current:
        total += n
    else:
        if current is not None:
            emit(current, total)
        current, total = key, n

if current is not None:
    emit(current, total)
