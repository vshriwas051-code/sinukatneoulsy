"""Deterministic demo data for MediTrack.

Everything is inserted through plain SQL so the triggers fire: patient
registration is audited, admissions occupy beds, discharges free them.
Run `python seed.py` to reset meditrack.db and print a summary.
"""
import random
from datetime import date, datetime, timedelta

from db import DB_PATH, get_db
from logic import PREFERRED_WARD, suggest_bed, suggest_department, suggest_doctor, suggest_triage

FMT = "%Y-%m-%d %H:%M:%S"

DEPARTMENTS = [
    ("Emergency", 0),
    ("General Medicine", 1),
    ("Cardiology", 2),
    ("Orthopedics", 2),
    ("Pediatrics", 3),
    ("Neurology", 3),
]

DOCTORS = [  # (name, specialization, department)
    ("Dr. Arjun Mehta", "Emergency Medicine", "Emergency"),
    ("Dr. Kavya Reddy", "Emergency Medicine", "Emergency"),
    ("Dr. Suresh Iyer", "Internal Medicine", "General Medicine"),
    ("Dr. Neha Kulkarni", "Internal Medicine", "General Medicine"),
    ("Dr. Rajesh Nair", "Cardiologist", "Cardiology"),
    ("Dr. Ananya Sharma", "Cardiologist", "Cardiology"),
    ("Dr. Vikram Rao", "Orthopedic Surgeon", "Orthopedics"),
    ("Dr. Pooja Desai", "Orthopedic Surgeon", "Orthopedics"),
    ("Dr. Meera Krishnan", "Pediatrician", "Pediatrics"),
    ("Dr. Sanjay Gupta", "Pediatrician", "Pediatrics"),
    ("Dr. Farhan Qureshi", "Neurologist", "Neurology"),
    ("Dr. Lakshmi Menon", "Neurologist", "Neurology"),
]

BEDS = (
    [(f"ICU-{n:02d}", "ICU") for n in range(1, 7)]
    + [(f"EMR-{n:02d}", "Emergency") for n in range(1, 9)]
    + [(f"GEN-{n:02d}", "General") for n in range(1, 17)]
)

PATIENTS = [  # (name, gender, age, blood group, allergies)
    ("Rahul Sharma", "Male", 34, "B+", "None"),
    ("Priya Nair", "Female", 28, "O+", "Penicillin"),
    ("Mohammed Irfan", "Male", 52, "A+", "None"),
    ("Lakshmi Venkatesh", "Female", 67, "AB+", "Sulfa drugs"),
    ("Aarav Patel", "Male", 7, "O+", "Peanuts"),
    ("Sneha Reddy", "Female", 41, "A-", "None"),
    ("Karthik Subramanian", "Male", 58, "B+", "Aspirin"),
    ("Fatima Begum", "Female", 73, "O-", "None"),
    ("Rohan Joshi", "Male", 22, "A+", "None"),
    ("Divya Menon", "Female", 35, "B-", "Latex"),
    ("Venkatesh Gowda", "Male", 85, "O+", "None"),
    ("Ananya Rao", "Female", 11, "A+", "None"),
    ("Suresh Kumar", "Male", 46, "AB-", "Penicillin"),
    ("Meenakshi Iyer", "Female", 62, "B+", "None"),
    ("Arjun Hegde", "Male", 29, "O+", "None"),
    ("Kavitha Shetty", "Female", 50, "A+", "Sulfa drugs"),
    ("Imran Khan", "Male", 39, "B+", "None"),
    ("Deepa Pillai", "Female", 31, "O+", "None"),
    ("Ishaan Verma", "Male", 3, "B+", "None"),
    ("Shalini Murthy", "Female", 55, "A-", "Peanuts"),
    ("Ganesh Bhat", "Male", 70, "O+", "None"),
    ("Nandini Kulkarni", "Female", 26, "AB+", "None"),
    ("Abdul Rahman", "Male", 64, "A+", "Aspirin"),
    ("Pooja Agarwal", "Female", 19, "B+", "None"),
    ("Ravi Shankar", "Male", 48, "O-", "None"),
    ("Sarah D'Souza", "Female", 37, "A+", "Latex"),
    ("Manoj Tiwari", "Male", 60, "B-", "None"),
    ("Alex Fernandes", "Other", 30, "Unknown", "None"),
]

AREAS = [
    "Jayanagar 4th Block, Bengaluru 560011",
    "Koramangala 5th Block, Bengaluru 560095",
    "Indiranagar, Bengaluru 560038",
    "Malleshwaram, Bengaluru 560003",
    "Whitefield, Bengaluru 560066",
    "HSR Layout Sector 2, Bengaluru 560102",
    "Basavanagudi, Bengaluru 560004",
    "Rajajinagar, Bengaluru 560010",
    "BTM Layout 2nd Stage, Bengaluru 560076",
    "Yelahanka New Town, Bengaluru 560064",
    "Banashankari 3rd Stage, Bengaluru 560085",
    "Electronic City Phase 1, Bengaluru 560100",
    "Hebbal, Bengaluru 560024",
    "Marathahalli, Bengaluru 560037",
]

