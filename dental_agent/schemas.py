"""Pydantic models: every request (API, UI, LLM tools) is validated through these."""
import re
from datetime import date, datetime, time
from typing import Annotated, List, Optional

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from dental_agent.config.settings import VALID_SPECIALIZATIONS, WEEKDAYS
from dental_agent.utils import norm_name, parse_date, parse_slot


# ── Reusable validated types ──────────────────────────────────────────────────
def _blank_to_none(v):
    return None if v is None or (isinstance(v, str) and not v.strip()) else v


def _norm_spec(v) -> str:
    return str(v).strip().lower().replace(" ", "_").replace("-", "_")


def _check_spec(v: str) -> str:
    if v not in VALID_SPECIALIZATIONS:
        raise ValueError(f"Unknown specialization '{v}'. Valid: {', '.join(VALID_SPECIALIZATIONS)}")
    return v


def _norm_patient_id(v) -> str:
    return re.sub(r"\.0$", "", str(v).strip())


def _norm_phone(v) -> str:
    return re.sub(r"[\s\-()]", "", str(v))


def _norm_day(v) -> str:
    s = str(v).strip().capitalize()[:3]
    if s not in WEEKDAYS:
        raise ValueError(f"Invalid weekday '{v}'. Use {', '.join(WEEKDAYS)}")
    return s


def _parse_time(v):
    if isinstance(v, time):
        return v
    h, _, m = str(v).strip().partition(":")
    return time(int(h), int(m or 0))


Specialization = Annotated[str, BeforeValidator(_norm_spec), AfterValidator(_check_spec)]
DoctorName = Annotated[str, BeforeValidator(norm_name), StringConstraints(min_length=2, max_length=60)]
PatientId = Annotated[str, BeforeValidator(_norm_patient_id), StringConstraints(pattern=r"^\d{6,10}$")]
Phone = Annotated[str, BeforeValidator(_norm_phone), StringConstraints(pattern=r"^\+?\d{10,13}$")]
PhoneLast4 = Annotated[str, BeforeValidator(lambda v: str(v).strip()), StringConstraints(pattern=r"^\d{4}$")]
SlotDT = Annotated[datetime, BeforeValidator(parse_slot)]
DateOnly = Annotated[date, BeforeValidator(parse_date)]
Weekday = Annotated[str, BeforeValidator(_norm_day)]
ClockTime = Annotated[time, BeforeValidator(_parse_time)]

OptSpecialization = Annotated[Optional[Specialization], BeforeValidator(_blank_to_none)]
OptDoctor = Annotated[Optional[DoctorName], BeforeValidator(_blank_to_none)]
OptDate = Annotated[Optional[DateOnly], BeforeValidator(_blank_to_none)]
OptLast4 = Annotated[Optional[PhoneLast4], BeforeValidator(_blank_to_none)]


class _Base(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")


# ── Patients ──────────────────────────────────────────────────────────────────
class PatientCreate(_Base):
    name: Annotated[str, StringConstraints(min_length=2, max_length=80)]
    phone: Phone


# ── Appointments ──────────────────────────────────────────────────────────────
class SlotQuery(_Base):
    specialization: OptSpecialization = None
    doctor_name: OptDoctor = None
    date_filter: OptDate = None
    limit: int = Field(20, ge=1, le=200)


class BookRequest(_Base):
    patient_id: PatientId
    doctor_name: DoctorName
    date_slot: SlotDT


class CancelRequest(_Base):
    patient_id: PatientId
    date_slot: SlotDT
    phone_last4: OptLast4 = None


class RescheduleRequest(_Base):
    patient_id: PatientId
    current_date_slot: SlotDT
    new_date_slot: SlotDT
    doctor_name: OptDoctor = None
    phone_last4: OptLast4 = None

    @model_validator(mode="after")
    def _different(self):
        if self.current_date_slot == self.new_date_slot and not self.doctor_name:
            raise ValueError("New slot must be different from the current slot")
        return self


class PatientLookup(_Base):
    patient_id: PatientId
    phone_last4: OptLast4 = None


# ── Schedule ──────────────────────────────────────────────────────────────────
class WorkingHoursUpdate(_Base):
    doctor_name: DoctorName
    days: List[Weekday] = Field(min_length=1)
    start: ClockTime
    end: ClockTime

    @model_validator(mode="after")
    def _order(self):
        if self.end <= self.start:
            raise ValueError("end time must be after start time")
        return self


class LeaveCreate(_Base):
    doctor_name: DoctorName
    start_date: DateOnly
    end_date: DateOnly
    reason: str = Field("", max_length=200)
    cancel_affected: bool = False

    @model_validator(mode="after")
    def _order(self):
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class HolidayCreate(_Base):
    date: DateOnly
    name: Annotated[str, StringConstraints(min_length=2, max_length=100)]
    cancel_affected: bool = False


# ── Waitlist ──────────────────────────────────────────────────────────────────
class WaitlistCreate(_Base):
    patient_id: PatientId
    specialization: Specialization
    doctor_name: OptDoctor = None
    preferred_date: OptDate = None
    phone_last4: OptLast4 = None


# ── Chat ──────────────────────────────────────────────────────────────────────
class ChatRequest(_Base):
    message: Annotated[str, StringConstraints(min_length=1, max_length=2000)]
    session_id: Optional[str] = None
    patient_id: Optional[str] = None      # act as this signed-in patient (optional)
    phone_last4: OptLast4 = None
