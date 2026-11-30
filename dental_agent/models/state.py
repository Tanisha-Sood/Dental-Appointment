from typing import Annotated, List, Literal, Optional, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

IntentType = Literal["get_info", "book", "cancel", "reschedule", "unknown", "end"]

RouteTarget = Literal[
    "info_agent",
    "booking_agent",
    "cancellation_agent",
    "rescheduling_agent",
    "end",
]


class AppointmentState(TypedDict, total=False):
    # Conversation history (persisted per thread by the checkpointer)
    messages: Annotated[List[BaseMessage], add_messages]

    # Supervisor routing
    intent: Optional[IntentType]
    next_agent: Optional[RouteTarget]
    active_agent: Optional[str]   # agent handling the current task (keeps multi-turn flows sticky)

    # Final text produced by the active agent
    final_response: Optional[str]
