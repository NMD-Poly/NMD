"""Unit tests for the read-only Polymarket CLOB client."""

from backend.data.clob import _normalize_book


def test_normalize_book_preserves_snapshot_metadata() -> None:
    raw = {
        "market": "condition-1",
        "asset_id": "token-yes",
        "timestamp": "1760000000",
        "hash": "book-hash",
        "bids": [{"price": "0.49", "size": "100"}],
        "asks": [{"price": "0.51", "size": "80"}],
        "min_order_size": "1",
        "tick_size": "0.01",
        "last_trade_price": "0.50",
    }

    book = _normalize_book("token-yes", raw)

    assert book.market == "condition-1"
    assert book.timestamp == "1760000000"
    assert book.hash == "book-hash"
    assert book.min_order_size == "1"
    assert book.tick_size == "0.01"
    assert book.last_trade_price == 0.50
