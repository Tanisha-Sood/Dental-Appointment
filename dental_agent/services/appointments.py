"""Core appointment logic: search, book, cancel, reschedule, reminders.

Every function validates its input with pydantic, returns a result dict
(see services/result.py) and never raises for expected business errors.
`date_slot` fields stay machine-readable (M/D/YYYY H:MM); `label` is the patient-friendly
version (e.g. "Tue, 2 Dec 2026 at 4:30 PM") that UIs and the assistant should show.
"""
from datetime import datetime, timedelta

import pandas as pd

from dental_agent.config import settings
from dental_agent.logger import get_logger
from dental_agent.schemas import BookRequest, CancelRequest, PatientLookup, RescheduleRequest, SlotQuery
from dental_agent.services import notifications, patients, store, waitlist
from dental_agent.services.result import fail, ok, validate
from dental_agent.services.schedule import ScheduleChecker
from dental_agent.utils import fmt_nice, fmt_slot, now, title_name

log = get_logger(__name__)


def _is_past(dt: datetime) -> bool:
    return dt <= now() and not settings.ALLOW_PAST_BOOKINGS


def _slot_mask(df: pd.DataFrame, doctor: str, dt: datetime):
    return (df["doctor_name"] == doctor) & (df["date_slot"] == pd.Timestamp(dt))


def _bookable_problem(checker: ScheduleChecker, doctor: str, dt: datetime) -> str | None:
    if _is_past(dt):
        return "That time has already passed. Please choose a future time."
    return checker.check(doctor, dt)


def _patient_conflict(df: pd.DataFrame, patient_id: str, doctor: str, dt: datetime,
                      ignore_mask=None) -> str | None:
    """Rules about what ONE patient may hold. `ignore_mask` = the booking being moved."""
    mine = df[(df["patient_to_attend"] == patient_id) & (~df["is_available"])]
    if ignore_mask is not None:
        mine = mine[~ignore_mask.loc[mine.index]]
    if (mine["date_slot"] == pd.Timestamp(dt)).any():
        return "You already have another appointment at this time."
    same_day = mine[mine["date_slot"].dt.date == dt.date()]
    same_doc = same_day[same_day["doctor_name"] == doctor]
    if not same_doc.empty:
        return (f"You already have an appointment with {title_name(doctor)} that day "
                f"({fmt_nice(same_doc.iloc[0]['date_slot'])}). Please reschedule it instead of "
                f"booking a second one.")
    if len(same_day) >= settings.MAX_APPOINTMENTS_PER_DAY:
        return (f"You can have at most {settings.MAX_APPOINTMENTS_PER_DAY} appointments on the "
                f"same day.")
    return None


# ── Read operations ───────────────────────────────────────────────────────────
def list_doctors(specialization: str | None = None) -> dict:
    req, err = validate(SlotQuery, specialization=specialization)
    if err:
        return err
    df = store.load_slots()
    if req.specialization:
        df = df[df["specialization"] == req.specialization]
    pairs = df[["specialization", "doctor_name"]].drop_duplicates().sort_values(["specialization", "doctor_name"])
    doctors = [{"doctor_name": r.doctor_name, "specialization": r.specialization}
               for r in pairs.itertuples()]
    return ok(f"{len(doctors)} doctor(s).", doctors=doctors, count=len(doctors))


def get_available_slots(specialization=None, doctor_name=None, date_filter=None, limit: int = 20) -> dict:
    req, err = validate(SlotQuery, specialization=specialization, doctor_name=doctor_name,
                        date_filter=date_filter, limit=limit)
    if err:
        return err
    df = store.load_slots()
    mask = df["is_available"].copy()
    if req.specialization:
        mask &= df["specialization"] == req.specialization
    if req.doctor_name:
        mask &= df["doctor_name"] == req.doctor_name
    if req.date_filter:
        mask &= df["date_slot"].dt.date == req.date_filter
    if not settings.ALLOW_PAST_BOOKINGS:
        mask &= df["date_slot"] > pd.Timestamp(now())

    checker = ScheduleChecker()
    slots = []
    for r in df[mask].sort_values("date_slot").itertuples():
        dt = r.date_slot.to_pydatetime()
        if checker.check(r.doctor_name, dt):
            continue
        slots.append({"date_slot": fmt_slot(dt), "label": fmt_nice(dt),
                      "specialization": r.specialization, "doctor_name": r.doctor_name})
        if len(slots) >= req.limit:
            break
    msg = f"{len(slots)} available slot(s)." if slots else "No available slots match your request."
    return ok(msg, slots=slots, count=len(slots))


