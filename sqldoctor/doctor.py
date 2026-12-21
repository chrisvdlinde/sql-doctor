#!/usr/bin/env python3
"""
doctor - database health report in one command.

SQLite: full health check with zero dependencies (integrity, pragmas,
table sizes, missing indexes, row counts).

PostgreSQL: optional - if psycopg2/psycopg is installed, run the same kind
of audit via pg_stat (seq_scan hotspots, connection pressure, cache hit
ratio, long-running queries).

Standard library only for the SQLite path. No dependencies required.
"""
from __future__ import annotations

import sqlite3
import sys
from dataclasses import dataclass, field


@dataclass
class Report:
    engine: str
    findings: list = field(default_factory=list)  # (severity, message)
    tables: list = field(default_factory=list)     # dicts

    def warn(self, msg): self.findings.append(("WARN", msg))
    def fail(self, msg): self.findings.append(("FAIL", msg))
    def ok(self, msg):   self.findings.append(("OK", msg))


def check_sqlite(path: str, big_table_rows: int = 1000) -> Report:
    rep = Report(engine="sqlite")
    con = sqlite3.connect(path)
    try:
        # Integrity
        (result,) = con.execute("PRAGMA integrity_check").fetchone()
        if result == "ok":
            rep.ok("integrity_check: ok")
        else:
            rep.fail(f"integrity_check: {result}")

        journal = con.execute("PRAGMA journal_mode").fetchone()[0]
        fk = con.execute("PRAGMA foreign_keys").fetchone()[0]
        if str(journal).lower() == "wal":
            rep.ok("journal_mode=wal (concurrent readers don't block writers)")
        else:
            rep.warn(f"journal_mode={journal} - consider WAL for write-heavy workloads")
        if fk:
            rep.ok("foreign_keys enforced")
        else:
            rep.warn("foreign_keys pragma is OFF - orphan rows possible (per-connection setting!)")

        # Tables, row counts, indexes
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )]
        indexed: dict[str, list] = {t: [] for t in tables}
        for t in tables:
            idxs = [r[1] for r in con.execute(f"PRAGMA index_list('{t}')")]
            indexed[t] = idxs
            try:
                (count,) = con.execute(f"SELECT count(*) FROM '{t}'").fetchone()
            except sqlite3.Error:
                count = None
            rep.tables.append({"table": t, "rows": count, "indexes": idxs})

        for t in tables:
            count = next((x["rows"] for x in rep.tables if x["table"] == t), None)
            idxs = indexed[t]
            if count is not None and count >= big_table_rows and not idxs:
                rep.fail(f"table '{t}' has {count} rows and NO indexes - every query is a full scan")
            elif idxs:
                rep.ok(f"table '{t}': {count} rows, {len(idxs)} index(es)")

        # Query-plan smell test on the biggest table
        biggest = max((x for x in rep.tables if x["rows"]), key=lambda x: x["rows"], default=None)
        if biggest:
            plan = [r for r in con.execute(f"EXPLAIN QUERY PLAN SELECT * FROM '{biggest['table']}' WHERE rowid = 1")]
            plan_text = " ".join(str(r[-1]) for r in plan)
            if "SCAN" in plan_text.upper() and "SEARCH" not in plan_text.upper():
                rep.warn(f"query plan for '{biggest['table']}' shows SCAN (expected for rowid lookup only if no indexes)")
    finally:
        con.close()
    return rep


PG_CHECKS = {
    "seq_scan_hotspots": """
        SELECT relname, seq_scan, seq_tup_read, idx_scan,
               CASE WHEN idx_scan IS NULL OR idx_scan = 0 THEN NULL
                    ELSE round(seq_tup_read::numeric / greatest(idx_scan, 1), 1) END AS read_ratio
        FROM pg_stat_user_tables
        WHERE seq_tup_read > 0 AND coalesce(idx_scan, 0) = 0
        ORDER BY seq_tup_read DESC LIMIT 10;
    """,
    "connection_pressure": """
        SELECT (SELECT count(*) FROM pg_stat_activity) AS active,
               (SELECT setting::int FROM pg_settings WHERE name='max_connections') AS max_connections;
    """,
    "cache_hit_ratio": """
        SELECT datname, blks_hit, blks_read,
               round(100.0 * blks_hit / greatest(blks_hit + blks_read, 1), 2) AS hit_pct
        FROM pg_stat_database WHERE datname = current_database();
    """,
    "long_running_queries": """
        pid, state, now() - query_start AS runtime, left(query, 120) AS query
        FROM pg_stat_activity
        WHERE state <> 'idle' AND now() - query_start > interval '30 seconds'
        ORDER BY runtime DESC LIMIT 10;
    """,
}


def check_postgres(dsn: str) -> Report:
    rep = Report(engine="postgresql")
    try:
        try:
            import psycopg2 as pg  # type: ignore
        except ImportError:
            try:
                import psycopg as pg  # type: ignore  (v3)
            except ImportError:
                pg = None
        if pg is None:
            rep.fail("no PostgreSQL driver installed (pip install psycopg2-binary or psycopg)")
            return rep

        con = pg.connect(dsn)
        con.autocommit = True
        cur = con.cursor()

        cur.execute(PG_CHECKS["connection_pressure"])
        active, max_conn = cur.fetchone()
        if max_conn and active / max(max_conn, 1) > 0.8:
            rep.fail(f"connection pressure: {active}/{max_conn} ({100*active/max(max_conn,1):.0f}%)")
        else:
            rep.ok(f"connections: {active}/{max_conn}")

        cur.execute(PG_CHECKS["cache_hit_ratio"])
        row = cur.fetchone()
        if row and row[2] is not None and float(row[2]) < 99:
            rep.warn(f"cache hit ratio {row[2]}% on '{row[0]}' - consider more shared_buffers or fewer seq scans")
        elif row:
            rep.ok(f"cache hit ratio: {row[2]}%")

        cur.execute(PG_CHECKS["seq_scan_hotspots"])
        for relname, seq_scan, seq_tup_read, idx_scan, ratio in cur.fetchall():
            rep.warn(f"seq_scan hotspot: '{relname}' read {seq_tup_read} tuples via seq scan, idx_scan={idx_scan}")

        cur.execute(PG_CHECKS["long_running_queries"])
        for pid, state, runtime, query in cur.fetchall():
            rep.warn(f"long-running query pid={pid} state={state} runtime={runtime}: {query.strip()}")

        con.close()
    except Exception as err:
        rep.fail(f"connection failed: {type(err).__name__}: {err}")
    return rep


SEVERITY_ORDER = {"FAIL": 0, "WARN": 1, "OK": 2}


def render(rep: Report) -> str:
    lines = [f"== sql-doctor report ({rep.engine}) =="]
    for sev, msg in sorted(rep.findings, key=lambda f: SEVERITY_ORDER.get(f[0], 9)):
        lines.append(f"  [{sev}] {msg}")
    if rep.tables:
        lines.append("")
        lines.append(f"  {'TABLE':<24} {'ROWS':>10}  INDEXES")
        for t in rep.tables:
            lines.append(f"  {t['table']:<24} {str(t['rows']):>10}  {', '.join(t['indexes']) or '(none)'}")
    fails = sum(1 for s, _ in rep.findings if s == "FAIL")
    warns = sum(1 for s, _ in rep.findings if s == "WARN")
    lines.append(f"\n  {fails} FAIL, {warns} WARN")
    return "\n".join(lines)