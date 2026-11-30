# 🦷 Dental Appointment Management System

A multi-agent AI assistant **plus** a full appointment back-office for a dental clinic.
Built with **LangGraph**, **Google Gemini (free API key)**, **FastAPI**, **Streamlit** and **Pydantic**.

| What | Command | Who it is for |
|---|---|---|
| 🔌 **REST API** (FastAPI) | `python main.py` → http://localhost:8000/docs | developers, clinic staff (admin), integrations |
| 🌐 **Patient web app** (Streamlit) | `streamlit run streamlit_app.py` → http://localhost:8501 | patients |

Both use the same business rules and the same data. **Admin work (doctor hours, leaves, holidays, reminders, stats) is done through the API only** (`/admin/*` in Swagger); the Streamlit app is deliberately patient-only.

## Features

**For patients (Streamlit)**
- Sidebar **sign in / create account** (Patient ID + last 4 digits of phone) - no repeated typing
- **Book** in 3 steps: dentist → day → time (times shown as *4:30 PM*)
- Shows up-front when a doctor is on **leave** or the clinic is **closed**, and explains in plain words why a day has no slots; suggests the next free time
- **My appointments**: change time, cancel (with confirmation), past visits, waiting list, messages
- **Waitlist**: when a day is fully booked, "Notify me if a slot opens" - you get a message when someone cancels
- **AI assistant** page: ask in natural language (book, cancel, reschedule, doctor info). When you are signed in it already knows who you are - it never asks for your Patient ID or phone digits (they reach the tools securely, not through the AI). Input is locked while it is answering, so questions can't overlap, and you stay on the same page

**AI assistant (Gemini + LangGraph)**
- Supervisor routes each message to a specialist: *Info*, *Booking*, *Cancellation*, *Rescheduling*
- Memory per session; short answers ("yes", "9:00") stay with the same agent and skip an LLM call (faster)
- Understands "tomorrow", "next Monday"; always talks in 12-hour AM/PM times

**Clinic rules**
- No past bookings, no double-booking, **one appointment per doctor per day**, max 2 appointments per patient per day
- Doctor working days/hours, leaves and holidays are enforced
- **Patient verification**: registered patients must give the last 4 phone digits to view/cancel/reschedule
- In-app messages ("Messages for you", stored in `data/notifications.csv`): booking, change, cancellation, reminders, waitlist alerts

**Engineering**
- **Pydantic validation** everywhere (`dental_agent/schemas.py`) with **plain-language error messages** (no raw regex errors shown to users)
- Single LLM factory: `dental_agent/llm.py` → `get_llm()`
- Concurrency-safe CSV storage (file lock + atomic writes)
- **Logs**: printed in the terminal **and** saved to `logs/YYYY-MM-DD.log`
- **72 automated tests** (`pytest`, offline)

## Setup

```bash
conda activate <your-env>            # or any Python 3.10+ environment
pip install -r requirements.txt
```
1. Get a free key: https://aistudio.google.com/apikey
2. `copy .env.example .env` (Windows) and set `GOOGLE_API_KEY`. Never commit `.env`.
3. Sample slots end on 8 Dec 2026 and past slots can't be booked, so create new ones:
   ```bash
   python scripts/generate_slots.py --days 60
   ```
4. Run: `python main.py` (API) and/or `streamlit run streamlit_app.py` (patients).

> **Model choice matters.** Big "flash" models are often overloaded (HTTP 503) and took 10-20 s per call in testing. The default `gemini-3.5-flash-lite` answers in about 1 s. Change `MODEL_NAME` in `.env` if your key has other models; `THINKING_LEVEL=low` keeps replies fast.

## REST API

Open http://localhost:8000/docs. Optional keys (`.env`): `API_KEY` → header `X-API-Key` on patient endpoints, `ADMIN_API_KEY` → header `X-Admin-Key` on `/admin/*` (use the **Authorize** button in Swagger).

**Patient endpoints**

| Endpoint | Purpose |
|---|---|
| `POST /patients` | register |
| `GET /doctors`, `GET /slots` | doctors, open slots |
| `POST /appointments` | book |
| `GET /patients/{id}/appointments?phone_last4=` | a patient's appointments |
| `POST /appointments/cancel`, `POST /appointments/reschedule` | change bookings |
| `POST /waitlist` | join the waitlist (only when nothing is open) |
| `POST /chat` | AI assistant (`session_id` keeps memory) |
| `GET /health` | status |

**Admin endpoints (`/admin/...`)**

| Endpoint | Purpose |
|---|---|
| `GET /admin/stats` | dashboard numbers |
| `PUT /admin/doctors/hours` | working days + hours |
| `GET/POST /admin/leaves`, `DELETE /admin/leaves/{id}` | doctor leaves (optionally cancel affected bookings + notify) |
| `GET/POST /admin/holidays`, `DELETE /admin/holidays/{date}` | clinic holidays |
| `GET /admin/waitlist`, `GET /admin/notifications` | see waitlist and sent messages |
| `POST /admin/reminders?hours=24` | create reminders |

Status codes: `422` invalid input (readable message), `404` not found, `403` verification failed, `409` conflict/unavailable, `401` bad key.

## Project structure

```
├── main.py                      # starts the FastAPI server
├── streamlit_app.py             # patient web app
├── api/app.py                   # REST API (patient + /admin routers)
├── scripts/generate_slots.py    # create future slots from working hours
├── data/                        # CSV "database" (doctor_availability.csv + auto-created tables)
├── logs/                        # one file per day
├── dental_agent/
│   ├── llm.py                   # the single LLM factory
│   ├── logger.py                # terminal + daily log files
│   ├── schemas.py               # pydantic models / validated types
│   ├── chat.py                  # chat() / stream_chat(): memory, per-session lock, crash repair
│   ├── config/settings.py       # .env configuration
│   ├── workflows/graph.py       # supervisor + agents graph
│   ├── agents/                  # base factory, supervisor, info, booking, cancellation, rescheduling
│   ├── tools/agent_tools.py     # tools exposed to the LLM
│   └── services/                # store, patients, appointments, schedule, waitlist, notifications, stats
└── tests/
```
All CSV access goes through `services/store.py`, so moving to SQLite/PostgreSQL later means rewriting only that file.

## Testing

```bash
pytest          # offline, no API key needed, never touches your real data
```
Full manual test plan (API, Streamlit, assistant, logs): see **[TESTING.md](TESTING.md)**.


## Logs

Every action is logged to the terminal and to `logs/<date>.log`: routing decisions, tool calls (phone digits masked), bookings, cancellations, notifications, API requests, errors. Follow live on Windows PowerShell: `Get-Content logs\<date>.log -Wait`. Verbosity: `LOG_LEVEL`, `CONSOLE_LOG_LEVEL`.

## Known limitations

- CSV is fine for one clinic on one machine; use PostgreSQL for multi-server deployments.
- Chat memory is in-process (lost on restart).
- Verification is "last 4 phone digits"; use OTP in real production.
- Messages are shown inside the app only; e-mail/SMS/WhatsApp could be added later in `services/notifications.py`.
