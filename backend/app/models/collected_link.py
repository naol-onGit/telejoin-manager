"""Account-scoped collected Telegram links.

Public links keep their exact original URL in plain text. Private invite links
are stored encrypted, deduplicated per account through a fingerprint. Links
are removed softly so queue/history references can be retained.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, utcnow
from app.models.enums import (
    AccessRequirement,
    CollectedLinkStatus,
    LinkType,
    sql_in,
)


class CollectedLink(Base):
    __tablename__ = "collected_links"
    __table_args__ = (
        CheckConstraint(sql_in("link_type", LinkType), name="link_type_valid"),
        CheckConstraint(
            "(link_type = 'public_username' AND public_username IS NOT NULL "
            "AND original_url IS NOT NULL AND invite_url_encrypted IS NULL) "
            "OR (link_type = 'private_invite' AND invite_url_encrypted IS NOT NULL "
            "AND public_username IS NULL AND original_url IS NULL)",
            name="link_payload_matches_type",
        ),
        CheckConstraint(
            sql_in("access_requirement", AccessRequirement),
            name="access_requirement_valid",
        ),
        CheckConstraint(sql_in("status", CollectedLinkStatus), name="status_valid"),
        CheckConstraint(
            f"manual_override_status IS NULL OR {sql_in('manual_override_status', CollectedLinkStatus)}",
            name="manual_override_status_valid",
        ),
        UniqueConstraint("account_id", "fingerprint", name="uq_collected_links_account_fingerprint"),
        Index("ix_collected_links_account_id", "account_id"),
        Index("ix_collected_links_account_status", "account_id", "status"),
        Index("ix_collected_links_account_added", "account_id", "added_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("telegram_account.id", ondelete="CASCADE"),
        nullable=False,
    )
    link_type: Mapped[str] = mapped_column(String(20), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)

    # Public links: exact original URL and canonical normalized URL.
    # Private invites: only encrypted original URL is stored.
    original_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    public_username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    invite_url_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)

    community_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    community_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    community_username: Mapped[str | None] = mapped_column(String(64), nullable=True)

    access_requirement: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=AccessRequirement.UNKNOWN.value,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=CollectedLinkStatus.PENDING_VALIDATION.value,
    )
    manual_override_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    manual_override_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    manual_override_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    last_validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    validation_evidence_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    validation_evidence_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
