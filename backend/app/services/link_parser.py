"""Telegram group/channel link parsing and safe display helpers.

Pure functions only: no database, network, or logging. Private invite hashes
are preserved exactly so the queue service can encrypt them, but the display
helpers in this module never reveal a full invite hash.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

MAX_LINKS_PER_BATCH = 50
MAX_LINK_LENGTH = 2048
MAX_DISPLAY_LENGTH = 120

PUBLIC_USERNAME = "public_username"
PRIVATE_INVITE = "private_invite"

ALLOWED_HOSTS = frozenset({"t.me", "telegram.me", "telegram.dog"})

# t.me paths that are service pages rather than public group/channel usernames.
RESERVED_PATHS = frozenset(
    {
        "addbg",
        "addemoji",
        "addlist",
        "addstickers",
        "addtheme",
        "api",
        "apps",
        "bg",
        "blog",
        "boost",
        "c",
        "confirm",
        "contact",
        "faq",
        "giftcode",
        "invoice",
        "iv",
        "joinchat",
        "login",
        "mtproto",
        "privacy",
        "proxy",
        "public",
        "schema",
        "setlanguage",
        "share",
        "socks",
        "tos",
        "web",
    }
)

USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{4,31}$")
INVITE_HASH_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
POST_ID_RE = re.compile(r"^[0-9]{1,12}$")
TOKEN_SPLIT_RE = re.compile(r"[\s,;]+")
LINK_EXTRACT_RE = re.compile(
    r"(?i)(?<![\w@.-])"
    r"(?:"
    r"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me|telegram\.dog)/[^\s<>\"'`]+"
    r"|tg://(?:resolve|join)\?[^\s<>\"'`]+"
    r")"
)
TRAILING_LINK_PUNCTUATION = ".,;:!?)]}>\"'`，。；：！？）】》」』”’"
MASK_INVITE_RE = re.compile(
    r"(?i)((?:(?:t\.me|telegram\.me|telegram\.dog)/(?:\+|joinchat/))|(?:[?&]invite=))"
    r"([A-Za-z0-9_-]+)"
)


class LinkParseError(ValueError):
    """A safe, user-facing link validation error."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ParsedLink:
    kind: str
    public_username: str | None = None
    invite_hash: str | None = None

    @property
    def normalized_url(self) -> str | None:
        """Canonical public URL. Always ``None`` for private invites."""

        if self.kind == PUBLIC_USERNAME and self.public_username:
            return f"https://t.me/{self.public_username}"
        return None

    @property
    def secret_invite_url(self) -> str | None:
        """Canonical private invite URL. Only for encryption; never store plainly."""

        if self.kind == PRIVATE_INVITE and self.invite_hash:
            return f"https://t.me/+{self.invite_hash}"
        return None

    @property
    def display(self) -> str:
        if self.kind == PUBLIC_USERNAME and self.public_username:
            return f"t.me/{self.public_username}"
        if self.invite_hash:
            return f"t.me/+••••{self.invite_hash[-4:]}"
        return "Private invite"


def _mask_match(match: re.Match[str]) -> str:
    prefix, value = match.group(1), match.group(2)
    if len(value) <= 4:
        return f"{prefix}••••"
    return f"{prefix}••••{value[-4:]}"


def mask_for_display(raw: str) -> str:
    """Return a short, safe rendering of arbitrary input for preview lists.

    Invite-like hashes are masked; the result is truncated so oversized input
    cannot flood the UI.
    """

    collapsed = " ".join(raw.split())
    masked = MASK_INVITE_RE.sub(_mask_match, collapsed)
    if len(masked) > MAX_DISPLAY_LENGTH:
        masked = masked[: MAX_DISPLAY_LENGTH - 1] + "…"
    return masked


def split_link_tokens(text: str) -> list[str]:
    """Split pasted text into link tokens on whitespace, commas, and semicolons."""

    return [token for token in TOKEN_SPLIT_RE.split(text.strip()) if token]


def split_batch(text: str, *, limit: int = MAX_LINKS_PER_BATCH) -> list[str]:
    """Split a bulk paste and enforce the per-batch entry limit."""

    tokens = split_link_tokens(text)
    if not tokens:
        raise LinkParseError("empty_input", "Paste at least one Telegram link.")
    if len(tokens) > limit:
        raise LinkParseError(
            "too_many_links",
            f"Paste up to {limit} links at a time. Found {len(tokens)} entries.",
        )
    return tokens


def extract_links(text: str, *, limit: int = MAX_LINKS_PER_BATCH) -> list[str]:
    """Extract Telegram link candidates from arbitrary pasted message text.

    Unlike :func:`split_batch`, surrounding words and punctuation are ignored
    and only Telegram-looking links are returned. Invalid Telegram-looking
    candidates are kept so the caller can report a safe validation error for
    each one instead of silently dropping it.
    """

    if not text or not text.strip():
        raise LinkParseError("empty_input", "Paste text containing at least one Telegram link.")
    candidates: list[str] = []
    for match in LINK_EXTRACT_RE.finditer(text):
        value = match.group(0).strip()
        while value and value[-1] in TRAILING_LINK_PUNCTUATION:
            value = value[:-1]
        if value:
            candidates.append(value)
    if not candidates:
        raise LinkParseError(
            "no_links_found",
            "No Telegram links were found in the pasted text.",
        )
    if len(candidates) > limit:
        raise LinkParseError(
            "too_many_links",
            f"Paste up to {limit} links at a time. Found {len(candidates)} links.",
        )
    return candidates


