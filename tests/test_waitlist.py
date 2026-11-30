from dental_agent.config import settings
from dental_agent.services import appointments, notifications, patients, waitlist
from tests.conftest import slot_str


def _fill_all_orthodontist_slots(day):
    """Book every orthodontist slot so the waitlist becomes possible."""
    p = patients.register("Filler", "9000000001")["patient_id"]
    q = patients.register("Filler Two", "9000000002")["patient_id"]
    for who in (p, q):
        pass
    from dental_agent.services import store
    df = store.load_slots()
    m = (df["specialization"] == "orthodontist") & df["is_available"]
    df.loc[m, ["is_available", "patient_to_attend"]] = [False, p]
    store.save_slots(df)
    return p


def test_cannot_join_waitlist_when_slots_exist(patient):
    res = waitlist.join(patient, "orthodontist", phone_last4="4321")
    assert res["code"] == "conflict"


def test_waitlist_notified_when_slot_freed(patient, day):
    holder = _fill_all_orthodontist_slots(day)
    res = waitlist.join(patient, "orthodontist", "emily johnson", phone_last4="4321")
    assert res["success"], res
    assert waitlist.join(patient, "orthodontist", "emily johnson", phone_last4="4321")["code"] == "conflict"

    from dental_agent.services import store
    df = store.load_slots()
    freed = df[(df["doctor_name"] == "emily johnson") & (df["patient_to_attend"] == holder)].iloc[0]
    assert appointments.cancel(holder, slot_str(freed["date_slot"]), skip_verification=True)["success"]

    entry = waitlist.list_entries(patient)[0]
    assert entry["status"] == "notified"
    assert any(n["kind"] == "waitlist" for n in notifications.list_notifications(patient))


def test_waitlist_ignores_other_doctor(patient, day):
    holder = _fill_all_orthodontist_slots(day)
    waitlist.join(patient, "orthodontist", "kevin anderson", phone_last4="4321")
    from dental_agent.services import store
    df = store.load_slots()
    row = df[(df["doctor_name"] == "emily johnson") & (df["patient_to_attend"] == holder)].iloc[0]
    appointments.cancel(holder, slot_str(row["date_slot"]), skip_verification=True)
    assert waitlist.list_entries(patient)[0]["status"] == "waiting"


def test_waitlist_fulfilled_after_booking(patient, day):
    holder = _fill_all_orthodontist_slots(day)
    waitlist.join(patient, "orthodontist", phone_last4="4321")
    from dental_agent.services import store
    df = store.load_slots()
    row = df[(df["doctor_name"] == "emily johnson") & (df["patient_to_attend"] == holder)].iloc[0]
    s = slot_str(row["date_slot"])
    appointments.cancel(holder, s, skip_verification=True)
    assert appointments.book(patient, "emily johnson", s)["success"]
    assert waitlist.list_entries(patient)[0]["status"] == "fulfilled"


def test_notify_limit(patient, day, monkeypatch):
    monkeypatch.setattr(settings, "WAITLIST_NOTIFY_LIMIT", 1)
    holder = _fill_all_orthodontist_slots(day)
    other = patients.register("Waiter Two", "9111111111")["patient_id"]
    waitlist.join(patient, "orthodontist", phone_last4="4321")
    waitlist.join(other, "orthodontist", phone_last4="1111")
    from dental_agent.services import store
    df = store.load_slots()
    row = df[(df["doctor_name"] == "emily johnson") & (df["patient_to_attend"] == holder)].iloc[0]
    appointments.cancel(holder, slot_str(row["date_slot"]), skip_verification=True)
    statuses = sorted(e["status"] for e in waitlist.list_entries())
    assert statuses == ["notified", "waiting"]   # FIFO, limited to 1 per freed slot


def test_leave_waitlist(patient, day):
    _fill_all_orthodontist_slots(day)
    entry = waitlist.join(patient, "orthodontist", phone_last4="4321")["entry"]
    assert waitlist.leave(entry["id"], patient, "0000")["code"] == "forbidden"
    assert waitlist.leave(entry["id"], patient, "4321")["success"]
