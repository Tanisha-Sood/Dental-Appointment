"""Patient web app.  Run:  streamlit run streamlit_app.py

Clinic staff / developers manage doctors, leaves, holidays etc. through the REST API (/admin/*).
"""
import itertools
import re
from datetime import date, datetime, timedelta

import streamlit as st

from dental_agent.config import settings
from dental_agent.logger import get_logger
from dental_agent.services import appointments, notifications, patients, schedule, waitlist
from dental_agent.utils import fmt_time12, title_name

log = get_logger("ui")

st.set_page_config(page_title="Dental Appointments", page_icon="🦷", layout="centered")
st.markdown(
    """
    <style>
      .hero {background: linear-gradient(120deg,#0ea5e9,#6366f1); color:#fff; padding: 16px 22px;
             border-radius: 14px; margin-bottom: 12px;}
      .hero h1 {margin:0; font-size: 1.6rem;} .hero p {margin:2px 0 0; opacity:.92;}
    </style>
    <div class="hero"><h1>🦷 Dental Appointments</h1>
    <p>Book a visit, change it, or ask our assistant - it only takes a minute.</p></div>
    """,
    unsafe_allow_html=True,
)

SPECS = settings.VALID_SPECIALIZATIONS


def pretty(spec: str) -> str:
    return spec.replace("_", " ").title()


def day_label(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%a}, {d.day} {d:%b}"


def flash(kind: str, message: str):
    """Show a message on the next page run (survives st.rerun)."""
    st.session_state["flash"] = (kind, message)


def set_user(pid: str, last4: str, name: str):
    st.session_state["user"] = {"id": pid, "last4": last4, "name": name}


user = st.session_state.get("user")

# ── Sidebar: account (sign in / new patient) ──────────────────────────────────
with st.sidebar:
    st.header("👤 Your account")
    if user:
        st.success(f"Hello, {user['name']}!")
        st.caption(f"Your Patient ID: **{user['id']}**")
        if st.button("Sign out", width="stretch"):
            for k in ("user", "chat_id", "chat_messages", "pending"):
                st.session_state.pop(k, None)
            st.rerun()
    else:
        mode = st.radio("Are you new here?", ["I have a Patient ID", "I'm a new patient"])
        if mode == "I have a Patient ID":
            with st.form("signin"):
                pid = st.text_input("Patient ID", placeholder="e.g. 1000082")
                l4 = st.text_input("Last 4 digits of your phone", max_chars=4, type="password",
                                   help="Leave empty if you were never asked for a phone number.")
                go = st.form_submit_button("Sign in", type="primary", width="stretch")
            if go:
                res = patients.lookup(pid, l4)
                if res["success"]:
                    set_user(res["patient"]["patient_id"], l4.strip(), res["patient"]["name"])
                    st.rerun()
                else:
                    st.error(res["message"])
        else:
            with st.form("register"):
                name = st.text_input("Full name")
                phone = st.text_input("Phone number", placeholder="e.g. 9876543210")
                go = st.form_submit_button("Create my account", type="primary", width="stretch")
            if go:
                res = patients.register(name, phone)
                if res["success"]:
                    digits = re.sub(r"\D", "", phone)
                    set_user(res["patient_id"], digits[-4:], res["name"])
                    flash("success", f"Welcome, {res['name']}! Your Patient ID is {res['patient_id']} - "
                                     f"please note it down. To sign in later you'll need this ID and "
                                     f"the last 4 digits of your phone.")
                    st.rerun()
                else:
                    st.error(res["message"])

# Message left by the previous action (booking done, cancelled, ...)
if "flash" in st.session_state:
    kind, text = st.session_state.pop("flash")
    getattr(st, kind)(text)

# A radio (not st.tabs) remembers the page across reruns - st.tabs jumps back to the first tab.
PAGES = ["📅 Book", "🗂 My appointments", "💬 Ask the assistant"]
page = st.radio("Menu", PAGES, horizontal=True, key="page", label_visibility="collapsed")

