"""Pydantic v2 request/response schemas for PRD_Idea1.md v1.3."""

from __future__ import annotations

import datetime as dt
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import settings

TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
REGISTER_RE = re.compile(r"^[A-Z0-9/\-]{3,20}$")
PC_NUMBER_RE = re.compile(settings.pc_number_pattern)
SLOT_CODE_RE = re.compile(r"^[a-z0-9_]{2,32}$")


def _clean_pc_number(value: str) -> str:
    cleaned = value.strip()
    if not PC_NUMBER_RE.match(cleaned):
        raise ValueError("PC number must be digits only (e.g. 1852)")
    return cleaned


class RequestModel(BaseModel):
    """Base for request payloads: unknown fields are rejected (422)."""

    model_config = ConfigDict(extra="forbid")


class EntryCreate(RequestModel):
    register_number: str = Field(min_length=1, max_length=20)
    system_number: str = Field(min_length=1, max_length=10)
    slots: list[str] = Field(min_length=1, max_length=10)

    @field_validator("register_number")
    @classmethod
    def normalise_register(cls, v: str) -> str:
        v = v.strip().upper().replace(" ", "")
        if not REGISTER_RE.match(v):
            raise ValueError("Invalid register number format")
        return v

    @field_validator("system_number")
    @classmethod
    def valid_pc_number(cls, v: str) -> str:
        return _clean_pc_number(v)

    @field_validator("slots")
    @classmethod
    def valid_unique_slots(cls, values: list[str]) -> list[str]:
        cleaned = [s.strip().lower() for s in values if s and s.strip()]
        if not cleaned:
            raise ValueError("Select at least one time slot")
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("Duplicate time slots are not allowed")
        for code in cleaned:
            if not SLOT_CODE_RE.match(code):
                raise ValueError(f"Invalid slot code '{code}'")
        return cleaned


class StudentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    register_number: str
    name: str
    department: str
    year: int


class SystemPublicOut(BaseModel):
    system_number: str
    lab_name: str


class TimeSlotOut(BaseModel):
    id: int
    code: str
    label: str
    starts_at: str
    ends_at: str


class EntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    register_number: str
    student_name: str
    department_id: int
    student_year: int
    lab_id: int
    system_id: int
    slot_id: int | None = None
    slot_code: str | None = None
    slot_label: str | None = None
    system_number: str
    lab_name: str | None = None
    starts_at: dt.datetime
    ends_at: dt.datetime
    status: str


class EntryUpdate(RequestModel):
    in_time: str | None = None
    out_time: str | None = None
    system_number: str | None = None
    system_id: int | None = None
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("in_time", "out_time")
    @classmethod
    def valid_optional_time(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not TIME_RE.match(v):
            raise ValueError("Time must be HH:MM in 24-hour format")
        return v

    @field_validator("system_number")
    @classmethod
    def valid_optional_pc(cls, v: str | None) -> str | None:
        if v is None:
            return v
        return _clean_pc_number(v)

    @field_validator("reason")
    @classmethod
    def trimmed_reason(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("Reason must be at least 3 characters")
        return v


class ReasonIn(RequestModel):
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("reason")
    @classmethod
    def trimmed_reason(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 3:
            raise ValueError("Reason must be at least 3 characters")
        return v


class GlossaryStudentIn(RequestModel):
    register_number: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=200)
    department_code: str = Field(min_length=1, max_length=20)
    year: int = Field(ge=1, le=6)
    active: bool = True


class LabIn(RequestModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    department_code: str | None = None
    opens_at: str
    closes_at: str
    active: bool = True

    @field_validator("opens_at", "closes_at")
    @classmethod
    def valid_time(cls, v: str) -> str:
        v = v.strip()
        if not TIME_RE.match(v):
            raise ValueError("Time must be HH:MM")
        return v


class LabUpdate(RequestModel):
    name: str | None = None
    department_code: str | None = None
    opens_at: str | None = None
    closes_at: str | None = None
    active: bool | None = None

    @field_validator("opens_at", "closes_at")
    @classmethod
    def valid_optional_time(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not TIME_RE.match(v):
            raise ValueError("Time must be HH:MM")
        return v


class SystemIn(RequestModel):
    lab_id: int = Field(ge=1)
    system_number: str = Field(min_length=1, max_length=10)
    active: bool = True

    @field_validator("system_number")
    @classmethod
    def valid_pc(cls, v: str) -> str:
        return _clean_pc_number(v)


class SystemUpdate(RequestModel):
    lab_id: int | None = Field(default=None, ge=1)
    system_number: str | None = Field(default=None, max_length=10)
    active: bool | None = None

    @field_validator("system_number")
    @classmethod
    def valid_optional_pc(cls, v: str | None) -> str | None:
        if v is None:
            return v
        return _clean_pc_number(v)


class StaffIn(RequestModel):
    username: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=256)
    role: str
    department_code: str | None = None
    lab_ids: list[int] = Field(default_factory=list)

    @field_validator("role")
    @classmethod
    def valid_role(cls, v: str) -> str:
        if v not in ("lab_incharge", "hod", "it_admin"):
            raise ValueError("Invalid role")
        return v


class StaffUpdate(RequestModel):
    name: str | None = None
    password: str | None = Field(default=None, min_length=8, max_length=256)
    role: str | None = None
    department_code: str | None = None
    lab_ids: list[int] | None = None
    active: bool | None = None

    @field_validator("role")
    @classmethod
    def valid_optional_role(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if v not in ("lab_incharge", "hod", "it_admin"):
            raise ValueError("Invalid role")
        return v
