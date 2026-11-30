"""Schemas, utils, logger, LLM factory, tools and graph wiring (no network needed)."""
from datetime import date, datetime, time

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import ValidationError

from dental_agent import llm as llm_module
from dental_agent.config import settings
from dental_agent.logger import get_logger, setup_logging
from dental_agent.schemas import BookRequest, LeaveCreate, PatientCreate, SlotQuery, WorkingHoursUpdate
from dental_agent.utils import content_to_text, fmt_slot, norm_name, parse_slot, sanitize_messages


# ── utils ─────────────────────────────────────────────────────────────────────
def test_parse_and_format_slot_roundtrip():
    dt = parse_slot("5/10/2026 9:00")
    assert dt == datetime(2026, 5, 10, 9, 0)
    assert fmt_slot(dt) == "5/10/2026 9:00"          # works on Windows too (no %-m)
    assert parse_slot("2026-05-10 09:00:00") == dt


def test_parse_slot_rejects_garbage():
    with pytest.raises(ValueError):
        parse_slot("tomorrow-ish")


def test_norm_name():
    assert norm_name("  Dr.  Emily   Johnson ") == "emily johnson"


def test_sanitize_and_content_to_text():
    msgs = sanitize_messages([HumanMessage(content=""), AIMessage(content="", tool_calls=[
        {"name": "x", "args": {}, "id": "1"}])])
    assert all(m.content == " " for m in msgs) and msgs[1].tool_calls
    assert content_to_text([{"type": "text", "text": "hi "}, "there"]) == "hi there"
    assert content_to_text(None) == ""


# ── schemas ───────────────────────────────────────────────────────────────────
def test_book_request_normalises():
    req = BookRequest(patient_id="1000082.0", doctor_name="Dr. Emily Johnson", date_slot="5/10/2026 9:00")
    assert req.patient_id == "1000082" and req.doctor_name == "emily johnson"
    assert req.date_slot == datetime(2026, 5, 10, 9)


@pytest.mark.parametrize("pid", ["abc", "12", "", "1234567890123"])
def test_bad_patient_ids(pid):
    with pytest.raises(ValidationError):
        BookRequest(patient_id=pid, doctor_name="x y", date_slot="5/10/2026 9:00")


def test_slot_query_blank_filters_become_none():
    q = SlotQuery(specialization="", doctor_name="", date_filter="")
    assert q.specialization is None and q.doctor_name is None and q.date_filter is None
    assert SlotQuery(specialization="Oral Surgeon").specialization == "oral_surgeon"


def test_patient_phone_normalised():
    assert PatientCreate(name="Ab", phone="+91 98765-43210").phone == "+919876543210"
    with pytest.raises(ValidationError):
        PatientCreate(name="Ab", phone="12345")


def test_working_hours_and_leave_models():
    w = WorkingHoursUpdate(doctor_name="a b", days=["monday", "TUE"], start="9:00", end="17:30")
    assert w.days == ["Mon", "Tue"] and w.start == time(9, 0)
    with pytest.raises(ValidationError):
        LeaveCreate(doctor_name="a b", start_date="5/10/2026", end_date="5/9/2026")
    assert LeaveCreate(doctor_name="a b", start_date="5/10/2026", end_date="5/12/2026").end_date == date(2026, 5, 12)


# ── friendly errors ───────────────────────────────────────────────────────────
def test_validation_errors_are_plain_language(env):
    from dental_agent.services import appointments, patients
    msg = patients.register("Asha Verma", "12345")["message"]
    assert "10 to 13 digits" in msg and "pattern" not in msg and "String should" not in msg
    assert "Patient ID" in appointments.book("abc", "emily johnson", "5/10/2026 9:00")["message"]
    assert "understand" in appointments.book("1000001", "emily johnson", "blah")["message"]
    assert "dentist type" in appointments.get_available_slots(specialization="magic")["message"]


def test_time_helpers():
    from dental_agent.utils import fmt_nice, fmt_time12, hhmm_to_12h
    assert fmt_time12(datetime(2026, 12, 2, 16, 30)) == "4:30 PM"
    assert fmt_time12(datetime(2026, 12, 2, 0, 5)) == "12:05 AM"
    assert fmt_time12(datetime(2026, 12, 2, 12, 0)) == "12:00 PM"
    assert fmt_nice(datetime(2026, 12, 2, 9, 0)) == "Wed, 2 Dec 2026 at 9:00 AM"
    assert hhmm_to_12h("16:30") == "4:30 PM"


