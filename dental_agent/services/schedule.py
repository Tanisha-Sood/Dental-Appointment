"""Doctor working hours, leaves and clinic holidays."""
from datetime import date, datetime

import pandas as pd

from dental_agent.config.settings import WEEKDAYS
from dental_agent.logger import get_logger
from dental_agent.schemas import HolidayCreate, LeaveCreate, WorkingHoursUpdate
from dental_agent.services import store
from dental_agent.services.result import fail, ok, validate
from dental_agent.utils import fmt_date, hhmm_to_12h, norm_name, now

log = get_logger(__name__)

HOURS_FILE, HOURS_COLS = "working_hours.csv", ["doctor_name", "days", "start", "end"]
LEAVES_FILE, LEAVES_COLS = "leaves.csv", ["id", "doctor_name", "start_date", "end_date", "reason", "created_at"]
HOLIDAYS_FILE, HOLIDAYS_COLS = "holidays.csv", ["date", "name"]


# ── Working hours ─────────────────────────────────────────────────────────────
def _load_hours() -> pd.DataFrame:
    """On first run, derive each doctor's hours/days from the existing slot data."""
    with store.transaction():
        if store.path(HOURS_FILE).exists():
            return store.read_table(HOURS_FILE, HOURS_COLS)
        slots = store.load_slots()
        rows = []
        for doctor, g in slots.groupby("doctor_name"):
            days = sorted({d for d in g["date_slot"].dt.dayofweek})
            rows.append({
                "doctor_name": doctor,
                "days": ",".join(WEEKDAYS[d] for d in days),
                "start": g["date_slot"].dt.strftime("%H:%M").min(),
                "end": g["date_slot"].dt.strftime("%H:%M").max(),
            })
        df = pd.DataFrame(rows, columns=HOURS_COLS)
        if rows:
            store.write_table(HOURS_FILE, df)
        return df.astype(str) if rows else pd.DataFrame({c: pd.Series(dtype=str) for c in HOURS_COLS})


def get_working_hours(doctor_name: str | None = None) -> list[dict]:
    df = _load_hours()
    if doctor_name:
        df = df[df["doctor_name"] == norm_name(doctor_name)]
    return df.to_dict(orient="records")


def set_working_hours(doctor_name: str, days: list[str], start: str, end: str) -> dict:
    req, err = validate(WorkingHoursUpdate, doctor_name=doctor_name, days=days, start=start, end=end)
    if err:
        return err
    if not doctor_exists(req.doctor_name):
        return fail("not_found", f"Doctor '{req.doctor_name}' not found.")
    with store.transaction():
        df = _load_hours()
        df = df[df["doctor_name"] != req.doctor_name]
        row = {"doctor_name": req.doctor_name,
               "days": ",".join(sorted(set(req.days), key=WEEKDAYS.index)),
               "start": req.start.strftime("%H:%M"), "end": req.end.strftime("%H:%M")}
        store.write_table(HOURS_FILE, pd.concat([df, pd.DataFrame([row])], ignore_index=True))
    log.info("Working hours updated for %s: %s", req.doctor_name, row)
    return ok("Working hours updated.", **row)


def doctor_exists(doctor_name: str) -> bool:
    slots = store.load_slots()
    return bool((slots["doctor_name"] == norm_name(doctor_name)).any())


# ── Leaves & holidays ─────────────────────────────────────────────────────────
def list_leaves(doctor_name: str | None = None, include_past: bool = False) -> list[dict]:
    df = store.read_table(LEAVES_FILE, LEAVES_COLS)
    if doctor_name:
        df = df[df["doctor_name"] == norm_name(doctor_name)]
    if not include_past:
        df = df[df["end_date"] >= now().date().isoformat()]
    return df.sort_values("start_date").to_dict(orient="records")


def list_holidays(include_past: bool = False) -> list[dict]:
    df = store.read_table(HOLIDAYS_FILE, HOLIDAYS_COLS)
    if not include_past:
        df = df[df["date"] >= now().date().isoformat()]
    return df.sort_values("date").to_dict(orient="records")


def _affected(start: date, end: date, doctor: str | None = None) -> list[dict]:
    slots = store.load_slots()
    m = (~slots["is_available"]) & (slots["date_slot"].dt.date >= start) & (slots["date_slot"].dt.date <= end)
    if doctor:
        m &= slots["doctor_name"] == doctor
    return [
        {"patient_id": r.patient_to_attend, "doctor_name": r.doctor_name, "date_slot": r.date_slot.to_pydatetime()}
        for r in slots[m].itertuples()
    ]


def _handle_affected(affected: list[dict], cancel: bool, why: str) -> list[dict]:
    from dental_agent.services import appointments  # local import: avoids a cycle

    out = []
    for a in affected:
        cancelled = False
        if cancel:
            res = appointments.cancel(a["patient_id"], a["date_slot"], skip_verification=True,
                                      reason=why)
            cancelled = res["success"]
        out.append({**a, "date_slot": a["date_slot"].isoformat(sep=" "), "cancelled": cancelled})
    return out


