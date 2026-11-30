from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from dental_agent.agents.booking_agent import booking_agent_node, booking_tool_node
from dental_agent.agents.cancellation_agent import cancellation_agent_node, cancellation_tool_node
from dental_agent.agents.info_agent import info_agent_node, info_tool_node
from dental_agent.agents.rescheduling_agent import rescheduling_agent_node, rescheduling_tool_node
from dental_agent.agents.supervisor import supervisor_node
from dental_agent.models.state import AppointmentState

AGENTS = {
    "info_agent": (info_agent_node, info_tool_node, "info_tools"),
    "booking_agent": (booking_agent_node, booking_tool_node, "booking_tools"),
    "cancellation_agent": (cancellation_agent_node, cancellation_tool_node, "cancellation_tools"),
    "rescheduling_agent": (rescheduling_agent_node, rescheduling_tool_node, "rescheduling_tools"),
}

GOODBYE = "You're welcome! Take care of your smile. 🦷 Message me any time you need help with an appointment."


def route_from_supervisor(state: AppointmentState) -> str:
    target = state.get("next_agent") or "info_agent"
    return target if target in AGENTS or target == "end" else "info_agent"


def _should_continue(state: AppointmentState) -> str:
    """Tool calls pending -> run tools, otherwise the agent is done."""
    messages = state.get("messages", [])
    if messages and isinstance(messages[-1], AIMessage) and messages[-1].tool_calls:
        return "tools"
    return "end"


def end_node(state: AppointmentState) -> dict:
    return {"messages": [AIMessage(content=GOODBYE)], "final_response": GOODBYE}


def build_graph(checkpointer=None):
    """Supervisor -> specialist agent <-> tools. Conversation state lives in `checkpointer`."""
    graph = StateGraph(AppointmentState)
    graph.add_node("supervisor", supervisor_node)
    graph.add_node("end_node", end_node)

    for agent_name, (agent_fn, tool_fn, tool_name) in AGENTS.items():
        graph.add_node(agent_name, agent_fn)
        graph.add_node(tool_name, tool_fn)
        graph.add_conditional_edges(agent_name, _should_continue, {"tools": tool_name, "end": END})
        graph.add_edge(tool_name, agent_name)

    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        route_from_supervisor,
        {**{name: name for name in AGENTS}, "end": "end_node"},
    )
    graph.add_edge("end_node", END)
    return graph.compile(checkpointer=checkpointer or MemorySaver())


dental_graph = build_graph()
