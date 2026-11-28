"""Pydantic v2 contracts for CivicFix REST API (/api/v1)."""

from datetime import datetime
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field


class DevLoginRequest(BaseModel):
    auth_subject: str = Field(..., min_length=3, max_length=160)


class DemoAccountOut(BaseModel):
    auth_subject: str
    display_name: str
    email: str
    role: str
    tenant_slug: str
    department_code: str | None = None
    mfa_verified: bool


class AuthUserOut(BaseModel):
    id: uuid.UUID
    auth_subject: str
    display_name: str
    role: str
    tenant_id: uuid.UUID
    tenant_slug: str
    tenant_name: str
    department_id: uuid.UUID | None = None
    mfa_verified: bool


class DevLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: AuthUserOut


class NotificationOut(BaseModel):
    id: uuid.UUID
    issue_id: uuid.UUID
    title: str
    body: str
    channel: str
    read_at: datetime | None = None
    created_at: datetime


class NotificationPreferenceIn(BaseModel):
    in_app_enabled: bool = True
    push_enabled: bool = False
    email_enabled: bool = False
    push_token: str | None = Field(default=None, max_length=255)


class MediaOut(BaseModel):
    id: uuid.UUID
    kind: str
    review_state: str
    width: int
    height: int
    url: str
    thumb_url: str | None = None
    redaction_boxes: list[dict[str, float]] | None = None
    created_at: datetime


class IssueEventOut(BaseModel):
    id: uuid.UUID
    actor_role: str
    event_type: str
    old_status: str | None = None
    new_status: str | None = None
    reason: str | None = None
    metadata_json: dict[str, Any] | None = None
    created_at: datetime


class IssueCreateResponse(BaseModel):
    id: uuid.UUID
    reference_code: str
    status: str
    visibility: str
    category: str
    version: int
    ward_ambiguous: bool
    created_at: datetime


class DuplicateSearchRequest(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    category: str = Field(..., min_length=2, max_length=32)
    description: str = Field(default="", max_length=1000)
    radius_m: float = Field(default=40.0, ge=1.0, le=200.0)


class DuplicateCandidateOut(BaseModel):
    issue_id: uuid.UUID
    reference_code: str
    category: str
    status: str
    summary: str
    public_lat: float | None = None
    public_lon: float | None = None
    distance_band: str
    distance_m: float | None = None
    score: float
    suggested: bool
    why_shown: list[str]


class StaffStatusUpdateRequest(BaseModel):
    new_status: Literal[
        "verified",
        "assigned",
        "in_progress",
        "resolved",
        "closed",
        "rejected",
        "reopened",
    ]
    expected_version: int = Field(..., ge=1)
    reason: str | None = Field(default=None, max_length=500)
    department_id: uuid.UUID | None = None
    assignee_id: uuid.UUID | None = None
    due_date: datetime | None = None
    severity: float | None = Field(default=None, ge=0.0, le=1.0)
    exposure: float | None = Field(default=None, ge=0.0, le=1.0)
    priority_override: float | None = Field(default=None, ge=0.0, le=100.0)
    priority_override_reason: str | None = Field(default=None, max_length=400)
    public_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    public_lon: float | None = Field(default=None, ge=-180.0, le=180.0)
    publish_public: bool = True


class MergeRequest(BaseModel):
    canonical_id: uuid.UUID
    expected_version: int = Field(..., ge=1)
    reason: str = Field(..., min_length=3, max_length=400)


class UnmergeRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=400)


class TakedownRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=400)


class RedactionBox(BaseModel):
    x: float = Field(..., ge=0.0, le=1.0)
    y: float = Field(..., ge=0.0, le=1.0)
    width: float = Field(..., gt=0.0, le=1.0)
    height: float = Field(..., gt=0.0, le=1.0)


class MediaReviewRequest(BaseModel):
    decision: Literal["approved", "redacted", "rejected"]
    boxes: list[RedactionBox] = Field(default_factory=list)
    reason: str | None = Field(default=None, max_length=300)


class ReopenRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=400)


class DepartmentCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=160)
    default_categories: list[str] = Field(default_factory=list)


class WardCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=160)
    coordinates: list[list[float]] = Field(..., min_length=4)
    source: str = Field(default="admin_geojson", max_length=120)
    version: str = Field(default="2026.1", max_length=32)


class RoleUpdateRequest(BaseModel):
    role: Literal["citizen", "moderator", "department_staff", "admin"]
    department_id: uuid.UUID | None = None
    active: bool = True
