#!/usr/bin/env python3
"""
slowlog - slow query log forensics.

Parses PostgreSQL and MySQL slow query logs, normalizes literals so identical
query shapes cluster together, and ranks patterns by total and worst-case
duration. The question this answers: "which queries are actually hurting us,
ranked by pain, not by novelty."

Standard library only.

Usage:
    python -m sqldoctor.slowlog postgres_slow.log --engine postgres --top 10
    python -m sqldoctor.slowlog mysql_slow.log --engine mysql --json out.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict

# PostgreSQL: "2026-12-18 09:12:33.123 EST user=app dbname=sales LOG:  duration: 1234.567 ms  statement: SELECT ..."
PG_DURATION_RE = re.compile(r"duration:\s*([\d.]+)\s*ms\s+statement:\s*(.+)$", re.IGNORECASE)

# MySQL: "# Query_time: 2.345678  Lock_time: 0.000123  Rows_sent: 11  Rows_examined: 1000000"
MY_QUERY_TIME_RE = re.compile(r"#\s*Query_time:\s*([\d.]+)")
MY_ROWS_RE = re.compile(r"Rows_examined:\s*(\d+)")

LITERAL_NORMALIZERS = [
    (re.compile(r"'(?:[^'\\]|\\.)*'"), "?"),          # quoted strings
    (re.compile(r"\b\d+\.\d+\b"), "?"),               # floats
    (re.compile(r"\b\d+\b"), "?"),                    # integers
    (re.compile(r"\s+"), " "),
]

IN_LIST_RE = re.compile(r"\(\s*\?\s*(?:,\s*\?\s*)+\)")  # ( ?, ?, ? ) -> (?)


def normalize(sql: str) -> str:
    sql = sql.strip().rstrip(";")
    for pattern, repl in LITERAL_NORMALIZERS:
        sql = pattern.sub(repl, sql)
    # Collapse IN (?, ?, ?, ...) to a single placeholder - one pattern, not five.
    prev = None
    while prev != sql:
        prev = sql
        sql = IN_LIST_RE.sub("(?)", sql)
    return sql.strip()


def parse_postgres(text: str):
    """Yield (duration_ms, sql) for each 'duration: N ms statement:' line."""
    for line in text.splitlines():
        m = PG_DURATION_RE.search(line)
        if m:
            yield float(m.group(1)), m.group(2)


def parse_mysql(text: str):
    """Yield (duration_seconds*1000, sql) per '# Query_time' block."""
    current = None
    sql_parts = []
    for line in text.splitlines():
        qt = MY_QUERY_TIME_RE.search(line)
        if qt:
            if current is not None and sql_parts:
                yield current, " ".join(sql_parts)
            current = float(qt.group(1)) * 1000.0
            sql_parts = []
        elif line.strip() and not line.startswith(("#", "Tcp port", "Time", "User@Host")):
            if current is not None:
                sql_parts.append(line.strip())
    if current is not None and sql_parts:
        yield current, " ".join(sql_parts)


def analyze(durations_and_sqls, top: int = 10):
    patterns = defaultdict(lambda: {"count": 0, "total_ms": 0.0, "max_ms": 0.0, "example": ""})
    total_ms = 0.0
    n = 0
    for duration_ms, sql in durations_and_sqls:
        n += 1
        total_ms += duration_ms
        key = normalize(sql)
        p = patterns[key]
        p["count"] += 1
        p["total_ms"] += duration_ms
        p["max_ms"] = max(p["max_ms"], duration_ms)
        p["example"] = p["example"] or sql.strip()[:160]

    ranked = sorted(patterns.items(), key=lambda kv: kv[1]["total_ms"], reverse=True)[:top]
    return {
        "queries_seen": n,
        "total_ms": round(total_ms, 1),
        "patterns": [
            {
                "pattern": key,
                "count": p["count"],
                "total_ms": round(p["total_ms"], 1),
                "max_ms": round(p["max_ms"], 1),
                "avg_ms": round(p["total_ms"] / p["count"], 1),
                "example": p["example"],
            }
            for key, p in ranked
        ],
    }


def render(result) -> str:
    lines = [
        f"queries analyzed : {result['queries_seen']}",
        f"total query time : {result['total_ms']:.0f} ms",
        "",
        f"{'COUNT':>7} {'TOTAL(ms)':>12} {'AVG(ms)':>10} {'MAX(ms)':>10}  PATTERN",
        "-" * 100,
    ]
    for p in result["patterns"]:
        lines.append(
            f"{p['count']:>7} {p['total_ms']:>12.1f} {p['avg_ms']:>10.1f} {p['max_ms']:>10.1f}  {p['pattern'][:60]}"
        )
        lines.append(f"{'':>76}e.g. {p['example'][:80]}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logfile")
    ap.add_argument("--engine", choices=["postgres", "mysql"], default="postgres")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--json", metavar="FILE")
    args = ap.parse_args(argv)

    with open(args.logfile, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()

    parser = parse_postgres if args.engine == "postgres" else parse_mysql
    result = analyze(parser(text), top=args.top)

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2)
        print(f"wrote JSON report to {args.json}")
    print(render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())