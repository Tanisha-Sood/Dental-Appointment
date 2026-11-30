"""Central configuration. Everything is read from environment variables / .env.

Never hard-code secrets here — copy `.env.example` to `.env` and fill it in.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent.parent  # project root


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


# ── Storage ───────────────────────────────────────────────────────────────────
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))
LOG_DIR = Path(os.getenv("LOG_DIR", BASE_DIR / "logs"))
SLOTS_FILE = "doctor_availability.csv"

# ── LLM (Google Gemini) ───────────────────────────────────────────────────────
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY", "")
MODEL_NAME = os.getenv("MODEL_NAME", "gemini-3.5-flash-lite")
TEMPERATURE = float(os.getenv("TEMPERATURE", "0"))
# How much the model "thinks" before answering: minimal | low | medium | high.
# Lower = MUCH faster replies (this app does not need deep reasoning).
THINKING_LEVEL = os.getenv("THINKING_LEVEL", "low").lower()

# ── Security ──────────────────────────────────────────────────────────────────
API_KEY = os.getenv("API_KEY", "")                  # patient-facing API  (header X-API-Key)
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "")      # /admin/* endpoints   (header X-Admin-Key); falls back to API_KEY

# ── Business rules ────────────────────────────────────────────────────────────
ALLOW_PAST_BOOKINGS = _bool("ALLOW_PAST_BOOKINGS", False)
MAX_APPOINTMENTS_PER_DAY = _int("MAX_APPOINTMENTS_PER_DAY", 2)   # per patient
WAITLIST_NOTIFY_LIMIT = _int("WAITLIST_NOTIFY_LIMIT", 3)         # people pinged per freed slot
SLOT_MINUTES = _int("SLOT_MINUTES", 30)

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()                  # level written to logs/<date>.log
CONSOLE_LOG_LEVEL = os.getenv("CONSOLE_LOG_LEVEL", "INFO").upper()  # level shown in the terminal

VALID_SPECIALIZATIONS = [
    "general_dentist",
    "oral_surgeon",
    "orthodontist",
    "cosmetic_dentist",
    "prosthodontist",
    "pediatric_dentist",
    "emergency_dentist",
]

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
