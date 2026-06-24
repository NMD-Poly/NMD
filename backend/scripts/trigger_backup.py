"""Trigger a protected backend DuckDB backup without exposing API key in argv."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Protocol
from urllib.parse import urljoin
from urllib.request import Request, urlopen


class FetchJson(Protocol):
    def __call__(self, url: str, headers: dict[str, str], *, timeout: float) -> dict: ...



def _post_json(url: str, headers: dict[str, str], *, timeout: float) -> dict:
    request = Request(url, data=b"", headers=headers, method="POST")
    with urlopen(request, timeout=timeout) as response:
        body = response.read().decode("utf-8")
    return json.loads(body)


def trigger_backup(
    base_url: str,
    api_key: str | None = None,
    *,
    fetch: FetchJson | None = None,
    timeout: float = 10.0,
) -> dict:
    effective_api_key = api_key or os.getenv("API_KEY")
    if not effective_api_key:
        raise ValueError("API key is required")

    url = urljoin(base_url.rstrip("/") + "/", "api/admin/duckdb-backup")
    headers = {"Authorization": f"Bearer {effective_api_key}"}
    if fetch is not None:
        return fetch(url, headers, timeout=timeout)
    return _post_json(url, headers, timeout=timeout)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--api-key",
        default=os.getenv("API_KEY"),
        help="Backend API key. Defaults to API_KEY from the environment.",
    )
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args(argv)
    if not args.api_key:
        parser.error("--api-key is required when API_KEY is not set")

    result = trigger_backup(args.base_url, args.api_key, timeout=args.timeout)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
