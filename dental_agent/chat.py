"""Chat entry points shared by the REST API and the Streamlit UI."""
import threading
import uuid
from typing import Iterator

from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage, RemoveMessage

from dental_agent.logger import get_logger
from dental_agent.utils import content_to_text
from dental_agent.workflows.graph import dental_graph

log = get_logger("chat")
AGENT_NODES = {"info_agent", "booking_agent", "cancellation_agent", "rescheduling_agent"}

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def new_session_id() -> str:
    return uuid.uuid4().hex


def _lock_for(session_id: str) -> threading.Lock:
    """One lock per session: a second message waits until the first one is fully answered."""
    with _locks_guard:
        return _locks.setdefault(session_id, threading.Lock())


def _config(session_id: str, patient: dict | None = None) -> dict:
    """`patient` = {"id", "last4", "name"} of the signed-in user. It travels in the run config, so the
    tools can use it without the LLM ever seeing the phone digits."""
    configurable = {"thread_id": session_id}
    if patient:
        configurable.update(patient_id=patient["id"], phone_last4=patient.get("last4", ""),
                            patient_name=patient.get("name", ""))
    return {"configurable": configurable, "recursion_limit": 25}


def _repair(session_id: str) -> None:
    """If a previous turn was interrupted (browser rerun, timeout, crash) the history ends with
    an unanswered user message or dangling tool calls. Remove that unfinished tail so the next
    message starts from a clean, valid conversation."""
    cfg = _config(session_id)
    msgs = dental_graph.get_state(cfg).values.get("messages", [])
    last_done = -1
    for i, m in enumerate(msgs):
        if isinstance(m, AIMessage) and not m.tool_calls:
            last_done = i
    tail = msgs[last_done + 1:]
    if tail:
        log.warning("[%s] removing %d unfinished message(s) from an interrupted turn",
                    session_id[:8], len(tail))
        dental_graph.update_state(cfg, {"messages": [RemoveMessage(id=m.id) for m in tail]})


def _last_ai_text(session_id: str) -> str:
    state = dental_graph.get_state(_config(session_id))
    for msg in reversed(state.values.get("messages", [])):
        if isinstance(msg, AIMessage) and not msg.tool_calls and content_to_text(msg.content).strip():
            return content_to_text(msg.content)
    return "Sorry, I could not produce an answer. Please try again."


def chat(session_id: str, message: str, patient: dict | None = None) -> str:
    """Send one user message, get the full reply (memory is kept per session_id)."""
    with _lock_for(session_id):
        _repair(session_id)
        log.info("[%s] user: %s", session_id[:8], message)
        dental_graph.invoke({"messages": [HumanMessage(content=message)]}, _config(session_id, patient))
        reply = _last_ai_text(session_id)
        log.info("[%s] assistant: %s", session_id[:8], reply)
        return reply


def stream_chat(session_id: str, message: str, patient: dict | None = None) -> Iterator[str]:
    """Yield the reply token-by-token (only the agent's final answer, not tool traffic)."""
    with _lock_for(session_id):
        _repair(session_id)
        log.info("[%s] user: %s", session_id[:8], message)
        streamed = False
        for chunk, meta in dental_graph.stream(
            {"messages": [HumanMessage(content=message)]},
            _config(session_id, patient),
            stream_mode="messages",
        ):
            if (
                isinstance(chunk, AIMessageChunk)
                and meta.get("langgraph_node") in AGENT_NODES
                and not chunk.tool_call_chunks
            ):
                text = content_to_text(chunk.content)
                if text:
                    streamed = True
                    yield text
        if not streamed:  # e.g. the goodbye node, or a provider that does not stream
            yield _last_ai_text(session_id)
        log.info("[%s] assistant: %s", session_id[:8], _last_ai_text(session_id))