# ── Book ──────────────────────────────────────────────────────────────────────
if page == PAGES[0]:
    if not user:
        st.info("👈 Please sign in (or create an account) in the sidebar first - then you can book here.")

    st.subheader("1. Choose a dentist")
    c1, c2 = st.columns(2)
    spec = c1.selectbox("Type of dentist", SPECS, format_func=pretty)
    docs = [d["doctor_name"] for d in appointments.list_doctors(spec)["doctors"]]
    doctor = c2.selectbox("Doctor", docs, format_func=title_name)

    # Tell the patient up-front when this doctor / the clinic is away.
    leaves = schedule.list_leaves(doctor)
    holidays = schedule.list_holidays()
    if leaves or holidays:
        lines = [f"• {title_name(doctor)} is on leave: {day_label(l['start_date'])}"
                 + (f" to {day_label(l['end_date'])}" if l["end_date"] != l["start_date"] else "")
                 + (f" ({l['reason']})" if l["reason"] else "") for l in leaves]
        lines += [f"• Clinic closed on {day_label(h['date'])} ({h['name']})" for h in holidays]
        st.info("**Days you can't book:**\n\n" + "\n\n".join(lines))

    st.subheader("2. Choose a day")
    day = st.date_input("Day", min_value=date.today(), value=date.today() + timedelta(days=1),
                        label_visibility="collapsed")

    slots = appointments.get_available_slots(spec, doctor, day, limit=100).get("slots", [])
    if slots:
        st.subheader("3. Choose a time")
        by_label = {fmt_time12(datetime.strptime(s["date_slot"], "%m/%d/%Y %H:%M")): s["date_slot"]
                    for s in slots}
        pick = st.radio("Time", list(by_label), horizontal=True, label_visibility="collapsed")
        if st.button("✅ Confirm my appointment", type="primary", disabled=not user):
            res = appointments.book(user["id"], doctor, by_label[pick])
            flash("success" if res["success"] else "error", res["message"])
            st.rerun()
    else:
        reason = appointments.no_slots_reason(doctor, day)
        st.warning(f"No times available for {title_name(doctor)} on {day_label(day.isoformat())}. {reason}")
        nxt = appointments.get_available_slots(spec, doctor, limit=1).get("slots", [])
        if nxt:
            st.write(f"👉 Next available time: **{nxt[0]['label']}** - pick that day above.")
        if reason.startswith("All appointments") and user:
            st.write("Fully booked? We can message you if someone cancels.")
            if st.button("🔔 Notify me if a slot opens"):
                res = waitlist.join(user["id"], spec, doctor, day, user["last4"])
                flash("success" if res["success"] else "error", res["message"])
                st.rerun()

