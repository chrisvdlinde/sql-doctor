#!/usr/bin/env python3
"""Build a SQLite demo database with deliberate problems, so `sql-doctor check`
has something honest to find: an unindexed 50k-row table, a healthy indexed
table, and FK enforcement left off."""
from __future__ import annotations

import os
import random
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "demo.db")


def main():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    con = sqlite3.connect(DB_PATH)
    rng = random.Random(7)

    con.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT, amount REAL, status TEXT, created TEXT)")
    con.execute("CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, email TEXT, country TEXT)")
    con.execute("CREATE INDEX idx_customers_email ON customers(email)")

    countries = ["US", "ZA", "DE", "GB", "CA", "NG", "IN", "BR"]
    statuses = ["paid", "pending", "failed", "refunded"]
    customers = [(i, f"Customer {i}", f"user{i}@example.com", rng.choice(countries)) for i in range(1, 501)]
    con.executemany("INSERT INTO customers VALUES (?,?,?,?)", customers)

    orders = [
        (i, f"Customer {rng.randint(1, 500)}", round(rng.uniform(5, 900), 2),
         rng.choice(statuses), f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}")
        for i in range(1, 50001)
    ]
    con.executemany("INSERT INTO orders VALUES (?,?,?,?,?)", orders)
    con.commit()
    con.close()
    print(f"wrote {DB_PATH} (50k orders unindexed, 500 customers indexed)")


if __name__ == "__main__":
    main()