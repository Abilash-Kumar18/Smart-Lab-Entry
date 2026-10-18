"""Pydantic v2 request/response schemas."""

from __future__ import annotations

import datetime as dt
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
REGISTER_RE = re.compile(r"^[A-Z0-9/\-]{3,20}$")


class RequestModel(BaseModel):
    """Base for request payloads: unknown fields are rejected (422)."""

    model_config = ConfigDict(extra="forbid")


class EntryCreate(RequestModel):
    register_number: str = Field(min_length=1, max_length=20)
    in_time: str
    out_time: str
    lab_code: str | None = Field(default=None, max_length=64)

    @field_validator("register_number")
    @classmethod
    def normalise_register(cls, v: str) -> str:
        v = v.strip().upper().replace(" ", "")
        if not REGISTER_RE.match(v):
            raise ValueError("Invalid register number format")
        return v

    @field_validator("in_time", "out_time")
    @classmethod
    def valid_time(cls, v: str) -> str:
        v = v.strip()
        if not TIME_RE.match(v):
            raise ValueError("Time must be HH:MM in 24-hour format")
        return v


class StudentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    register_number: str
    name: str
    department: str
    year: int


class ContextOut(BaseModel):
    lab_code: str | None
    lab_name: str | None
    system_number: str | None
    is_laptop: bool
    opens_at: str | None
    closes_at: str | None
    server_time: str
    server_date: str
    labs: list[dict]


class EntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    register_number: str
    student_name: str
    department_id: int
    student_year: int
    lab_id: int
    system_id: int | None
    system_number: str | None = None
    lab_name: str | None = None
    starts_at: dt.datetime
    ends_at: dt.datetime
    status: str


class EntryUpdate(RequestModel):
    in_time: str | None = None
    out_time: str | None = None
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


class ReasonIn(RequestModel):
    reason: str = Field(min_length=3, max_length=500)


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


class SystemIn(RequestModel):
    lab_id: int
    system_number: str = Field(min_length=1, max_length=64)


class SystemUpdate(RequestModel):
    system_number: str | None = Field(default=None, max_length=64)
    active: bool | None = None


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
