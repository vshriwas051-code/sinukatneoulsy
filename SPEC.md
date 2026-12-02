# MediTrack SPEC

## Stack (fixed — do not change)
- Python 3.10+, Flask (only pip dependency), built-in sqlite3 module, Jinja2 templates, plain CSS + a little vanilla JS. No React, no npm, no ORM.
- Database file: meditrack.db in the project root (committed to git so the mentor can open it).
- Run with one command: `python app.py` → http://127.0.0.1:5000
- Must work on Windows and Mac. Use pathlib for paths. No OS-specific commands in code.
- ALL SQL that includes user input must use parameterised queries (? placeholders). Never build SQL with f-strings or + from user input.
- Enable foreign keys on every connection: PRAGMA foreign_keys = ON.
- Timestamps stored as TEXT 'YYYY-MM-DD HH:MM:SS' in local time (use datetime('now','localtime') in SQL defaults).

## File layout
app.py            Flask routes only
db.py             get_db(), get_readonly_db(), init_db(), reset_db()
schema.sql        tables, constraints, indexes, triggers, views
seed.py           demo data; `python seed.py` also resets the DB from the terminal
logic.py          triage / department / doctor / ward+bed suggestion
reports.py        the 9 reports as a list of dicts {id, title, description, sql}
db_shell.py       terminal SQL shell for the mentor demo (read-only)
templates/        base.html + one template per page
static/style.css, static/app.js
requirements.txt  flask
run.bat / run.sh  create venv if missing, pip install, python app.py
README.md

