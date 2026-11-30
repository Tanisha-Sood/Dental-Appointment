"""LangChain tools the agents can call. They are thin wrappers over dental_agent.services,
so the chat assistant, the REST API and the Streamlit UI all share the same business rules."""
import functools

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from dental_agent.logger import get_logger
from dental_agent.services import appointments, patients, schedule, waitlist
from dental_agent.services.result import ok
from dental_agent.utils import norm_name

log = get_logger("tools")
_SENSITIVE = ("phone", "last4")


def identity(config: RunnableConfig | None, patient_id: str = "", phone_last4: str = "") -> tuple[str, str]:
    """Who is calling? If the user is signed in, the app injects their ID + phone digits through the
    session config (the LLM never sees the digits and cannot act for someone else). Otherwise fall
    back to what the user typed in the chat."""
    cfg = (config or {}).get("configurable", {})
    if cfg.get("patient_id"):
        return cfg["patient_id"], cfg.get("phone_last4", "")
    return patient_id, phone_last4


def traced(fn):
    """Log every tool call (arguments with phone data are masked) and its outcome."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        shown = {k: ("***" if any(s in k for s in _SENSITIVE) else v) for k, v in kwargs.items() if k != "config"}
        log.info("TOOL %s args=%s", fn.__name__, shown)
        result = fn(*args, **kwargs)
        if isinstance(result, dict) and result.get("success") is False:
            log.info("TOOL %s failed: [%s] %s", fn.__name__, result.get("code"), result.get("message"))
        return result

    return wrapper


# ── Read tools ────────────────────────────────────────────────────────────────
@tool
@traced
def get_available_slots(specialization: str = "", doctor_name: str = "", date_filter: str = "") -> dict:
    """Find open future appointment slots (earliest first, max 20). Leave a filter empty to skip it.

    Args:
        specialization: e.g. 'orthodontist'.
        doctor_name: e.g. 'emily johnson'.
        date_filter: a date such as '5/10/2026'.
    """
    return appointments.get_available_slots(specialization, doctor_name, date_filter)


@tool
@traced
def get_patient_appointments(config: RunnableConfig, patient_id: str = "", phone_last4: str = "") -> dict:
    """List a patient's booked appointments. If the user is signed in, leave patient_id and
    phone_last4 empty - they are filled in automatically.

    Args:
        patient_id: numeric patient ID (only when the user is NOT signed in).
        phone_last4: last 4 digits of the registered phone (only when NOT signed in).
    """
    pid, l4 = identity(config, patient_id, phone_last4)
    return appointments.get_patient_appointments(pid, l4)


@tool
@traced
def check_slot_availability(doctor_name: str, date_slot: str) -> dict:
    """Check whether one doctor's slot can be booked (also checks leave, holidays, working hours).

    Args:
        doctor_name: e.g. 'emily johnson'.
        date_slot: M/D/YYYY H:MM, e.g. '5/10/2026 9:00'.
    """
    return appointments.check_slot_availability(doctor_name, date_slot)


@tool
@traced
def list_doctors_by_specialization(specialization: str = "") -> dict:
    """List doctors, optionally only those of one specialization.

    Args:
        specialization: e.g. 'orthodontist'. Empty = all doctors.
    """
    return appointments.list_doctors(specialization)


@tool
@traced
def get_doctor_schedule(doctor_name: str) -> dict:
    """Show a doctor's working days/hours and upcoming leaves, plus clinic holidays.

    Args:
        doctor_name: e.g. 'emily johnson'.
    """
    name = norm_name(doctor_name)
    if not schedule.doctor_exists(name):
        return {"success": False, "code": "not_found", "message": f"Doctor '{name}' not found."}
    return ok("Schedule loaded.", working_hours=schedule.get_working_hours(name),
              upcoming_leaves=schedule.list_leaves(name), upcoming_holidays=schedule.list_holidays())


# ── Write tools ───────────────────────────────────────────────────────────────
@tool
@traced
def register_patient(name: str, phone: str) -> dict:
    """Register a NEW patient and return their patient ID.

    Args:
        name: full name.
        phone: 10-13 digit phone number (optional leading +).
    """
    return patients.register(name, phone)


@tool
@traced
def book_appointment(doctor_name: str, date_slot: str, config: RunnableConfig, patient_id: str = "") -> dict:
    """Book an appointment for a registered patient. If the user is signed in, leave patient_id
    empty - it is filled in automatically.

    Args:
        doctor_name: e.g. 'emily johnson'.
        date_slot: M/D/YYYY H:MM, e.g. '5/10/2026 9:00'.
        patient_id: numeric patient ID (only when the user is NOT signed in).
    """
    pid, _ = identity(config, patient_id)
    return appointments.book(pid, doctor_name, date_slot)


@tool
@traced
def cancel_appointment(date_slot: str, config: RunnableConfig, patient_id: str = "",
                       phone_last4: str = "") -> dict:
    """Cancel a patient's appointment. If the user is signed in, leave patient_id and
    phone_last4 empty - they are filled in automatically.

    Args:
        date_slot: slot to cancel, M/D/YYYY H:MM.
        patient_id: numeric patient ID (only when NOT signed in).
        phone_last4: last 4 digits of the registered phone (only when NOT signed in).
    """
    pid, l4 = identity(config, patient_id, phone_last4)
    return appointments.cancel(pid, date_slot, l4)


@tool
@traced
def reschedule_appointment(current_date_slot: str, new_date_slot: str, config: RunnableConfig,
                           doctor_name: str = "", patient_id: str = "", phone_last4: str = "") -> dict:
    """Move an appointment to a new slot (same doctor unless doctor_name is given). If the user is
    signed in, leave patient_id and phone_last4 empty - they are filled in automatically.

    Args:
        current_date_slot: existing booking, M/D/YYYY H:MM.
        new_date_slot: desired new slot, M/D/YYYY H:MM.
        doctor_name: optional - a different doctor with the same specialization.
        patient_id: numeric patient ID (only when NOT signed in).
        phone_last4: last 4 digits of the registered phone (only when NOT signed in).
    """
    pid, l4 = identity(config, patient_id, phone_last4)
    return appointments.reschedule(pid, current_date_slot, new_date_slot, doctor_name, l4)


@tool
@traced
def join_waitlist(specialization: str, config: RunnableConfig, doctor_name: str = "",
                  preferred_date: str = "", patient_id: str = "", phone_last4: str = "") -> dict:
    """Put a patient on the waitlist; they are notified when a matching slot frees up.
    Only works when no matching slot is open right now. If the user is signed in, leave
    patient_id and phone_last4 empty - they are filled in automatically.

    Args:
        specialization: e.g. 'orthodontist'.
        doctor_name: optional preferred doctor.
        preferred_date: optional preferred date, e.g. '5/10/2026'.
        patient_id: numeric patient ID (only when NOT signed in).
        phone_last4: last 4 digits of the registered phone (only when NOT signed in).
    """
    pid, l4 = identity(config, patient_id, phone_last4)
    return waitlist.join(pid, specialization, doctor_name, preferred_date, l4)
