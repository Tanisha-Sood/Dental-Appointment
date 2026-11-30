from datetime import timedelta

from dental_agent.config import settings
from dental_agent.services import appointments, notifications, patients, schedule, store
from tests.conftest import slot_str


# ── Patients ──────────────────────────────────────────────────────────────────
def test_register_generates_id_and_rejects_duplicate_phone(env):
    r1 = patients.register("Asha Verma", "+919876543210")
    assert r1["success"] and r1["patient_id"].isdigit()
    r2 = patients.register("Someone Else", "+919876543210")
    assert not r2["success"] and r2["code"] == "conflict"


def test_register_validation(env):
    assert patients.register("A", "123")["code"] == "invalid"


def test_legacy_patients_imported_from_slots(env):
    assert patients.exists("1000001")


def test_verification(patient):
    assert patients.verify(patient, "4321") is None
    assert patients.verify(patient, "0000")["code"] == "forbidden"
    assert patients.verify(patient, None)["code"] == "forbidden"
    assert patients.verify("1000001", None) is None      # legacy: ID only
    assert patients.verify("5555555")["code"] == "not_found"


# ── Search ────────────────────────────────────────────────────────────────────
def test_available_slots_filtering(day):
    res = appointments.get_available_slots(specialization="orthodontist", date_filter=str(day.date()))
    assert res["success"] and res["count"] > 0
    assert all(s["specialization"] == "orthodontist" for s in res["slots"])
    assert appointments.get_available_slots(specialization="astrology")["code"] == "invalid"


def test_doctor_name_normalisation(day):
    res = appointments.get_available_slots(doctor_name="Dr. Emily Johnson")
    assert res["count"] > 0 and {s["doctor_name"] for s in res["slots"]} == {"emily johnson"}


def test_past_slots_hidden(env, day):
    df = store.load_slots()
    df.loc[0, "date_slot"] = df.loc[0, "date_slot"] - timedelta(days=60)
    df.loc[0, "is_available"] = True
    store.save_slots(df)
    res = appointments.get_available_slots(limit=200)
    assert all(s["date_slot"] != slot_str(df.loc[0, "date_slot"]) for s in res["slots"])


# ── Booking ───────────────────────────────────────────────────────────────────
def test_book_success_and_double_booking(patient, day):
    s = slot_str(day.replace(hour=9))
    assert appointments.book(patient, "emily johnson", s)["success"]
    again = appointments.book(patient, "emily johnson", s)
    assert not again["success"] and again["code"] == "conflict"
    assert appointments.check_slot_availability("emily johnson", s)["is_available"] is False


def test_book_requires_registered_patient(day):
    res = appointments.book("7777777", "emily johnson", slot_str(day))
    assert res["code"] == "not_found"


def test_book_rejects_unknown_slot_and_bad_date(patient, day):
    assert appointments.book(patient, "emily johnson", slot_str(day.replace(hour=3)))["code"] == "not_found"
    assert appointments.book(patient, "emily johnson", "not a date")["code"] == "invalid"


def test_patient_cannot_hold_two_slots_at_same_time(patient, day):
    s = slot_str(day.replace(hour=9))
    assert appointments.book(patient, "emily johnson", s)["success"]
    res = appointments.book(patient, "john doe", s)
    assert res["code"] == "conflict"


def test_max_appointments_per_day(patient, day):
    assert appointments.book(patient, "emily johnson", slot_str(day.replace(hour=9)))["success"]
    assert appointments.book(patient, "john doe", slot_str(day.replace(hour=10)))["success"]
    third = appointments.book(patient, "kevin anderson", slot_str(day.replace(hour=9, minute=30)))
    assert third["code"] == "conflict" and "at most 2" in third["message"]


