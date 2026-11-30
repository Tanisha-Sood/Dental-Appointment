"""REST API (FastAPI). Start with:  python main.py   ->  docs at http://localhost:8000/docs

Two groups of endpoints:
  * patient endpoints  - register, find slots, book / cancel / reschedule, waitlist, chat
  * /admin/* endpoints - doctor hours, leaves, holidays, reminders, stats (for clinic staff / developers)

Authentication (both optional - leave empty in .env for local development):
  API_KEY        -> header  X-API-Key    on patient endpoints
  ADMIN_API_KEY  -> header  X-Admin-Key  on /admin endpoints (falls back to API_KEY)
"""
import hmac
import time
from typing import Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel

from dental_agent.config import settings
from dental_agent.logger import get_logger
from dental_agent.schemas import (
    BookRequest,
    CancelRequest,
    ChatRequest,
    HolidayCreate,
    LeaveCreate,
    PatientCreate,
    RescheduleRequest,
    WaitlistCreate,
    WorkingHoursUpdate,
)
from dental_agent.services import appointments, notifications, patients, schedule, stats, waitlist
from dental_agent.services.result import HTTP_STATUS, friendly_errors

log = get_logger("api")

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
_admin_key_header = APIKeyHeader(name="X-Admin-Key", auto_error=False)


def _check(provided: Optional[str], expected: str, what: str):
    if not expected:
        return  # no key configured -> open (development)
    if not provided or not hmac.compare_digest(provided, expected):
        log.warning("Rejected request: bad or missing %s", what)
        raise HTTPException(status_code=401, detail=f"Invalid or missing {what} header.")


def require_api_key(key: Optional[str] = Security(_api_key_header)):
    _check(key, settings.API_KEY, "X-API-Key")


def require_admin(key: Optional[str] = Security(_admin_key_header)):
    _check(key, settings.ADMIN_API_KEY or settings.API_KEY, "X-Admin-Key")


app = FastAPI(
    title="Dental Appointment API",
    version="2.1.0",
    description="Patient endpoints at the top, clinic-staff endpoints under /admin, "
                "plus /chat for the Gemini AI assistant.",
)
patient_api = APIRouter(dependencies=[Depends(require_api_key)])
admin_api = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@app.on_event("startup")
def _startup():
    if not settings.API_KEY:
        log.warning("API_KEY is not set - the API is open. Set API_KEY (and ADMIN_API_KEY) in .env for production.")
    patients.list_all()           # seeds patients.csv on first run
    schedule.get_working_hours()  # seeds working_hours.csv on first run


@app.middleware("http")
async def access_log(request: Request, call_next):
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})
    log.info("%s %s -> %s (%.0f ms)", request.method, request.url.path, response.status_code,
             (time.perf_counter() - start) * 1000)
    return response


@app.exception_handler(RequestValidationError)
async def friendly_validation_errors(request: Request, exc: RequestValidationError):
    """Return readable messages instead of raw pydantic output."""
    return JSONResponse(status_code=422, content={"detail": friendly_errors(exc.errors())})


def respond(result: dict) -> dict:
    """Turn a service result into an HTTP response (errors -> proper status codes)."""
    if result.get("success") is False:
        raise HTTPException(status_code=HTTP_STATUS.get(result.get("code"), 400), detail=result["message"])
    return result


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok", "model": settings.MODEL_NAME, "llm_configured": bool(settings.GOOGLE_API_KEY)}


# ══ Patient endpoints ═════════════════════════════════════════════════════════
@patient_api.post("/patients", status_code=201, tags=["patient"], summary="Register a new patient")
def register_patient(body: PatientCreate):
    return respond(patients.register(body.name, body.phone))


@patient_api.get("/doctors", tags=["patient"], summary="List doctors (optionally by specialization)")
def doctors(specialization: Optional[str] = None):
    return respond(appointments.list_doctors(specialization))


@patient_api.get("/slots", tags=["patient"], summary="Find open appointment slots")
def slots(specialization: Optional[str] = None, doctor_name: Optional[str] = None,
          date: Optional[str] = None, limit: int = 20):
    return respond(appointments.get_available_slots(specialization, doctor_name, date, limit))


@patient_api.post("/appointments", status_code=201, tags=["patient"], summary="Book an appointment")
def book(body: BookRequest):
    return respond(appointments.book(body.patient_id, body.doctor_name, body.date_slot))


