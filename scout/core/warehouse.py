"""DuckDB helpers. Loads are idempotent: re-running a day replaces that day."""
import os

import duckdb

from scout.core.settings import ROOT


def db_path():
    return os.environ.get("SCOUT_DB", str(ROOT / "scout.duckdb"))


def connect():
    con = duckdb.connect(db_path())
    con.execute("create schema if not exists raw")
    return con


def replace_rows(con, table, schema, rows, keys):
    """Delete the rows that share `keys` with the new batch, then insert it.

    table   e.g. "raw.listings"
    schema  {"column": "sql type"}, also fixes the column order
    keys    the columns that identify a batch or a row

    A column that is new in `schema` is added to an older table, so an update never needs a fresh database.
    """
    columns = ", ".join(f"{name} {kind}" for name, kind in schema.items())
    con.execute(f"create table if not exists {table} ({columns})")
    for name, kind in schema.items():
        con.execute(f"alter table {table} add column if not exists {name} {kind}")
    if not rows:
        return 0
    where = " and ".join(f"{key} = ?" for key in keys)
    batches = {tuple(row[key] for key in keys) for row in rows}
    con.execute("begin")
    try:
        con.executemany(f"delete from {table} where {where}", [list(b) for b in batches])
        marks = ", ".join("?" for _ in schema)
        con.executemany(
            f"insert into {table} ({', '.join(schema)}) values ({marks})",
            [[row.get(name) for name in schema] for row in rows],
        )
        con.execute("commit")
    except Exception:
        con.execute("rollback")
        raise
    return len(rows)


def fetch_dicts(con, sql, params=None):
    cursor = con.execute(sql, params or [])
    names = [c[0] for c in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
