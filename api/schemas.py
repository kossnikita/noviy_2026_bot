from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, computed_field


class _ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---- Users ----


class UserOut(_ORM):
    id: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_admin: bool
    is_blacklisted: bool
    registered_at: datetime
    last_active: datetime


class UserCreate(BaseModel):
    id: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_admin: bool = False
    is_blacklisted: bool = False


class UserUpdate(BaseModel):
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_admin: Optional[bool] = None
    is_blacklisted: Optional[bool] = None


class BlacklistByUsername(BaseModel):
    username: str


class BlacklistByUsernameOut(BaseModel):
    updated: int


# ---- Chats ----


class ChatOut(_ORM):
    chat_id: int
    type: str
    title: Optional[str] = None
    created_at: datetime


class ChatCreate(BaseModel):
    chat_id: int
    type: str
    title: Optional[str] = None


class ChatUpdate(BaseModel):
    type: Optional[str] = None
    title: Optional[str] = None


class CountOut(BaseModel):
    count: int


# ---- Blacklist ----


class BlacklistOut(_ORM):
    tag: str
    note: Optional[str] = None
    created_at: datetime


class BlacklistCreate(BaseModel):
    tag: str
    note: Optional[str] = None


class BlacklistUpdate(BaseModel):
    note: Optional[str] = None


# ---- Settings ----


class SettingOut(_ORM):
    key: str
    value: Optional[str] = None


class SettingUpsert(BaseModel):
    value: Optional[str] = None


# ---- Spotify tracks ----


class SpotifyTrackOut(_ORM):
    id: int
    spotify_id: str
    name: str
    artist: str
    url: Optional[str] = None
    added_by: int
    added_at: datetime


class SpotifyTrackCreate(BaseModel):
    spotify_id: str
    name: str
    artist: str
    url: Optional[str] = None
    added_by: int


class SpotifyTrackUpdate(BaseModel):
    spotify_id: Optional[str] = None
    name: Optional[str] = None
    artist: Optional[str] = None
    url: Optional[str] = None
    added_by: Optional[int] = None


class ExistsOut(BaseModel):
    exists: bool


class DeletedOut(BaseModel):
    deleted: int


# ---- Prizes ----


class PrizeOut(_ORM):
    name: str
    title: str


class PrizeCreate(BaseModel):
    name: str
    title: str


class PrizeUpdate(BaseModel):
    title: str


class PrizeWinOut(BaseModel):
    id: int
    user_id: int
    prize: PrizeOut
    won_at: datetime


class PrizeWinCreate(BaseModel):
    user_id: int
    prize_name: str
    won_at: Optional[datetime] = None


class PrizeWinsCreate(BaseModel):
    wins: list[PrizeWinCreate]


# ---- Vouchers ----


class VoucherCreate(BaseModel):
    user_id: int
    issued_by: Optional[int] = None
    total_games: int = 1


class VoucherOut(_ORM):
    id: int
    code: str
    user_id: Optional[int] = None
    issued_by: Optional[int] = None
    created_at: datetime
    used_at: Optional[datetime] = None
    use_count: int = 0
    total_games: int = 1

    @computed_field
    @property
    def remaining_games(self) -> int:
        return max(0, self.total_games - self.use_count)


class VoucherMessageCreate(BaseModel):
    user_id: int
    voucher_code: str
    message_id: int


class VoucherMessageOut(_ORM):
    id: int
    user_id: int
    voucher_code: str
    message_id: int
    sent_at: datetime
    deleted_at: Optional[datetime] = None


# ---- Photos ----


class PhotoCreate(BaseModel):
    name: str
    url: str
    added_by: int


class PhotoOut(_ORM):
    id: int
    name: str
    url: str
    added_by: int
    added_at: datetime
    file_unique_id: Optional[str] = None
    media_type: str = "photo"
    mime_type: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    duration: Optional[float] = None
    source_duration: Optional[float] = None
    fps: Optional[int] = None
    file_size: Optional[int] = None
    sha256: Optional[str] = None
    media_group_id: Optional[str] = None
    chat_id: Optional[int] = None
    message_id: Optional[int] = None
    caption: Optional[str] = None
    message_date: Optional[datetime] = None
    public_id: Optional[str] = None
    tags: list[str] = []
    person: Optional[str] = None
    removed_at: Optional[datetime] = None
    removed_reason: Optional[str] = None


# ---- Mini App ----


class MiniAppUserOut(BaseModel):
    id: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_admin: bool = True


class MiniAppTrackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    spotify_id: str
    name: str
    artist: str
    url: Optional[str] = None
    added_by: int
    added_at: Optional[datetime] = None
    author_username: Optional[str] = None
    author_first_name: Optional[str] = None
    author_last_name: Optional[str] = None
    author_label: str


class MiniAppUserPage(BaseModel):
    items: list[UserOut]
    total: int


class MiniAppUserCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int = Field(gt=0, le=9223372036854775807)
    username: Optional[str] = Field(default=None, max_length=64)
    first_name: Optional[str] = Field(default=None, max_length=64)
    last_name: Optional[str] = Field(default=None, max_length=64)
    is_admin: bool = False
    is_blacklisted: bool = False


class MiniAppUserPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Optional[str] = Field(default=None, max_length=64)
    first_name: Optional[str] = Field(default=None, max_length=64)
    last_name: Optional[str] = Field(default=None, max_length=64)
    is_admin: Optional[bool] = None
    is_blacklisted: Optional[bool] = None


class MiniAppAccessOut(BaseModel):
    allow_new_users: bool
    guest_features_enabled: bool


class MiniAppAccessPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class MiniAppUsersSummaryOut(BaseModel):
    total: int
    admins: int
    banned: int


class MiniAppCollectionOut(BaseModel):
    id: int
    title: str
    fee_amount_minor: int
    fee_amount: str
    currency: str
    tolerance_percent: str
    reminders_enabled: bool
    created_by: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    participants_count: int = 0
    paid_count: int = 0
    unpaid_count: int = 0
    total_minor: int = 0
    payments_count: int = 0


class MiniAppCollectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=128)
    fee_amount: str = Field(min_length=1, max_length=32)
    currency: str = Field(
        min_length=3, max_length=3, pattern=r"^[A-Za-z]{3}$"
    )
    tolerance_percent: str = Field(min_length=1, max_length=16)
    reminders_enabled: bool = False


class MiniAppCollectionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[str] = Field(default=None, max_length=128)
    fee_amount: Optional[str] = Field(default=None, max_length=32)
    tolerance_percent: Optional[str] = Field(default=None, max_length=16)
    reminders_enabled: Optional[bool] = None


class MiniAppCollectionSummaryOut(BaseModel):
    id: int
    title: str
    fee_amount_minor: int
    fee_amount: str
    currency: str
    tolerance_percent: str
    reminders_enabled: bool
    unique_payers: int
    payments_count: int
    anonymous_halves: int
    total_minor: int
    unpaid_count: int
    participants_count: int
    paid_count: int


class MiniAppFinanceOverviewOut(BaseModel):
    available: bool
    collections_count: int
    unpaid_count: int
    payments_count: int
    totals_minor: dict[str, int] = Field(default_factory=dict)


class MiniAppCollectionParticipantOut(UserOut):
    paid: bool


class MiniAppCollectionParticipantPage(BaseModel):
    items: list[MiniAppCollectionParticipantOut]
    total: int


class MiniAppCollectionParticipantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(gt=0, le=9223372036854775807)


class MiniAppCollectionCopyOut(BaseModel):
    added: int


class MiniAppUserCollectionOut(BaseModel):
    id: int
    title: str
    fee_amount_minor: int
    fee_amount: str
    currency: str
    tolerance_percent: str
    reminders_enabled: bool
    participates: bool


class MiniAppUserCollectionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participates: bool


class MiniAppTracksSummaryOut(BaseModel):
    total: int
    accepting_enabled: bool
    accepting: bool
    closed: bool
    close_at_ts: Optional[int] = None
    max_tracks_per_user: int
    max_track_duration_ms: int


class MiniAppOverviewOut(BaseModel):
    access: MiniAppAccessOut
    users: MiniAppUsersSummaryOut
    tracks: MiniAppTracksSummaryOut
    finance: MiniAppFinanceOverviewOut


class MiniAppTrackPage(BaseModel):
    items: list[MiniAppTrackOut]
    total: int


class MiniAppTrackSettingsOut(BaseModel):
    max_tracks_per_user: int
    max_track_duration_ms: int
    tracks_close_at_ts: Optional[int] = None
    tracks_closed: bool
    tracks_accepting_enabled: bool
    tracks_accepting: bool
    event_timezone: str


class MiniAppTrackSettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_tracks_per_user: Optional[int] = None
    max_track_duration_ms: Optional[int] = None
    tracks_close_at_ts: Optional[int] = None


class MiniAppCandidateOut(BaseModel):
    user_id: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_blacklisted: bool = False


class MiniAppCandidateLookupOut(BaseModel):
    status: str
    candidate: Optional[MiniAppCandidateOut] = None
    reason: Optional[str] = None


class MiniAppPaymentOut(BaseModel):
    id: int
    collection_id: int
    user_id: int
    second_user_id: Optional[int] = None
    first_user: Optional[UserOut] = None
    second_user: Optional[UserOut] = None
    amount_minor: int
    currency: str
    guests_covered: int
    source: str
    payer_details: Optional[str] = None
    created_by: Optional[int] = None
    created_at: datetime
    cancelled_at: Optional[datetime] = None
    cancelled_by: Optional[int] = None


class MiniAppPaymentActionOut(BaseModel):
    status: str
    payment: Optional[MiniAppPaymentOut] = None


class MiniAppPaymentPage(BaseModel):
    items: list[MiniAppPaymentOut]
    total: int


class MiniAppUnpaidPage(BaseModel):
    items: list[UserOut]
    total: int


class MiniAppLookupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=200)


class MiniAppManualPaymentRequest(MiniAppLookupRequest):
    user_id: int = Field(gt=0, le=9223372036854775807)


class MiniAppSecondUserAttachRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(gt=0, le=9223372036854775807)


class MiniAppStatementRowOut(BaseModel):
    row_index: int
    date: Optional[str] = None
    status: str
    reason: Optional[str] = None
    candidate: Optional[MiniAppCandidateOut] = None
    amount_minor: Optional[int] = None
    currency: Optional[str] = None
    guests_covered: int = 1
    details: str = ""


class MiniAppStatementAnalysisOut(BaseModel):
    rows: list[MiniAppStatementRowOut]
    errors: list[str] = []


class MiniAppStatementConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(gt=0, le=9223372036854775807)
    amount_minor: int = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    guests_covered: int = Field(ge=1, le=2)
    details: Optional[str] = Field(default=None, max_length=1000)


class MiniAppApiTokenOut(BaseModel):
    id: int
    name: str
    created_at: datetime
    is_protected: bool


class MiniAppApiTokenPage(BaseModel):
    items: list[MiniAppApiTokenOut]
    total: int


class MiniAppApiTokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    token_hash: str = Field(
        min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$"
    )
