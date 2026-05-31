"""Tests for XTracker countability filtering."""
from __future__ import annotations

from backend.data.xtracker_count import _is_countable_post


def test_retweet_is_countable() -> None:
    assert _is_countable_post({"text": "RT @someone: useful repost"}) is True


def test_original_post_is_countable() -> None:
    assert _is_countable_post({"text": "Original post"}) is True


def test_reply_field_is_not_countable() -> None:
    assert _is_countable_post({"text": "reply", "in_reply_to_user_id": "123"}) is False


def test_reply_camelcase_field_is_not_countable() -> None:
    assert _is_countable_post({"text": "reply", "inReplyToUserId": "123"}) is False


def test_reply_text_without_reply_metadata_is_countable() -> None:
    assert _is_countable_post({"text": "@someone mention"}) is True
