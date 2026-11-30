"""The ONE place where the LLM is created. Every agent calls `get_llm(...)`.

To change provider/model/temperature, edit this file (or the .env) - nothing else.
"""
import re
from functools import lru_cache
from typing import Optional, Sequence

from langchain_google_genai import ChatGoogleGenerativeAI

from dental_agent.config import settings
from dental_agent.logger import get_logger

log = get_logger(__name__)


class MissingAPIKeyError(RuntimeError):
    pass


def _thinking_kwargs(model: str) -> dict:
    """Limit hidden 'thinking' - it is the #1 cause of slow Gemini replies."""
    m = re.search(r"gemini-(\d+(?:\.\d+)?)", model)
    if not m:
        return {}
    version = float(m.group(1))
    if version >= 3:
        return {"thinking_config": {"thinking_level": settings.THINKING_LEVEL}}
    if version >= 2.5:
        return {"thinking_budget": 128 if "pro" in model else 0}  # 2.5-pro cannot be fully disabled
    return {}


@lru_cache(maxsize=4)
def _base_llm(model: str, temperature: float) -> ChatGoogleGenerativeAI:
    if not settings.GOOGLE_API_KEY:
        raise MissingAPIKeyError(
            "GOOGLE_API_KEY is not set. Get a free key at https://aistudio.google.com/apikey "
            "and put it in your .env file."
        )
    log.info("Creating LLM client: model=%s temperature=%s thinking=%s", model, temperature,
             _thinking_kwargs(model) or "default")
    return ChatGoogleGenerativeAI(
        model=model,
        google_api_key=settings.GOOGLE_API_KEY,
        temperature=temperature,
        max_retries=2,   # free tier rate-limits; long retry chains just look like a hang
        timeout=45,
        **_thinking_kwargs(model),
    )


def get_llm(
    *,
    tools: Optional[Sequence] = None,
    schema: Optional[type] = None,
    model: Optional[str] = None,
    temperature: Optional[float] = None,
):
    """Return a ready-to-use chat model.

    tools   -> model with these LangChain tools bound (for agents)
    schema  -> model that returns an instance of this pydantic class (structured output)
    """
    llm = _base_llm(model or settings.MODEL_NAME,
                    settings.TEMPERATURE if temperature is None else temperature)
    if schema is not None:
        return llm.with_structured_output(schema)
    if tools:
        return llm.bind_tools(list(tools))
    return llm