CONTACT_NAMES = [
    "Anil Sharma", "Sunita Nair", "Ramesh Iyer", "Geeta Rao", "Prakash Reddy",
    "Usha Menon", "Naveen Kumar", "Rekha Pillai", "Sunil Joshi", "Asha Gowda",
]

# Past-visit templates: (complaint, (sys, dia, pulse, temp, spo2), diagnosis, notes)
ADULT_CASES = [
    ("Fever and body ache for 3 days", (118, 76, 104, 38.6, 96),
     "Viral fever", "Symptomatic treatment and oral fluids. Review if fever persists."),
    ("Chest pain on exertion", (152, 94, 96, 37.0, 97),
     "Stable angina", "Started on antianginal therapy; TMT advised in 2 weeks."),
    ("Fall from bike, pain in right ankle", (126, 80, 98, 36.8, 99),
     "Right ankle sprain (grade II)", "Crepe bandage and rest; Ortho OPD follow-up after 10 days."),
    ("Severe headache with vomiting", (148, 92, 88, 37.1, 98),
     "Migraine with aura", "IV analgesics given; trigger diary advised."),
    ("Breathlessness and cough", (138, 86, 112, 38.7, 91),
     "Community-acquired pneumonia", "IV antibiotics for 5 days, then oral; chest X-ray clear at discharge."),
    ("Burning urination and fever", (122, 78, 102, 38.9, 97),
     "Urinary tract infection", "Culture-guided antibiotics; increase fluid intake."),
    ("Low back pain after lifting", (132, 84, 86, 36.9, 98),
     "Lumbar muscle strain", "Physiotherapy started; avoid heavy lifting for 4 weeks."),
    ("Dizziness and numbness in left hand", (168, 98, 84, 37.0, 96),
     "Transient ischaemic attack", "MRI brain normal; antiplatelet and BP control; neuro review in 1 month."),
    ("Uncontrolled blood sugar, fatigue", (144, 90, 94, 37.2, 97),
     "Type 2 diabetes - uncontrolled", "Insulin regimen adjusted; diet counselling done."),
    ("Palpitations and anxiety", (142, 88, 124, 37.0, 98),
     "Paroxysmal SVT", "Reverted with vagal manoeuvres; beta-blocker started."),
    ("Vomiting and loose stools", (104, 68, 108, 38.0, 97),
     "Acute gastroenteritis", "IV fluids and ORS; stool culture negative."),
    ("Knee joint pain and swelling", (130, 82, 88, 37.4, 98),
     "Osteoarthritis knee flare", "Intra-articular injection given; physiotherapy advised."),
    ("High BP reading at home with headache", (184, 112, 90, 36.9, 98),
     "Hypertensive urgency", "BP controlled with oral agents; home BP monitoring advised."),
]
CHILD_CASES = [
    ("Fever and ear pain", (98, 62, 124, 38.8, 98),
     "Acute otitis media", "Oral antibiotics; ENT review in 1 week."),
    ("Cough and runny nose", (96, 60, 118, 38.2, 96),
     "Upper respiratory tract infection", "Steam inhalation and syrups; review if breathing worsens."),
]

# Past visits: (patient index, admitted N days ago, stay in days). All discharged.
# 6 repeat visitors with 3 visits each (patients 6 and 10 have 2 past visits +
# their current admission); every other patient has exactly one visit.
# 26 past + 14 current = 40 intakes.
PAST_VISITS = [
    # repeat visitors
    (3, 85, 5), (3, 52, 3), (3, 9, 4),
    (6, 70, 4), (6, 30, 2),
    (10, 78, 6), (10, 40, 7),
    (12, 88, 3), (12, 60, 2), (12, 21, 4),
    (20, 66, 5), (20, 30, 2), (20, 12, 6),
    (26, 75, 4), (26, 45, 2), (26, 8, 3),
    # single visits (patients not currently admitted)
    (1, 6, 2), (5, 74, 3), (9, 5, 1), (14, 82, 1), (16, 7, 4),
    (17, 63, 2), (18, 28, 3), (23, 38, 1), (25, 17, 5), (27, 4, 2),
]

