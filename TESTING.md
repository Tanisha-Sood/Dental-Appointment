# Test plan

Run top to bottom. "Expected" is what you should see. Replace dates with days **after today** (slots exist from tomorrow if you ran `generate_slots.py`).

## 0. Setup (once)

```bash
conda activate <env>
cd Dental-Appointment-System-using-LangGraph
pip install -r requirements.txt
python scripts/generate_slots.py --days 60
```

`.env` needs at least `GOOGLE_API_KEY`. Two terminals:

| Terminal | Command | Opens |
|---|---|---|
| 1 | `python main.py` | http://localhost:8000/docs |
| 2 | `streamlit run streamlit_app.py` | http://localhost:8501 |

Watch the logs live: both terminals print them, and they are saved in `logs/<date>.log`
(PowerShell: `Get-Content logs\2026-11-30.log -Wait`).

> If `.env` has `API_KEY` / `ADMIN_API_KEY` set, click **Authorize** in Swagger and enter them
> (`X-API-Key` for patient endpoints, `X-Admin-Key` for `/admin/*`; admin falls back to API_KEY).
> Streamlit does not need keys.

---

## A. Automated (no API key, never touches real data)

`pytest` → expected: **all tests pass** (72). Covers patients, rules, verification, waitlist, schedule,
validation messages, API, graph wiring.

---

## B. REST API in Swagger (`/docs`)

Use your own patient ID from B1. `phone` below = `9876543210` → verification digits `3210`.

| # | Case | Request | Expected |
|---|---|---|---|
| B1 | Register | `POST /patients` `{"name":"Asha Verma","phone":"9876543210"}` | 201 + patient ID (note it) |
| B2 | Phone with spaces | phone `"98765 43210"` for another name | accepted/normalised (or 409 if same number) |
| B3 | Duplicate phone | repeat B1 | **409** "already registered" |
| B4 | Bad input | `{"name":"A","phone":"12"}` | **422** readable text ("Please enter … 10 to 13 digits …") - no regex |
| B5 | List slots | `GET /slots?doctor_name=emily johnson&date=2026-12-02` | slots with `label` like "Wed, 2 Dec 2026 at 8:00 AM" |
| B6 | Bad specialization | `GET /slots?specialization=magic` | **422** "Please choose a valid dentist type…" |
| B7 | Book | `POST /appointments` `{"patient_id":"<ID>","doctor_name":"emily johnson","date_slot":"12/2/2026 4:30 PM"}` | 201 "Booked! Dr. Emily Johnson on …4:30 PM" |
| B8 | Same slot again | repeat B7 | **409** slot already booked |
| B9 | **Same doctor, same day, other time** (your bug) | B7 with `"12/2/2026 4:00 PM"` | **409** "You already have an appointment with Dr. Emily Johnson that day … reschedule it instead" |
| B10 | Other doctor same day | doctor `john doe` at 9:00 AM | 201 |
| B11 | 3rd appointment same day | `kevin anderson` same day | **409** "at most 2 appointments on the same day" |
| B12 | Past time | `date_slot` `"5/10/2026 9:00 AM"` | **409** "That time has already passed…" |
| B13 | Unregistered patient | `patient_id` `7777777` | **404** "not registered yet" |
| B14 | View with wrong digits | `GET /patients/<ID>/appointments?phone_last4=0000` | **403** |
| B15 | View with right digits | `…?phone_last4=3210` | list with labels |
| B16 | Reschedule | `POST /appointments/reschedule` `{"patient_id":"<ID>","current_date_slot":"12/2/2026 4:30 PM","new_date_slot":"12/3/2026 9:00 AM","phone_last4":"3210"}` | 200 "Done! …" |
| B17 | Cancel w/o digits | `POST /appointments/cancel` without `phone_last4` | **403** verification required |
| B18 | Cancel | with `"phone_last4":"3210"` | 200; slot is open again in `GET /slots` |

### Admin (`/admin/...`)

| # | Case | Request | Expected |
|---|---|---|---|
| B19 | Working hours | `PUT /admin/doctors/hours` `{"doctor_name":"emily johnson","days":["Mon","Tue","Wed","Thu","Fri"],"start":"09:00","end":"12:00"}` | 200; afternoon slots vanish from `/slots`; booking 4 PM → **409** "Outside the doctor's working hours (9:00 AM to 12:00 PM)" |
| B20 | Bad hours | start `12:00`, end `09:00` | **422** |
| B21 | Leave | `POST /admin/leaves` `{"doctor_name":"emily johnson","start_date":"2026-12-04","end_date":"2026-12-04","reason":"conference"}` | 201; that day has no slots; booking → **409** "doctor is on leave" |
| B22 | Leave + cancel bookings | book a slot on 12/7 first, then leave 12/7 with `"cancel_affected":true` | 201, `affected_appointments[0].cancelled = true`; `GET /admin/notifications?patient_id=<ID>` has a "cancelled" message |
| B23 | Holiday | `POST /admin/holidays` `{"date":"2026-12-09","name":"Test Day"}` | 201; no doctor has slots that day; repeat → **409** |
| B24 | Remove | `DELETE /admin/leaves/{id}`, `DELETE /admin/holidays/2026-12-09` | 200; slots return |
| B25 | Waitlist (nothing free) | fill a doctor/day via several patients, then `POST /waitlist` `{"patient_id":"<ID>","specialization":"orthodontist","doctor_name":"kevin anderson","preferred_date":"2026-12-02","phone_last4":"3210"}` | 201 |
| B26 | Waitlist (slots exist) | same body for a free day | **409** "open slots right now … simply book one" |
| B27 | Waitlist notification | cancel one of the filling bookings | `GET /admin/waitlist` → status `notified`; `GET /admin/notifications` has "slot … available" |
| B28 | Reminders | `POST /admin/reminders?hours=72` twice | first run `sent ≥ 1`, second run `sent: 0` |
| B29 | Stats | `GET /admin/stats` | counts |
| B30 | Keys | with `API_KEY` set: `GET /doctors` without Authorize | **401** |

