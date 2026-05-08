"""Tests for backend/data/tweet_sources/__init__.py (STRATEGY.md §6)."""

from datetime import datetime, timedelta, timezone
from typing import ClassVar

import pytest

from backend.data.tweet_sources import (
    Tweet,
    all_sources,
    enabled_source_names,
    fetch_all_enabled,
    register,
    unregister,
)

NOW = datetime(2026, 5, 4, 12, 0, 0, tzinfo=timezone.utc)


def _make_tweet(id_: str, src: str, ts: datetime, fetched_at: datetime | None = None) -> Tweet:
    return Tweet(
        id=id_,
        text=f"text-{id_}",
        timestamp=ts,
        url=f"https://example.com/{id_}",
        source=src,
        fetched_at=fetched_at or ts,
        stale=False,
    )


class StaticSource:
    """Test double that returns a canned list of tweets."""

    def __init__(self, name: str, tweets: list[Tweet], enabled: bool = True):
        self.name = name
        self._tweets = tweets
        self.enabled = enabled

    def fetch(self) -> list[Tweet]:
        return list(self._tweets)


class FailingSource:
    name: ClassVar[str] = "failing"
    enabled: bool = True

    def fetch(self) -> list[Tweet]:
        raise RuntimeError("simulated outage")


@pytest.fixture
def clean_registry(monkeypatch):
    """Save / restore the module-level registry so tests don't leak state.

    We additionally clear TWEET_SOURCES so the default "all enabled" branch
    runs unless a test sets it explicitly.
    """
    from backend.data import tweet_sources as ts_module

    original = dict(ts_module._REGISTRY)
    ts_module._REGISTRY.clear()
    monkeypatch.delenv("TWEET_SOURCES", raising=False)
    yield ts_module
    ts_module._REGISTRY.clear()
    ts_module._REGISTRY.update(original)


class TestRegistry:
    def test_register_adds_source(self, clean_registry):
        src = StaticSource("test_a", [])
        register(src)
        assert "test_a" in all_sources()
        assert all_sources()["test_a"] is src

    def test_register_replaces_same_name(self, clean_registry):
        register(StaticSource("test", [_make_tweet("1", "test", NOW)]))
        register(StaticSource("test", []))  # second registration wins
        assert all_sources()["test"].fetch() == []

    def test_unregister_removes(self, clean_registry):
        register(StaticSource("temp", []))
        unregister("temp")
        assert "temp" not in all_sources()

    def test_unregister_unknown_is_safe(self, clean_registry):
        unregister("never-existed")  # must not raise


class TestEnabledSourceNames:
    def test_no_env_returns_all(self, clean_registry, monkeypatch):
        monkeypatch.delenv("TWEET_SOURCES", raising=False)
        register(StaticSource("a", []))
        register(StaticSource("b", []))
        names = set(enabled_source_names())
        assert names == {"a", "b"}

    def test_env_filters_subset(self, clean_registry, monkeypatch):
        register(StaticSource("a", []))
        register(StaticSource("b", []))
        register(StaticSource("c", []))
        monkeypatch.setenv("TWEET_SOURCES", "a,c")
        assert set(enabled_source_names()) == {"a", "c"}

    def test_env_case_insensitive(self, clean_registry, monkeypatch):
        register(StaticSource("Nitter", []))
        monkeypatch.setenv("TWEET_SOURCES", "NITTER")
        assert "Nitter" in enabled_source_names()

    def test_env_unknown_names_ignored(self, clean_registry, monkeypatch):
        register(StaticSource("a", []))
        monkeypatch.setenv("TWEET_SOURCES", "a,does_not_exist")
        assert enabled_source_names() == ["a"]


class TestFetchAllEnabled:
    def test_aggregates_across_sources(self, clean_registry):
        t1 = _make_tweet("1", "a", NOW - timedelta(minutes=10))
        t2 = _make_tweet("2", "b", NOW - timedelta(minutes=5))
        register(StaticSource("a", [t1]))
        register(StaticSource("b", [t2]))
        out = fetch_all_enabled()
        assert {t.id for t in out} == {"1", "2"}
        # newest first
        assert out[0].id == "2"

    def test_dedups_by_id_keeps_freshest_fetched_at(self, clean_registry):
        older = _make_tweet("1", "a", NOW, fetched_at=NOW - timedelta(minutes=5))
        newer = _make_tweet("1", "b", NOW, fetched_at=NOW)
        register(StaticSource("a", [older]))
        register(StaticSource("b", [newer]))
        out = fetch_all_enabled()
        assert len(out) == 1
        assert out[0].source == "b"
        assert out[0].fetched_at == NOW

    def test_disabled_source_skipped(self, clean_registry):
        register(StaticSource("on", [_make_tweet("1", "on", NOW)]))
        register(StaticSource("off", [_make_tweet("2", "off", NOW)], enabled=False))
        out = fetch_all_enabled()
        assert {t.id for t in out} == {"1"}

    def test_failing_source_does_not_kill_aggregator(self, clean_registry):
        register(StaticSource("ok", [_make_tweet("1", "ok", NOW)]))
        register(FailingSource())
        out = fetch_all_enabled()
        assert {t.id for t in out} == {"1"}

    def test_empty_registry_returns_empty(self, clean_registry):
        assert fetch_all_enabled() == []

    def test_env_filter_applies(self, clean_registry, monkeypatch):
        register(StaticSource("a", [_make_tweet("1", "a", NOW)]))
        register(StaticSource("b", [_make_tweet("2", "b", NOW)]))
        monkeypatch.setenv("TWEET_SOURCES", "a")
        out = fetch_all_enabled()
        assert {t.id for t in out} == {"1"}


class TestBuiltInSources:
    """Smoke checks: built-in sources self-register on import."""

    def test_built_ins_registered(self):
        import backend.data.tweet_sources  # noqa: F401
        names = set(all_sources().keys())
        assert {"nitter", "xtracker", "x_api", "webhook"}.issubset(names)

    def test_xtracker_enabled_by_default(self):
        sources = all_sources()
        assert sources["xtracker"].enabled is True

    def test_x_api_disabled_by_default(self):
        sources = all_sources()
        assert sources["x_api"].enabled is False

    def test_webhook_disabled_by_default(self):
        sources = all_sources()
        assert sources["webhook"].enabled is False