# Current admissions: (patient index, hours ago, complaint, (sys, dia, pulse, temp, spo2))
CURRENT_ADMISSIONS = [
    (10, 3, "Severe breathlessness and confusion", (78, 50, 132, 38.9, 82)),
    (6, 6, "Crushing chest pain radiating to left arm", (186, 110, 124, 37.2, 91)),
    (22, 10, "Sudden weakness on right side, slurred speech", (192, 104, 96, 37.0, 95)),
    (7, 20, "High fever with chills and cough", (104, 66, 118, 39.1, 92)),
    (13, 30, "Palpitations and dizziness", (164, 96, 114, 37.1, 96)),
    (2, 48, "Chest discomfort on exertion", (150, 92, 92, 36.9, 97)),
    (8, 5, "Suspected fracture of left wrist after fall", (128, 82, 104, 36.8, 99)),
    (15, 60, "Lower back pain, unable to walk", (136, 86, 88, 36.7, 98)),
    (4, 14, "High fever and vomiting", (100, 64, 128, 39.4, 96)),
    (11, 2, "Asthma attack with wheezing", (110, 70, 136, 37.4, 88)),
    (19, 40, "Severe headache and blurred vision", (172, 100, 90, 37.0, 97)),
    (24, 22, "Seizure episode at home", (142, 90, 102, 37.9, 95)),
    (21, 66, "Mild abdominal pain and nausea", (118, 76, 84, 37.3, 99)),
    (0, 1, "Road accident, heavy bleeding from thigh", (76, 48, 156, 36.4, 90)),
]


def _ts(dt):
    return dt.strftime(FMT)


def _unique_phone(rng, used, prefix):
    while True:
        phone = prefix + "".join(str(rng.randint(0, 9)) for _ in range(10 - len(prefix)))
        if phone not in used:
            used.add(phone)
            return phone


def _dob_for_age(rng, age, today):
    month, day = rng.randint(1, 12), rng.randint(1, 28)
    year = today.year - age
    if (month, day) > (today.month, today.day):
        year -= 1  # birthday not reached yet this year -> keep the exact age
    return date(year, month, day)


def _weight(rng, age):
    if age < 14:
        return round(10 + age * 2.8 + rng.uniform(-2, 2), 1)
    return round(rng.uniform(48, 92), 1)


