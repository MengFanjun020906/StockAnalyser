# -*- coding: utf-8 -*-
"""Migrate the main SQLite database into PostgreSQL.

The application keeps auxiliary SQLite files (adj factors, candidate pool, paper
trading, Sequoia) but the main analysis DB can run on PostgreSQL through
``DATABASE_URL``. This script copies every table defined in ``src.storage.Base``
from the legacy SQLite file into PostgreSQL using SQLAlchemy metadata.

Usage (inside the analyzer container, where DATABASE_URL/DATABASE_PATH exist):

    python scripts/migrate_sqlite_to_postgres.py --dry-run
    python scripts/migrate_sqlite_to_postgres.py --max-rows 2000
    python scripts/migrate_sqlite_to_postgres.py

Notes:
  - Target tables are created from the ORM metadata when missing.
  - VARCHAR columns are widened to TEXT because SQLite does not enforce lengths
    and legacy rows can exceed the ORM declaration (use --keep-varchar-length to opt out).
  - Rows are inserted with ON CONFLICT DO NOTHING, so the script is re-runnable.
  - ``graphiti_outbox`` is skipped by default: the graph is rebuilt on the
    server, and replaying the legacy backlog would only burn LLM/embedding calls.
  - Foreign key triggers are disabled for the migration session when the PG
    user is allowed to do so (default superuser in the bundled container).
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import (  # noqa: E402
    Boolean,
    Date,
    DateTime,
    JSON,
    create_engine,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert  # noqa: E402

from src.storage import Base  # noqa: E402

DEFAULT_SKIP_TABLES = {"graphiti_outbox"}
DEFAULT_CHUNK_SIZE = 1000


def _resolve_sqlite_path(explicit: Optional[str]) -> Path:
    raw = explicit or os.getenv("DATABASE_PATH") or str(ROOT / "data" / "stock_analysis.db")
    path = Path(raw).expanduser()
    return path if path.is_absolute() else (ROOT / path)


def _resolve_database_url(explicit: Optional[str]) -> str:
    url = (explicit or os.getenv("DATABASE_URL") or "").strip()
    if not url:
        raise SystemExit("DATABASE_URL is required (postgresql+psycopg://...)")
    if not url.startswith("postgresql"):
        raise SystemExit(f"DATABASE_URL must be PostgreSQL, got: {url.split(':', 1)[0]}")
    return url


def _coerce_value(value: Any, column) -> Any:
    if value is None:
        return None
    col_type = column.type
    if isinstance(col_type, Boolean) and not isinstance(value, bool):
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)
    if isinstance(col_type, DateTime) and not isinstance(value, datetime):
        if isinstance(value, str):
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
    if isinstance(col_type, Date) and not isinstance(value, date):
        if isinstance(value, str):
            return date.fromisoformat(value[:10])
    if isinstance(col_type, JSON) and isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return None
    return value


def _sqlite_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {str(row[0]) for row in rows}


def _sqlite_count(conn: sqlite3.Connection, table: str) -> int:
    try:
        return int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
    except sqlite3.Error:
        return 0


def _iter_rows(
    conn: sqlite3.Connection,
    table: str,
    columns: Sequence[str],
    chunk_size: int,
    max_rows: Optional[int],
) -> Iterable[Dict[str, Any]]:
    quoted = ", ".join(f'"{name}"' for name in columns)
    cursor = conn.execute(f'SELECT {quoted} FROM "{table}"')
    emitted = 0
    while True:
        rows = cursor.fetchmany(chunk_size)
        if not rows:
            break
        for row in rows:
            if max_rows is not None and emitted >= max_rows:
                return
            emitted += 1
            yield dict(zip(columns, row))


def _reset_sequences(conn, tables: Sequence) -> None:
    for table in tables:
        pk_columns = [col for col in table.columns if col.primary_key]
        if len(pk_columns) != 1:
            continue
        pk = pk_columns[0]
        try:
            if pk.type.python_type is not int:
                continue
        except (AttributeError, NotImplementedError):
            continue
        sequence = conn.execute(
            text("SELECT pg_get_serial_sequence(:table_name, :column_name)"),
            {"table_name": table.name, "column_name": pk.name},
        ).scalar()
        if not sequence:
            continue
        qualified = f'"{table.name}"'
        pk_quoted = f'"{pk.name}"'
        conn.execute(
            text(
                f"SELECT setval(:seq, COALESCE((SELECT MAX({pk_quoted}) FROM {qualified}), 1), "
                f"(SELECT MAX({pk_quoted}) FROM {qualified}) IS NOT NULL)"
            ),
            {"seq": sequence},
        )


def _relax_varchar_columns(conn) -> int:
    """SQLite ignores VARCHAR lengths; widen every PG varchar column to TEXT.

    Legacy rows can exceed the ORM's declared length (e.g. news provider names),
    and PostgreSQL would reject them. TEXT keeps all data without truncation.
    """
    rows = conn.execute(
        text(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND data_type = 'character varying'"
        )
    ).fetchall()
    for table_name, column_name in rows:
        conn.execute(
            text(f'ALTER TABLE "{table_name}" ALTER COLUMN "{column_name}" TYPE TEXT')
        )
    return len(rows)


def _copy_table(
    sqlite_conn: sqlite3.Connection,
    raw_pg_conn,
    table,
    columns: Sequence[str],
    chunk_size: int,
    max_rows: Optional[int],
) -> int:
    """Stream rows into PostgreSQL with COPY (orders of magnitude faster)."""
    quoted_table = f'"{table.name}"'
    quoted_columns = ", ".join(f'"{name}"' for name in columns)
    copied = 0
    with raw_pg_conn.cursor() as cursor:
        with cursor.copy(f"COPY {quoted_table} ({quoted_columns}) FROM STDIN") as copy:
            for row in _iter_rows(sqlite_conn, table.name, columns, chunk_size, max_rows):
                values = tuple(
                    _coerce_value(row[name], table.columns[name]) for name in columns
                )
                copy.write_row(values)
                copied += 1
    return copied


def migrate(args: argparse.Namespace) -> int:
    sqlite_path = _resolve_sqlite_path(args.sqlite_path)
    database_url = _resolve_database_url(args.database_url)
    if not sqlite_path.exists():
        raise SystemExit(f"SQLite database not found: {sqlite_path}")

    print(f"[migrate] sqlite: {sqlite_path}")
    print(f"[migrate] postgres: {database_url.split('@', 1)[-1]}")
    if args.dry_run:
        print("[migrate] dry-run, no writes")

    sqlite_conn = sqlite3.connect(str(sqlite_path), timeout=60)
    sqlite_conn.row_factory = None
    existing = _sqlite_tables(sqlite_conn)

    engine = create_engine(database_url, pool_pre_ping=True)
    if not args.dry_run:
        Base.metadata.create_all(engine)

    skip_tables = set(DEFAULT_SKIP_TABLES) | set(args.skip_table or [])
    summary: List[Dict[str, Any]] = []

    with engine.begin() as pg_conn:
        if not args.dry_run:
            if not args.keep_varchar_length:
                relaxed = _relax_varchar_columns(pg_conn)
                print(f"[migrate] relaxed {relaxed} varchar columns to TEXT")
            try:
                pg_conn.execute(text("SET session_replication_role = replica"))
            except Exception as exc:  # pragma: no cover - depends on PG privileges
                print(f"[migrate] warning: cannot defer FK triggers: {exc}")

        if not args.dry_run and args.copy_all:
            copy_tables = [
                table
                for table in Base.metadata.sorted_tables
                if table.name not in skip_tables and table.name in existing
            ]
            if copy_tables:
                quoted = ", ".join(f'"{table.name}"' for table in copy_tables)
                pg_conn.execute(text(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE"))
                print(f"[migrate] truncated {len(copy_tables)} tables")
            raw_conn = pg_conn.connection.driver_connection
            for table in copy_tables:
                columns = [
                    col.name
                    for col in table.columns
                    if col.name in {
                        row[1]
                        for row in sqlite_conn.execute(
                            f'PRAGMA table_info("{table.name}")'
                        ).fetchall()
                    }
                ]
                if not columns:
                    continue
                sqlite_total = _sqlite_count(sqlite_conn, table.name)
                copied = _copy_table(
                    sqlite_conn,
                    raw_conn,
                    table,
                    columns,
                    args.chunk_size,
                    args.max_rows,
                )
                summary.append({"table": table.name, "sqlite": sqlite_total, "inserted": copied})
                print(f"[migrate] {table.name}: sqlite={sqlite_total} copied={copied}")
            if not args.no_reset_sequences:
                _reset_sequences(pg_conn, copy_tables)
            total_sqlite = sum(item["sqlite"] for item in summary)
            total_inserted = sum(item["inserted"] for item in summary)
            print(
                f"[migrate] done (copy): tables={len(summary)} "
                f"sqlite_rows={total_sqlite} copied_rows={total_inserted}"
            )
            sqlite_conn.close()
            engine.dispose()
            return 0

        for table in Base.metadata.sorted_tables:
            name = table.name
            if name in skip_tables:
                print(f"[migrate] skip {name}")
                continue
            if name not in existing:
                print(f"[migrate] skip {name} (not in sqlite)")
                continue

            sqlite_total = _sqlite_count(sqlite_conn, name)
            if sqlite_total == 0:
                summary.append({"table": name, "sqlite": 0, "inserted": 0})
                continue
            if args.dry_run:
                print(f"[migrate] would copy {name}: {sqlite_total} rows")
                summary.append({"table": name, "sqlite": sqlite_total, "inserted": 0})
                continue

            columns = [col.name for col in table.columns if col.name in {
                row[1] for row in sqlite_conn.execute(f'PRAGMA table_info("{name}")').fetchall()
            }]
            if not columns:
                print(f"[migrate] skip {name} (no shared columns)")
                continue

            before = int(pg_conn.execute(select(func.count()).select_from(table)).scalar() or 0)
            inserted = 0
            batch: List[Dict[str, Any]] = []
            for row in _iter_rows(sqlite_conn, name, columns, args.chunk_size, args.max_rows):
                coerced = {
                    key: _coerce_value(value, table.columns[key])
                    for key, value in row.items()
                }
                batch.append(coerced)
                if len(batch) >= args.chunk_size:
                    stmt = pg_insert(table).values(batch).on_conflict_do_nothing()
                    pg_conn.execute(stmt)
                    inserted += len(batch)
                    batch = []
            if batch:
                stmt = pg_insert(table).values(batch).on_conflict_do_nothing()
                pg_conn.execute(stmt)
                inserted += len(batch)

            after = int(pg_conn.execute(select(func.count()).select_from(table)).scalar() or 0)
            copied = max(0, after - before)
            summary.append({"table": name, "sqlite": sqlite_total, "inserted": copied})
            print(f"[migrate] {name}: sqlite={sqlite_total} inserted={copied}")

        if not args.dry_run and not args.no_reset_sequences:
            _reset_sequences(pg_conn, Base.metadata.sorted_tables)

    sqlite_conn.close()
    engine.dispose()

    total_sqlite = sum(item["sqlite"] for item in summary)
    total_inserted = sum(item["inserted"] for item in summary)
    print(f"[migrate] done: tables={len(summary)} sqlite_rows={total_sqlite} inserted_rows={total_inserted}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sqlite-path", default=None, help="Legacy SQLite file (default: DATABASE_PATH)")
    parser.add_argument("--database-url", default=None, help="Target PostgreSQL URL (default: DATABASE_URL)")
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    parser.add_argument("--max-rows", type=int, default=None, help="Limit rows per table (smoke test)")
    parser.add_argument(
        "--copy-all",
        action="store_true",
        help="Truncate target tables and stream all rows with COPY (fast full reload)",
    )
    parser.add_argument("--skip-table", action="append", default=[], help="Extra table to skip")
    parser.add_argument("--no-reset-sequences", action="store_true")
    parser.add_argument(
        "--keep-varchar-length",
        action="store_true",
        help="Keep ORM varchar lengths instead of widening every varchar column to TEXT",
    )
    parser.add_argument("--dry-run", action="store_true")
    return parser


if __name__ == "__main__":
    raise SystemExit(migrate(build_parser().parse_args()))