def test_same_doctor_same_day_blocked(patient, day):
    """Regression: 4:30 PM then another time with the same doctor on the same day used to both succeed."""
    assert appointments.book(patient, "emily johnson", slot_str(day.replace(hour=16, minute=30)))["success"]
    res = appointments.book(patient, "emily johnson", slot_str(day.replace(hour=9, minute=30)))
    assert res["code"] == "conflict" and "reschedule it" in res["message"]
    assert appointments.get_patient_appointments(patient, "4321")["count"] == 1
    # a different doctor on the same day is still fine
    assert appointments.book(patient, "john doe", slot_str(day.replace(hour=9, minute=30)))["success"]


def test_reschedule_within_same_day_is_allowed(patient, day):
    appointments.book(patient, "emily johnson", slot_str(day.replace(hour=16, minute=30)))
    res = appointments.reschedule(patient, slot_str(day.replace(hour=16, minute=30)),
                                  slot_str(day.replace(hour=9, minute=30)), phone_last4="4321")
    assert res["success"], res
    assert appointments.get_patient_appointments(patient, "4321")["count"] == 1


def test_cannot_book_past(env, patient):
    df = store.load_slots()
    past = df.loc[1, "date_slot"] - timedelta(days=90)
    df.loc[1, "date_slot"] = past
    store.save_slots(df)
    res = appointments.book(patient, df.loc[1, "doctor_name"], slot_str(past))
    assert not res["success"] and "passed" in res["message"]


def test_booking_is_persisted_and_creates_notification(patient, day):
    s = slot_str(day.replace(hour=9))
    appointments.book(patient, "emily johnson", s)
    mine = appointments.get_patient_appointments(patient, "4321")
    assert mine["count"] == 1 and mine["appointments"][0]["date_slot"] == s
    assert any(n["kind"] == "booking" for n in notifications.list_notifications(patient))


# ── Cancel / reschedule ───────────────────────────────────────────────────────
def test_cancel_requires_verification(patient, day):
    s = slot_str(day.replace(hour=9))
    appointments.book(patient, "emily johnson", s)
    assert appointments.cancel(patient, s)["code"] == "forbidden"
    assert appointments.cancel(patient, s, "0000")["code"] == "forbidden"
    assert appointments.cancel(patient, s, "4321")["success"]
    assert appointments.check_slot_availability("emily johnson", s)["is_available"] is True


def test_cannot_cancel_someone_elses_appointment(patient, day):
    other = patients.register("Other Person", "9123456780")["patient_id"]
    s = slot_str(day.replace(hour=9))
    appointments.book(other, "emily johnson", s)
    res = appointments.cancel(patient, s, "4321")
    assert res["code"] == "not_found"


def test_reschedule_atomic_and_same_doctor(patient, day):
    old, new = slot_str(day.replace(hour=9)), slot_str(day.replace(hour=10))
    appointments.book(patient, "emily johnson", old)
    res = appointments.reschedule(patient, old, new, phone_last4="4321")
    assert res["success"], res
    assert appointments.check_slot_availability("emily johnson", old)["is_available"] is True
    assert appointments.check_slot_availability("emily johnson", new)["is_available"] is False


def test_reschedule_to_taken_slot_keeps_original(patient, day):
    other = patients.register("Other Person", "9123456780")["patient_id"]
    old, taken = slot_str(day.replace(hour=9)), slot_str(day.replace(hour=10))
    appointments.book(patient, "emily johnson", old)
    appointments.book(other, "emily johnson", taken)
    res = appointments.reschedule(patient, old, taken, phone_last4="4321")
    assert res["code"] == "conflict"
    assert appointments.get_patient_appointments(patient, "4321")["appointments"][0]["date_slot"] == old


def test_reschedule_other_specialization_rejected(patient, day):
    old = slot_str(day.replace(hour=9))
    appointments.book(patient, "emily johnson", old)
    res = appointments.reschedule(patient, old, slot_str(day.replace(hour=10)),
                                  doctor_name="john doe", phone_last4="4321")
    assert res["code"] == "invalid"


