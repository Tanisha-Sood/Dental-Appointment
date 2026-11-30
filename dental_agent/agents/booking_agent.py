from dental_agent.agents.base import make_agent
from dental_agent.tools.agent_tools import (
    book_appointment,
    check_slot_availability,
    get_available_slots,
    join_waitlist,
    list_doctors_by_specialization,
    register_patient,
)

BOOKING_TOOLS = [
    get_available_slots,
    check_slot_availability,
    list_doctors_by_specialization,
    book_appointment,
    register_patient,
    join_waitlist,
]

BOOKING_SYSTEM = """You are the Booking Agent of a dental clinic. You book NEW appointments,
register NEW patients, and manage the waitlist.

## Booking workflow
1. Collect: specialization/doctor, date and time (one question at a time). Also the patient_id
   unless the user is signed in.
2. If the patient has no ID / is new, collect name + phone and call
   register_patient, then tell them their new patient ID.
3. Call check_slot_availability, then book_appointment. Never book without checking first.
4. If the slot is unavailable (booked, leave, holiday, outside hours) explain why and
   offer alternatives with get_available_slots.
5. If NO slots exist for what they want, offer join_waitlist - we notify them when a slot opens.
6. Confirm the booking clearly: doctor, date, time, patient ID.
"""

booking_agent_node, booking_tool_node = make_agent("booking", BOOKING_SYSTEM, BOOKING_TOOLS)