# ── logger ────────────────────────────────────────────────────────────────────
def test_daily_log_file_is_created(tmp_path):
    logs = tmp_path / "mylogs"
    setup_logging(logs)
    get_logger("tests").info("hello log")
    files = list(logs.glob("*.log"))
    assert len(files) == 1 and files[0].stem == date.today().isoformat()
    assert "hello log" in files[0].read_text(encoding="utf-8")


# ── LLM factory ───────────────────────────────────────────────────────────────
def test_get_llm_requires_key(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "")
    llm_module._base_llm.cache_clear()
    with pytest.raises(llm_module.MissingAPIKeyError):
        llm_module.get_llm()


def test_get_llm_is_cached(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "fake-key-for-tests")
    llm_module._base_llm.cache_clear()
    assert llm_module.get_llm() is llm_module.get_llm()
    llm_module._base_llm.cache_clear()


# ── tools & graph ─────────────────────────────────────────────────────────────
def test_tool_wrappers_call_services(patient, day):
    from dental_agent.tools.agent_tools import book_appointment, get_available_slots, register_patient
    from tests.conftest import slot_str

    res = get_available_slots.invoke({"specialization": "orthodontist"})
    assert res["success"] and res["count"] > 0
    reg = register_patient.invoke({"name": "Tool User", "phone": "9000011111"})
    assert reg["success"]
    booked = book_appointment.invoke({"patient_id": reg["patient_id"], "doctor_name": "emily johnson",
                                      "date_slot": slot_str(day.replace(hour=9))})
    assert booked["success"]


def test_graph_compiles_and_routes():
    from dental_agent.models.state import AppointmentState
    from dental_agent.workflows.graph import dental_graph, route_from_supervisor, _should_continue

    assert {"supervisor", "info_agent", "booking_agent", "cancellation_agent",
            "rescheduling_agent", "end_node"} <= set(dental_graph.get_graph().nodes)
    assert route_from_supervisor({"next_agent": "booking_agent"}) == "booking_agent"
    assert route_from_supervisor({"next_agent": "garbage"}) == "info_agent"
    assert route_from_supervisor({"next_agent": "end"}) == "end"
    state: AppointmentState = {"messages": [AIMessage(content="", tool_calls=[{"name": "x", "args": {}, "id": "1"}])]}
    assert _should_continue(state) == "tools"
    assert _should_continue({"messages": [AIMessage(content="done")]}) == "end"


# ── signed-in identity for the assistant ──────────────────────────────────────
def test_tools_use_signed_in_identity_and_ignore_llm_supplied_id(patient, day):
    from dental_agent.chat import _config
    from dental_agent.services import patients
    from dental_agent.tools.agent_tools import (book_appointment, cancel_appointment,
                                                get_patient_appointments, identity)
    from tests.conftest import slot_str

    other = patients.register("Other Person", "9123456780")["patient_id"]
    cfg = _config("sess", {"id": patient, "last4": "4321", "name": "Test Patient"})
    s = slot_str(day.replace(hour=9))

    # the LLM passes NO patient id -> the signed-in one is used
    assert book_appointment.invoke({"doctor_name": "emily johnson", "date_slot": s}, config=cfg)["success"]
    mine = get_patient_appointments.invoke({}, config=cfg)
    assert mine["success"] and mine["count"] == 1

    # the LLM tries to act for someone else -> ignored, still the signed-in patient
    res = get_patient_appointments.invoke({"patient_id": other, "phone_last4": "6780"}, config=cfg)
    assert res["count"] == 1
    assert cancel_appointment.invoke({"date_slot": s}, config=cfg)["success"]

    # not signed in -> falls back to what was typed
    assert identity({"configurable": {"thread_id": "x"}}, "1000001", "") == ("1000001", "")


def test_tool_schema_hides_identity_config_from_llm():
    from dental_agent.tools.agent_tools import book_appointment
    schema = book_appointment.args
    assert "config" not in schema and "doctor_name" in schema and "date_slot" in schema


def test_agent_prompt_mentions_signed_in_user():
    from dental_agent.agents.base import _who
    text = _who({"configurable": {"patient_id": "1000082", "patient_name": "Asha"}})
    assert "SIGNED IN" in text and "1000082" in text and "NEVER ask" in text
    assert "NOT signed in" in _who({"configurable": {}})
    assert "4321" not in _who({"configurable": {"patient_id": "1", "phone_last4": "4321"}})  # digits never in prompt
