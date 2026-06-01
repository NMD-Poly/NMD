"""Build market data coverage + sanity report for resolved tweet-count markets.

Inputs:
  - data/raw/market_registry.json   (DATA-06)
  - data/raw/market_prices.json     (DATA-05 / #69)
  - DuckDB table `markets`          (DATA-07)

Output:
  - stdout summary
  - data/processed/market_data_report.md
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REGISTRY_PATH = PROJECT_ROOT / "data" / "raw" / "market_registry.json"
PRICES_PATH = PROJECT_ROOT / "data" / "raw" / "market_prices.json"
REPORT_PATH = PROJECT_ROOT / "data" / "processed" / "market_data_report.md"
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "polymarket.duckdb"

SANITY_THRESHOLD = 0.1


class InputDataError(RuntimeError):
    """Raised when required input data is missing or unreadable."""


@dataclass(frozen=True)
class MarketsSnapshot:
    row_count: int
    min_close_date: str | None
    max_close_date: str | None


def _require_file(path: Path, ticket_hint: str) -> None:
    if not path.exists():
        raise InputDataError(
            f"Missing input file: {path}\n"
            f"Hint: run {ticket_hint} first."
        )


def _load_registry() -> list[dict[str, Any]]:
    _require_file(REGISTRY_PATH, "DATA-06 (collect_market_history.py)")
    payload = json.loads(REGISTRY_PATH.read_text())
    if not isinstance(payload, list):
        raise InputDataError(f"Invalid registry format in {REGISTRY_PATH}: expected list.")
    rows = [row for row in payload if isinstance(row, dict)]
    if not rows:
        raise InputDataError(f"Registry is empty: {REGISTRY_PATH}.")
    return rows


def _load_prices() -> dict[str, dict[str, Any]]:
    _require_file(PRICES_PATH, "DATA-05 / #69 (collect_market_prices_history.py)")
    payload = json.loads(PRICES_PATH.read_text())
    if not isinstance(payload, dict):
        raise InputDataError(f"Invalid prices format in {PRICES_PATH}: expected object.")
    return {str(k): v for k, v in payload.items() if isinstance(v, dict)}


def _connect_markets_db() -> duckdb.DuckDBPyConnection:
    db_path = Path(os.getenv("DUCKDB_PATH", str(DEFAULT_DB_PATH)))
    if not db_path.exists():
        raise InputDataError(
            f"DuckDB not found: {db_path}\n"
            "Hint: run DATA-07 first to populate table `markets`."
        )

    try:
        return duckdb.connect(str(db_path), read_only=True)
    except duckdb.IOException as exc:
        # Fallback: copy DB files to a temporary location for read-only reporting
        # when a conflicting lock is held by another local process.
        if "Conflicting lock is held" not in str(exc):
            raise

    temp_dir = Path(tempfile.mkdtemp(prefix="market-report-"))
    tmp_db = temp_dir / db_path.name
    shutil.copy2(db_path, tmp_db)
    wal_path = db_path.with_suffix(db_path.suffix + ".wal")
    if wal_path.exists():
        shutil.copy2(wal_path, temp_dir / wal_path.name)
    return duckdb.connect(str(tmp_db), read_only=True)


def _read_markets_snapshot() -> MarketsSnapshot:
    try:
        conn = _connect_markets_db()
    except InputDataError:
        raise
    except Exception as exc:
        raise InputDataError(
            "Unable to open DuckDB markets table.\n"
            "Hint: run DATA-07 first and ensure the DB is readable."
        ) from exc

    try:
        row = conn.execute(
            """
            SELECT
                COUNT(*)::BIGINT AS row_count,
                MIN(close_date)::VARCHAR AS min_close_date,
                MAX(close_date)::VARCHAR AS max_close_date
            FROM markets
            """
        ).fetchone()
    except duckdb.Error as exc:
        raise InputDataError(
            "Table `markets` is unavailable in DuckDB.\n"
            "Hint: run DATA-07 first to populate `markets`."
        ) from exc
    finally:
        conn.close()

    if row is None:
        return MarketsSnapshot(row_count=0, min_close_date=None, max_close_date=None)

    return MarketsSnapshot(
        row_count=int(row[0] or 0),
        min_close_date=row[1],
        max_close_date=row[2],
    )


def _parse_dt(raw: Any) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _bracket_label(bracket: Any) -> str:
    if not isinstance(bracket, list) or len(bracket) != 2:
        return "unknown"
    low = bracket[0]
    high = bracket[1]
    if high is None:
        return f"{low}+"
    return f"{low}-{high}"


def _extract_points(prices_entry: Any) -> list[dict[str, Any]]:
    if not isinstance(prices_entry, dict):
        return []
    points = prices_entry.get("points")
    if not isinstance(points, list):
        return []
    return [pt for pt in points if isinstance(pt, dict)]


def _build_report() -> str:
    registry = _load_registry()
    prices = _load_prices()
    markets_snapshot = _read_markets_snapshot()

    total_registry = len(registry)
    date_starts = [_parse_dt(row.get("window_start")) for row in registry]
    date_ends = [_parse_dt(row.get("window_end")) for row in registry]
    start_min = min((dt for dt in date_starts if dt is not None), default=None)
    end_max = max((dt for dt in date_ends if dt is not None), default=None)

    bracket_counter: Counter[str] = Counter(_bracket_label(row.get("bracket")) for row in registry)

    yes_count = sum(1 for row in registry if row.get("winner_yes") is True)
    no_count = sum(1 for row in registry if row.get("winner_yes") is False)
    winner_total = yes_count + no_count

    with_history = 0
    with_history_ge2 = 0
    sanity_checked = 0
    sanity_mismatches: list[dict[str, Any]] = []

    for row in registry:
        token_id = str(row.get("token_id") or "").strip()
        if not token_id:
            continue
        points = _extract_points(prices.get(token_id))
        if points:
            with_history += 1
            if len(points) >= 2:
                with_history_ge2 += 1

        winner_yes = row.get("winner_yes")
        if winner_yes is None or not points:
            continue

        sanity_checked += 1
        expected = 1.0 if bool(winner_yes) else 0.0
        try:
            last_p = float(points[-1].get("p"))
        except (TypeError, ValueError):
            continue
        delta = abs(last_p - expected)
        if delta > SANITY_THRESHOLD:
            sanity_mismatches.append(
                {
                    "token_id": token_id,
                    "event_id": row.get("event_id"),
                    "question": str(row.get("question") or ""),
                    "expected": expected,
                    "last_p": last_p,
                    "delta": delta,
                    "points": len(points),
                }
            )

    coverage_history = (with_history / total_registry) if total_registry else 0.0
    coverage_history_ge2 = (with_history_ge2 / total_registry) if total_registry else 0.0
    yes_share = (yes_count / winner_total) if winner_total else 0.0
    no_share = (no_count / winner_total) if winner_total else 0.0
    mismatch_rate = (len(sanity_mismatches) / sanity_checked) if sanity_checked else 0.0

    lines: list[str] = []
    lines.append("# Market Data Coverage Report")
    lines.append("")
    lines.append("## Inputs")
    lines.append(f"- Registry (DATA-06): `{REGISTRY_PATH}`")
    lines.append(f"- Prices (DATA-05/#69): `{PRICES_PATH}`")
    lines.append(f"- DuckDB `markets` (DATA-07): `{os.getenv('DUCKDB_PATH', str(DEFAULT_DB_PATH))}`")
    lines.append("")
    lines.append("## Summary")
    lines.append(f"- Registry rows: **{total_registry}**")
    lines.append(
        "- Date range (registry): "
        f"**{start_min.isoformat() if start_min else '-'}** .. "
        f"**{end_max.isoformat() if end_max else '-'}**"
    )
    lines.append(
        "- `markets` table rows (DATA-07): "
        f"**{markets_snapshot.row_count}** "
        f"(close_date: {markets_snapshot.min_close_date or '-'} .. {markets_snapshot.max_close_date or '-'})"
    )
    lines.append(
        f"- Winner share: YES **{yes_count}/{winner_total} ({yes_share:.2%})**, "
        f"NO **{no_count}/{winner_total} ({no_share:.2%})**"
    )
    lines.append(
        "- Price history coverage: "
        f"**{with_history}/{total_registry} ({coverage_history:.2%})** with >=1 point; "
        f"**{with_history_ge2}/{total_registry} ({coverage_history_ge2:.2%})** with >=2 points"
    )
    lines.append("")
    lines.append("## Bracket Distribution")
    for label, count in sorted(bracket_counter.items(), key=lambda item: (-item[1], item[0])):
        lines.append(f"- {label}: {count}")
    lines.append("")
    lines.append("## Sanity Check (last p_market vs resolved outcome)")
    lines.append(f"- Threshold: `|last_p - expected| > {SANITY_THRESHOLD}`")
    lines.append(
        f"- Checked resolved markets with history: **{sanity_checked}**"
    )
    lines.append(
        f"- Mismatches: **{len(sanity_mismatches)} ({mismatch_rate:.2%})**"
    )
    lines.append("")

    if sanity_mismatches:
        lines.append("### Mismatch List")
        for row in sorted(sanity_mismatches, key=lambda item: item["delta"], reverse=True):
            lines.append(
                "- token_id={token} event_id={event} delta={delta:.3f} "
                "last_p={last_p:.3f} expected={expected:.1f} points={points} question={question}".format(
                    token=row["token_id"],
                    event=row["event_id"],
                    delta=row["delta"],
                    last_p=row["last_p"],
                    expected=row["expected"],
                    points=row["points"],
                    question=row["question"],
                )
            )
    else:
        lines.append("No sanity mismatches above threshold.")

    lines.append("")
    lines.append(
        "_Interpretation: mismatch rate should be close to 0 for healthy resolved-market history data._"
    )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    try:
        report = _build_report()
    except InputDataError as exc:
        print(f"ERROR: {exc}")
        raise SystemExit(1) from exc

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(report)
    print(report)
    print(f"\nSaved report: {REPORT_PATH}")


if __name__ == "__main__":
    main()
