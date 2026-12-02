# MediTrack — Hospital Patient Intake Management

A DBMS college project: a small but complete web app for registering patients,
triaging them at intake, assigning a department, doctor and bed, tracking current
admissions and discharging them. **The database does the heavy lifting** —
constraints reject bad data, triggers keep beds and the audit log in sync, and
views power the screens.

- **Stack:** Python 3.10+, Flask (the only dependency), built-in `sqlite3`, Jinja2, plain CSS + a little vanilla JS. No ORM, no npm.
- **Database:** a single file, `meditrack.db`, committed to the repo so it can be opened directly.
- **Run:** `python app.py` → <http://127.0.0.1:5000>

---

## Features

| # | Page | What it does |
|---|------|--------------|
| 1 | **Dashboard** | 6 live stat cards, bed occupancy per ward (from `v_ward_occupancy`), triage breakdown, last 12 audit-log events |
| 2 | **Register patient** | Validated form → review screen → save. Inline errors, duplicate-phone check, success screen with "Start intake now" |
| 3 | **Patient intake** | Find patient → vitals → **automatic triage (1–5), department, least-busy doctor and bed**, all overridable by staff |
| 4 | **Current admissions** | `v_current_admissions` sorted by triage then waiting time, with time in hospital and a Discharge button |
| 5 | **Find patient** | Search by name / phone / ID (`v_patient_summary`), full profile with latest vitals and visit history |
| 6 | **Discharge patient** | Diagnosis + notes; one `UPDATE`, and **the trigger frees the bed** |
| 7 | **Doctors & wards** | Doctor workload bars and a colour bed map (hover = patient) |
| 8 | **Reports** | 9 SQL reports, each with a "Show SQL" block |
| 9 | **SQL console** | Read-only SQL console with `.tables`, `.views`, `.triggers`, `.schema <name>` |
| R | **Reset demo data** | Rebuilds the database from `schema.sql` + `seed.py` |

All SQL that contains user input uses `?` placeholders. Errors raised by triggers and
constraints are caught and shown as friendly messages — never a stack trace.

---

## ER diagram

```mermaid
erDiagram
    departments ||--o{ doctors  : "employs"
    departments |o--o{ intakes  : "admits to"
    doctors     |o--o{ intakes  : "treats"
    beds        |o--o{ intakes  : "assigned to"
    patients    ||--o{ intakes  : "has visits"
    patients    |o..o{ activity_log : "REGISTER (logical link via entity_id)"
    intakes     |o..o{ activity_log : "ADMIT / DISCHARGE (logical link)"

    departments {
        INTEGER dept_id PK
        TEXT    name UK
        INTEGER floor "CHECK >= 0"
    }
    doctors {
        INTEGER doctor_id PK
        TEXT    full_name
        TEXT    specialization
        INTEGER dept_id FK
        TEXT    phone UK "10 chars"
        INTEGER max_patients "CHECK > 0, default 6"
        INTEGER is_active "0 or 1"
    }
    beds {
        INTEGER bed_id PK
        TEXT    bed_code UK
        TEXT    ward "ICU | Emergency | General"
        TEXT    status "free | occupied"
    }
    patients {
        INTEGER patient_id PK
        TEXT    full_name "trimmed length >= 2"
        TEXT    dob
        TEXT    gender "Male | Female | Other"
        TEXT    blood_group "8 groups or Unknown"
        TEXT    phone UK "exactly 10 digits"
        TEXT    address
        TEXT    emergency_name
        TEXT    emergency_phone "NULL or 10 chars"
        TEXT    allergies "default None"
        TEXT    created_at
    }
    intakes {
        INTEGER intake_id PK
        INTEGER patient_id FK
        INTEGER doctor_id FK "nullable"
        INTEGER dept_id FK "nullable"
        INTEGER bed_id FK "nullable"
        TEXT    complaint
        INTEGER bp_systolic "40-300"
        INTEGER bp_diastolic "20-200"
        INTEGER pulse "20-250"
        REAL    temperature "30-45"
        INTEGER spo2 "50-100"
        REAL    weight "0-400"
        INTEGER triage_level "1-5"
        TEXT    triage_reason
        TEXT    status "admitted | discharged"
        TEXT    admitted_at
        TEXT    discharged_at
        TEXT    diagnosis
        TEXT    discharge_notes
    }
    activity_log {
        INTEGER log_id PK
        TEXT    action "REGISTER | ADMIT | DISCHARGE"
        TEXT    entity
        INTEGER entity_id
        TEXT    details
        TEXT    logged_at
    }
```