# ── My appointments ───────────────────────────────────────────────────────────
elif page == PAGES[1]:
    if not user:
        st.info("👈 Please sign in using the sidebar to see your appointments.")
    else:
        res = appointments.get_patient_appointments(user["id"], user["last4"])
        appts = res.get("appointments", [])
        upcoming = [a for a in appts if not a["is_past"]]
        past = [a for a in appts if a["is_past"]]

        st.subheader("Upcoming")
        if not upcoming:
            st.info("You have no upcoming appointments. Use the **Book** tab to make one.")
        for i, a in enumerate(upcoming):
            with st.container(border=True):
                st.markdown(f"### {a['label']}")
                st.write(f"{title_name(a['doctor_name'])} · {pretty(a['specialization'])}")
                col1, col2 = st.columns(2)
                with col1.popover("Change time", width="stretch"):
                    alt = appointments.get_available_slots(a["specialization"], a["doctor_name"],
                                                           limit=40)["slots"]
                    if not alt:
                        st.write("No other times are open with this doctor right now.")
                    else:
                        choice = st.selectbox("New time", [x["label"] for x in alt], key=f"new{i}")
                        if st.button("Move my appointment", key=f"mv{i}", type="primary"):
                            slot = next(x["date_slot"] for x in alt if x["label"] == choice)
                            r = appointments.reschedule(user["id"], a["date_slot"], slot,
                                                        phone_last4=user["last4"])
                            flash("success" if r["success"] else "error", r["message"])
                            st.rerun()
                with col2.popover("Cancel", width="stretch"):
                    st.write("Are you sure you want to cancel this appointment?")
                    if st.button("Yes, cancel it", key=f"cx{i}"):
                        r = appointments.cancel(user["id"], a["date_slot"], user["last4"])
                        flash("success" if r["success"] else "error", r["message"])
                        st.rerun()

        if past:
            with st.expander(f"Past visits ({len(past)})"):
                for a in reversed(past):
                    st.write(f"{a['label']} - {title_name(a['doctor_name'])}")

        waiting = [e for e in waitlist.list_entries(user["id"]) if e["status"] in ("waiting", "notified")]
        if waiting:
            st.subheader("Waiting list")
            for e in waiting:
                who = title_name(e["doctor_name"]) if e["doctor_name"] else pretty(e["specialization"])
                when = f" on {day_label(e['preferred_date'])}" if e["preferred_date"] else ""
                with st.container(border=True):
                    if e["status"] == "notified":
                        st.success(f"🔔 A time opened up with {who}{when}! Go to the Book tab and grab it.")
                    else:
                        st.write(f"⏳ Waiting for a time with {who}{when}. We'll message you.")
                    if st.button("Remove me from this list", key=f"wl{e['id']}"):
                        r = waitlist.leave(e["id"], user["id"], user["last4"])
                        flash("success" if r["success"] else "error", r["message"])
                        st.rerun()

        msgs = notifications.list_notifications(user["id"], 10)
        if msgs:
            with st.expander(f"💌 Messages for you ({len(msgs)})"):
                for n in msgs:
                    st.markdown(f"**{n['subject']}**  \n{n['message']}")
                    st.caption(n["created_at"][:16])

# ── Assistant ─────────────────────────────────────────────────────────────────
else:
    if not settings.GOOGLE_API_KEY:
        st.info("The assistant is not switched on yet (missing GOOGLE_API_KEY). "
                "You can still book from the other pages.")
    else:
        if not user:
            st.caption("💡 Sign in from the sidebar and the assistant will already know who you are.")
        from dental_agent.chat import new_session_id, stream_chat

        ss = st.session_state
        ss.setdefault("chat_id", new_session_id())
        ss.setdefault("chat_messages", [])
        ss.setdefault("pending", None)
        busy = ss.pending is not None

        if not ss.chat_messages and not busy:
            st.caption("Try one of these, or type your own question:")
            for text in ["Which dentists are available?", "I want to book a checkup",
                         "What are the clinic's working hours?"]:
                if st.button(text, width="stretch"):
                    ss.pending = text
                    ss.chat_messages.append({"role": "user", "content": text})
                    st.rerun()

        for m in ss.chat_messages:
            with st.chat_message(m["role"]):
                st.markdown(m["content"])

        # The answer is produced in a run where the input box is DISABLED, so a second
        # question can't be sent while the first one is still being answered.
        if busy:
            with st.chat_message("assistant"):
                try:
                    gen = stream_chat(ss.chat_id, ss.pending, user)
                    with st.spinner("Thinking..."):
                        first = next(gen, "")
                    reply = st.write_stream(itertools.chain([first], gen))
                except Exception:
                    log.exception("Assistant failed")
                    reply = "Sorry, the assistant is busy or unreachable right now. Please try again in a moment."
                    st.error(reply)
            ss.chat_messages.append({"role": "assistant", "content": reply})
            ss.pending = None
            st.rerun()

        prompt = st.chat_input("Ask me anything about appointments..." if not busy
                               else "Please wait for the answer...", disabled=busy)
        if prompt:
            ss.pending = prompt
            ss.chat_messages.append({"role": "user", "content": prompt})
            st.rerun()

        if ss.chat_messages and not busy and st.button("🧹 Start a new chat"):
            ss.chat_id, ss.chat_messages = new_session_id(), []
            st.rerun()
