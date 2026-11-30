"""Uniform result dicts + pydantic validation helper shared by all services."""
from pydantic import BaseModel, ValidationError

from dental_agent.config.settings import VALID_SPECIALIZATIONS

# error code -> HTTP status (used by the REST API)
HTTP_STATUS = {
    "invalid": 422,
    "not_found": 404,
    "conflict": 409,
    "forbidden": 403,
    "unavailable": 409,
}

_DATE_HELP = ("I couldn't understand that date/time. Pick one from the list, or write it like "
              "5/10/2026 9:00 AM.")
_DAY_HELP = "I couldn't understand that date. Try something like 5/10/2026."

# Plain-language messages shown to patients instead of raw pydantic errors.
FRIENDLY = {
    "name": "Please enter the full name (at least 2 letters).",
    "phone": "Please enter a valid phone number with 10 to 13 digits, for example 9876543210.",
    "patient_id": "Patient ID should be a number with 6 to 10 digits, for example 1000082.",
    "phone_last4": "Please enter exactly the last 4 digits of the phone number you registered with.",
    "date_slot": _DATE_HELP,
    "current_date_slot": _DATE_HELP,
    "new_date_slot": _DATE_HELP,
    "date_filter": _DAY_HELP,
    "preferred_date": _DAY_HELP,
    "start_date": _DAY_HELP,
    "end_date": _DAY_HELP,
    "date": _DAY_HELP,
    "specialization": "Please choose a valid dentist type: "
                      + ", ".join(s.replace("_", " ") for s in VALID_SPECIALIZATIONS) + ".",
    "doctor_name": "Please enter the doctor's name, for example Emily Johnson.",
    "days": "Please choose at least one working day (Mon, Tue, ...).",
    "start": "Please give the start time like 09:00.",
    "end": "Please give the end time like 17:00.",
    "limit": "The number of results must be between 1 and 200.",
}


def ok(message: str = "", **extra) -> dict:
    return {"success": True, "message": message, **extra}


def fail(code: str, message: str) -> dict:
    return {"success": False, "code": code, "message": message}


def _friendly_message(error: dict) -> str:
    field = str(error["loc"][0]) if error["loc"] else ""
    if field in FRIENDLY:
        return FRIENDLY[field]
    msg = error["msg"].removeprefix("Value error, ")   # our own validators already read well
    return msg[:1].upper() + msg[1:]


def friendly_errors(errors: list[dict]) -> str:
    """Turn pydantic/FastAPI error dicts into one plain-language sentence (de-duplicated)."""
    seen, parts = set(), []
    for e in errors:
        loc = [p for p in e.get("loc", ()) if p not in ("body", "query", "path")]
        text = _friendly_message({"loc": loc[-1:], "msg": e.get("msg", "Invalid value")})
        if text not in seen:
            seen.add(text)
            parts.append(text)
    return " ".join(parts)


def validate(model: type[BaseModel], **kwargs):
    """Return (instance, None) or (None, fail-dict with a human-readable message)."""
    try:
        return model(**kwargs), None
    except ValidationError as exc:
        return None, fail("invalid", friendly_errors(exc.errors()))
