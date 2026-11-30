"""Extend doctor_availability.csv with new empty slots.

    python scripts/generate_slots.py --days 60            # from tomorrow, 60 days ahead
    python scripts/generate_slots.py --start 2027-01-01 --days 30

Uses each doctor's working hours (data/working_hours.csv) and skips holidays/leaves.
Existing slots are never touched or duplicated.
"""
import argparse
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dental_agent.config.settings import SLOT_MINUTES, WEEKDAYS  # noqa: E402
from dental_agent.services import schedule, store  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default=str(date.today() + timedelta(days=1)))
    ap.add_argument("--days", type=int, default=30)
    args = ap.parse_args()
    start = date.fromisoformat(args.start)

    with store.transaction():
        df = store.load_slots()
        existing = set(zip(df["doctor_name"], df["date_slot"]))
        spec_of = df.drop_duplicates("doctor_name").set_index("doctor_name")["specialization"].to_dict()
        checker = schedule.ScheduleChecker()
        new_rows = []
        for hrs in schedule.get_working_hours():
            doc = hrs["doctor_name"]
            for n in range(args.days):
                day = start + timedelta(days=n)
                h, m = map(int, hrs["start"].split(":"))
                cur = datetime(day.year, day.month, day.day, h, m)
                eh, em = map(int, hrs["end"].split(":"))
                end = datetime(day.year, day.month, day.day, eh, em)
                while cur <= end:
                    ts = pd.Timestamp(cur)
                    if (doc, ts) not in existing and not checker.check(doc, cur):
                        new_rows.append({"date_slot": ts, "specialization": spec_of[doc], "doctor_name": doc,
                                         "is_available": True, "patient_to_attend": ""})
                    cur += timedelta(minutes=SLOT_MINUTES)
        if new_rows:
            store.save_slots(pd.concat([df, pd.DataFrame(new_rows)], ignore_index=True))
    print(f"Added {len(new_rows)} new slots.")


if __name__ == "__main__":
    main()