`activity_log` deliberately has no foreign key: it is an audit trail and refers to
either a patient or an intake through `entity` + `entity_id`.

---

## Database objects (all in `schema.sql`)

### 6 tables
`departments`, `doctors`, `beds`, `patients`, `intakes`, `activity_log`

### Constraints
| Table | Constraints |
|-------|-------------|
| departments | `name` NOT NULL UNIQUE · `floor >= 0` |
| doctors | FK `dept_id → departments` · `phone` UNIQUE, length 10 · `max_patients > 0` · `is_active IN (0,1)` |
| beds | `bed_code` UNIQUE · `ward IN ('ICU','Emergency','General')` · `status IN ('free','occupied')` |
| patients | name trimmed length ≥ 2 · `gender` and `blood_group` from fixed lists · `phone` UNIQUE, exactly 10 digits (`NOT GLOB '*[^0-9]*'`) · emergency phone NULL or 10 chars · allergies default `'None'` |
| intakes | FKs to patients, doctors, departments, beds · vitals range CHECKs (BP, pulse, temperature, SpO2, weight) · `triage_level BETWEEN 1 AND 5` · `status IN ('admitted','discharged')` · table CHECK: `status='admitted' OR discharged_at IS NOT NULL` |
| activity_log | `action IN ('REGISTER','ADMIT','DISCHARGE')` |

Foreign keys are enforced on every connection with `PRAGMA foreign_keys = ON`.
Timestamps are local-time TEXT `'YYYY-MM-DD HH:MM:SS'` defaulting to `datetime('now','localtime')`.

### 6 triggers
| Trigger | When | What it does |
|---------|------|--------------|
| `trg_block_double_admission` | BEFORE INSERT ON intakes | `RAISE(ABORT, 'Patient is already admitted')` if the patient has an open admission |
| `trg_block_occupied_bed` | BEFORE INSERT ON intakes | `RAISE(ABORT, 'Bed is already occupied')` if the chosen bed is occupied ¹ |
| `trg_block_future_dob` | BEFORE INSERT ON patients | `RAISE(ABORT, 'Date of birth cannot be in the future')` |
| `trg_occupy_bed_on_admit` | AFTER INSERT ON intakes | marks the bed `occupied` and writes an `ADMIT` log row |
| `trg_free_bed_on_discharge` | AFTER UPDATE OF status ON intakes | when admitted → discharged: frees the bed and writes a `DISCHARGE` log row |
| `trg_audit_patient_register` | AFTER INSERT ON patients | writes a `REGISTER` log row |

Every audit-log row comes from a trigger; the application never writes to
`activity_log` or `beds.status` itself.

¹ `trg_block_occupied_bed` is skipped when the patient is already admitted. SQLite
does not guarantee the order in which two BEFORE triggers fire, so without this a
double admission into the patient's own bed could report "bed occupied" instead of
"already admitted".

### 3 views
| View | Used by | Columns |
|------|---------|---------|
| `v_current_admissions` | Admissions, Discharge, Dashboard | intake_id, patient_id, patient_name, age, allergies, complaint, triage_level, doctor_name, department, bed_code, ward, admitted_at, hours_in_hospital |
| `v_ward_occupancy` | Dashboard | ward, total_beds, occupied, free, occupancy_pct |
| `v_patient_summary` | Find patient, reports | patient_id, full_name, age, gender, blood_group, phone, total_visits, last_visit, current_status |

Age is computed in SQL:
`(strftime('%Y','now','localtime') - strftime('%Y',dob)) - (strftime('%m-%d','now','localtime') < strftime('%m-%d',dob))`.

### 5 indexes
`idx_patients_name(full_name)`, `idx_intakes_patient_status(patient_id, status)`,
`idx_intakes_doctor_status(doctor_id, status)`, `idx_beds_ward_status(ward, status)`,
`idx_log_time(logged_at)` — plus the automatic indexes behind every UNIQUE column
(e.g. `patients.phone`).

---

## Clinical logic (`logic.py`)

- **Triage** — checked from most severe down; the first level with any matching rule wins:
  - L1 Resuscitation: SpO2 < 85, systolic < 80, pulse > 150 or < 40, temp ≥ 41
  - L2 Emergent: SpO2 < 90, systolic ≥ 180 or < 90, pulse > 130, temp ≥ 40
  - L3 Urgent: SpO2 < 94, systolic ≥ 160, pulse > 110, temp ≥ 38.5
  - L4 Less urgent: temp ≥ 37.8, pulse > 100, systolic ≥ 140
  - L5 Non-urgent: everything normal