@patient_api.get("/patients/{patient_id}/appointments", tags=["patient"], summary="A patient's appointments")
def patient_appointments(patient_id: str, phone_last4: Optional[str] = None):
    return respond(appointments.get_patient_appointments(patient_id, phone_last4))


@patient_api.post("/appointments/cancel", tags=["patient"], summary="Cancel an appointment")
def cancel(body: CancelRequest):
    return respond(appointments.cancel(body.patient_id, body.date_slot, body.phone_last4))


@patient_api.post("/appointments/reschedule", tags=["patient"], summary="Move an appointment")
def reschedule(body: RescheduleRequest):
    return respond(appointments.reschedule(body.patient_id, body.current_date_slot, body.new_date_slot,
                                           body.doctor_name, body.phone_last4))


@patient_api.post("/waitlist", status_code=201, tags=["patient"],
                  summary="Join the waitlist (only when nothing is open)")
def join_waitlist(body: WaitlistCreate):
    return respond(waitlist.join(body.patient_id, body.specialization, body.doctor_name,
                                 body.preferred_date, body.phone_last4))


class ChatResponse(BaseModel):
    session_id: str
    reply: str


@patient_api.post("/chat", response_model=ChatResponse, tags=["patient"], summary="Talk to the AI assistant")
def chat_endpoint(body: ChatRequest):
    from dental_agent.chat import chat, new_session_id  # lazy: only this endpoint needs the LLM
    from dental_agent.llm import MissingAPIKeyError

    session_id = body.session_id or new_session_id()
    patient = None
    if body.patient_id:  # act as this patient - only after verifying the phone digits
        who = respond(patients.lookup(body.patient_id, body.phone_last4))["patient"]
        patient = {"id": who["patient_id"], "last4": body.phone_last4 or "", "name": who["name"]}
    try:
        return ChatResponse(session_id=session_id, reply=chat(session_id, body.message, patient))
    except MissingAPIKeyError as exc:
        raise HTTPException(503, str(exc))
    except Exception:
        log.exception("Chat failed")
        raise HTTPException(502, "The AI assistant failed to respond. Please try again.")


# ══ Admin endpoints ═══════════════════════════════════════════════════════════
@admin_api.get("/stats", summary="Dashboard numbers")
def get_stats():
    return stats.get_stats()


@admin_api.put("/doctors/hours", summary="Set a doctor's working days and hours")
def update_hours(body: WorkingHoursUpdate):
    return respond(schedule.set_working_hours(body.doctor_name, body.days,
                                              body.start.strftime("%H:%M"), body.end.strftime("%H:%M")))


@admin_api.get("/leaves", summary="List upcoming doctor leaves")
def leaves(doctor_name: Optional[str] = None):
    return schedule.list_leaves(doctor_name)


@admin_api.post("/leaves", status_code=201, summary="Add a doctor leave (optionally cancel affected bookings)")
def add_leave(body: LeaveCreate):
    return respond(schedule.add_leave(body.doctor_name, body.start_date, body.end_date,
                                      body.reason, body.cancel_affected))


@admin_api.delete("/leaves/{leave_id}", summary="Remove a leave")
def delete_leave(leave_id: str):
    return respond(schedule.remove_leave(leave_id))


@admin_api.get("/holidays", summary="List upcoming clinic holidays")
def holidays():
    return schedule.list_holidays()


@admin_api.post("/holidays", status_code=201, summary="Add a clinic holiday")
def add_holiday(body: HolidayCreate):
    return respond(schedule.add_holiday(body.date, body.name, body.cancel_affected))


@admin_api.delete("/holidays/{date}", summary="Remove a holiday (date as YYYY-MM-DD)")
def delete_holiday(date: str):
    return respond(schedule.remove_holiday(date))


@admin_api.get("/waitlist", summary="All waitlist entries")
def list_waitlist(status: Optional[str] = None):
    return waitlist.list_entries(status=status)


@admin_api.get("/notifications", summary="Recent notifications (outbox)")
def all_notifications(patient_id: Optional[str] = None, limit: int = 50):
    return notifications.list_notifications(patient_id, limit)


@admin_api.post("/reminders", summary="Create reminders for appointments in the next N hours")
def send_reminders(hours: int = 24):
    return respond(appointments.send_reminders(hours))


app.include_router(patient_api)
app.include_router(admin_api)