def _parse_tg_link(value: str) -> ParsedLink:
    try:
        parts = urlsplit(value)
    except ValueError as error:
        raise LinkParseError("invalid_link", "This is not a valid Telegram link.") from error
    action = (parts.netloc or parts.path).strip("/").lower()
    query = parse_qs(parts.query)

    if action == "resolve":
        domains = query.get("domain") or []
        if len(domains) != 1:
            raise LinkParseError(
                "username_invalid",
                "This Telegram link is missing a valid channel or group username.",
            )
        username = domains[0]
        if username.lower() in RESERVED_PATHS or not USERNAME_RE.match(username):
            raise LinkParseError(
                "username_invalid",
                "This does not look like a valid Telegram username link.",
            )
        return ParsedLink(kind=PUBLIC_USERNAME, public_username=username.lower())

    if action == "join":
        invites = query.get("invite") or []
        if len(invites) != 1 or not INVITE_HASH_RE.match(invites[0]):
            raise LinkParseError(
                "invite_invalid",
                "This private invite link looks incomplete or invalid.",
            )
        return ParsedLink(kind=PRIVATE_INVITE, invite_hash=invites[0])

    raise LinkParseError(
        "unsupported_link",
        "Only Telegram channel, group, and private invite links are supported.",
    )


def _parse_tme_segments(segments: list[str]) -> ParsedLink:
    if not segments:
        raise LinkParseError(
            "invalid_link",
            "This link does not point to a Telegram group or channel.",
        )

    first = segments[0]
    if first.startswith("+"):
        invite_hash = first[1:]
        if len(segments) != 1 or not INVITE_HASH_RE.match(invite_hash):
            raise LinkParseError(
                "invite_invalid",
                "This private invite link looks incomplete or invalid.",
            )
        return ParsedLink(kind=PRIVATE_INVITE, invite_hash=invite_hash)

    lowered = first.lower()
    if lowered == "joinchat":
        if len(segments) != 2 or not INVITE_HASH_RE.match(segments[1]):
            raise LinkParseError(
                "invite_invalid",
                "This private invite link looks incomplete or invalid.",
            )
        return ParsedLink(kind=PRIVATE_INVITE, invite_hash=segments[1])

    if lowered in RESERVED_PATHS:
        raise LinkParseError(
            "reserved_link",
            "This t.me path is not a group or channel username.",
        )

    if not USERNAME_RE.match(first):
        raise LinkParseError(
            "username_invalid",
            "This does not look like a valid Telegram username link.",
        )

    if len(segments) > 2 or (len(segments) == 2 and not POST_ID_RE.match(segments[1])):
        raise LinkParseError(
            "username_invalid",
            "This does not look like a valid Telegram post link.",
        )

    return ParsedLink(kind=PUBLIC_USERNAME, public_username=lowered)


def parse_link(raw: str) -> ParsedLink:
    """Parse one public, private-invite, or tg:// Telegram link.

    Supported forms (scheme and ``www.`` are optional, ``http`` is upgraded):
      - ``t.me/<username>`` and ``t.me/<username>/<post>``
      - ``t.me/+<invite-hash>`` and ``t.me/joinchat/<invite-hash>``
      - ``telegram.me/...`` and ``telegram.dog/...``
      - ``tg://resolve?domain=<username>`` and ``tg://join?invite=<hash>``
    """

    value = raw.strip()
    if not value:
        raise LinkParseError("empty", "Enter a Telegram link.")
    if len(value) > MAX_LINK_LENGTH:
        raise LinkParseError(
            "too_long",
            "This link is too long to be a Telegram invitation link.",
        )

    if value.lower().startswith("tg:"):
        return _parse_tg_link(value)

    if "://" in value:
        candidate = value
    else:
        # Bare values may be ``host/path`` or ``host:port/path``. Reject other
        # URI schemes such as ``javascript:`` or ``data:`` up front so they
        # are never mistaken for a host with a port.
        scheme_match = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*):", value)
        if scheme_match and scheme_match.group(1).lower() not in ALLOWED_HOSTS:
            raise LinkParseError("unsupported_link", "Only Telegram links are supported.")
        candidate = f"https://{value}"

    try:
        parts = urlsplit(candidate)
    except ValueError as error:
        raise LinkParseError("invalid_link", "This is not a valid link.") from error

    if parts.scheme.lower() not in {"http", "https"}:
        raise LinkParseError("unsupported_link", "Only Telegram links are supported.")
    if parts.username is not None or parts.password is not None:
        raise LinkParseError("unsupported_link", "Only Telegram links are supported.")
    try:
        port = parts.port
    except ValueError as error:
        raise LinkParseError("invalid_link", "This is not a valid link.") from error
    if port is not None:
        raise LinkParseError(
            "unsupported_link",
            "Only standard Telegram links (t.me, telegram.me, telegram.dog) are supported.",
        )

    host = (parts.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if host not in ALLOWED_HOSTS:
        raise LinkParseError(
            "unsupported_link",
            "Only Telegram links (t.me, telegram.me, telegram.dog) are supported.",
        )

    segments = [segment for segment in parts.path.split("/") if segment]
    return _parse_tme_segments(segments)
