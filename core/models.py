from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    first_name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    last_name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    is_admin: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    is_blacklisted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    registered_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    last_active: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class Chat(Base):
    __tablename__ = "chats"

    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    type: Mapped[str] = mapped_column(String, nullable=False)
    title: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class Blacklist(Base):
    __tablename__ = "blacklist"

    tag: Mapped[str] = mapped_column(String, primary_key=True)
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class SpotifyTrack(Base):
    __tablename__ = "spotify_tracks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    spotify_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    artist: Mapped[str] = mapped_column(String, nullable=False)
    url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    added_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    added_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class ApiToken(Base):
    __tablename__ = "api_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    token_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    label: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    last_used_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )


class Prize(Base):
    __tablename__ = "slot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(128), nullable=False)


class PrizeWin(Base):
    __tablename__ = "prize_wins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    prize_name: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("slot.name", ondelete="RESTRICT"),
        nullable=False,
    )
    won_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class Voucher(Base):
    __tablename__ = "vouchers"
    __table_args__ = (
        CheckConstraint("use_count >= 0", name="ck_vouchers_use_count_ge_0"),
        CheckConstraint("total_games >= 1", name="ck_vouchers_total_games_ge_1"),
        CheckConstraint(
            "use_count <= total_games", name="ck_vouchers_use_le_total"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    # When user_id is NULL, the code is available for reuse.
    user_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    issued_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    used_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    use_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    total_games: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="1"
    )


class VoucherMessage(Base):
    """Track sent voucher DM messages for cleanup when vouchers are used up."""

    __tablename__ = "voucher_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    voucher_code: Mapped[str] = mapped_column(String, nullable=False)
    message_id: Mapped[int] = mapped_column(Integer, nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    cleanup_claimed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    cleanup_lease_until: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    cleanup_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    last_cleanup_error: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )


class Photo(Base):
    __tablename__ = "photos"
    __table_args__ = (
        UniqueConstraint("name", name="uq_photos_name"),
        Index("uq_photos_file_unique_id", "file_unique_id", unique=True),
        Index("uq_photos_public_id", "public_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    added_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    added_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    file_unique_id: Mapped[Optional[str]] = mapped_column(
        String, nullable=True
    )
    media_type: Mapped[str] = mapped_column(
        String, nullable=False, default="photo", server_default="photo"
    )
    mime_type: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    width: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    height: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    duration: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source_duration: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fps: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    file_size: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    media_group_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    chat_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    message_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    caption: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    message_date: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    public_id: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    tags_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    person: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    removed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    removed_reason: Mapped[Optional[str]] = mapped_column(
        String, nullable=True
    )

    @property
    def tags(self) -> list[str]:
        if not self.tags_json:
            return []
        try:
            import json

            value = json.loads(self.tags_json)
            if isinstance(value, list):
                return [str(item) for item in value]
        except Exception:
            pass
        return []


class TdEvent(Base):
    __tablename__ = "td_events"
    __table_args__ = (
        Index("ix_td_events_type_created_at", "type", "created_at"),
    )

    seq: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    type: Mapped[str] = mapped_column(String, nullable=False)
    data_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class TdScreenState(Base):
    __tablename__ = "td_screen_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    blackout: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    paused: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    phase: Mapped[str] = mapped_column(
        String, nullable=False, server_default="auto"
    )
    chat_media: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=true()
    )
    last_status_json: Mapped[Optional[str]] = mapped_column(
        Text, nullable=True
    )
    last_status_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True, server_default=func.current_timestamp()
    )


class AppLock(Base):
    """Keyed lock rows used to serialize multi-row operations across processes."""

    __tablename__ = "app_locks"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)


class DeliveryJob(Base):
    """Durable outbox for Telegram deliveries and announcements."""

    __tablename__ = "delivery_jobs"
    __table_args__ = (
        Index("ix_delivery_jobs_kind_status", "kind", "status"),
        Index("ix_delivery_jobs_available_at", "available_at"),
        Index("ix_delivery_jobs_lease_until", "lease_until"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    dedup_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, server_default="pending"
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    claimed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    lease_until: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class PaymentCollection(Base):
    """Named fee collection with fixed per-person fee parameters."""

    __tablename__ = "payment_collections"
    __table_args__ = (
        CheckConstraint(
            "fee_amount_minor > 0",
            name="ck_payment_collections_fee_positive",
        ),
        CheckConstraint(
            "tolerance_percent >= 0 AND tolerance_percent < 50",
            name="ck_payment_collections_tolerance_range",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    fee_amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    tolerance_percent: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False
    )
    reminders_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )
    created_by: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class CollectionParticipant(Base):
    """Membership of a user in a payment collection."""

    __tablename__ = "collection_participants"
    __table_args__ = (
        Index("ix_collection_participants_user_id", "user_id"),
    )

    collection_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("payment_collections.id", ondelete="CASCADE"),
        primary_key=True,
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )


class GuestPayment(Base):
    """Confirmed guest payment for one or two party guests."""

    __tablename__ = "guest_payments"
    __table_args__ = (
        CheckConstraint(
            "guests_covered IN (1, 2)",
            name="ck_guest_payments_guests_covered",
        ),
        CheckConstraint(
            "second_user_id IS NULL OR "
            "(guests_covered = 2 AND second_user_id <> user_id)",
            name="ck_guest_payments_second_user",
        ),
        CheckConstraint(
            "source IN ('pdf', 'manual')",
            name="ck_guest_payments_source",
        ),
        Index("ix_guest_payments_user_id", "user_id"),
        Index("ix_guest_payments_second_user_id", "second_user_id"),
        Index("ix_guest_payments_collection_id", "collection_id"),
        Index(
            "uq_guest_payments_active_user",
            "collection_id",
            "user_id",
            unique=True,
            sqlite_where=text("cancelled_at IS NULL"),
            postgresql_where=text("cancelled_at IS NULL"),
        ),
        Index(
            "uq_guest_payments_active_second_user",
            "collection_id",
            "second_user_id",
            unique=True,
            sqlite_where=text(
                "cancelled_at IS NULL AND second_user_id IS NOT NULL"
            ),
            postgresql_where=text(
                "cancelled_at IS NULL AND second_user_id IS NOT NULL"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    collection_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("payment_collections.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    second_user_id: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True
    )
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    guests_covered: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="1"
    )
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    payer_details: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime, nullable=True
    )
    cancelled_by: Mapped[Optional[int]] = mapped_column(
        BigInteger, nullable=True
    )


class GuestPaymentUiMessage(Base):
    """Tracked admin-chat messages owned by the guest payments plugin."""

    __tablename__ = "guest_payment_ui_messages"
    __table_args__ = (
        Index(
            "uq_guest_payment_ui_messages_chat_message",
            "chat_id",
            "message_id",
            unique=True,
        ),
        Index("ix_guest_payment_ui_messages_admin_id", "admin_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    admin_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.current_timestamp()
    )
