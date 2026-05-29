"""Print a read-only calibration report from resolved paper trades.

Usage:
    python3 backend/scripts/calibration_report.py
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from statistics import median

import duckdb

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = ROOT / "data" / "polymarket.duckdb"
NO_DATA_MESSAGE = "No resolved trades with data yet"

BRACKET_RE = re.compile(r"^\s*(\d+)\s*(?:[-\u2013]\s*(\d+)|\+)?\s*$")


def _db_path() -> Path:
    configured = os.getenv("DUCKDB_PATH")
    return Path(configured) if configured else DEFAULT_DB_PATH


def _actual_count_estimate(bracket: str) -> float | None:
    match = BRACKET_RE.match(bracket)
    if match is None:
        return None

    lower = int(match.group(1))
    upper_raw = match.group(2)
    if upper_raw is None:
        return float(lower)

    upper = int(upper_raw)
    if upper < lower:
        return None
    return (lower + upper) / 2.0


def _has_required_schema(conn: duckdb.DuckDBPyConnection) -> bool:
    table = conn.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_name = ?
        """,
        ["paper_trades"],
    ).fetchone()
    if table is None:
        return False

    columns = {
        row[0]
        for row in conn.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_name = ?
            """,
            ["paper_trades"],
        ).fetchall()
    }
    return {"bracket", "actual_bracket", "tweets_so_far", "status"}.issubset(columns)


def _load_samples(db_path: Path) -> list[tuple[str, str, int, float]]:
    if not db_path.exists():
        return []

    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        if not _has_required_schema(conn):
            return []
        rows = conn.execute(
            """
            SELECT bracket, actual_bracket, tweets_so_far
            FROM paper_trades
            WHERE status = 'resolved'
              AND actual_bracket IS NOT NULL
              AND tweets_so_far IS NOT NULL
            ORDER BY created_at
            """
        ).fetchall()
    finally:
        conn.close()

    samples: list[tuple[str, str, int, float]] = []
    for bracket_bought, actual_bracket, tweets_so_far in rows:
        actual_estimate = _actual_count_estimate(str(actual_bracket))
        tweets = int(tweets_so_far)
        if actual_estimate is None or actual_estimate <= 0:
            continue
        samples.append(
            (
                str(bracket_bought),
                str(actual_bracket),
                tweets,
                tweets / actual_estimate,
            )
        )
    return samples


def generate_report(db_path: Path | None = None) -> str:
    samples = _load_samples(db_path or _db_path())
    if not samples:
        return NO_DATA_MESSAGE

    lines = [
        "| bracket_bought | actual_bracket | tweets_so_far | ratio |",
        "|---|---|---:|---:|",
    ]
    for bracket_bought, actual_bracket, tweets_so_far, ratio in samples:
        lines.append(
            f"| {bracket_bought} | {actual_bracket} | {tweets_so_far} | {ratio:.2f} |"
        )

    median_ratio = median(sample[3] for sample in samples)
    lines.append(
        f"Median XTracker/Polymarket ratio: {median_ratio:.2f} "
        f"({len(samples)} samples)"
    )
    return "\n".join(lines)


def main() -> None:
    print(generate_report())


if __name__ == "__main__":
    main()
