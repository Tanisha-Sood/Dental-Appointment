from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from dental_agent.llm import get_llm
from dental_agent.logger import get_logger
from dental_agent.models.state import AppointmentState, RouteTarget
from dental_agent.utils import content_to_text

log = get_logger("agent.supervisor")


class SupervisorDecision(BaseModel):
    """Routing decision produced by the supervisor."""
    intent: str = Field(description="One of: get_info, book, cancel, reschedule, unknown, end.")
    next_agent: RouteTarget = Field(
        description="One of: info_agent, booking_agent, cancellation_agent, rescheduling_agent, end."
    )
    reasoning: str = Field(description="Brief explanation of the routing decision.")


SUPERVISOR_SYSTEM = """You are the router of a dental clinic appointment assistant.
Classify the user's LATEST message and pick the specialist. Do NOT answer the user.

- get_info    -> info_agent         : slots, doctors, working hours, leaves, holidays, "what appointments do I have"
- book        -> booking_agent      : book a NEW appointment, register as a new patient, join the waitlist
- cancel      -> cancellation_agent : cancel an appointment
- reschedule  -> rescheduling_agent : move/change an existing appointment
- end         -> end                : goodbye / thanks / nothing more needed
- unknown     -> info_agent

Important:
- If the previous assistant message asked the user a question (or asked for details/confirmation)
  and the latest message answers it, KEEP the same agent as before (previous agent: {active}) -
  even for short replies like "yes", "9:00", "1000082".
- If several intents appear, choose the primary action.
"""


def _transcript(messages, limit: int = 8) -> str:
    """Condensed text-only view of the conversation (no tool traffic)."""
    lines = []
    for m in messages:
        text = content_to_text(m.content).strip()
        if isinstance(m, HumanMessage) and text:
            lines.append(f"User: {text}")
        elif isinstance(m, AIMessage) and text and not m.tool_calls:
            lines.append(f"Assistant: {text}")
    return "\n".join(lines[-limit:])


_SWITCH_WORDS = ("cancel", "reschedule", "book", "register", "slots", "available", "thanks",
                 "thank", "bye", "schedule", "doctor", "waitlist", "appointments")


def _is_short_answer(state: AppointmentState) -> bool:
    """True when the user is just answering the assistant's last question ("9:00", "yes",
    "1000082"). We then keep the same agent and skip one slow LLM call."""
    msgs = state["messages"]
    if len(msgs) < 2 or not state.get("active_agent"):
        return False
    last_user = content_to_text(msgs[-1].content).strip().lower()
    prev_ai = next((m for m in reversed(msgs[:-1]) if isinstance(m, AIMessage) and not m.tool_calls
                    and content_to_text(m.content).strip()), None)
    return bool(
        isinstance(msgs[-1], HumanMessage)
        and prev_ai is not None
        and content_to_text(prev_ai.content).strip().endswith("?")
        and len(last_user.split()) <= 5
        and not any(w in last_user for w in _SWITCH_WORDS)
    )


def supervisor_node(state: AppointmentState) -> dict:
    if _is_short_answer(state):
        agent = state["active_agent"]
        log.info("route -> %s (short follow-up answer, no LLM call needed)", agent)
        return {"intent": "unknown", "next_agent": agent, "active_agent": agent}
    active = state.get("active_agent") or "none"
    system = SystemMessage(content=SUPERVISOR_SYSTEM.format(active=active))
    try:
        decision = get_llm(schema=SupervisorDecision).invoke(
            [system, HumanMessage(content=_transcript(state["messages"]))]
        )
    except Exception as exc:
        log.error("Supervisor failed, defaulting to info_agent: %s", exc)
        decision = None
    if decision is None:
        decision = SupervisorDecision(intent="unknown", next_agent="info_agent", reasoning="fallback")
    log.info("route -> %s (intent=%s): %s", decision.next_agent, decision.intent, decision.reasoning)
    return {
        "intent": decision.intent,
        "next_agent": decision.next_agent,
        "active_agent": decision.next_agent if decision.next_agent != "end" else None,
    }
