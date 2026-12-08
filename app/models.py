"""
Pydantic Request & Validation Models for TripSplit API.
Compatible with both Pydantic v1 and Pydantic v2.
"""

from __future__ import annotations

import re
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


TravelMode = Literal["car", "bus", "train", "flight", "bike", "walking"]
ExpenseCategory = Literal["stay", "food", "transport", "activities", "shopping", "other"]
SplitType = Literal["equal", "exact"]
MemberRole = Literal["admin", "member"]

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def validate_iso_date(value: str, field_name: str = "date") -> str:
    if not DATE_RE.match(value):
        raise ValueError(f"{field_name} must be in YYYY-MM-DD format.")
    return value


class CreateTripRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    origin: str = Field(..., min_length=1, max_length=100)
    destination: str = Field(..., min_length=1, max_length=100)
    start_date: str = Field(..., min_length=10, max_length=10)
    end_date: str = Field(..., min_length=10, max_length=10)
    base_currency: str = Field(default="INR", min_length=3, max_length=3)
    creator_name: str = Field(..., min_length=1, max_length=80)
    initial_travel_mode: TravelMode = "train"


class UpdateTripRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=120)
    start_date: Optional[str] = Field(None, min_length=10, max_length=10)
    end_date: Optional[str] = Field(None, min_length=10, max_length=10)
    base_currency: Optional[str] = Field(None, min_length=3, max_length=3)
    status: Optional[Literal["active", "closed"]] = None
    actor_member_id: int
    expected_version: Optional[int] = None


class JoinTripRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    joined_at: Optional[str] = None  # Defaults to current UTC/ISO timestamp if omitted
    role: MemberRole = "member"


class UpdateMemberRequest(BaseModel):
    actor_member_id: int
    role: Optional[MemberRole] = None
    is_active: Optional[bool] = None
    left_at: Optional[str] = None
    joined_at: Optional[str] = None


class CreateStopRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    insert_at_position: Optional[int] = None  # 0-based index; appends to end if None
    travel_mode_from_prev: Optional[TravelMode] = "car"
    travel_mode_to_next: Optional[TravelMode] = None  # Optional override for the leg after inserted stop
    arrival_at: Optional[str] = None
    departure_at: Optional[str] = None
    duration_hours: Optional[float] = Field(None, ge=0)
    notes: str = Field(default="", max_length=500)
    lat: Optional[float] = None
    lng: Optional[float] = None
    actor_member_id: Optional[int] = None


class UpdateStopRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    travel_mode_from_prev: Optional[TravelMode] = None
    arrival_at: Optional[str] = None
    departure_at: Optional[str] = None
    duration_hours: Optional[float] = Field(None, ge=0)
    notes: Optional[str] = Field(None, max_length=500)
    lat: Optional[float] = None
    lng: Optional[float] = None
    expected_version: Optional[int] = None
    actor_member_id: Optional[int] = None


class ReorderStopsRequest(BaseModel):
    stop_ids: List[int] = Field(...)
    actor_member_id: Optional[int] = None
    expected_trip_version: Optional[int] = None


class CreateExpenseRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=150)
    amount: float = Field(..., gt=0)
    category: ExpenseCategory = "other"
    expense_date: str = Field(..., min_length=10, max_length=10)
    paid_by: int
    split_type: SplitType = "equal"
    participant_ids: List[int] = Field(default_factory=list)
    exact_amounts: Optional[Dict[str, float]] = None  # member_id (str) -> major amount
    is_fixed_cost: bool = False
    allow_admin_override: bool = False
    notes: str = Field(default="", max_length=500)
    actor_member_id: int


class UpdateExpenseRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=150)
    amount: Optional[float] = Field(None, gt=0)
    category: Optional[ExpenseCategory] = None
    expense_date: Optional[str] = Field(None, min_length=10, max_length=10)
    paid_by: Optional[int] = None
    split_type: Optional[SplitType] = None
    participant_ids: Optional[List[int]] = None
    exact_amounts: Optional[Dict[str, float]] = None
    is_fixed_cost: Optional[bool] = None
    allow_admin_override: bool = False
    notes: Optional[str] = Field(None, max_length=500)
    expected_version: Optional[int] = None
    actor_member_id: int


class MarkSettlementPaidRequest(BaseModel):
    from_member_id: int
    to_member_id: int
    amount: float = Field(..., gt=0)
    actor_member_id: int