## Database (schema.sql) — exactly 6 tables
1. departments(dept_id INTEGER PK AUTOINCREMENT, name TEXT NOT NULL UNIQUE, floor INTEGER NOT NULL DEFAULT 0 CHECK(floor >= 0))
2. doctors(doctor_id INTEGER PK AUTOINCREMENT, full_name TEXT NOT NULL, specialization TEXT NOT NULL, dept_id INTEGER NOT NULL REFERENCES departments(dept_id), phone TEXT NOT NULL UNIQUE CHECK(length(phone)=10), max_patients INTEGER NOT NULL DEFAULT 6 CHECK(max_patients > 0), is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)))
3. beds(bed_id INTEGER PK AUTOINCREMENT, bed_code TEXT NOT NULL UNIQUE, ward TEXT NOT NULL CHECK(ward IN ('ICU','Emergency','General')), status TEXT NOT NULL DEFAULT 'free' CHECK(status IN ('free','occupied')))
4. patients(patient_id INTEGER PK AUTOINCREMENT, full_name TEXT NOT NULL CHECK(length(trim(full_name)) >= 2), dob TEXT NOT NULL, gender TEXT NOT NULL CHECK(gender IN ('Male','Female','Other')), blood_group TEXT NOT NULL CHECK(blood_group IN ('A+','A-','B+','B-','AB+','AB-','O+','O-','Unknown')), phone TEXT NOT NULL UNIQUE CHECK(length(phone)=10 AND phone NOT GLOB '*[^0-9]*'), address TEXT, emergency_name TEXT, emergency_phone TEXT CHECK(emergency_phone IS NULL OR length(emergency_phone)=10), allergies TEXT NOT NULL DEFAULT 'None', created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')))
5. intakes(intake_id INTEGER PK AUTOINCREMENT, patient_id INTEGER NOT NULL REFERENCES patients(patient_id), doctor_id INTEGER REFERENCES doctors(doctor_id), dept_id INTEGER REFERENCES departments(dept_id), bed_id INTEGER REFERENCES beds(bed_id), complaint TEXT NOT NULL, bp_systolic INTEGER CHECK(bp_systolic BETWEEN 40 AND 300), bp_diastolic INTEGER CHECK(bp_diastolic BETWEEN 20 AND 200), pulse INTEGER CHECK(pulse BETWEEN 20 AND 250), temperature REAL CHECK(temperature BETWEEN 30 AND 45), spo2 INTEGER CHECK(spo2 BETWEEN 50 AND 100), weight REAL CHECK(weight > 0 AND weight < 400), triage_level INTEGER NOT NULL CHECK(triage_level BETWEEN 1 AND 5), triage_reason TEXT, status TEXT NOT NULL DEFAULT 'admitted' CHECK(status IN ('admitted','discharged')), admitted_at TEXT NOT NULL DEFAULT (datetime('now','localtime')), discharged_at TEXT, diagnosis TEXT, discharge_notes TEXT, CHECK(status='admitted' OR discharged_at IS NOT NULL))
6. activity_log(log_id INTEGER PK AUTOINCREMENT, action TEXT NOT NULL CHECK(action IN ('REGISTER','ADMIT','DISCHARGE')), entity TEXT NOT NULL, entity_id INTEGER NOT NULL, details TEXT, logged_at TEXT NOT NULL DEFAULT (datetime('now','localtime')))

Indexes: idx_patients_name(full_name), idx_intakes_patient_status(patient_id,status), idx_intakes_doctor_status(doctor_id,status), idx_beds_ward_status(ward,status), idx_log_time(logged_at). (phone is already indexed by UNIQUE.)

### Exactly 6 triggers
1. trg_block_double_admission — BEFORE INSERT ON intakes: if the patient already has an intake with status='admitted' → RAISE(ABORT, 'Patient is already admitted').
2. trg_block_occupied_bed — BEFORE INSERT ON intakes WHEN NEW.bed_id IS NOT NULL: if that bed's status='occupied' → RAISE(ABORT, 'Bed is already occupied').
3. trg_block_future_dob — BEFORE INSERT ON patients WHEN NEW.dob > date('now','localtime') → RAISE(ABORT, 'Date of birth cannot be in the future').
4. trg_occupy_bed_on_admit — AFTER INSERT ON intakes: UPDATE beds SET status='occupied' WHERE bed_id=NEW.bed_id; INSERT activity_log('ADMIT','intake',NEW.intake_id, 'Patient #<id> admitted, triage <n>, bed <code>', NEW.admitted_at).
5. trg_free_bed_on_discharge — AFTER UPDATE OF status ON intakes WHEN OLD.status='admitted' AND NEW.status='discharged': UPDATE beds SET status='free' WHERE bed_id=NEW.bed_id; INSERT activity_log('DISCHARGE', ..., NEW.discharged_at).
6. trg_audit_patient_register — AFTER INSERT ON patients: INSERT activity_log('REGISTER','patient',NEW.patient_id,'Registered <name>', NEW.created_at).
(Triggers 4 and 5 also write the audit log, so all audit entries come from triggers. The log uses the event's own timestamp so seeded history looks realistic.)

### Exactly 3 views
- v_current_admissions: admitted intakes joined with patients, doctors, departments, beds. Columns: intake_id, patient_id, patient_name, age, allergies, complaint, triage_level, doctor_name, department, bed_code, ward, admitted_at, hours_in_hospital = ROUND((julianday('now','localtime') - julianday(admitted_at))*24, 1).
- v_ward_occupancy: per ward → total_beds, occupied, free, occupancy_pct.
- v_patient_summary: per patient → patient_id, full_name, age, gender, blood_group, phone, total_visits, last_visit, current_status ('Admitted' or 'Not admitted').
Age formula: (strftime('%Y','now','localtime') - strftime('%Y',dob)) - (strftime('%m-%d','now','localtime') < strftime('%m-%d',dob)).

## Logic (logic.py) — pure functions, unit-testable
suggest_triage(vitals) → (level, [reasons]). Check from most severe down; first match wins; reasons list every rule that fired at that level:
- L1 Resuscitation: spo2 < 85, systolic < 80, pulse > 150 or < 40, temp >= 41
- L2 Emergent: spo2 < 90, systolic >= 180 or < 90, pulse > 130, temp >= 40
- L3 Urgent: spo2 < 94, systolic >= 160, pulse > 110, temp >= 38.5
- L4 Less urgent: temp >= 37.8, pulse > 100, systolic >= 140
- L5 Non-urgent: otherwise, reason "All vitals within normal range"
Triage names: 1 Resuscitation, 2 Emergent, 3 Urgent, 4 Less urgent, 5 Non-urgent. Colours: 1 red, 2 orange, 3 yellow, 4 green, 5 blue.

suggest_department(age, triage, complaint): age < 14 → Pediatrics; triage <= 2 → Emergency; else complaint keywords (case-insensitive): chest/heart/palpitation → Cardiology; fracture/bone/joint/back/sprain → Orthopedics; headache/seizure/stroke/dizzy/numb → Neurology; else General Medicine. Return (dept_name, reason).

suggest_doctor(conn, dept_id): active doctor in that department with the fewest admitted patients (tie → lowest doctor_id). Return row + current load.

suggest_bed(conn, triage): preferred ward L1 → ICU, L2 → Emergency, L3–5 → General. Pick the first free bed (lowest bed_code) in the preferred ward; if none, fall back: ICU→Emergency→General, Emergency→ICU→General, General→Emergency→ICU. Return (bed row, ward, note about fallback) or None if the hospital is full.

## Seed data (seed.py) — deterministic (random.seed(42))
- 6 departments: Emergency (0), General Medicine (1), Cardiology (2), Orthopedics (2), Pediatrics (3), Neurology (3).
- 12 doctors, 2 per department, Indian names, matching specializations, unique 10-digit phones.
- 30 beds: ICU-01..ICU-06, EMR-01..EMR-08, GEN-01..GEN-16.
- 28 patients: realistic Indian names, mix of genders and blood groups, ages 3–85 (include 3 children under 14), Bangalore addresses, unique phones, about 1 in 3 with allergies (Penicillin, Sulfa drugs, Peanuts, Latex, Aspirin), created_at spread over the last 120 days.
- About 30 past intakes (discharged) over the last 90 days, each with diagnosis and notes, stays of 1–7 days. Make 5–6 patients repeat visitors (2–3 visits, not overlapping in time). Include several discharges in the last 7 days.
- 14 current admissions (admitted_at in the last 0–72 h, at least 5 within the last 24 h) with vitals that produce a spread of triage levels 1–5 (at least 2 critical = level 1–2). Use logic.py to compute triage, department, doctor and bed so the data is consistent.
- Insert everything THROUGH the normal SQL so the triggers fire (insert intake as admitted, then UPDATE to discharged for past visits). Pass explicit created_at / admitted_at / discharged_at timestamps.
- reset_db() deletes meditrack.db, runs schema.sql, runs the seed. `python seed.py` prints a summary of row counts.

## Pages (sidebar menu, numbered exactly like this)
1 Dashboard (/) — 6 stat cards: total patients, admitted now, critical cases (admitted triage 1–2), free beds, intakes in last 24 h, discharges in last 7 days. Bed occupancy bars per ward (from v_ward_occupancy, animated width). Triage breakdown of admitted patients levels 1–5 (bar per level). Recent activity: last 12 rows of activity_log with action badges.
2 Register patient (/register) — form: full name, DOB (date input), gender, blood group, phone, address, emergency contact name + phone, allergies (blank → 'None'). Server-side validation: name ≥ 2 chars, DOB not in future and not before 1900, phone exactly 10 digits, phone not already registered (check with a SELECT, and also catch sqlite3.IntegrityError), emergency phone 10 digits if given. Errors shown inline, form keeps values. Valid → review screen showing all values with "Edit" and "Confirm & save" (hidden fields). Saved → success screen with the new patient ID and a big "Start intake now" button → /intake?patient_id=<id>.
3 Patient intake (/intake) — step 1: search box (patient ID or 10-digit phone). Step 2: patient card (name, age, gender, blood group, phone; allergies shown in a red highlighted box if not 'None'). If already admitted → red banner "Already admitted" with a link to the profile and the form disabled. Otherwise a form: complaint, BP systolic/diastolic, pulse, temperature °C, SpO2 %, weight kg (validated against the CHECK ranges). Step 3 "Analyse" → review screen showing suggested triage (badge + reasons), department (+ reason), doctor (+ current load), ward + bed (+ fallback note). Department, doctor and bed are dropdowns pre-selected with the suggestion so staff can override; triage can be overridden too. "Confirm admission" inserts the intake. If a trigger raises (double admission / occupied bed), show its message as a friendly error. Success → link to profile.
4 Current admissions (/admissions) — table from v_current_admissions ORDER BY triage_level ASC, admitted_at ASC. Columns: triage badge, patient (link to profile), age, complaint, doctor, department, bed, time in hospital ("5h", "2d 3h"), Discharge button.
5 Find patient (/find?q=) — search by name (LIKE, case-insensitive), exact phone, or exact patient ID. Results table from v_patient_summary. Profile page (/patient/<id>): personal details, allergies box, current status (and current bed/doctor if admitted), latest vitals (most recent intake), full visit history table (date in/out, complaint, triage, doctor, department, diagnosis, length of stay).
6 Discharge patient (/discharge, /discharge/<intake_id>) — list of current admissions to pick from; form with final diagnosis (required) and notes. Submit runs UPDATE intakes SET status='discharged', discharged_at=..., diagnosis=?, discharge_notes=? WHERE intake_id=? AND status='admitted'. The trigger frees the bed (do NOT update beds from Python). Confirmation screen shows length of stay ("2 days 4 hours") and a note "Bed EMR-03 freed automatically by trigger trg_free_bed_on_discharge".
7 Doctors & wards (/doctors) — doctors table: name, specialization, department, current patients / max, workload bar. Bed map grouped by ward: tiles, green = free, red = occupied, hover tooltip shows patient name for occupied beds.
8 Reports (/reports) — 9 reports, each a card with title, one-line description, result table, and a collapsible "Show SQL" block showing the exact query that ran:
   1 Department load (admitted now + total intakes per department, LEFT JOIN, GROUP BY)
   2 Doctor workload (current, total, capacity %)
   3 Critical vitals alert (admitted with spo2 < 92 OR systolic >= 180 OR systolic < 90 OR pulse > 120 OR temp >= 39)
   4 Allergy alert (admitted patients whose allergies <> 'None')
   5 Average length of stay per department (discharged only, in days, 1 decimal)
   6 Repeat patients (GROUP BY patient HAVING COUNT(*) > 1)
   7 Doctors busier than average (subquery comparing each doctor's total intakes with the average)
   8 Patients by age group (CASE: 0–13 Child, 14–17 Teen, 18–40 Adult, 41–60 Middle-aged, 61+ Senior)
   9 Blood group distribution (count + percentage)
9 SQL console (/console) — textarea + Run. Uses get_readonly_db(): sqlite3.connect('file:<path>?mode=ro', uri=True) plus PRAGMA query_only = ON, so INSERT/UPDATE/DELETE/DROP fail with a friendly "read-only" message. One statement at a time. Show columns + up to 500 rows + row count + time taken. Shortcuts: `.tables`, `.views`, `.triggers` (list from sqlite_master), `.schema <name>` (show its CREATE statement). Clickable example queries under the box.
R Reset demo data (/reset, POST only, JS confirm dialog) — calls reset_db(), flashes "Demo data reloaded: 28 patients, 12 doctors, 30 beds", redirects to dashboard.

## Mentor database access (3 ways, document all in README)
1. In-app SQL console (page 9).
2. `python db_shell.py` — terminal shell on a read-only connection, same shortcuts as the console plus `.quit`; prints results as aligned tables.
3. Open meditrack.db in "DB Browser for SQLite" (free, sqlitebrowser.org) to show tables, triggers, views visually.

## Design (NEW — medical app style, inspired by a modern healthcare mobile UI)
Overall feel: clean, friendly, modern healthcare app. Soft blue gradient page, deep navy panels, white rounded cards, big bold navy headings, pill-shaped buttons, flat illustrations.

Colours (CSS variables in :root):
--bg-grad: linear-gradient(135deg, #4facfe 0%, #5b8def 45%, #6a7fe8 100%)   (page background)
--navy: #14234b        (sidebar, top hero panels, headings)
--navy-2: #1d3166      (hover / secondary navy)
--card: #ffffff        (main cards)
--card-soft: #eef4ff   (inner panels, table header, input background)
--text: #14234b  --muted: #6b7a99  --border: #dbe5f7
--accent: #4f8cff  --accent-2: #38bdf8 (gradient buttons: linear-gradient(90deg, var(--accent), var(--accent-2)))
--danger: #ef4444  --success: #16a34a
Triage badges keep: 1 #ef4444, 2 #f97316, 3 #eab308, 4 #22c55e, 5 #3b82f6 (white text, pill shape).
Bed tiles: free #16a34a, occupied #dc2626 (rounded 10px, white bed icon + code).

Layout:
- Page background = --bg-grad, fixed, full height.
- Left sidebar: navy (--navy), rounded 24px on the right side, logo "MediTrack" with a small white cross/heart SVG icon at the top, numbered menu (1–9, R) as rounded pill items; active item = white pill with navy text; hover = --navy-2. R (Reset) at the bottom in a muted red outline pill.
- Main area: content sits on white cards (radius 24px, shadow 0 10px 30px rgba(20,35,75,0.15)), 24px padding, 20px gap.
- Each page starts with a HERO card: navy background, white bold heading (e.g. "Find your patient", "Register a new patient", "Doctors ready to help"), one-line muted-white subtitle, a pill CTA button, and an original flat SVG illustration on the right (draw simple ones yourself in static/illustrations/: doctor with clipboard, patient on bed, nurse with chart, hospital building — flat shapes in navy/blue/light-blue/skin tones, no copied artwork, no external images).
- Headings: font-weight 800, navy, tight letter-spacing. Font: "Poppins" from Google Fonts with fallback system-ui, "Segoe UI", sans-serif (app must still work offline using the fallback).
- Buttons: pill (border-radius 999px), gradient accent primary, white with navy outline secondary, danger red for discharge.
- Forms (Register, Intake, Discharge): look like the "Registration" mobile screen — centred white card, max-width 560px for the form, rounded inputs (radius 12px) on --card-soft with no hard borders, focus ring in --accent, labels small muted; full-width gradient pill submit button; small muted link under it (e.g. "Already registered? Find patient").
- Stat cards on the Dashboard: white, rounded 20px, round light-blue icon circle on the left, big navy number, small muted label; critical-cases card uses a red icon circle.
- Tables: white card, header row on --card-soft, rows 52px tall, zebra-free, hover row --card-soft, rounded corners.
- Patient card (Intake/Profile): avatar circle with initials, name bold navy, chips for age/gender/blood group; allergies in a red rounded box with a warning icon.
- Bars (occupancy/triage/workload): 10px tall, rounded, light track #e3ebfb, gradient fill.
- SQL console: keep a dark navy code box (monospace) inside a white card so it reads like a terminal.

Animations (smooth, subtle):
- Cards fade-in-up with 60ms staggered delay; hero illustration floats gently (translateY 6px, 4s ease-in-out infinite).
- Bars animate width from 0 on load (600ms ease-out).
- Buttons lift on hover (translateY -2px, stronger shadow, 180ms).
- Flash messages slide in from the top-right as white rounded toasts with a coloured left stripe, auto-hide after 4s.
- Page content fades in on load. Respect prefers-reduced-motion (disable all of the above).

Responsive: looks good at 1366×768 (projector) and 1920×1080; below 900px the sidebar collapses to a top bar.

## Definition of done
- `python seed.py` then `python app.py` works on a fresh clone with only `pip install -r requirements.txt`.
- Every page loads without errors; register → intake → discharge works end-to-end; trigger errors are shown nicely (never a raw stack trace).
- tests/test_core.py (pytest optional, plain asserts runnable with `python -m pytest` or `python tests/test_core.py`) checks: triage rules, double admission blocked, occupied bed blocked, future DOB blocked, duplicate phone blocked, discharge frees bed, console rejects writes.
