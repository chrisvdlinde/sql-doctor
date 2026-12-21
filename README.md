# sql-doctor

**Database health checks and slow-log forensics — zero dependencies, runs anywhere.**

"Your database is slow" is not a diagnosis. sql-doctor turns that complaint into
a ranked list of findings in one command: unindexed tables, connection pressure,
cache-hit ratios, and the slow queries that actually eat your wall-clock time.

SQLite checks run on the pure standard library. PostgreSQL checks light up when
`psycopg` is installed. No ORM, no framework, no pip install required for the
SQLite path — drop it on the problem machine and run it *during* the incident.

## `sql-doctor check` — health report

```bash
python -m sqldoctor.cli check --sqlite demo.db          # zero dependencies
sql-doctor check --postgres "postgresql://user@host/db" # needs psycopg2
```

Real output against a 50k-row table with no indexes:

```
== sql-doctor report (sqlite) ==
  [FAIL] table 'orders' has 50000 rows and NO indexes - every query is a full scan
  [WARN] journal_mode=delete - consider WAL for write-heavy workloads
  [WARN] foreign_keys pragma is OFF - orphan rows possible (per-connection setting!)
  [OK] integrity_check: ok
  [OK] table 'customers': 500 rows, 1 index(es)

  TABLE                          ROWS  INDEXES
  customers                       500  idx_customers_email
  orders                        50000  (none)

  1 FAIL, 2 WARN
```

Exit code is 1 when anything FAILs — wire it into CI or cron and page yourself
before customers page you.

PostgreSQL findings include seq-scan hotspots (`pg_stat_user_tables`),
connection pressure vs `max_connections`, cache-hit ratio, and long-running
queries from `pg_stat_activity`.

## `sql-doctor slowlog` — slow query log forensics

Parses PostgreSQL and MySQL slow logs, collapses literals so identical query
shapes cluster, and ranks patterns by **total** time consumed — the queries
that hurt most often outrank the one that was catastrophically slow once.

```bash
python -m sqldoctor.cli slowlog postgres_slow.log --engine postgres --top 5
```

```
queries analyzed : 10
total query time : 12308 ms

  COUNT    TOTAL(ms)    AVG(ms)    MAX(ms)  PATTERN
      6       8513.2     1418.9     2341.9  SELECT * FROM orders WHERE customer_id = ? AND status = ?
      1       3120.4     3120.4     3120.4  SELECT * FROM orders WHERE customer_id = ? AND status IN (?)
      1        560.8      560.8      560.8  UPDATE orders SET status = ? WHERE id = ?
```

## Try it in 30 seconds

```bash
python examples/make_demo_db.py                        # builds a DB with deliberate problems
python -m sqldoctor.cli check --sqlite examples/demo.db # find them
```

## Why this exists

After ~20 years of L2/L3 support, the same database complaints arrive in a loop:
missing indexes, pool exhaustion, one tenant's runaway query. These tools exist
so the diagnosis takes seconds instead of an hour, and so the answer is a ranked
list a customer can act on — not a vibe.

## Requirements

Python 3.9+. Optional: `psycopg2-binary` for PostgreSQL checks.

## Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE)