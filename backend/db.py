"""DuckDB connection management."""

import os
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Generator, Iterable

import duckdb

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_DEFAULT_DB = str(_PROJECT_ROOT / "data" / "polymarket.duckdb")
MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "data" / "migrations"
LEGACY_MIGRATION_ERROR_SNIPPETS = (
    "FOREIGN KEY constraints cannot use CASCADE, SET NULL or SET DEFAULT",
    "Table with name estimates does not exist",
    "Table with name signals does not exist",
    "Table with name order_book_snapshots does not exist",
    "Table with name calibration does not exist",
)

_db_lock = threading.Lock()
_db_conn: duckdb.DuckDBPyConnection | None = None
_db_path: str | None = None


@dataclass(frozen=True)
class DuckDBBackup:
    path: Path
    size_bytes: int
    created_at: datetime


def _get_connection() -> duckdb.DuckDBPyConnection:
    global _db_conn, _db_path

    path = os.getenv("DUCKDB_PATH", _DEFAULT_DB)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    _db_conn = duckdb.connect(path)
    _db_path = path
    return _db_conn


def get_db() -> Generator[duckdb.DuckDBPyConnection, None, None]:
    """Return a DuckDB connection. Use as FastAPI dependency: Depends(get_db)."""
    global _db_conn

    with _db_lock:
        path = os.getenv("DUCKDB_PATH", _DEFAULT_DB)
        if _db_conn is not None and _db_path != path:
            _close_connection_unlocked()
        if _db_conn is None:
            _get_connection()
        yield _db_conn


def _close_connection_unlocked() -> None:
    global _db_conn, _db_path

    if _db_conn is not None:
        try:
            _db_conn.execute("CHECKPOINT")
        except Exception:
            pass
        _db_conn.close()
        _db_conn = None
        _db_path = None


def close_db() -> None:
    with _db_lock:
        _close_connection_unlocked()


def _quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _quote_sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _legacy_local_timezone() -> str:
    return os.environ.get("POLYMARKET_LEGACY_LOCAL_TZ") or os.environ.get("TZ") or "Europe/Riga"


def _column_type(conn: duckdb.DuckDBPyConnection, table: str, column: str) -> str | None:
    rows = conn.execute(f"PRAGMA table_info({_quote_sql_string(table)})").fetchall()
    for row in rows:
        if str(row[1]) == column:
            return str(row[2]).upper()
    return None


def _ensure_timestamptz_column(
    conn: duckdb.DuckDBPyConnection,
    *,
    table: str,
    column: str,
) -> None:
    column_type = _column_type(conn, table, column)
    if column_type is None or "WITH TIME ZONE" in column_type:
        return
    conn.execute(
        "ALTER TABLE "
        f"{_quote_identifier(table)} ALTER COLUMN {_quote_identifier(column)} "
        "SET DATA TYPE TIMESTAMPTZ "
        f"USING {_quote_identifier(column)} AT TIME ZONE {_quote_sql_string(_legacy_local_timezone())}"
    )


def _primary_catalog_name(conn: duckdb.DuckDBPyConnection) -> str:
    rows = conn.execute("PRAGMA database_list").fetchall()
    for _, name, path in rows:
        if path:
            return str(name)
    if rows:
        return str(rows[0][1])
    raise RuntimeError("DuckDB connection has no attached database")


def create_duckdb_backup(
    conn: duckdb.DuckDBPyConnection,
    *,
    backup_dir: str | os.PathLike[str],
    now: datetime | None = None,
) -> DuckDBBackup:
    """Create a consistent DuckDB snapshot through the active backend connection."""
    created_at = now or datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    created_at = created_at.astimezone(timezone.utc)

    source_catalog = _primary_catalog_name(conn)
    target_dir = Path(backup_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target_stem = f"{source_catalog}-{created_at:%Y%m%dT%H%M%SZ}"
    target_path = target_dir / f"{target_stem}.duckdb"
    suffix = 1
    while target_path.exists():
        target_path = target_dir / f"{target_stem}-{suffix}.duckdb"
        suffix += 1

    alias = "backup_db"
    attached = False
    conn.execute("CHECKPOINT")
    try:
        conn.execute(f"ATTACH {_quote_sql_string(str(target_path))} AS {_quote_identifier(alias)}")
        attached = True
        conn.execute(
            "COPY FROM DATABASE "
            f"{_quote_identifier(source_catalog)} TO {_quote_identifier(alias)}"
        )
    finally:
        if attached:
            conn.execute(f"DETACH {_quote_identifier(alias)}")

    return DuckDBBackup(
        path=target_path,
        size_bytes=target_path.stat().st_size,
        created_at=created_at,
    )


def get_test_db() -> duckdb.DuckDBPyConnection:
    """In-memory DB for unit tests."""
    return duckdb.connect(":memory:")


def ensure_signal_history_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Create the signal_history table when it is first needed."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS signal_history (
            market_id TEXT NOT NULL,
            bracket TEXT NOT NULL,
            recorded_at TIMESTAMPTZ NOT NULL,
            observed_at TIMESTAMPTZ,
            collected_at TIMESTAMPTZ,
            collection_run_id TEXT,
            p_model FLOAT NOT NULL,
            p_final FLOAT,
            p_market FLOAT,
            tweets_so_far INTEGER NOT NULL,
            direction TEXT,
            edge FLOAT,
            fee FLOAT,
            net_edge FLOAT,
            ev_roi FLOAT,
            ev_roi_net FLOAT,
            ev_threshold FLOAT,
            kelly_fraction FLOAT,
            recommended_size FLOAT,
            size_final FLOAT,
            is_actionable BOOLEAN,
            blocked_reasons TEXT,
            best_bid FLOAT,
            best_ask FLOAT,
            spread FLOAT,
            slippage FLOAT,
            volume_24h FLOAT,
            count_quality TEXT,
            window_status TEXT,
            hours_remaining FLOAT,
            effective_elapsed FLOAT,
            effective_remaining FLOAT,
            quote_recorded_at TIMESTAMPTZ
        )
        """
    )
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS p_final FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS observed_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS collected_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS collection_run_id TEXT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS direction TEXT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS edge FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS fee FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS net_edge FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS ev_roi FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS ev_roi_net FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS ev_threshold FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS kelly_fraction FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS recommended_size FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS size_final FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS is_actionable BOOLEAN")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS blocked_reasons TEXT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS best_bid FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS best_ask FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS spread FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS slippage FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS volume_24h FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS count_quality TEXT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS window_status TEXT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS hours_remaining FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS effective_elapsed FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS effective_remaining FLOAT")
    conn.execute("ALTER TABLE signal_history ADD COLUMN IF NOT EXISTS quote_recorded_at TIMESTAMPTZ")
    _ensure_timestamptz_column(conn, table="signal_history", column="recorded_at")
    _ensure_timestamptz_column(conn, table="signal_history", column="observed_at")
    _ensure_timestamptz_column(conn, table="signal_history", column="collected_at")
    _ensure_timestamptz_column(conn, table="signal_history", column="quote_recorded_at")


def ensure_signal_quote_snapshots_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Create durable per-signal quote/book snapshot evidence."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS signal_quote_snapshots (
            id VARCHAR PRIMARY KEY,
            market_id TEXT NOT NULL,
            bracket TEXT NOT NULL,
            token_id TEXT,
            side TEXT,
            signal_recorded_at TIMESTAMPTZ NOT NULL,
            book_timestamp TIMESTAMPTZ,
            collected_at TIMESTAMPTZ,
            collection_run_id TEXT,
            quote_age_ms BIGINT,
            best_bid FLOAT,
            best_ask FLOAT,
            spread FLOAT,
            slippage FLOAT,
            bid_levels_json TEXT NOT NULL,
            ask_levels_json TEXT NOT NULL,
            status TEXT NOT NULL,
            missing_reason TEXT
        )
        """
    )
    _ensure_timestamptz_column(
        conn,
        table="signal_quote_snapshots",
        column="signal_recorded_at",
    )
    _ensure_timestamptz_column(
        conn,
        table="signal_quote_snapshots",
        column="book_timestamp",
    )
    conn.execute(
        "ALTER TABLE signal_quote_snapshots ADD COLUMN IF NOT EXISTS collected_at TIMESTAMPTZ"
    )
    conn.execute(
        "ALTER TABLE signal_quote_snapshots ADD COLUMN IF NOT EXISTS collection_run_id TEXT"
    )
    _ensure_timestamptz_column(
        conn,
        table="signal_quote_snapshots",
        column="collected_at",
    )


