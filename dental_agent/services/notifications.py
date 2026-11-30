"""In-app notifications ("Messages for you"). Every message is stored in notifications.csv
and written to the log. Nothing is sent outside the app."""
import pandas as pd

from dental_agent.logger import get_logger
from dental_agent.services import store
from dental_agent.utils import now

log = get_logger(__name__)

FILE = "notifications.csv"
COLUMNS = ["id", "patient_id", "kind", "subject", "message", "created_at", "dedupe_key"]


def notify(patient_id: str, kind: str, subject: str, message: str,
           dedupe_key: str = "") -> bool:
    """Store a notification. Returns False if it was a duplicate (same dedupe_key)."""
    with store.transaction():
        df = store.read_table(FILE, COLUMNS)
        if dedupe_key and (df["dedupe_key"] == dedupe_key).any():
            return False
        row = {
            "id": str(store.next_id(df)), "patient_id": patient_id, "kind": kind,
            "subject": subject, "message": message,
            "created_at": str(now()), "dedupe_key": dedupe_key,
        }
        store.write_table(FILE, pd.concat([df, pd.DataFrame([row])], ignore_index=True))
    log.info("Notification [%s] -> patient %s: %s", kind, patient_id, subject)
    return True


def list_notifications(patient_id: str | None = None, limit: int = 50) -> list[dict]:
    df = store.read_table(FILE, COLUMNS)
    if patient_id:
        df = df[df["patient_id"] == str(patient_id)]
    return df.drop(columns=["dedupe_key"]).iloc[::-1].head(limit).to_dict(orient="records")