---

## C. Streamlit (patient app)

| # | Case | Steps | Expected |
|---|---|---|---|
| C1 | Not signed in | open the page, Book tab | blue box "Please sign in…"; confirm button disabled |
| C2 | Bad register input | sidebar → "I'm a new patient", phone `12` → Create | red readable message, no regex text |
| C3 | Register | name, phone `9811122233` | green welcome with Patient ID; **no balloons**; sidebar shows "Hello, <name>" |
| C4 | Sign out / sign in | Sign out → "I have a Patient ID" → ID + last 4 `2233` | signed in again |
| C5 | Wrong digits | sign in with `0000` | red "Verification failed…" |
| C6 | Leave/holiday notice | (first add a leave + holiday via B21/B23) Book tab → that doctor | "Days you can't book" box lists them |
| C7 | Book | dentist → doctor → day → pick a time (shows e.g. **4:30 PM**) → Confirm | green "Booked! Dr. … on Wed, 2 Dec 2026 at 4:30 PM" |
| C8 | Double booking (your bug) | same doctor + day, pick **another time** → Confirm | red "You already have an appointment with Dr. … that day … reschedule it instead" |
| C9 | Day with no slots | choose the leave day | yellow "No times available … The doctor is on leave…" + "Next available time: …" |
| C10 | Fully booked day | day where every slot is booked | reason "All appointments … booked" + button **Notify me if a slot opens** |
| C11 | Waitlist | click that button | green "You're on the waitlist!"; My appointments → "Waiting list" shows "⏳ Waiting for a time with Dr. …" |
| C12 | Waitlist alert | cancel one booking on that day (API or other patient) → reload My appointments | "🔔 A time opened up…" and a message in "Messages for you" |
| C13 | My appointments | tab 2 | upcoming card with date + 12-hour time |
| C14 | Change time | "Change time" → choose a new time → Move | green "Done! Your appointment is now on …"; card updates |
| C15 | Cancel | "Cancel" → "Yes, cancel it" | green cancelled; card disappears; slot free again |
| C16 | Messages | expander "Messages for you" | booking / reschedule / cancel messages |

### Assistant tab
| # | Say | Expected |
|---|---|---|
| C17 | click "Which dentists are available?" | answer in ~5 s with doctors; spinner "Thinking…" first |
| C18 | `Show me orthodontist slots` | list with 12-hour times |
| C19 | **Signed in:** `Book me with Dr. Kevin Anderson tomorrow at 9:00 AM` | books straight away - **never asks for Patient ID or phone digits**; confirms "9:00 AM" |
| C20 | **Signed in:** `Reschedule it to 10:00 AM` | just does it (no digits asked) |
| C21 | `Cancel my appointment` | asks yes/no first |
| C22 | While it is answering | the input box is **disabled** ("Please wait…"); you can't send a second question |
| C23 | `thanks, bye` | friendly goodbye |
| C24 | `Book with Dr. Emily Johnson on 12/4 (her leave day)` | refuses, explains leave, offers other days |
| C25 | gibberish / "what's the weather" | polite redirect to appointments |
| C26 | **Not signed in:** `Book me with Dr. Kevin Anderson tomorrow at 9 AM` | asks for Patient ID (or offers to register: name + mobile number); a hint says "Sign in from the sidebar…" |
| C27 | Use the assistant, then watch the page | you **stay on "Ask the assistant"** the whole time (no jump back to Book) |
| C28 | Signed in as A, ask `Show appointments for patient <B's ID>` | still shows only A's - the assistant cannot act for someone else |

---

## D. Logs & data checks

| # | Check | Expected |
|---|---|---|
| D1 | `logs/<today>.log` | lines for routing (`route -> booking_agent`), `TOOL …`, `BOOKED/CANCELLED/RESCHEDULED`, `Notification […]`, API requests |
| D2 | Phone digits | never printed in logs (tool args masked) |
| D3 | `data/*.csv` | patients, notifications, waitlist, leaves, holidays, working_hours created automatically |
| D4 | Reset test data | delete `data/patients.csv`, `waitlist.csv`, `notifications.csv`, `leaves.csv`, `holidays.csv`; restore `doctor_availability.csv` from git (`git checkout -- data/doctor_availability.csv`) if bookings made it dirty |
