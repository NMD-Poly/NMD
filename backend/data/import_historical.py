"""Print historical Musk tweet-count windows from a Kaggle CSV.

The script does not mutate ``historical_rates.py``. It prints ready-to-review
``HISTORICAL_WINDOWS`` entries for manual promotion.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

START_DATE = pd.Timestamp("2024-01-01", tz="UTC")
END_DATE = pd.Timestamp("2025-04-30", tz="UTC")
WINDOW_DAYS = 7
WINDOW_HOURS = float(WINDOW_DAYS * 24)
TIMESTAMP_COLUMNS = ("created_at", "createdAt", "timestamp", "date")
REPLY_COLUMNS = ("isReply", "is_reply")


@dataclass(frozen=True)
class WindowCount:
    start: pd.Timestamp
    end_exclusive: pd.Timestamp
    count: int

    @property
    def end_inclusive(self) -> pd.Timestamp:
        return self.end_exclusive - pd.Timedelta(days=1)


def _load_tweets(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, low_memory=False)

    timestamp_column = next((col for col in TIMESTAMP_COLUMNS if col in df.columns), None)
    if timestamp_column is None:
        expected = ", ".join(TIMESTAMP_COLUMNS)
        raise ValueError(f"CSV is missing a timestamp column; expected one of: {expected}")

    parsed_created_at = pd.to_datetime(df[timestamp_column], errors="coerce", utc=True)
    df = df.assign(created_at=parsed_created_at)
    df = df.dropna(subset=["created_at"])

    is_reply = pd.Series(False, index=df.index)
    if "type" in df.columns:
        type_values = df["type"].fillna("").astype(str).str.strip().str.lower()
        is_reply = is_reply | (type_values == "reply")
    for column in REPLY_COLUMNS:
        if column in df.columns:
            reply_values = df[column].astype("string").fillna("")
            is_reply = is_reply | reply_values.str.strip().str.lower().isin(
                {"true", "1", "yes"}
            )

    in_range = (df["created_at"] >= START_DATE) & (
        df["created_at"] < END_DATE + pd.Timedelta(days=1)
    )
    return df.loc[in_range & ~is_reply].copy()


def _count_windows(df: pd.DataFrame) -> list[WindowCount]:
    windows: list[WindowCount] = []
    start = START_DATE
    hard_end = END_DATE + pd.Timedelta(days=1)

    while start + pd.Timedelta(days=WINDOW_DAYS) <= hard_end:
        end_exclusive = start + pd.Timedelta(days=WINDOW_DAYS)
        mask = (df["created_at"] >= start) & (df["created_at"] < end_exclusive)
        count = int(mask.sum())
        windows.append(WindowCount(start=start, end_exclusive=end_exclusive, count=count))
        start = end_exclusive

    return windows


def _anomaly_threshold(counts: list[int]) -> float:
    if not counts:
        return float("inf")
    values = np.asarray(counts, dtype=float)
    return float(values.mean() + 3.0 * values.std(ddof=0))


def _format_window(window: WindowCount, *, anomaly: bool) -> str:
    start_label = window.start.strftime("%Y-%m-%d")
    end_label = window.end_inclusive.strftime("%Y-%m-%d")
    suffix = "  # ANOMALY: count > 3σ" if anomaly else ""
    return f"({window.count}, {WINDOW_HOURS:.1f}),  # {start_label} – {end_label}{suffix}"


def import_historical(path: Path) -> list[str]:
    df = _load_tweets(path)
    windows = _count_windows(df)
    counts = [window.count for window in windows]
    threshold = _anomaly_threshold(counts)
    return [
        _format_window(window, anomaly=window.count > threshold)
        for window in windows
        if window.count > 0
    ]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Print HISTORICAL_WINDOWS rows from a Musk tweets CSV.",
    )
    parser.add_argument("csv_path", type=Path, help="Path to Kaggle Musk tweets CSV")
    args = parser.parse_args()

    if not args.csv_path.exists():
        parser.error(f"CSV file not found: {args.csv_path}")

    for line in import_historical(args.csv_path):
        print(line)


if __name__ == "__main__":
    main()