# ── Working hours, leaves, holidays ───────────────────────────────────────────
def test_working_hours_enforced(patient, day):
    schedule.set_working_hours("emily johnson", ["Mon", "Tue", "Wed", "Thu", "Fri"], "09:00", "12:00")
    res = appointments.book(patient, "emily johnson", slot_str(day.replace(hour=16, minute=30)))
    assert res["code"] == "unavailable" and "working hours" in res["message"]
    assert appointments.book(patient, "emily johnson", slot_str(day.replace(hour=9)))["success"]


def test_working_hours_validation(env):
    assert schedule.set_working_hours("emily johnson", ["Mon"], "12:00", "09:00")["code"] == "invalid"
    assert schedule.set_working_hours("nobody", ["Mon"], "09:00", "12:00")["code"] == "not_found"


def test_leave_blocks_booking_and_hides_slots(patient, day):
    schedule.add_leave("emily johnson", day.date(), day.date(), "conference")
    res = appointments.book(patient, "emily johnson", slot_str(day.replace(hour=9)))
    assert res["code"] == "unavailable" and "leave" in res["message"]
    slots = appointments.get_available_slots(doctor_name="emily johnson", date_filter=str(day.date()))
    assert slots["count"] == 0


def test_holiday_blocks_all_doctors(patient, day):
    schedule.add_holiday(day.date(), "Founders Day")
    assert appointments.book(patient, "john doe", slot_str(day.replace(hour=9)))["code"] == "unavailable"
    assert appointments.get_available_slots(date_filter=str(day.date()))["count"] == 0


def test_leave_cancels_affected_appointments_and_notifies(patient, day):
    s = slot_str(day.replace(hour=9))
    appointments.book(patient, "emily johnson", s)
    res = schedule.add_leave("emily johnson", day.date(), day.date(), "sick", cancel_affected=True)
    assert res["success"] and res["affected_appointments"][0]["cancelled"]
    assert appointments.get_patient_appointments(patient, "4321")["count"] == 0
    assert any(n["kind"] == "cancellation" for n in notifications.list_notifications(patient))


def test_leave_validation(env, day):
    bad = schedule.add_leave("emily johnson", day.date(), day.date() - timedelta(days=1))
    assert bad["code"] == "invalid"


# ── Extras ────────────────────────────────────────────────────────────────────
def test_reminders_are_deduplicated(patient, day, monkeypatch):
    s = slot_str(day.replace(hour=9))
    appointments.book(patient, "emily johnson", s)
    assert appointments.send_reminders(hours=24 * 30)["sent"] >= 1
    assert appointments.send_reminders(hours=24 * 30)["sent"] == 0


def test_friendly_labels_use_12_hour_clock(patient, day):
    appointments.book(patient, "emily johnson", slot_str(day.replace(hour=16, minute=30)))
    appt = appointments.get_patient_appointments(patient, "4321")["appointments"][0]
    assert appt["label"].endswith("4:30 PM") and "16:30" not in appt["label"]
    slot = appointments.get_available_slots(doctor_name="emily johnson")["slots"][0]
    assert "AM" in slot["label"] or "PM" in slot["label"]


def test_no_slots_reason_explains_leave_holiday_and_full(patient, day):
    schedule.add_leave("emily johnson", day.date(), day.date(), "conference")
    assert "on leave" in appointments.no_slots_reason("emily johnson", day.date())
    next_day = day.date() + timedelta(days=1)
    schedule.add_holiday(next_day, "Founders Day")
    assert "closed" in appointments.no_slots_reason("john doe", next_day)


def test_no_slots_reason_when_fully_booked(env, day):
    df = store.load_slots()
    m = df["doctor_name"] == "john doe"
    df.loc[m, ["is_available", "patient_to_attend"]] = [False, "1000001"]
    store.save_slots(df)
    assert "booked" in appointments.no_slots_reason("john doe", day.date())


def test_csv_roundtrip_keeps_format(patient, day):
    appointments.book(patient, "emily johnson", slot_str(day.replace(hour=9)))
    raw = (settings.DATA_DIR / settings.SLOTS_FILE).read_text()
    assert "nan" not in raw.lower() and "TRUE" in raw and "FALSE" in raw
