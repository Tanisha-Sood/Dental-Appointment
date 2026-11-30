"""Shared fixtures: every test gets its own throw-away data/ and logs/ folders."""
from datetime import datetime, timedelta

import pandas as pd
import pytest

from dental_agent.config import settings
from dental_agent.logger import setup_logging
from dental_agent.services import store
from dental_agent.utils import now


def next_weekday(hour: int = 9, minute: int = 0, days_ahead: int = 3) -> datetime:
    """A future Mon-Fri datetime (so tests are stable on any day)."""
    d = (now() + timedelta(days=days_ahead)).replace(hour=hour, minute=minute, second=0, microsecond=0)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


@pytest.fixture
def day() -> datetime:
    return next_weekday()


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch, day):
    data, logs = tmp_path / "data", tmp_path / "logs"
    data.mkdir()
    monkeypatch.setattr(settings, "DATA_DIR", data)
    monkeypatch.setattr(settings, "LOG_DIR", logs)
    monkeypatch.setattr(settings, "API_KEY", "")          # tests must not depend on your .env
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "")
    monkeypatch.setattr(settings, "ALLOW_PAST_BOOKINGS", False)
    monkeypatch.setattr(settings, "MAX_APPOINTMENTS_PER_DAY", 2)
    setup_logging(logs)

    rows = []
    for doctor, spec in [("emily johnson", "orthodontist"), ("john doe", "general_dentist"),
                         ("kevin anderson", "orthodontist")]:
        for h, m in [(8, 0), (9, 0), (9, 30), (10, 0), (16, 30)]:
            for offset in (0, 1):   # `day` and the following day
                dt = day.replace(hour=h, minute=m) + timedelta(days=offset)
                rows.append({"date_slot": dt.strftime("%Y-%m-%d %H:%M:%S"), "specialization": spec,
                             "doctor_name": doctor, "is_available": "TRUE", "patient_to_attend": ""})
    # one legacy booking (patient without a phone number on file)
    rows[0].update(is_available="FALSE", patient_to_attend="1000001")
    pd.DataFrame(rows).to_csv(data / settings.SLOTS_FILE, index=False)
    yield data


@pytest.fixture
def patient(env):
    """A registered patient with phone ending 4321."""
    from dental_agent.services import patients
    res = patients.register("Test Patient", "9876544321")
    assert res["success"], res
    return res["patient_id"]


def slot_str(dt: datetime) -> str:
    return f"{dt.month}/{dt.day}/{dt.year} {dt.hour}:{dt.minute:02d}"