def no_slots_reason(doctor_name: str, day) -> str:
    """Plain-language explanation of why a doctor has no open slots on `day`."""
    req, err = validate(SlotQuery, doctor_name=doctor_name, date_filter=day)
    if err:
        return err["message"]
    if req.date_filter < now().date() and not settings.ALLOW_PAST_BOOKINGS:
        return "That date has already passed."
    df = store.load_slots()
    rows = df[(df["doctor_name"] == req.doctor_name) & (df["date_slot"].dt.date == req.date_filter)]
    if rows.empty:
        return "We don't have a schedule published for that date yet."
    checker = ScheduleChecker()
    problem = checker.check(req.doctor_name, rows["date_slot"].iloc[0].to_pydatetime())
    if problem:
        return problem
    if not rows["is_available"].any():
        return "All appointments on that day are already booked."
    return "The remaining times that day have already passed."


def check_slot_availability(doctor_name: str, date_slot) -> dict:
    req, err = validate(BookRequest, patient_id="000000", doctor_name=doctor_name, date_slot=date_slot)
    if err:
        return err
    df = store.load_slots()
    rows = df[_slot_mask(df, req.doctor_name, req.date_slot)]
    if rows.empty:
        return ok("That time slot does not exist for this doctor.", found=False, is_available=False)
    if not rows.iloc[0]["is_available"]:
        return ok("That slot is already booked.", found=True, is_available=False)
    problem = _bookable_problem(ScheduleChecker(), req.doctor_name, req.date_slot)
    if problem:
        return ok(problem, found=True, is_available=False)
    return ok("That slot is available.", found=True, is_available=True)


def get_patient_appointments(patient_id: str, phone_last4=None, upcoming_only: bool = False,
                             skip_verification: bool = False) -> dict:
    req, err = validate(PatientLookup, patient_id=patient_id, phone_last4=phone_last4)
    if err:
        return err
    if not skip_verification:
        bad = patients.verify(req.patient_id, req.phone_last4)
        if bad:
            return bad
    df = store.load_slots()
    df = df[(df["patient_to_attend"] == req.patient_id) & (~df["is_available"])]
    if upcoming_only:
        df = df[df["date_slot"] > pd.Timestamp(now())]
    appts = [{"date_slot": fmt_slot(r.date_slot), "label": fmt_nice(r.date_slot),
              "specialization": r.specialization, "doctor_name": r.doctor_name,
              "is_past": bool(r.date_slot <= pd.Timestamp(now()))}
             for r in df.sort_values("date_slot").itertuples()]
    return ok(f"{len(appts)} appointment(s).", appointments=appts, count=len(appts))


# ── Write operations ──────────────────────────────────────────────────────────
def book(patient_id: str, doctor_name: str, date_slot) -> dict:
    req, err = validate(BookRequest, patient_id=patient_id, doctor_name=doctor_name,
                        date_slot=date_slot)
    if err:
        return err
    with store.transaction():
        if not patients.exists(req.patient_id):
            return fail("not_found", f"Patient {req.patient_id} is not registered yet. Please register first.")
        df = store.load_slots()
        mask = _slot_mask(df, req.doctor_name, req.date_slot)
        if not mask.any():
            return fail("not_found", "That time slot does not exist for this doctor.")
        if not df.loc[mask, "is_available"].iloc[0]:
            return fail("conflict", "Sorry, that slot has just been booked by someone else. "
                                    "Please pick another time.")
        problem = _bookable_problem(ScheduleChecker(), req.doctor_name, req.date_slot)
        if problem:
            return fail("unavailable", problem)
        conflict = _patient_conflict(df, req.patient_id, req.doctor_name, req.date_slot)
        if conflict:
            return fail("conflict", conflict)

        spec = df.loc[mask, "specialization"].iloc[0]
        df.loc[mask, ["is_available", "patient_to_attend"]] = [False, req.patient_id]
        store.save_slots(df)

    waitlist.mark_fulfilled(req.patient_id, spec, req.doctor_name, req.date_slot)
    notifications.notify(
        req.patient_id, "booking", "Appointment confirmed",
        f"Your appointment with {title_name(req.doctor_name)} ({spec.replace('_', ' ')}) is "
        f"confirmed for {fmt_nice(req.date_slot)}.")
    log.info("BOOKED patient=%s doctor=%s slot=%s", req.patient_id, req.doctor_name, fmt_slot(req.date_slot))
    return ok(f"Booked! {title_name(req.doctor_name)} on {fmt_nice(req.date_slot)}.",
              patient_id=req.patient_id, doctor_name=req.doctor_name, specialization=spec,
              date_slot=fmt_slot(req.date_slot), label=fmt_nice(req.date_slot))


