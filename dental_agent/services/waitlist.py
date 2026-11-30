"""Waitlist: patients queue for a specialization/doctor/date and are notified when a slot frees up."""
from datetime import datetime

import pandas as pd

from dental_agent.config import settings
from dental_agent.logger import get_logger
from dental_agent.schemas import WaitlistCreate
from dental_agent.services import notifications, patients, store
from dental_agent.services.result import fail, ok, validate
from dental_agent.utils import fmt_nice, fmt_slot, now, title_name

log = get_logger(__name__)

FILE = "waitlist.csv"
COLUMNS = ["id", "patient_id", "specialization", "doctor_name", "preferred_date",
           "status", "created_at", "notified_at"]
ACTIVE = ("waiting", "notified")


def _load() -> pd.DataFrame:
    return store.read_table(FILE, COLUMNS)


def _matches(row, specialization: str, doctor: str, dt: datetime) -> bool:
    return (
        row["specialization"] == specialization
        and (not row["doctor_name"] or row["doctor_name"] == doctor)
        and (not row["preferred_date"] or row["preferred_date"] == dt.date().isoformat())
    )


def join(patient_id: str, specialization: str, doctor_name: str | None = None,
         preferred_date=None, phone_last4: str | None = None) -> dict:
    from dental_agent.services import appointments  # avoid import cycle

    req, err = validate(WaitlistCreate, patient_id=patient_id, specialization=specialization,
                        doctor_name=doctor_name, preferred_date=preferred_date,
                        phone_last4=phone_last4)
    if err:
        return err
    bad = patients.verify(req.patient_id, req.phone_last4)
    if bad:
        return bad
    if req.doctor_name:
        doc = store.load_slots()
        m = (doc["doctor_name"] == req.doctor_name) & (doc["specialization"] == req.specialization)
        if not m.any():
            return fail("not_found", f"{title_name(req.doctor_name)} is not a {req.specialization}.")

    open_now = appointments.get_available_slots(
        req.specialization, req.doctor_name, req.preferred_date, limit=1)
    if open_now.get("count"):
        return fail("conflict", "Good news - there are open slots for that request right now, so you can "
                                "simply book one. The waitlist is only for when nothing is free.")

    with store.transaction():
        df = _load()
        dup = df[(df["patient_id"] == req.patient_id) & (df["specialization"] == req.specialization)
                 & (df["doctor_name"] == (req.doctor_name or ""))
                 & (df["preferred_date"] == (req.preferred_date.isoformat() if req.preferred_date else ""))
                 & df["status"].isin(ACTIVE)]
        if not dup.empty:
            return fail("conflict", "You are already on the waitlist for this request.")
        row = {"id": str(store.next_id(df)), "patient_id": req.patient_id,
               "specialization": req.specialization, "doctor_name": req.doctor_name or "",
               "preferred_date": req.preferred_date.isoformat() if req.preferred_date else "",
               "status": "waiting", "created_at": str(now()), "notified_at": ""}
        store.write_table(FILE, pd.concat([df, pd.DataFrame([row])], ignore_index=True))
    log.info("Patient %s joined waitlist #%s", req.patient_id, row["id"])
    return ok("You're on the waitlist! We'll send you a message as soon as a matching slot opens up.",
              entry=row)


def notify_slot_freed(specialization: str, doctor: str, dt: datetime) -> int:
    """Called whenever a slot becomes free. Notifies the oldest matching waiting patients."""
    from dental_agent.services.schedule import ScheduleChecker

    if dt <= now() and not settings.ALLOW_PAST_BOOKINGS:
        return 0
    if ScheduleChecker().check(doctor, dt):
        return 0  # doctor on leave / clinic closed — not really bookable
    count = 0
    with store.transaction():
        df = _load()
        for idx, row in df[df["status"] == "waiting"].iterrows():
            if count >= settings.WAITLIST_NOTIFY_LIMIT:
                break
            if not _matches(row, specialization, doctor, dt):
                continue
            notifications.notify(
                row["patient_id"], "waitlist",
                "A slot you were waiting for is now available",
                f"Good news! {title_name(doctor)} ({specialization.replace('_', ' ')}) has an "
                f"opening on {fmt_nice(dt)}. Book it soon — slots are first come, first served.",
            )
            df.loc[idx, ["status", "notified_at"]] = ["notified", str(now())]
            count += 1
        if count:
            store.write_table(FILE, df)
    if count:
        log.info("Waitlist: notified %d patient(s) about %s %s", count, doctor, fmt_slot(dt))
    return count


def mark_fulfilled(patient_id: str, specialization: str, doctor: str, dt: datetime) -> None:
    with store.transaction():
        df = _load()
        changed = False
        for idx, row in df[(df["patient_id"] == patient_id) & df["status"].isin(ACTIVE)].iterrows():
            if _matches(row, specialization, doctor, dt):
                df.loc[idx, "status"] = "fulfilled"
                changed = True
        if changed:
            store.write_table(FILE, df)


def list_entries(patient_id: str | None = None, status: str | None = None) -> list[dict]:
    df = _load()
    if patient_id:
        df = df[df["patient_id"] == str(patient_id)]
    if status:
        df = df[df["status"] == status]
    return df.to_dict(orient="records")


def leave(entry_id: str, patient_id: str, phone_last4: str | None = None) -> dict:
    bad = patients.verify(patient_id, phone_last4)
    if bad:
        return bad
    with store.transaction():
        df = _load()
        m = (df["id"] == str(entry_id)) & (df["patient_id"] == str(patient_id)) & df["status"].isin(ACTIVE)
        if not m.any():
            return fail("not_found", "Waitlist entry not found.")
        df.loc[m, "status"] = "cancelled"
        store.write_table(FILE, df)
    return ok("Removed from the waitlist.")
