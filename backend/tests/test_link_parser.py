"""Tests for pure Telegram link parsing, masking, and batch limits."""

from __future__ import annotations

import pytest

from app.services.link_parser import (
    MAX_LINKS_PER_BATCH,
    LinkParseError,
    PRIVATE_INVITE,
    PUBLIC_USERNAME,
    mask_for_display,
    parse_link,
    split_batch,
    split_link_tokens,
)


@pytest.mark.parametrize(
    "raw",
    [
        "t.me/example_group",
        "https://t.me/example_group",
        "http://t.me/example_group",
        "https://www.t.me/example_group",
        "https://telegram.me/example_group",
        "https://telegram.dog/example_group/",
        "https://t.me/Example_Group",
        "tg://resolve?domain=example_group",
        "tg:resolve?domain=example_group",
    ],
)
def test_parse_public_links_and_normalize(raw: str) -> None:
    parsed = parse_link(raw)

    assert parsed.kind == PUBLIC_USERNAME
    assert parsed.public_username == "example_group"
    assert parsed.normalized_url == "https://t.me/example_group"
    assert parsed.secret_invite_url is None
    assert parsed.display == "t.me/example_group"


@pytest.mark.parametrize(
    "raw",
    [
        "t.me/example_group/12345",
        "https://t.me/example_group/12345?single",
        "https://telegram.me/example_group/42",
    ],
)
def test_post_links_resolve_to_their_channel_username(raw: str) -> None:
    parsed = parse_link(raw)

    assert parsed.kind == PUBLIC_USERNAME
    assert parsed.public_username == "example_group"


@pytest.mark.parametrize(
    "raw",
    [
        "t.me/+AbCdEf123456",
        "https://t.me/+AbCdEf123456",
        "https://telegram.me/+AbCdEf123456",
        "t.me/joinchat/AbCdEf123456",
        "https://t.me/joinchat/AbCdEf123456",
        "tg://join?invite=AbCdEf123456",
        "tg:join?invite=AbCdEf123456",
    ],
)
def test_parse_private_invite_links_without_leaking_hash(raw: str) -> None:
    parsed = parse_link(raw)

    assert parsed.kind == PRIVATE_INVITE
    assert parsed.invite_hash == "AbCdEf123456"
    assert parsed.public_username is None
    assert parsed.normalized_url is None
    assert parsed.secret_invite_url == "https://t.me/+AbCdEf123456"
    assert parsed.display == "t.me/+••••3456"
    assert "AbCdEf12" not in parsed.display


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("https://example.com/example_group", "unsupported_link"),
        ("https://t.me.evil.example/example_group", "unsupported_link"),
        ("https://user:pass@t.me/example_group", "unsupported_link"),
        ("https://t.me:8443/example_group", "unsupported_link"),
        ("ftp://t.me/example_group", "unsupported_link"),
        ("javascript:alert(1)", "unsupported_link"),
        ("https://t.me/share/url?url=https://example.com", "reserved_link"),
        ("https://t.me/c/123456/78", "reserved_link"),
        ("https://t.me/joinchat/", "invite_invalid"),
        ("https://t.me/+short", "invite_invalid"),
        ("https://t.me/+AbCdEf123456/extra", "invite_invalid"),
        ("https://t.me/joinchat/AbCdEf123456/extra", "invite_invalid"),
        ("https://t.me/abc", "username_invalid"),
        ("https://t.me/12345678", "username_invalid"),
        ("https://t.me/example_group/not-a-post", "username_invalid"),
        ("https://t.me/example_group/123/extra", "username_invalid"),
        ("tg://resolve", "username_invalid"),
        ("tg://resolve?domain=share", "username_invalid"),
        ("tg://join", "invite_invalid"),
        ("tg://join?invite=bad", "invite_invalid"),
        ("tg://unknown?domain=example_group", "unsupported_link"),
        ("https://t.me/" + "a" * 2100, "too_long"),
    ],
)
def test_reject_invalid_links_with_safe_errors(raw: str, code: str) -> None:
    with pytest.raises(LinkParseError) as caught:
        parse_link(raw)

    assert caught.value.code == code
    assert caught.value.message
    if raw:
        assert raw not in caught.value.message


def test_mask_for_display_hides_invite_hashes_and_truncates() -> None:
    assert mask_for_display("https://t.me/+AbCdEf123456") == "https://t.me/+••••3456"
    assert mask_for_display("t.me/joinchat/AbCdEf123456") == "t.me/joinchat/••••3456"
    assert mask_for_display("https://t.me/join?invite=AbCdEf123456") == (
        "https://t.me/join?invite=••••3456"
    )
    assert mask_for_display("https://telegram.me/+AbCdEf123456/extra") == (
        "https://telegram.me/+••••3456/extra"
    )
    assert mask_for_display("tg://join?invite=AbCdEf123456") == "tg://join?invite=••••3456"
    assert mask_for_display("https://t.me/+abc") == "https://t.me/+••••"
    long_value = "https://example.com/" + "x" * 300
    masked = mask_for_display(long_value)
    assert len(masked) == 120
    assert masked.endswith("…")


def test_split_supports_whitespace_commas_and_semicolons() -> None:
    text = "t.me/a_group, https://t.me/b_group;\n\tt.me/c_group  t.me/d_group"

    assert split_link_tokens(text) == [
        "t.me/a_group",
        "https://t.me/b_group",
        "t.me/c_group",
        "t.me/d_group",
    ]


def test_split_batch_enforces_50_link_limit() -> None:
    fifty = "\n".join(f"https://t.me/group_{index:02d}" for index in range(MAX_LINKS_PER_BATCH))
    assert len(split_batch(fifty)) == 50

    fifty_one = fifty + "\nhttps://t.me/group_50"
    with pytest.raises(LinkParseError) as caught:
        split_batch(fifty_one)
    assert caught.value.code == "too_many_links"
    assert "50" in caught.value.message


def test_split_batch_rejects_empty_input() -> None:
    for value in ("", "   ", "\n\t", ",,,"):
        with pytest.raises(LinkParseError) as caught:
            split_batch(value)
        assert caught.value.code == "empty_input"
