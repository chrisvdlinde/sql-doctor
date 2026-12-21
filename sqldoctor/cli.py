#!/usr/bin/env python3
"""sql-doctor command line: subcommands `check` and `slowlog`."""
from __future__ import annotations

import argparse
import json
import sys

from . import doctor, slowlog


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sql-doctor", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="database health report")
    p_check.add_argument("--sqlite", metavar="PATH", help="SQLite database file")
    p_check.add_argument("--postgres", metavar="DSN", help="PostgreSQL connection string")
    p_check.add_argument("--json", metavar="FILE")
    p_check.add_argument("--big-table-rows", type=int, default=1000)

    p_slow = sub.add_parser("slowlog", help="slow query log forensics")
    p_slow.add_argument("logfile")
    p_slow.add_argument("--engine", choices=["postgres", "mysql"], default="postgres")
    p_slow.add_argument("--top", type=int, default=10)
    p_slow.add_argument("--json", metavar="FILE")

    args = ap.parse_args(argv)

    if args.cmd == "check":
        if args.sqlite:
            rep = doctor.check_sqlite(args.sqlite, big_table_rows=args.big_table_rows)
        elif args.postgres:
            rep = doctor.check_postgres(args.postgres)
        else:
            ap.error("provide --sqlite PATH or --postgres DSN")
        if args.json:
            with open(args.json, "w", encoding="utf-8") as fh:
                json.dump({"engine": rep.engine, "findings": rep.findings, "tables": rep.tables}, fh, indent=2)
            print(f"wrote JSON report to {args.json}")
        print(doctor.render(rep))
        return 1 if any(s == "FAIL" for s, _ in rep.findings) else 0

    # slowlog
    with open(args.logfile, "r", encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    parser = slowlog.parse_postgres if args.engine == "postgres" else slowlog.parse_mysql
    result = slowlog.analyze(parser(text), top=args.top)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2)
        print(f"wrote JSON report to {args.json}")
    print(slowlog.render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())