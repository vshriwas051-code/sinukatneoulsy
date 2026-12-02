"""Clinical suggestion logic for MediTrack.

suggest_triage and suggest_department are pure functions.
suggest_doctor and suggest_bed only read from the database connection.
"""

TRIAGE_NAMES = {
    1: "Resuscitation",
    2: "Emergent",
    3: "Urgent",
    4: "Less urgent",
    5: "Non-urgent",
}
TRIAGE_COLORS = {1: "red", 2: "orange", 3: "yellow", 4: "green", 5: "blue"}

# Preferred ward per triage level, and the fallback order for each ward.
PREFERRED_WARD = {1: "ICU", 2: "Emergency", 3: "General", 4: "General", 5: "General"}
WARD_FALLBACK = {
    "ICU": ["ICU", "Emergency", "General"],
    "Emergency": ["Emergency", "ICU", "General"],
    "General": ["General", "Emergency", "ICU"],
}


def _lt(value, limit):
    return value is not None and value < limit


def _gt(value, limit):
    return value is not None and value > limit


def _ge(value, limit):
    return value is not None and value >= limit


def suggest_triage(vitals):
    """Return (level, [reasons]) for a dict of vitals.

    Keys: spo2, bp_systolic, pulse, temperature (missing/None values are
    ignored). Levels are checked from most severe down; the first level with
    any matching rule wins and every rule that fired at that level is listed.
    """
    spo2 = vitals.get("spo2")
    sys_bp = vitals.get("bp_systolic")
    pulse = vitals.get("pulse")
    temp = vitals.get("temperature")

    rules = {
        1: [
            (_lt(spo2, 85), f"SpO2 {spo2}% < 85"),
            (_lt(sys_bp, 80), f"Systolic BP {sys_bp} < 80"),
            (_gt(pulse, 150), f"Pulse {pulse} > 150"),
            (_lt(pulse, 40), f"Pulse {pulse} < 40"),
            (_ge(temp, 41), f"Temperature {temp}°C >= 41"),
        ],
        2: [
            (_lt(spo2, 90), f"SpO2 {spo2}% < 90"),
            (_ge(sys_bp, 180), f"Systolic BP {sys_bp} >= 180"),
            (_lt(sys_bp, 90), f"Systolic BP {sys_bp} < 90"),
            (_gt(pulse, 130), f"Pulse {pulse} > 130"),
            (_ge(temp, 40), f"Temperature {temp}°C >= 40"),
        ],
        3: [
            (_lt(spo2, 94), f"SpO2 {spo2}% < 94"),
            (_ge(sys_bp, 160), f"Systolic BP {sys_bp} >= 160"),
            (_gt(pulse, 110), f"Pulse {pulse} > 110"),
            (_ge(temp, 38.5), f"Temperature {temp}°C >= 38.5"),
        ],
        4: [
            (_ge(temp, 37.8), f"Temperature {temp}°C >= 37.8"),
            (_gt(pulse, 100), f"Pulse {pulse} > 100"),
            (_ge(sys_bp, 140), f"Systolic BP {sys_bp} >= 140"),
        ],
    }
    for level in (1, 2, 3, 4):
        reasons = [text for fired, text in rules[level] if fired]
        if reasons:
            return level, reasons
    return 5, ["All vitals within normal range"]


DEPARTMENT_KEYWORDS = [
    ("Cardiology", ("chest", "heart", "palpitation")),
    ("Orthopedics", ("fracture", "bone", "joint", "back", "sprain")),
    ("Neurology", ("headache", "seizure", "stroke", "dizzy", "numb")),
]


def suggest_department(age, triage, complaint):
    """Return (department_name, reason)."""
    if age is not None and age < 14:
        return "Pediatrics", f"Patient is a child (age {age} < 14)"
    if triage <= 2:
        return "Emergency", f"Critical triage level {triage} ({TRIAGE_NAMES[triage]})"
    text = (complaint or "").lower()
    for dept, words in DEPARTMENT_KEYWORDS:
        hits = [w for w in words if w in text]
        if hits:
            return dept, "Complaint mentions " + ", ".join(f"'{w}'" for w in hits)
    return "General Medicine", "No specialty keywords in complaint"


def suggest_doctor(conn, dept_id):
    """Active doctor in the department with the fewest admitted patients.

    Ties go to the lowest doctor_id. Returns (doctor_row, current_load) or None.
    """
    row = conn.execute(
        """
        SELECT d.*, COUNT(i.intake_id) AS current_load
        FROM doctors d
        LEFT JOIN intakes i ON i.doctor_id = d.doctor_id AND i.status = 'admitted'
        WHERE d.dept_id = ? AND d.is_active = 1
        GROUP BY d.doctor_id
        ORDER BY current_load ASC, d.doctor_id ASC
        LIMIT 1
        """,
        (dept_id,),
    ).fetchone()
    if row is None:
        return None
    return row, row["current_load"]


def suggest_bed(conn, triage):
    """First free bed in the preferred ward, falling back to other wards.

    Returns (bed_row, ward, note) or None if every bed is occupied.
    """
    preferred = PREFERRED_WARD[triage]
    for ward in WARD_FALLBACK[preferred]:
        bed = conn.execute(
            "SELECT * FROM beds WHERE ward = ? AND status = 'free' "
            "ORDER BY bed_code ASC LIMIT 1",
            (ward,),
        ).fetchone()
        if bed is not None:
            if ward == preferred:
                note = f"Preferred ward for triage {triage}: {preferred}"
            else:
                note = f"{preferred} ward is full; fell back to {ward}"
            return bed, ward, note
    return None