def ensure_scheduler_runs_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Create the scheduler run health table when it is first needed."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS scheduler_runs (
            id VARCHAR PRIMARY KEY,
            recorded_at TIMESTAMPTZ NOT NULL,
            dry_run BOOLEAN NOT NULL,
            markets_seen INTEGER NOT NULL,
            signals_seen INTEGER NOT NULL,
            actionable INTEGER NOT NULL,
            paper_trades_written INTEGER NOT NULL,
            skipped_reasons TEXT NOT NULL,
            errors TEXT NOT NULL
        )
        """
    )
    _ensure_timestamptz_column(conn, table="scheduler_runs", column="recorded_at")


def ensure_manual_execution_journal_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Create the dry-run/manual execution journal table."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS manual_execution_journal (
            id VARCHAR PRIMARY KEY,
            collection_run_id TEXT,
            created_at TIMESTAMPTZ NOT NULL,
            mode TEXT NOT NULL,
            market_id TEXT NOT NULL,
            bracket TEXT NOT NULL,
            direction TEXT NOT NULL,
            signal_time TIMESTAMPTZ,
            p_final FLOAT,
            p_market FLOAT,
            edge FLOAT,
            quote_snapshot_id TEXT,
            opened_at TIMESTAMPTZ,
            submitted_at TIMESTAMPTZ,
            simulated_filled_at TIMESTAMPTZ,
            latency_seconds FLOAT,
            intended_price FLOAT,
            fill_price FLOAT,
            slippage FLOAT,
            bankroll FLOAT,
            per_trade_cap FLOAT,
            exposure_cap FLOAT,
            loss_limit_status TEXT,
            decision_reason TEXT,
            blockers TEXT,
            missing_data_reasons TEXT
        )
        """
    )
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS id VARCHAR")
    conn.execute(
        "ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS collection_run_id TEXT"
    )
    conn.execute(
        "ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ"
    )
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS mode TEXT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS market_id TEXT")
    conn.execute(
        "ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS strategy_id TEXT DEFAULT 'count_signal_hold_to_resolution'"
    )
    conn.execute(
        "UPDATE manual_execution_journal SET strategy_id = 'count_signal_hold_to_resolution' WHERE strategy_id IS NULL"
    )
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS entry_reason TEXT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS bracket TEXT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS direction TEXT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS signal_time TIMESTAMPTZ")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS p_final FLOAT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS p_market FLOAT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS edge FLOAT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS quote_snapshot_id TEXT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS opened_at TIMESTAMPTZ")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS submitted_at TIMESTAMPTZ")
    conn.execute(
        "ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS simulated_filled_at TIMESTAMPTZ"
    )
    conn.execute(
        "ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS latency_seconds FLOAT"
    )
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS intended_price FLOAT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS fill_price FLOAT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS slippage FLOAT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS bankroll FLOAT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS per_trade_cap FLOAT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS exposure_cap FLOAT")
    conn.execute(
        "ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS loss_limit_status TEXT"
    )
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS decision_reason TEXT")
    conn.execute("ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS blockers TEXT")
    conn.execute(
        "ALTER TABLE manual_execution_journal ADD COLUMN IF NOT EXISTS missing_data_reasons TEXT"
    )
    _ensure_timestamptz_column(conn, table="manual_execution_journal", column="created_at")
    _ensure_timestamptz_column(conn, table="manual_execution_journal", column="signal_time")
    _ensure_timestamptz_column(conn, table="manual_execution_journal", column="opened_at")
    _ensure_timestamptz_column(conn, table="manual_execution_journal", column="submitted_at")
    _ensure_timestamptz_column(
        conn,
        table="manual_execution_journal",
        column="simulated_filled_at",
    )


def ensure_backup_runs_table(conn: duckdb.DuckDBPyConnection) -> None:
    """Create the backend-owned DuckDB backup run table when it is first needed."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS backup_runs (
            id VARCHAR PRIMARY KEY,
            recorded_at TIMESTAMPTZ NOT NULL,
            path TEXT NOT NULL,
            size_bytes BIGINT NOT NULL
        )
        """
    )
    _ensure_timestamptz_column(conn, table="backup_runs", column="recorded_at")


def _migration_statements(sql: str) -> Iterable[str]:
    for statement in sql.split(";"):
        cleaned = statement.strip()
        if cleaned:
            yield cleaned


def _is_legacy_migration_error(exc: duckdb.Error) -> bool:
    message = str(exc)
    return any(snippet in message for snippet in LEGACY_MIGRATION_ERROR_SNIPPETS)


def init_db(path: str | os.PathLike[str] | None = None) -> duckdb.DuckDBPyConnection:
    """Initialize DuckDB schema and return the open connection."""
    if path is None:
        path = os.getenv("DUCKDB_PATH", "./data/polymarket.duckdb")
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)

    conn = duckdb.connect(str(path))
    for migration_path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        for statement in _migration_statements(migration_path.read_text()):
            try:
                conn.execute(statement)
            except duckdb.Error as exc:
                if not _is_legacy_migration_error(exc):
                    raise
    return conn
