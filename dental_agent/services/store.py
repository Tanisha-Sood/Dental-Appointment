"""CSV storage layer: cross-process locking, atomic writes, typed slot loading.

All services go through this module, so swapping CSV for SQLite/PostgreSQL later
only means rewriting this file.
"""
import contextlib
import os
import re
import threading
import time
from pathlib import Path

import pandas as pd
from filelock import FileLock

from dental_agent.config import settings

SLOT_COLUMNS = ["date_slot", "specialization", "doctor_name", "is_available", "patient_to_attend"]

_rlock = threading.RLock()
_depth = 0
_file_lock: FileLock | None = None


def path(name: str) -> Path:
    return Path(settings.DATA_DIR) / name


@contextlib.contextmanager
def transaction():
    """Re-entrant lock (thread + OS-level file lock) for read-modify-write cycles."""
    global _depth, _file_lock
    with _rlock:
        if _depth == 0:
            Path(settings.DATA_DIR).mkdir(parents=True, exist_ok=True)
            _file_lock = FileLock(str(path(".data.lock")), timeout=15)
            _file_lock.acquire()
        _depth += 1
        try:
            yield
        finally:
            _depth -= 1
            if _depth == 0 and _file_lock is not None:
                _file_lock.release()
                _file_lock = None


def read_table(name: str, columns: list[str]) -> pd.DataFrame:
    """Read a CSV as all-string columns; missing file/columns become empty."""
    with transaction():
        p = path(name)
        if not p.exists():
            return pd.DataFrame({c: pd.Series(dtype=str) for c in columns})
        df = pd.read_csv(p, dtype=str, keep_default_na=False)
    df.columns = df.columns.str.strip()
    for c in columns:
        if c not in df.columns:
            df[c] = ""
    return df[columns]


def write_table(name: str, df: pd.DataFrame) -> None:
    """Atomic write (temp file + replace) so a crash never leaves a half-written CSV."""
    with transaction():
        p = path(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        df.to_csv(tmp, index=False)
        for attempt in range(5):  # Windows may briefly lock the target (antivirus/editor)
            try:
                os.replace(tmp, p)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.1)


def next_id(df: pd.DataFrame, column: str = "id", start: int = 1) -> int:
    if df.empty:
        return start
    nums = pd.to_numeric(df[column], errors="coerce").dropna()
    return int(nums.max()) + 1 if not nums.empty else start


# ── Slots (doctor_availability.csv) ───────────────────────────────────────────
def load_slots() -> pd.DataFrame:
    df = read_table(settings.SLOTS_FILE, SLOT_COLUMNS)
    df["is_available"] = df["is_available"].str.strip().str.upper() == "TRUE"
    df["date_slot"] = pd.to_datetime(df["date_slot"], format="mixed", dayfirst=False)
    df["doctor_name"] = df["doctor_name"].str.lower().str.strip()
    df["specialization"] = df["specialization"].str.lower().str.strip()
    df["patient_to_attend"] = (
        df["patient_to_attend"].str.strip().str.replace(r"\.0$", "", regex=True)
    )
    df.loc[df["patient_to_attend"].str.lower() == "nan", "patient_to_attend"] = ""
    return df


def save_slots(df: pd.DataFrame) -> None:
    out = df.copy()
    out["date_slot"] = out["date_slot"].dt.strftime("%Y-%m-%d %H:%M:%S")
    out["is_available"] = out["is_available"].map({True: "TRUE", False: "FALSE"})
    write_table(settings.SLOTS_FILE, out[SLOT_COLUMNS])
