"""Dashboard numbers for the admin UI / API."""
import pandas as pd

from dental_agent.services import patients, store, waitlist
from dental_agent.utils import now


def get_stats() -> dict:
    df = store.load_slots()
    future = df[df["date_slot"] > pd.Timestamp(now())]
    booked = df[~df["is_available"]]
    per_doctor = (
        df.groupby(["doctor_name", "specialization"])["is_available"]
        .agg(total="count", booked=lambda s: int((~s).sum()))
        .reset_index()
    )
    per_doctor["utilization_pct"] = (per_doctor["booked"] / per_doctor["total"] * 100).round(1)
    by_spec = booked.groupby("specialization").size().to_dict()
    upcoming = booked[booked["date_slot"] > pd.Timestamp(now())]
    return {
        "total_slots": int(len(df)),
        "booked_slots": int(len(booked)),
        "available_future_slots": int(future["is_available"].sum()),
        "upcoming_appointments": int(len(upcoming)),
        "patients": len(patients.list_all()),
        "waitlist_waiting": len(waitlist.list_entries(status="waiting")),
        "bookings_by_specialization": {k: int(v) for k, v in by_spec.items()},
        "per_doctor": per_doctor.to_dict(orient="records"),
    }
