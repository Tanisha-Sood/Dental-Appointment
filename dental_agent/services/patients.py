"""Patient registration and identity verification."""
import pandas as pd

from dental_agent.logger import get_logger
from dental_agent.schemas import PatientCreate, PatientLookup
from dental_agent.services import store
from dental_agent.services.result import fail, ok, validate
from dental_agent.utils import now

log = get_logger(__name__)

FILE = "patients.csv"
COLUMNS = ["patient_id", "name", "phone", "created_at", "legacy"]
FIRST_ID = 1000000
LAST_ID = 10000000  # new IDs are 7 digits


def _load() -> pd.DataFrame:
    """Load patients; on first run, import patient IDs already present in the slots file."""
    with store.transaction():
        if not store.path(FILE).exists():
            slots = store.load_slots()
            ids = sorted({p for p in slots["patient_to_attend"] if p})
            rows = [
                {"patient_id": i, "name": f"Patient {i}", "phone": "",
                 "created_at": str(now()), "legacy": "true"}
                for i in ids
            ]
            df = pd.DataFrame(rows, columns=COLUMNS)
            if rows:
                store.write_table(FILE, df)
                log.info("Imported %d legacy patients from slots file", len(rows))
            return df.astype(str) if rows else pd.DataFrame({c: pd.Series(dtype=str) for c in COLUMNS})
        return store.read_table(FILE, COLUMNS)


def _mask_phone(phone: str) -> str:
    return f"******{phone[-4:]}" if phone else ""


def _public(row) -> dict:
    return {
        "patient_id": row["patient_id"],
        "name": row["name"],
        "phone": _mask_phone(row["phone"]),
        "created_at": row["created_at"],
    }


def get(patient_id: str) -> dict | None:
    """Raw record (internal use — includes full phone)."""
    df = _load()
    rows = df[df["patient_id"] == str(patient_id).strip()]
    return None if rows.empty else rows.iloc[0].to_dict()


def exists(patient_id: str) -> bool:
    return get(patient_id) is not None


def register(name: str, phone: str) -> dict:
    req, err = validate(PatientCreate, name=name, phone=phone)
    if err:
        return err
    with store.transaction():
        df = _load()
        dup = df[(df["phone"] == req.phone)]
        if not dup.empty:
            return fail(
                "conflict",
                f"A patient with this phone number is already registered "
                f"(ID {dup.iloc[0]['patient_id']}).",
            )
        ids = pd.to_numeric(df["patient_id"], errors="coerce").dropna()
        ids = ids[(ids >= FIRST_ID) & (ids < LAST_ID)]  # ignore oddly-sized legacy IDs
        new_id = str(int(ids.max()) + 1) if not ids.empty else str(FIRST_ID)
        row = {"patient_id": new_id, "name": req.name, "phone": req.phone,
               "created_at": str(now()), "legacy": "false"}
        store.write_table(FILE, pd.concat([df, pd.DataFrame([row])], ignore_index=True))
    log.info("Registered patient %s", new_id)
    return ok(f"Patient registered. Your patient ID is {new_id}.",
              patient_id=new_id, name=req.name)


def verify(patient_id: str, phone_last4: str | None = None) -> dict | None:
    """Return None if the caller is verified, otherwise a fail-dict.

    Registered patients must supply the last 4 digits of their phone. Legacy patients
    (imported from the old CSV, no phone on file) are verified by ID alone.
    """
    patient = get(patient_id)
    if patient is None:
        return fail("not_found",
                    f"Patient {patient_id} is not registered. Please register first.")
    if patient["phone"]:
        if not phone_last4:
            return fail("forbidden",
                        "Verification required: please provide the last 4 digits of the "
                        "patient's registered phone number.")
        if patient["phone"][-4:] != str(phone_last4).strip():
            log.warning("Failed verification for patient %s", patient_id)
            return fail("forbidden", "Verification failed: phone digits do not match.")
    return None


def lookup(patient_id: str, phone_last4: str | None = None) -> dict:
    req, err = validate(PatientLookup, patient_id=patient_id, phone_last4=phone_last4)
    if err:
        return err
    bad = verify(req.patient_id, req.phone_last4)
    if bad:
        return bad
    return ok("Patient found.", patient=_public(get(req.patient_id)))


def list_all() -> list[dict]:
    return [_public(r) for _, r in _load().iterrows()]