def seed(db_path=None):
    rng = random.Random(42)
    random.seed(42)
    now = datetime.now().replace(microsecond=0)
    today = now.date()
    conn = get_db(db_path or DB_PATH)
    try:
        # --- departments, doctors, beds -------------------------------------
        conn.executemany("INSERT INTO departments (name, floor) VALUES (?, ?)", DEPARTMENTS)
        dept_id = {r["name"]: r["dept_id"] for r in conn.execute("SELECT dept_id, name FROM departments")}

        used_phones = set()
        for name, spec, dept in DOCTORS:
            conn.execute(
                "INSERT INTO doctors (full_name, specialization, dept_id, phone, max_patients) "
                "VALUES (?, ?, ?, ?, ?)",
                (name, spec, dept_id[dept], _unique_phone(rng, used_phones, "98450"), 6),
            )
        conn.executemany("INSERT INTO beds (bed_code, ward) VALUES (?, ?)", BEDS)
        beds_by_ward = {}
        for r in conn.execute("SELECT bed_id, bed_code, ward FROM beds ORDER BY bed_code"):
            beds_by_ward.setdefault(r["ward"], []).append(r)
        doctors_by_dept = {}
        for r in conn.execute("SELECT doctor_id, dept_id FROM doctors ORDER BY doctor_id"):
            doctors_by_dept.setdefault(r["dept_id"], []).append(r["doctor_id"])

        # --- timelines: past visits and current admissions -----------------
        past = []
        for idx, days_ago, stay in PAST_VISITS:
            admitted = now - timedelta(days=days_ago, hours=rng.randint(0, 10), minutes=rng.randint(0, 59))
            discharged = admitted + timedelta(days=stay) - timedelta(hours=rng.randint(0, 6), minutes=rng.randint(0, 59))
            past.append((admitted, discharged, idx))
        current = []
        for idx, hours_ago, complaint, vitals in CURRENT_ADMISSIONS:
            admitted = now - timedelta(hours=hours_ago, minutes=rng.randint(0, 50))
            current.append((admitted, idx, complaint, vitals))

        first_event = {}
        for admitted, _, idx in past:
            first_event[idx] = min(first_event.get(idx, admitted), admitted)
        for admitted, idx, _, _ in current:
            first_event[idx] = min(first_event.get(idx, admitted), admitted)

        # --- patients (inserted in registration order) ---------------------
        oldest = now - timedelta(days=120)
        profiles = []
        for idx, (name, gender, age, blood, allergies) in enumerate(PATIENTS):
            created = max(oldest, first_event[idx] - timedelta(hours=rng.randint(1, 24 * 25)))
            has_contact = idx not in (8, 14, 23)
            profiles.append({
                "idx": idx, "name": name, "gender": gender, "age": age, "blood": blood,
                "allergies": allergies, "created": created,
                "dob": _dob_for_age(rng, age, today),
                "phone": _unique_phone(rng, used_phones, rng.choice(["9", "8", "7"])),
                "address": f"{rng.randint(1, 250)}, {rng.choice(AREAS)}",
                "em_name": rng.choice(CONTACT_NAMES) if has_contact else None,
                "em_phone": _unique_phone(rng, used_phones, "9") if has_contact else None,
                "weight": _weight(rng, age),
            })
        patient_id = {}
        for p in sorted(profiles, key=lambda p: p["created"]):
            cur = conn.execute(
                "INSERT INTO patients (full_name, dob, gender, blood_group, phone, address, "
                "emergency_name, emergency_phone, allergies, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (p["name"], p["dob"].isoformat(), p["gender"], p["blood"], p["phone"],
                 p["address"], p["em_name"], p["em_phone"], p["allergies"], _ts(p["created"])),
            )
            patient_id[p["idx"]] = cur.lastrowid

        def insert_intake(pid, doctor, dept, bed, complaint, vitals, weight, admitted):
            sys_bp, dia_bp, pulse, temp, spo2 = vitals
            level, reasons = suggest_triage(
                {"bp_systolic": sys_bp, "pulse": pulse, "temperature": temp, "spo2": spo2})
            cur = conn.execute(
                "INSERT INTO intakes (patient_id, doctor_id, dept_id, bed_id, complaint, "
                "bp_systolic, bp_diastolic, pulse, temperature, spo2, weight, "
                "triage_level, triage_reason, admitted_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (pid, doctor, dept, bed, complaint, sys_bp, dia_bp, pulse, temp, spo2,
                 weight, level, "; ".join(reasons), _ts(admitted)),
            )
            return cur.lastrowid

        # --- past visits: admit, then discharge (triggers occupy + free bed)
        for admitted, discharged, idx in sorted(past):
            p = profiles[idx]
            pool = CHILD_CASES if p["age"] < 14 else ADULT_CASES
            complaint, vitals, diagnosis, notes = rng.choice(pool)
            sys_bp, _, pulse, temp, spo2 = vitals
            level, _ = suggest_triage(
                {"bp_systolic": sys_bp, "pulse": pulse, "temperature": temp, "spo2": spo2})
            dept_name, _ = suggest_department(p["age"], level, complaint)
            dept = dept_id[dept_name]
            doctor = rng.choice(doctors_by_dept[dept])
            bed = rng.choice(beds_by_ward[PREFERRED_WARD[level]])["bed_id"]
            intake_id = insert_intake(patient_id[idx], doctor, dept, bed, complaint, vitals,
                                      p["weight"], admitted)
            conn.execute(
                "UPDATE intakes SET status = 'discharged', discharged_at = ?, diagnosis = ?, "
                "discharge_notes = ? WHERE intake_id = ? AND status = 'admitted'",
                (_ts(discharged), diagnosis, notes, intake_id),
            )

        # --- current admissions: logic.py picks department, doctor and bed --
        for admitted, idx, complaint, vitals in sorted(current):
            p = profiles[idx]
            sys_bp, _, pulse, temp, spo2 = vitals
            level, _ = suggest_triage(
                {"bp_systolic": sys_bp, "pulse": pulse, "temperature": temp, "spo2": spo2})
            dept_name, _ = suggest_department(p["age"], level, complaint)
            dept = dept_id[dept_name]
            doctor_row, _ = suggest_doctor(conn, dept)
            bed_row, _, _ = suggest_bed(conn, level)
            insert_intake(patient_id[idx], doctor_row["doctor_id"], dept, bed_row["bed_id"],
                          complaint, vitals, p["weight"], admitted)

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def print_summary(db_path=None):
    conn = get_db(db_path or DB_PATH)
    try:
        print("Row counts")
        for table in ("departments", "doctors", "beds", "patients", "intakes", "activity_log"):
            n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]  # fixed names, no user input
            print(f"  {table:<13} {n:>4}")
        admitted = conn.execute("SELECT COUNT(*) FROM intakes WHERE status = 'admitted'").fetchone()[0]
        discharged = conn.execute("SELECT COUNT(*) FROM intakes WHERE status = 'discharged'").fetchone()[0]
        print(f"  (intakes: {admitted} admitted, {discharged} discharged)")
        print("Admitted patients per triage level")
        for r in conn.execute(
            "SELECT triage_level, COUNT(*) AS n FROM intakes WHERE status = 'admitted' "
            "GROUP BY triage_level ORDER BY triage_level"
        ):
            print(f"  Level {r['triage_level']}: {r['n']}")
    finally:
        conn.close()


if __name__ == "__main__":
    from db import reset_db

    reset_db()
    print(f"Database reset: {DB_PATH}")
    print_summary()
