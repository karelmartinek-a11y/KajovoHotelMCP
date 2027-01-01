import base64
import ipaddress
from datetime import date, datetime
from typing import Literal
from urllib.parse import urlsplit

try:
    from enum import StrEnum
except ImportError:  # pragma: no cover
    from enum import Enum

    class StrEnum(str, Enum):
        pass


from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.security.rbac import normalize_role


class ApiErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str | None = None
    details: object | None = None


class ApiErrorEnvelope(BaseModel):
    error: ApiErrorDetail


class ChatParticipantRead(BaseModel):
    id: int
    display_name: str
    email: str
    is_active: bool


class ChatMessageRead(BaseModel):
    id: int
    conversation_id: int
    sender_id: int
    is_mine: bool = False
    body: str
    sent_at: datetime
    read_at: datetime | None = None


class ChatMessageResult(BaseModel):
    state: Literal["confirmed", "not_found"]
    message: ChatMessageRead | None = None


class ChatConversationRead(BaseModel):
    id: int
    participant: ChatParticipantRead
    last_message: ChatMessageRead | None = None
    unread_count: int


class ChatConversationCreate(BaseModel):
    recipient_id: int


class ChatMessageCreate(BaseModel):
    recipient_id: int
    body: str = Field(min_length=1, max_length=4000)
    client_message_id: str = Field(min_length=1, max_length=64)


class ChatReadThrough(BaseModel):
    through_message_id: int


class WebPushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=255)
    auth: str = Field(min_length=1, max_length=255)

    @field_validator("p256dh", "auth")
    @classmethod
    def validate_key(cls, value: str) -> str:
        try:
            decoded = base64.b64decode(value + "=" * ((4 - len(value) % 4) % 4), altchars=b"-_", validate=True)
        except Exception as exc:
            raise ValueError("Push key must be base64url encoded.") from exc
        if len(decoded) < 16:
            raise ValueError("Push key is too short.")
        return value


class WebPushSubscriptionCreate(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2048)
    keys: WebPushKeys

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Push endpoint must be an HTTPS URL.")
        if parsed.port not in (None, 443):
            raise ValueError("Push endpoint must use the default HTTPS port.")
        try:
            address = ipaddress.ip_address(parsed.hostname)
        except ValueError:
            address = None
        host = parsed.hostname.lower().rstrip(".")
        allowed_push_hosts = (".googleapis.com", ".push.services.mozilla.com", ".push.apple.com", ".notify.windows.com")
        if (
            host == "localhost"
            or (address is not None and not address.is_global)
            or not any(host.endswith(suffix) for suffix in allowed_push_hosts)
        ):
            raise ValueError("Push endpoint host is invalid.")
        return value


class WebPushSubscriptionDelete(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2048)


class ChatPushConfigRead(BaseModel):
    enabled: bool
    public_key: str | None
    participant_id: int


class ChatPushSubscriptionStatus(BaseModel):
    subscribed: bool
    participant_id: int | None


