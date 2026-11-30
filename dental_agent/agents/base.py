"""Factory that builds an agent node + tool node. Removes the copy-paste between agents."""
from langchain_core.messages import SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.prebuilt import ToolNode

from dental_agent.llm import get_llm
from dental_agent.logger import get_logger
from dental_agent.models.state import AppointmentState
from dental_agent.utils import content_to_text, now, sanitize_messages

SHARED_RULES = """
## General rules
- Dates use M/D/YYYY H:MM (e.g. 5/10/2026 9:00). Today is {today}; resolve words like
  "tomorrow" or "next Monday" yourself, then confirm the exact date with the user.
- TIMES: when talking to the user ALWAYS use 12-hour AM/PM (e.g. "4:30 PM", never "16:30") -
  tool results include a friendly `label` you can quote. When calling tools you may use either.
- Use tools for facts. NEVER invent slots, doctors, patient IDs or confirmations.
- Registered patients who are NOT signed in must verify with the last 4 digits of their phone
  number for cancel / reschedule / viewing appointments / waitlist - ask only when a tool says so.
- Never reveal another person's personal details.
- Ask for ONE missing detail at a time. Keep replies short and friendly.
"""


SIGNED_IN = """
## Who you are talking to
The user is SIGNED IN as {name} (Patient ID {pid}). NEVER ask for their Patient ID, phone number or
verification digits, and never offer to register them - the tools use their account automatically
(leave patient_id / phone_last4 empty when calling tools). You cannot act for anyone else.
"""
NOT_SIGNED_IN = """
## Who you are talking to
The user is NOT signed in. For booking / cancelling / rescheduling / viewing appointments ask for their
Patient ID (they can also sign in from the sidebar), or offer to register them (full name + mobile
number). Only ask for the last 4 digits of the mobile number if a tool says verification is required.
"""


def _who(config: RunnableConfig | None) -> str:
    cfg = (config or {}).get("configurable", {})
    if cfg.get("patient_id"):
        return SIGNED_IN.format(name=cfg.get("patient_name") or "the patient", pid=cfg["patient_id"])
    return NOT_SIGNED_IN


def make_agent(name: str, system_prompt: str, tools: list):
    """Return (agent_node, tool_node) for use in the LangGraph workflow."""
    log = get_logger(f"agent.{name}")
    tool_node = ToolNode(tools)

    def agent_node(state: AppointmentState, config: RunnableConfig) -> dict:
        system = (system_prompt + _who(config)
                  + SHARED_RULES.format(today=now().strftime("%A, %m/%d/%Y %H:%M")))
        messages = [SystemMessage(content=system)] + sanitize_messages(state["messages"])
        response = get_llm(tools=tools).invoke(messages)
        if response.tool_calls:
            log.info("calls tools: %s", [c["name"] for c in response.tool_calls])
        return {
            "messages": [response],
            "final_response": None if response.tool_calls else content_to_text(response.content),
        }

    agent_node.__name__ = f"{name}_node"
    return agent_node, tool_node