def cancel(patient_id: str, date_slot, phone_last4=None, skip_verification: bool = False,
           reason: str = "") -> dict:
    req, err = validate(CancelRequest, patient_id=patient_id, date_slot=date_slot,
                        phone_last4=phone_last4)
    if err:
        return err
    with store.transaction():
        if not skip_verification:
            bad = patients.verify(req.patient_id, req.phone_last4)
            if bad:
                return bad
        df = store.load_slots()
        mask = ((df["patient_to_attend"] == req.patient_id)
                & (df["date_slot"] == pd.Timestamp(req.date_slot)) & (~df["is_available"]))
        if not mask.any():
            return fail("not_found", f"No appointment found for patient {req.patient_id} "
                                     f"on {fmt_nice(req.date_slot)}.")
        spec = df.loc[mask, "specialization"].iloc[0]
        doctor = df.loc[mask, "doctor_name"].iloc[0]
        df.loc[mask, ["is_available", "patient_to_attend"]] = [True, ""]
        store.save_slots(df)

    notifications.notify(
        req.patient_id, "cancellation", "Appointment cancelled",
        f"Your appointment with {title_name(doctor)} on {fmt_nice(req.date_slot)} has been "
        f"cancelled." + (f" Reason: {reason}" if reason else ""))
    waitlist.notify_slot_freed(spec, doctor, req.date_slot)
    log.info("CANCELLED patient=%s doctor=%s slot=%s", req.patient_id, doctor, fmt_slot(req.date_slot))
    return ok(f"Your appointment on {fmt_nice(req.date_slot)} has been cancelled.")


def reschedule(patient_id: str, current_date_slot, new_date_slot, doctor_name=None,
               phone_last4=None) -> dict:
    req, err = validate(RescheduleRequest, patient_id=patient_id, current_date_slot=current_date_slot,
                        new_date_slot=new_date_slot, doctor_name=doctor_name, phone_last4=phone_last4)
    if err:
        return err
    with store.transaction():
        bad = patients.verify(req.patient_id, req.phone_last4)
        if bad:
            return bad
        df = store.load_slots()
        old_mask = ((df["patient_to_attend"] == req.patient_id)
                    & (df["date_slot"] == pd.Timestamp(req.current_date_slot)) & (~df["is_available"]))
        if not old_mask.any():
            return fail("not_found", f"No appointment found for patient {req.patient_id} "
                                     f"on {fmt_nice(req.current_date_slot)}.")
        old_doctor = df.loc[old_mask, "doctor_name"].iloc[0]
        old_spec = df.loc[old_mask, "specialization"].iloc[0]
        new_doctor = req.doctor_name or old_doctor

        new_mask = _slot_mask(df, new_doctor, req.new_date_slot)
        if not new_mask.any():
            return fail("not_found", f"{title_name(new_doctor)} has no slot on "
                                     f"{fmt_nice(req.new_date_slot)}.")
        new_spec = df.loc[new_mask, "specialization"].iloc[0]
        if new_spec != old_spec:
            return fail("invalid", "The new doctor must be the same type of dentist as your booking.")
        if not df.loc[new_mask, "is_available"].iloc[0]:
            return fail("conflict", f"{fmt_nice(req.new_date_slot)} is already taken. "
                                    f"Please pick another time.")
        problem = _bookable_problem(ScheduleChecker(), new_doctor, req.new_date_slot)
        if problem:
            return fail("unavailable", problem)
        conflict = _patient_conflict(df, req.patient_id, new_doctor, req.new_date_slot, old_mask)
        if conflict:
            return fail("conflict", conflict)

        # Both changes happen in one save, so a failure can never lose the booking.
        df.loc[old_mask, ["is_available", "patient_to_attend"]] = [True, ""]
        df.loc[new_mask, ["is_available", "patient_to_attend"]] = [False, req.patient_id]
        store.save_slots(df)

    notifications.notify(
        req.patient_id, "reschedule", "Appointment rescheduled",
        f"Your appointment moved from {fmt_nice(req.current_date_slot)} to "
        f"{fmt_nice(req.new_date_slot)} with {title_name(new_doctor)}.")
    waitlist.notify_slot_freed(old_spec, old_doctor, req.current_date_slot)
    log.info("RESCHEDULED patient=%s %s -> %s (%s)", req.patient_id,
             fmt_slot(req.current_date_slot), fmt_slot(req.new_date_slot), new_doctor)
    return ok(f"Done! Your appointment is now on {fmt_nice(req.new_date_slot)} with "
              f"{title_name(new_doctor)}.",
              doctor_name=new_doctor, date_slot=fmt_slot(req.new_date_slot),
              label=fmt_nice(req.new_date_slot))


# ── Reminders (admin) ─────────────────────────────────────────────────────────
def send_reminders(hours: int = 24) -> dict:
    """Create a reminder notification for every appointment starting within `hours`."""
    start, end = now(), now() + timedelta(hours=hours)
    df = store.load_slots()
    due = df[(~df["is_available"]) & (df["date_slot"] > pd.Timestamp(start))
             & (df["date_slot"] <= pd.Timestamp(end))]
    sent = 0
    for r in due.itertuples():
        key = f"reminder:{r.patient_to_attend}:{r.date_slot:%Y%m%d%H%M}"
        if notifications.notify(
            r.patient_to_attend, "reminder", "Appointment reminder",
            f"Reminder: you have an appointment with {title_name(r.doctor_name)} on "
            f"{fmt_nice(r.date_slot)}.", dedupe_key=key):
            sent += 1
    log.info("Reminders sent: %d (window %dh)", sent, hours)
    return ok(f"{sent} reminder(s) created.", sent=sent)