class ReportCreate(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    status: str = Field(default="open", pattern="^(open|in_progress|closed)$")


class ReportUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    status: str | None = Field(default=None, pattern="^(open|in_progress|closed)$")


class ReportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    description: str | None
    status: str
    created_at: datetime | None
    updated_at: datetime | None
    photos: list["MediaPhotoRead"] = Field(default_factory=list)


class BreakfastStatus(StrEnum):
    PENDING = "pending"
    PREPARING = "preparing"
    SERVED = "served"
    CANCELLED = "cancelled"


class BreakfastOrderBase(BaseModel):
    service_date: date
    room_number: str = Field(min_length=1, max_length=32)
    guest_name: str = Field(min_length=1, max_length=255)
    guest_count: int = Field(ge=1, le=20)
    status: BreakfastStatus = BreakfastStatus.PENDING
    diet_no_gluten: bool = False
    diet_no_milk: bool = False
    diet_no_pork: bool = False


class BreakfastOrderCreate(BreakfastOrderBase):
    model_config = ConfigDict(extra="forbid")


class BreakfastOrderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_updated_at: datetime | None = None
    service_date: date | None = None
    room_number: str | None = Field(default=None, min_length=1, max_length=32)
    guest_name: str | None = Field(default=None, min_length=1, max_length=255)
    guest_count: int | None = Field(default=None, ge=1, le=20)
    status: BreakfastStatus | None = None
    diet_no_gluten: bool | None = None
    diet_no_milk: bool | None = None
    diet_no_pork: bool | None = None


class BreakfastReservationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reservation_id: str
    guest_name: str | None = None
    arrival: date | None = None
    departure: date | None = None
    company_name: str | None = None
    breakfast_adults: int = 0
    breakfast_children_0_2: int = 0
    breakfast_children_3_17: int = 0
    breakfast_age_unknown: int = 0
    diet_no_gluten: bool
    diet_no_milk: bool
    diet_no_pork: bool
    version: int


class BreakfastDietUpdate(BaseModel):
    kind: Literal['diet_no_gluten', 'diet_no_milk', 'diet_no_pork']
    enabled: bool
    version: int = Field(ge=1)


class BreakfastOrderRead(BreakfastOrderBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    note: str | None = None
    guest_names: str | None = None
    country_code: str | None = None
    created_at: datetime | None
    updated_at: datetime | None
    reservations: list[BreakfastReservationRead] = Field(default_factory=list)


class BreakfastDailySummary(BaseModel):
    service_date: date
    total_orders: int
    total_guests: int
    status_counts: dict[BreakfastStatus, int]
    source_imported_at: datetime | None = None


class BreakfastDailyOverview(BaseModel):
    orders: list[BreakfastOrderRead]
    summary: BreakfastDailySummary


class HousekeepingRoomStatus(StrEnum):
    CLEAN = "clean"
    DIRTY = "dirty"
    STAY_NO_LINEN = "stay_no_linen"
    STAY_WITH_LINEN = "stay_with_linen"
    DO_NOT_DISTURB = "do_not_disturb"
    TECHNICAL_ISSUE = "technical_issue"
    WINDOWS_CLEANED = "windows_cleaned"
    PAINTED = "painted"


class HousekeepingOperationalState(StrEnum):
    CHECKOUT_DEPARTED_DIRTY = "checkout_departed_dirty"
    CHECKOUT_DEPARTED_CLEAN = "checkout_departed_clean"
    CHECKOUT_PENDING = "checkout_pending"
    CHECKOUT_PENDING_CLEAN = "checkout_pending_clean"
    ARRIVED = "arrived"
    OCCUPIED = "occupied"
    FREE = "free"


class ReservationAmenityKind(StrEnum):
    DOG = "dog"
    COT = "cot"


class ReservationAmenityState(StrEnum):
    RED = "red"
    GREEN = "green"


class ReservationAmenityRead(BaseModel):
    kind: ReservationAmenityKind
    state: ReservationAmenityState
    version: int
    active: bool


class ReservationAmenityUpdate(BaseModel):
    state: ReservationAmenityState
    version: int = Field(ge=1)


class ReservationRequirementConfirm(BaseModel):
    version: int = Field(ge=0)
    quantity: int = Field(ge=1)


class HousekeepingGuestRead(BaseModel):
    name: str | None = None
    country_code: str | None = None
    age: int | None = Field(default=None, ge=0)
    age_group: Literal['adults', 'children', 'infants', 'unknown']


class HousekeepingChargeRead(BaseModel):
    kind: ReservationAmenityKind
    label: str
    quantity: float
    date: str | None = None

class ReservationTagRead(BaseModel):
    id: str
    name: str | None = None
    color: str | None = None


class HousekeepingStayRead(BaseModel):
    reservation_id: str
    guest_label: str | None = None
    persons: int = Field(ge=0)
    country_name: str | None = None
    country_code: str | None = None
    country_code_alpha3: str | None = Field(default=None, pattern=r'^[A-Z]{3}$')
    housekeeping_note: str | None = None
    arrival: date
    departure: date
    checked_in: datetime | None = None
    checked_out: datetime | None = None
    amenities: list[ReservationAmenityRead] = Field(default_factory=list)
    reservation_code: str | None = None
    reservation_state: Literal['confirmed', 'checked_in', 'checked_out', 'option'] | None = None
    reservation_status_name: str | None = None
    display_name: str | None = None
    main_guest_name: str | None = None
    company_name: str | None = None
    adults: int | None = Field(default=None, ge=0)
    children: int | None = Field(default=None, ge=0)
    infants: int | None = Field(default=None, ge=0)
    unknown_persons: int = Field(default=0, ge=0)
    guests: list[HousekeepingGuestRead] = Field(default_factory=list)
    arrival_time: str | None = Field(default=None, pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    departure_time: str | None = Field(default=None, pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    dog_count: int | None = Field(default=None, ge=0)
    cot_required: bool | None = None
    charges: list[HousekeepingChargeRead] = Field(default_factory=list)
    reservation_tags: list[ReservationTagRead] = Field(default_factory=list)


class HousekeepingBlockRead(BaseModel):
    block_id: str
    arrival: date
    departure: date
    coverage: Literal['left', 'right', 'full']


class HousekeepingRoomRead(BaseModel):
    room_id: str
    room_number: str
    room_name: str
    floor: str
    housekeeping_status_id: str | None = None
    housekeeping_status: str | None = None
    housekeeping_status_key: HousekeepingRoomStatus | None = None
    housekeeping_color: str | None = None
    ready_for_arrival: bool = False
    operational_state: HousekeepingOperationalState
    occupancy_state: Literal['departing', 'arrived', 'staying', 'free']
    departures: list[HousekeepingStayRead]
    arrivals: list[HousekeepingStayRead]
    stays: list[HousekeepingStayRead]
    blocks: list[HousekeepingBlockRead] = Field(default_factory=list)
    arrival_today: bool
    departure_today: bool
    checked_out: bool
    occupied: bool
    current_persons: int = Field(default=0, ge=0)
    guest_label: str | None = None
    persons: int = Field(ge=0)


class HousekeepingLiveRoom(BaseModel):
    room_id: str
    room_number: str
    floor: str
    housekeeping_status_key: HousekeepingRoomStatus | None
    housekeeping_status: str | None


class HousekeepingStatuses(BaseModel):
    loaded_at: datetime
    rooms: list[HousekeepingLiveRoom]


class HousekeepingPreview(HousekeepingStatuses):
    date: date
    pending_stays: Literal[True]
    continuation: str | None = None


class HousekeepingRoomsOverview(BaseModel):
    date: date
    housekeeping_status_is_current: bool
    occupancy_date: date
    loaded_at: datetime
    rooms: list[HousekeepingRoomRead]


class HousekeepingRoomStatusUpdate(BaseModel):
    status: HousekeepingRoomStatus
    expected_status: HousekeepingRoomStatus
    note: str | None = Field(default=None, max_length=500)


class LostFoundItemType(StrEnum):
    LOST = "lost"
    FOUND = "found"


class LostFoundStatus(StrEnum):
    NEW = "new"
    STORED = "stored"
    DISPOSED = "disposed"
    CLAIMED = "claimed"
    RETURNED = "returned"


ALLOWED_LOST_FOUND_TAGS = {"kontaktova", "nezastizen", "vyzvedne", "odesleme"}


class LostFoundItemBase(BaseModel):
    item_type: LostFoundItemType = LostFoundItemType.FOUND
    description: str = Field(min_length=3, max_length=4000)
    category: str = Field(max_length=64)
    location: str = Field(max_length=255)
    room_number: str | None = Field(default=None, min_length=1, max_length=32)
    event_at: datetime
    status: LostFoundStatus = LostFoundStatus.NEW
    tags: list[str] = Field(default_factory=list)
    claimant_name: str | None = Field(default=None, max_length=255)
    claimant_contact: str | None = Field(default=None, max_length=255)
    handover_note: str | None = Field(default=None, max_length=2000)
    claimed_at: datetime | None = None
    returned_at: datetime | None = None

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for tag in value:
            normalized = str(tag).strip().lower()
            if not normalized:
                continue
            if normalized not in ALLOWED_LOST_FOUND_TAGS:
                raise ValueError(
                    f"Tag must be one of: {', '.join(sorted(ALLOWED_LOST_FOUND_TAGS))}"
                )
            if normalized not in cleaned:
                cleaned.append(normalized)
        return cleaned


class LostFoundItemCreate(LostFoundItemBase):
    category: str = Field(default="", max_length=64)
    location: str = Field(default="", max_length=255)
    event_at: datetime | None = None


class LostFoundItemUpdate(BaseModel):
    item_type: LostFoundItemType | None = None
    description: str | None = Field(default=None, min_length=3, max_length=4000)
    category: str | None = Field(default=None, min_length=1, max_length=64)
    location: str | None = Field(default=None, min_length=1, max_length=255)
    room_number: str | None = Field(default=None, min_length=1, max_length=32)
    event_at: datetime | None = None
    status: LostFoundStatus | None = None
    tags: list[str] | None = None
    claimant_name: str | None = Field(default=None, max_length=255)
    claimant_contact: str | None = Field(default=None, max_length=255)
    handover_note: str | None = Field(default=None, max_length=2000)
    claimed_at: datetime | None = None
    returned_at: datetime | None = None

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned: list[str] = []
        for tag in value:
            normalized = str(tag).strip().lower()
            if not normalized:
                continue
            if normalized not in ALLOWED_LOST_FOUND_TAGS:
                raise ValueError(
                    f"Tag must be one of: {', '.join(sorted(ALLOWED_LOST_FOUND_TAGS))}"
                )
            if normalized not in cleaned:
                cleaned.append(normalized)
        return cleaned


class LostFoundWhatsappRead(BaseModel):
    state: str
    accepted_parts: int
    total_parts: int


class LostFoundItemRead(LostFoundItemBase):
    whatsapp_notification: LostFoundWhatsappRead | None = None
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime | None
    updated_at: datetime | None
    photos: list["MediaPhotoRead"] = Field(default_factory=list)


class IssuePriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class IssueStatus(StrEnum):
    NEW = "new"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


class IssueBase(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    location: str = Field(min_length=1, max_length=255)
    room_number: str | None = Field(default=None, min_length=1, max_length=32)
    priority: IssuePriority = IssuePriority.MEDIUM
    status: IssueStatus = IssueStatus.NEW
    assignee: str | None = Field(default=None, max_length=255)


class IssueCreate(IssueBase):
    pass


class IssueUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    location: str | None = Field(default=None, min_length=1, max_length=255)
    room_number: str | None = Field(default=None, min_length=1, max_length=32)
    priority: IssuePriority | None = None
    status: IssueStatus | None = None
    assignee: str | None = Field(default=None, max_length=255)


class IssueRead(IssueBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    in_progress_at: datetime | None
    resolved_at: datetime | None
    closed_at: datetime | None
    created_at: datetime | None
    updated_at: datetime | None
    photos: list["MediaPhotoRead"] = Field(default_factory=list)


class InventoryMovementType(StrEnum):
    IN = "in"
    OUT = "out"
    ADJUST = "adjust"


class InventoryCardType(StrEnum):
    IN = "in"
    OUT = "out"
    ADJUST = "adjust"


class InventoryItemBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    unit: str = Field(min_length=1, max_length=32)
    min_stock: int = Field(ge=0)
    current_stock: int = Field(ge=0)
    amount_per_piece_base: int = Field(default=1, ge=1)
    pictogram_path: str | None = None
    pictogram_thumb_path: str | None = None

    @field_validator("unit")
    @classmethod
    def validate_unit(cls, value: str) -> str:
        unit = value.strip().lower()
        if unit not in {"g", "l", "ks"}:
            raise ValueError("Jednotka musí být jedna z hodnot: g, l, ks")
        return unit


class InventoryItemCreate(InventoryItemBase):
    pass


class InventoryItemUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    unit: str | None = Field(default=None, min_length=1, max_length=32)
    min_stock: int | None = Field(default=None, ge=0)
    current_stock: int | None = Field(default=None, ge=0)
    amount_per_piece_base: int | None = Field(default=None, ge=1)
    pictogram_path: str | None = None
    pictogram_thumb_path: str | None = None

    @field_validator("unit")
    @classmethod
    def validate_unit(cls, value: str | None) -> str | None:
        if value is None:
            return None
        unit = value.strip().lower()
        if unit not in {"g", "l", "ks"}:
            raise ValueError("Jednotka musí být jedna z hodnot: g, l, ks")
        return unit


class MediaPhotoRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sort_order: int
    mime_type: str
    size_bytes: int
    file_path: str
    thumb_path: str
    created_at: datetime | None


class InventoryMovementBase(BaseModel):
    movement_type: InventoryMovementType
    quantity: int = Field(ge=1)
    quantity_pieces: int = Field(default=0, ge=0)
    document_date: date | None = None
    document_reference: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=2000)


class InventoryMovementCreate(InventoryMovementBase):
    document_date: date


class InventoryMovementRead(InventoryMovementBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    item_id: int
    item_name: str | None = None
    unit: str | None = None
    card_id: int | None = None
    card_item_id: int | None = None
    card_number: str | None = None
    document_number: str | None
    created_at: datetime | None


class InventoryCardItemBase(BaseModel):
    ingredient_id: int = Field(ge=1)
    quantity_base: int = Field(ge=1)
    quantity_pieces: int = Field(default=0, ge=0)
    note: str | None = Field(default=None, max_length=2000)


class InventoryCardItemCreate(InventoryCardItemBase):
    pass


class InventoryCardItemRead(InventoryCardItemBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    card_id: int
    ingredient_name: str | None = None
    unit: str | None = None
    created_at: datetime | None


class InventoryCardBase(BaseModel):
    card_type: InventoryCardType
    card_date: date
    supplier: str | None = Field(default=None, max_length=255)
    reference: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=2000)


class InventoryCardCreate(InventoryCardBase):
    items: list[InventoryCardItemCreate] = Field(min_length=1)


class InventoryCardRead(InventoryCardBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    number: str
    created_at: datetime | None
    updated_at: datetime | None


class InventoryCardDetailRead(InventoryCardRead):
    items: list[InventoryCardItemRead]


class InventoryAuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entity: str
    resource_id: int
    action: str
    detail: str
    created_at: datetime | None


class InventoryItemRead(InventoryItemBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime | None
    updated_at: datetime | None


class InventoryItemDetailRead(InventoryItemRead):
    movements: list[InventoryMovementRead]


class InventoryItemWithAuditRead(InventoryItemDetailRead):
    audit_logs: list[InventoryAuditLogRead]


ALLOWED_PORTAL_ROLES = {
    "admin",
    "pokojská",
    "údržba",
    "recepce",
    "snídaně",
    "sklad",
    "udrzba",
    "snidane",
    "pokojska",
}


class PortalUserBasePayload(BaseModel):
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(min_length=1, max_length=120)
    email: str = Field(min_length=3, max_length=255)
    roles: list[str] = Field(min_length=1)
    phone: str | None = Field(default=None, max_length=16)
    note: str | None = Field(default=None, max_length=4000)

    @field_validator("first_name", "last_name")
    @classmethod
    def validate_required_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Jméno a příjmení jsou povinné")
        return cleaned

    @field_validator("roles")
    @classmethod
    def validate_roles(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for role in value:
            normalized = role.strip().lower()
            if normalized not in ALLOWED_PORTAL_ROLES:
                raise ValueError(f"Role musí být jedna z hodnot: {', '.join(sorted(ALLOWED_PORTAL_ROLES))}")
            canonical = normalize_role(normalized)
            if canonical not in cleaned:
                cleaned.append(canonical)
        if not cleaned:
            raise ValueError("Vyberte alespoň jednu roli")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        email = value.strip().lower()
        import re

        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            raise ValueError("E-mail musí být platný")
        return email

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        phone = value.strip()
        if not phone:
            return None
        import re

        if not re.match(r"^\+[1-9]\d{1,14}$", phone):
            raise ValueError("Telefon musí být ve formátu E.164")
        return phone


class PortalUserCreate(PortalUserBasePayload):
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(min_length=1, max_length=120)
    roles: list[str] = Field(min_length=1)
    password: str | None = Field(default=None, max_length=255)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str | None) -> str | None:
        if value is None:
            return None
        password = value.strip()
        if not password:
            return None
        if len(password) < 8:
            raise ValueError("Heslo musí mít alespoň 8 znaků")
        return password


class PortalUserUpdate(PortalUserBasePayload):
    password: str | None = Field(default=None, max_length=255)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str | None) -> str | None:
        if value is None:
            return None
        password = value.strip()
        if not password:
            return None
        if len(password) < 8:
            raise ValueError("Heslo musí mít alespoň 8 znaků")
        return password


class PortalUserPasswordSet(BaseModel):
    password: str = Field(min_length=8, max_length=255)


class PortalUserStatusUpdate(BaseModel):
    is_active: bool


class PortalUserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    first_name: str
    last_name: str
    email: str
    role: str | None
    roles: list[str]
    phone: str | None
    note: str | None
    is_active: bool
    created_at: datetime | None
    updated_at: datetime | None
    last_login_at: datetime | None
    portal_locked_until: datetime | None = None
    admin_locked_until: datetime | None = None
    is_locked: bool = False


class AdminLoginRequest(BaseModel):
    email: str
    password: str
    web_activity_session: bool = False


class PortalLoginRequest(BaseModel):
    email: str
    password: str
    remember_me: bool = False
    web_activity_session: bool = False


class LogoutResponse(BaseModel):
    ok: bool = True


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)


class PortalPasswordChangeRequest(BaseModel):
    old_password: str = Field(min_length=8, max_length=255)
    new_password: str = Field(min_length=8, max_length=255)


class PortalPasswordResetRequest(BaseModel):
    token: str = Field(min_length=16, max_length=255)
    new_password: str = Field(min_length=8, max_length=255)


class AuthProfileRead(BaseModel):
    email: str
    first_name: str
    last_name: str
    phone: str | None = None
    note: str | None = None
    roles: list[str] = Field(default_factory=list)
    actor_type: str
    preferred_locale: Literal['cs', 'en', 'uk', 'ml'] = 'cs'


class AuthProfileUpdate(BaseModel):
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=16)
    note: str | None = Field(default=None, max_length=4000)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        phone = value.strip()
        if not phone:
            return None
        import re

        if not re.match(r"^\+[1-9]\d{1,14}$", phone):
            raise ValueError("Telefon musí být ve formátu E.164")
        return phone


class SelectRoleRequest(BaseModel):
    role: str = Field(min_length=1, max_length=32)


class AuthIdentityResponse(BaseModel):
    email: str
    role: str
    roles: list[str] = []
    active_role: str | None = None
    permissions: list[str]
    actor_type: str
    preferred_locale: Literal['cs', 'en', 'uk', 'ml'] = 'cs'


class LocaleUpdate(BaseModel):
    locale: Literal['cs', 'en', 'uk', 'ml']


class DeviceRegisterRequest(BaseModel):
    device_id: str = Field(min_length=3, max_length=128)
    display_name: str | None = Field(default=None, max_length=255)
    bootstrap_key: str = Field(min_length=8, max_length=255)


class DeviceRegisterResponse(BaseModel):
    device_id: str
    display_name: str
    status: str
    device_secret: str
    registered_at: datetime


class DeviceChallengeRequest(BaseModel):
    device_id: str = Field(min_length=3, max_length=128)
    device_secret: str = Field(min_length=16, max_length=255)


class DeviceChallengeResponse(BaseModel):
    challenge_id: str
    challenge: str
    expires_at: datetime


class DeviceVerifyRequest(BaseModel):
    device_id: str = Field(min_length=3, max_length=128)
    device_secret: str = Field(min_length=16, max_length=255)
    challenge_id: str = Field(min_length=8, max_length=64)
    signature: str = Field(min_length=32, max_length=256)


class DeviceVerifyResponse(BaseModel):
    token: str
    token_type: str = "bearer"
    expires_at: datetime


class DeviceStatusResponse(BaseModel):
    device_id: str
    display_name: str
    status: str
    registered_at: datetime
    last_seen_at: datetime | None
    token_expires_at: datetime | None = None


class AdminProfileRead(BaseModel):
    email: str
    display_name: str
    password_changed_at: datetime | None
    updated_at: datetime | None


class AdminProfileUpdate(BaseModel):
    display_name: str = Field(min_length=1, max_length=120)


class SmtpSettingsUpsert(BaseModel):
    from_email: str = Field(min_length=3, max_length=255)
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(ge=1, le=65535)
    username: str = Field(min_length=1, max_length=255)
    password: str | None = Field(default=None, max_length=1024)
    use_tls: bool = True
    use_ssl: bool = False

    @field_validator("from_email")
    @classmethod
    def validate_from_email(cls, value: str) -> str:
        email = value.strip().lower()
        import re

        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            raise ValueError("From email must be valid")
        return email


class SmtpSettingsRead(BaseModel):
    from_email: str
    host: str
    port: int
    username: str
    use_tls: bool
    use_ssl: bool
    password_masked: str


class SmtpOperationalStatusRead(BaseModel):
    configured: bool
    smtp_enabled: bool
    delivery_mode: str
    can_send_real_email: bool
    last_test_connected: bool | None = None
    last_test_send_attempted: bool | None = None
    last_tested_at: datetime | None = None
    last_test_success: bool | None = None
    last_test_recipient: str | None = None
    last_test_error: str | None = None


class SmtpTestEmailRequest(BaseModel):
    recipient: str = Field(min_length=3, max_length=255)


class SmtpTestEmailResponse(BaseModel):
    ok: bool = True
    delivery_mode: str
    connected: bool
    send_attempted: bool
    message: str


class BreakfastSyncRuntimeStatusRead(BaseModel):
    ok: bool
    range_start: date
    range_end: date
    attempt: int
    imported: bool
    imported_days: int = 0
    imported_rows: int = 0
    replaced_future_count: int = 0
    reservations_count: int = 0
    processed_days: int = 0
    generated_at: datetime | None = None
    error: str | None = None


class BreakfastSyncSettingsRead(BaseModel):
    provider: str
    connector_base_url: str
    scheduler_enabled: bool
    access_token_configured: bool
    client_token_configured: bool
    breakfast_window_days_forward: int
    breakfast_food_codes: list[int]
    scheduler_interval_seconds: int
    scheduler_retry_seconds: int
    scheduler_max_retries: int
    runtime_status: BreakfastSyncRuntimeStatusRead | None = None


class BreakfastImportLogEntry(BaseModel):
    id: int
    started_at: datetime
    finished_at: datetime
    ok: bool
    trigger: str
    details_json: str


class MailDispatchResponse(BaseModel):
    ok: bool
    connected: bool
    send_attempted: bool
    message: str


class UserPasswordResetLinkResponse(BaseModel):
    ok: bool
    connected: bool
    send_attempted: bool
    message: str