def add_leave(doctor_name: str, start_date, end_date, reason: str = "",
              cancel_affected: bool = False) -> dict:
    req, err = validate(LeaveCreate, doctor_name=doctor_name, start_date=start_date,
                        end_date=end_date, reason=reason, cancel_affected=cancel_affected)
    if err:
        return err
    if not doctor_exists(req.doctor_name):
        return fail("not_found", f"Doctor '{req.doctor_name}' not found.")
    with store.transaction():
        df = store.read_table(LEAVES_FILE, LEAVES_COLS)
        row = {"id": str(store.next_id(df)), "doctor_name": req.doctor_name,
               "start_date": req.start_date.isoformat(), "end_date": req.end_date.isoformat(),
               "reason": req.reason, "created_at": str(now())}
        store.write_table(LEAVES_FILE, pd.concat([df, pd.DataFrame([row])], ignore_index=True))
        affected = _affected(req.start_date, req.end_date, req.doctor_name)
        affected = _handle_affected(
            affected, req.cancel_affected,
            f"{req.doctor_name.title()} is on leave ({fmt_date(req.start_date)}"
            f" - {fmt_date(req.end_date)}).")
    log.info("Leave added for %s %s..%s (affected=%d, cancel=%s)", req.doctor_name,
             req.start_date, req.end_date, len(affected), req.cancel_affected)
    return ok("Leave recorded.", leave=row, affected_appointments=affected)


def remove_leave(leave_id: str) -> dict:
    with store.transaction():
        df = store.read_table(LEAVES_FILE, LEAVES_COLS)
        if not (df["id"] == str(leave_id)).any():
            return fail("not_found", f"Leave {leave_id} not found.")
        store.write_table(LEAVES_FILE, df[df["id"] != str(leave_id)])
    log.info("Leave %s removed", leave_id)
    return ok("Leave removed.")


def add_holiday(date_value, name: str, cancel_affected: bool = False) -> dict:
    req, err = validate(HolidayCreate, date=date_value, name=name, cancel_affected=cancel_affected)
    if err:
        return err
    with store.transaction():
        df = store.read_table(HOLIDAYS_FILE, HOLIDAYS_COLS)
        if (df["date"] == req.date.isoformat()).any():
            return fail("conflict", f"{fmt_date(req.date)} is already a holiday.")
        row = {"date": req.date.isoformat(), "name": req.name}
        store.write_table(HOLIDAYS_FILE, pd.concat([df, pd.DataFrame([row])], ignore_index=True))
        affected = _handle_affected(
            _affected(req.date, req.date), req.cancel_affected,
            f"The clinic is closed on {fmt_date(req.date)} ({req.name}).")
    log.info("Holiday added %s (%s), affected=%d", req.date, req.name, len(affected))
    return ok("Holiday recorded.", holiday=row, affected_appointments=affected)


def remove_holiday(date_value) -> dict:
    iso = date_value if isinstance(date_value, str) else date_value.isoformat()
    with store.transaction():
        df = store.read_table(HOLIDAYS_FILE, HOLIDAYS_COLS)
        if not (df["date"] == iso).any():
            return fail("not_found", f"No holiday on {iso}.")
        store.write_table(HOLIDAYS_FILE, df[df["date"] != iso])
    return ok("Holiday removed.")


# ── Checker used when listing / booking slots ─────────────────────────────────
class ScheduleChecker:
    """Loads the schedule once, then answers `check(doctor, datetime)` quickly."""

    def __init__(self):
        self.hours = {}
        for r in _load_hours().to_dict(orient="records"):
            self.hours[r["doctor_name"]] = (set(r["days"].split(",")), r["start"], r["end"])
        self.leaves = [
            (r["doctor_name"], r["start_date"], r["end_date"], r["reason"])
            for r in store.read_table(LEAVES_FILE, LEAVES_COLS).to_dict(orient="records")
        ]
        self.holidays = {
            r["date"]: r["name"] for r in store.read_table(HOLIDAYS_FILE, HOLIDAYS_COLS).to_dict(orient="records")
        }

    def check(self, doctor: str, dt: datetime) -> str | None:
        """Return None if the doctor can see patients at `dt`, else a human-readable reason."""
        day = dt.date().isoformat()
        if day in self.holidays:
            return f"The clinic is closed on {fmt_date(dt)} ({self.holidays[day]})."
        for d, start, end, reason in self.leaves:
            if d == doctor and start <= day <= end:
                return f"The doctor is on leave on {fmt_date(dt)}" + (f" ({reason})." if reason else ".")
        if doctor in self.hours:
            days, start, end = self.hours[doctor]
            if WEEKDAYS[dt.weekday()] not in days:
                return f"The doctor does not work on {WEEKDAYS[dt.weekday()]}days."
            hhmm = dt.strftime("%H:%M")
            if not (start <= hhmm <= end):
                return f"Outside the doctor's working hours ({hhmm_to_12h(start)} to {hhmm_to_12h(end)})."
        return None