- **Department** — age < 14 → Pediatrics; triage 1–2 → Emergency; otherwise complaint keywords
  (chest/heart/palpitation → Cardiology, fracture/bone/joint/back/sprain → Orthopedics,
  headache/seizure/stroke/dizzy/numb → Neurology) else General Medicine.
- **Doctor** — active doctor in that department with the fewest admitted patients.
- **Bed** — L1 → ICU, L2 → Emergency, L3–5 → General, with fallback to the other wards when full.

---

## Setup

You need **Python 3.10 or newer** ([python.org](https://www.python.org/downloads/)).
On Windows tick **"Add python.exe to PATH"** in the installer.

### Windows — one click
Double-click **`run.bat`** (or run it from Command Prompt). It creates `.venv`,
installs Flask, and starts the app.

### Mac / Linux — one command
```bash
chmod +x run.sh   # first time only
./run.sh
```

### Manual setup (any OS)
```bash
# Windows
python -m venv .venv
.venv\Scripts\activate
# Mac / Linux
python3 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
python seed.py      # optional: rebuild meditrack.db with fresh demo data
python app.py       # open http://127.0.0.1:5000
```

### Demo data
`python seed.py` (or menu **R → Reset demo data**) deletes `meditrack.db`, runs
`schema.sql` and loads deterministic demo data (`random.seed(42)`):
6 departments, 12 doctors, 30 beds, 28 patients, 26 past (discharged) visits and
14 current admissions spread over triage levels 1–5. Everything is inserted through
normal SQL so the triggers fire and fill the audit log (94 rows).

Timestamps are relative to the moment you seed, so **run `python seed.py` (or press R)
shortly before a demo** to make "last 24 h" and "time in hospital" look realistic.

> Note: with 28 patients, ~30 past visits and 14 admissions, at least 8 patients
> would have to be repeat visitors; to honour "5–6 repeat visitors" the seed uses
> 6 repeat patients (3 visits each) and 26 past visits.

### Tests
```bash
python tests/test_core.py      # plain runner, no extra packages
python -m pytest               # also works if you install pytest (optional)
```
12 tests cover the triage and department rules, bed fallback, double admission
blocked, occupied bed blocked, future DOB blocked, duplicate phone blocked (database
and form), CHECK/foreign-key constraints, admit occupies bed, discharge frees bed,
console rejects writes, and every page loading. Each test uses its own temporary
database, so `meditrack.db` is never modified.

---

## How the mentor can access the database (3 ways)

### 1. In-app SQL console (page 9)
Open <http://127.0.0.1:5000/console>. It uses `get_readonly_db()` —
`sqlite3.connect('file:…meditrack.db?mode=ro', uri=True)` plus `PRAGMA query_only = ON` —
so `INSERT/UPDATE/DELETE/DROP` fail with a friendly "read-only" message.
One statement at a time, up to 500 rows, with row count and time taken.
Shortcuts: `.tables` (with row counts), `.views`, `.triggers`, `.indexes`, `.schema <name>`.
Example queries are one click away, and every report has an "Open in SQL console" link.

### 2. Terminal shell — `python db_shell.py`
```text
$ python db_shell.py
MediTrack read-only SQL shell - …/meditrack.db
meditrack> .triggers
meditrack> SELECT * FROM v_ward_occupancy;
meditrack> .schema trg_free_bed_on_discharge
meditrack> .quit
```
Same read-only engine and shortcuts as the web console, results printed as aligned
tables. Multi-line SQL ends with `;`. One-shot mode:
`python db_shell.py "SELECT * FROM v_current_admissions"`.

### 3. DB Browser for SQLite
Install the free [DB Browser for SQLite](https://sqlitebrowser.org/), then
**File → Open Database Read Only…** and pick `meditrack.db`. The *Database Structure*
tab lists the 6 tables, 3 views, 6 triggers and indexes; *Browse Data* shows rows;
*Execute SQL* runs queries.
Close DB Browser before pressing **Reset** — on Windows an open file cannot be deleted
(the app shows a friendly message if this happens).

---

## Sample SQL to show

```sql
-- Who is in hospital right now, most urgent first (view)
SELECT patient_name, age, triage_level, department, bed_code, hours_in_hospital
FROM v_current_admissions ORDER BY triage_level, admitted_at;

-- Ward occupancy (view with conditional aggregation)
SELECT * FROM v_ward_occupancy;

-- The audit trail written entirely by triggers
SELECT action, details, logged_at FROM activity_log ORDER BY logged_at DESC LIMIT 10;

-- Department load: LEFT JOIN keeps departments with zero intakes
SELECT dp.name, COUNT(CASE WHEN i.status = 'admitted' THEN 1 END) AS admitted_now,
       COUNT(i.intake_id) AS total_intakes
FROM departments dp LEFT JOIN intakes i ON i.dept_id = dp.dept_id
GROUP BY dp.dept_id ORDER BY admitted_now DESC;

-- Repeat patients (GROUP BY ... HAVING)
SELECT p.full_name, COUNT(*) AS visits
FROM intakes i JOIN patients p ON p.patient_id = i.patient_id
GROUP BY p.patient_id HAVING COUNT(*) > 1;

-- Doctors busier than average (subquery)
SELECT d.full_name, COUNT(i.intake_id) AS total
FROM doctors d LEFT JOIN intakes i ON i.doctor_id = d.doctor_id
GROUP BY d.doctor_id
HAVING COUNT(i.intake_id) > (SELECT AVG(n) FROM (SELECT COUNT(i2.intake_id) AS n
                             FROM doctors d2 LEFT JOIN intakes i2 ON i2.doctor_id = d2.doctor_id
                             GROUP BY d2.doctor_id));

-- Average length of stay per department, in days
SELECT dp.name, ROUND(AVG(julianday(discharged_at) - julianday(admitted_at)), 1) AS avg_days
FROM intakes i JOIN departments dp ON dp.dept_id = i.dept_id
WHERE i.status = 'discharged' GROUP BY dp.dept_id;

-- Prove the console is read-only
DELETE FROM patients WHERE patient_id = 1;
```

---

## Demo script (about 5 minutes)

1. **Reset** — click **R → Reset demo data** so timestamps are fresh. Point out the
   dashboard: 28 patients, 14 admitted, 5 critical, bed occupancy bars, recent activity.
2. **Register** (page 2) — enter *Aditi Kulkarni*, DOB 1990-05-14, Female, O+,
   phone `9123456780`, allergy *Penicillin*.
   - First show validation: type a future DOB, or an existing patient's phone (copy one from page 5) → inline errors.
   - Fix → **Review** → **Confirm & save** → new patient ID. The dashboard now shows a `REGISTER` event, written by `trg_audit_patient_register`.
3. **Intake** (page 3) — click **Start intake now**. Complaint *"Breathless, chest tightness"*,
   BP 150/95, pulse 134, temp 37.6, SpO2 88, weight 62 → **Analyse**.
   - The system suggests **triage 2 Emergent** (SpO2 < 90, pulse > 130), **Emergency** department, the least-busy Emergency doctor and an **EMR** bed. Show that every choice is a dropdown staff can override.
   - **Confirm admission** → the success page notes the bed was marked occupied by `trg_occupy_bed_on_admit`.
   - Go back to page 3 and search the same patient → red **"Already admitted"** banner (`trg_block_double_admission`).
4. **Admissions** (page 4) — the new patient appears among the triage-2 rows, sorted
   by urgency, with the allergy pill. Open **Doctors & wards** (page 7) to see the
   bed tile turn red and the doctor's workload bar grow.
5. **Discharge** (page 6) — pick the patient, diagnosis *"Acute asthma exacerbation"*
   → confirmation shows the length of stay and **"Bed EMR-0x freed automatically by
   trigger trg_free_bed_on_discharge"**. The bed tile is green again.
6. **Reports** (page 8) — walk through a few reports and open **Show SQL**
   (LEFT JOIN, GROUP BY/HAVING, subquery, CASE).
7. **SQL console** (page 9) — click the examples: `.tables`, `.triggers`,
   `.schema intakes`, then **"Try a DELETE"** → blocked as read-only.
   Optionally repeat in the terminal with `python db_shell.py`, or open the file in
   DB Browser for SQLite.

---

## Project layout

```
app.py            Flask routes
db.py             get_db(), get_readonly_db(), init_db(), reset_db()
schema.sql        tables, constraints, indexes, triggers, views
seed.py           demo data; `python seed.py` resets the DB
logic.py          triage / department / doctor / bed suggestion
reports.py        the 9 reports {id, title, description, sql}
db_shell.py       read-only SQL engine + terminal shell
templates/        base.html + one template per page
static/           style.css, app.js
tests/            test_core.py
run.bat / run.sh  one-click launchers
meditrack.db      the SQLite database (committed)
```
