"""Tests for token comparison helpers."""

from __future__ import annotations

from app.services.security_service import generate_token, tokens_match


def test_generated_tokens_are_unique_and_long() -> None:
    first = generate_token()
    second = generate_token()

    assert first != second
    assert len(first) >= 48
    assert not any(character.isspace() for character in first)


def test_tokens_match_requires_exact_value(token: str) -> None:
    assert tokens_match(token, token) is True
    assert tokens_match(token, token + "x") is False
    assert tokens_match(token, token[:-1]) is False
    assert tokens_match(token, "") is False
    assert tokens_match(token, None) is False
    assert tokens_match("", "") is False
