from datetime import date, datetime
from enum import Enum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
OptionalShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
OptionalUrl = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class Status(str, Enum):
    WISHLIST = "Wishlist"
    APPLIED = "Applied"
    INTERVIEW = "Interview"
    OFFER = "Offer"
    REJECTED = "Rejected"
    WITHDRAWN = "Withdrawn"


class ApplicationCreate(BaseModel):
    company: ShortText
    role_title: ShortText
    location: OptionalShortText | None = None
    job_url: OptionalUrl | None = None
    status: Status = Status.APPLIED
    applied_on: date | None = None
    notes: str | None = Field(default=None, max_length=5000)

    @field_validator("location", "job_url", "notes", mode="after")
    @classmethod
    def blank_to_none(cls, value: str | None) -> str | None:
        return value or None


class ApplicationUpdate(BaseModel):
    """Partial update: only the fields that are present in the request are changed."""

    company: ShortText | None = None
    role_title: ShortText | None = None
    location: OptionalShortText | None = None
    job_url: OptionalUrl | None = None
    status: Status | None = None
    applied_on: date | None = None
    notes: str | None = Field(default=None, max_length=5000)

    @field_validator("location", "job_url", "notes", mode="after")
    @classmethod
    def blank_to_none(cls, value: str | None) -> str | None:
        return value or None


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company: str
    role_title: str
    location: str | None
    job_url: str | None
    status: Status
    applied_on: date | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


class Stats(BaseModel):
    total: int
    by_status: dict[str, int]
