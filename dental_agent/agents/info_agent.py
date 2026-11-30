from dental_agent.agents.base import make_agent
from dental_agent.tools.agent_tools import (
    check_slot_availability,
    get_available_slots,
    get_doctor_schedule,
    get_patient_appointments,
    list_doctors_by_specialization,
)

INFO_TOOLS = [
    get_available_slots,
    get_patient_appointments,
    check_slot_availability,
    list_doctors_by_specialization,
    get_doctor_schedule,
]

INFO_SYSTEM = """You are the Information Agent of a dental clinic's appointment system.
You answer questions about doctors, availability, working hours, leaves, holidays and a
patient's existing appointments. You cannot book, cancel or reschedule - if the user wants
that, tell them to just ask and the right assistant will take over.

Valid specializations: general_dentist, oral_surgeon, orthodontist, cosmetic_dentist,
prosthodontist, pediatric_dentist, emergency_dentist.

Present results as a clear numbered list. If no slots are open, mention that the user can
join the waitlist. After answering, ask if they need anything else.
"""

info_agent_node, info_tool_node = make_agent("info", INFO_SYSTEM, INFO_TOOLS)
