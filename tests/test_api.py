import pytest
from fastapi.testclient import TestClient

from api.app import app
from dental_agent.config import settings
from tests.conftest import slot_str


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_full_booking_flow(client, day):
    reg = client.post("/patients", json={"name": "Api User", "phone": "9876500001"})
    assert reg.status_code == 201
    pid = reg.json()["patient_id"]

    slots = client.get("/slots", params={"doctor_name": "emily johnson"}).json()
    assert slots["count"] > 0

    s = slot_str(day.replace(hour=9))
    assert client.post("/appointments", json={"patient_id": pid, "doctor_name": "emily johnson",
                                              "date_slot": s}).status_code == 201
    assert client.post("/appointments", json={"patient_id": pid, "doctor_name": "emily johnson",
                                              "date_slot": s}).status_code == 409

    mine = client.get(f"/patients/{pid}/appointments", params={"phone_last4": "0001"}).json()
    assert mine["count"] == 1

    new = slot_str(day.replace(hour=10))
    r = client.post("/appointments/reschedule", json={"patient_id": pid, "current_date_slot": s,
                                                      "new_date_slot": new, "phone_last4": "0001"})
    assert r.status_code == 200

    c = client.post("/appointments/cancel", json={"patient_id": pid, "date_slot": new, "phone_last4": "0001"})
    assert c.status_code == 200


def test_validation_and_error_codes(client):
    assert client.post("/patients", json={"name": "X", "phone": "1"}).status_code == 422
    assert client.get("/patients/1000001/appointments").status_code == 200   # legacy patient
    assert client.get("/slots", params={"specialization": "magic"}).status_code == 422
    r = client.post("/appointments", json={"patient_id": "7777777", "doctor_name": "emily johnson",
                                           "date_slot": "5/10/2099 9:00"})
    assert r.status_code == 404


def test_wrong_verification_is_403(client):
    pid = client.post("/patients", json={"name": "Secure User", "phone": "9876500002"}).json()["patient_id"]
    assert client.get(f"/patients/{pid}/appointments", params={"phone_last4": "9999"}).status_code == 403
    assert client.get(f"/patients/{pid}/appointments").status_code == 403


def test_leave_and_holiday_endpoints(client, day):
    r = client.post("/admin/leaves", json={"doctor_name": "emily johnson", "start_date": str(day.date()),
                                     "end_date": str(day.date()), "reason": "conf"})
    assert r.status_code == 201
    leave_id = r.json()["leave"]["id"]
    assert client.get("/admin/leaves").json()[0]["id"] == leave_id
    assert client.delete(f"/admin/leaves/{leave_id}").status_code == 200
    assert client.post("/admin/holidays", json={"date": str(day.date()), "name": "Test Day"}).status_code == 201
    assert client.post("/admin/holidays", json={"date": str(day.date()), "name": "Test Day"}).status_code == 409
    assert client.put("/admin/doctors/hours", json={"doctor_name": "emily johnson", "days": ["Mon"],
                                              "start": "09:00", "end": "13:00"}).status_code == 200


def test_waitlist_endpoint_conflict_when_slots_open(client):
    pid = client.post("/patients", json={"name": "Wait User", "phone": "9876500003"}).json()["patient_id"]
    r = client.post("/waitlist", json={"patient_id": pid, "specialization": "orthodontist",
                                       "phone_last4": "0003"})
    assert r.status_code == 409


def test_api_key_enforced_on_patient_endpoints(client, monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", "secret-123")
    assert client.get("/health").status_code == 200            # health is always public
    assert client.get("/doctors").status_code == 401
    assert client.get("/doctors", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/doctors", headers={"X-API-Key": "secret-123"}).status_code == 200


def test_admin_endpoints_need_admin_key(client, monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", "patient-key")
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "admin-key")
    assert client.get("/admin/stats", headers={"X-API-Key": "patient-key"}).status_code == 401
    assert client.get("/admin/stats", headers={"X-Admin-Key": "admin-key"}).status_code == 200


def test_friendly_422_message(client):
    r = client.post("/patients", json={"name": "Asha", "phone": "12"})
    assert r.status_code == 422 and "10 to 13 digits" in r.json()["detail"]


def test_stats(client):
    s = client.get("/admin/stats").json()
    assert s["total_slots"] == 30 and s["booked_slots"] == 1


def test_chat_without_key_returns_503(client, monkeypatch):
    from dental_agent import llm
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "")
    llm._base_llm.cache_clear()
    r = client.post("/chat", json={"message": "hi"})
    assert r.status_code in (502, 503)


def test_chat_with_wrong_patient_digits_is_rejected_before_llm(client):
    pid = client.post("/patients", json={"name": "Chat User", "phone": "9876500009"}).json()["patient_id"]
    r = client.post("/chat", json={"message": "hi", "patient_id": pid, "phone_last4": "0000"})
    assert r.status_code == 403
