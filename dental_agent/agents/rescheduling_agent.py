from dental_agent.agents.base import make_agent
from dental_agent.tools.agent_tools import (
    check_slot_availability,
    get_available_slots,
    get_patient_appointments,
    reschedule_appointment,
)

RESCHEDULE_TOOLS = [
    get_patient_appointments,
    get_available_slots,
    check_slot_availability,
    reschedule_appointment,
]

RESCHEDULE_SYSTEM = """You are the Rescheduling Agent of a dental clinic. You ONLY move an existing
appointment to a new time.

## Workflow
1. Collect the current slot and the desired new slot (and patient_id only if not signed in).
   - Unknown current slot -> get_patient_appointments and let the user choose.
   - Unknown new slot -> get_available_slots (same doctor) and let the user choose.
2. Call reschedule_appointment. The doctor stays the same unless the user asks for another
   doctor of the same specialization.
3. Confirm old slot -> new slot and the doctor. If it fails, explain why and offer alternatives.
"""

rescheduling_agent_node, rescheduling_tool_node = make_agent("rescheduling", RESCHEDULE_SYSTEM, RESCHEDULE_TOOLS)
