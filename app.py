"""MediTrack - Hospital Patient Intake Management (Flask routes)."""
import os
import re
import sqlite3
import sys
import traceback
from datetime import date, datetime

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for
from markupsafe import escape
from werkzeug.exceptions import HTTPException

from db import DB_PATH, get_db, get_readonly_db, reset_db
from db_shell import MAX_ROWS, open_readonly, run_query
from logic import (TRIAGE_NAMES, suggest_bed, suggest_department, suggest_doctor,
                   suggest_triage)
from reports import REPORTS, run_report

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("MEDITRACK_SECRET", "meditrack-dev-secret")
app.config["DATABASE"] = DB_PATH  # tests point this at a temporary copy
# Re-read templates when they change on disk, even with debug off. Without this a
# server started before a template edit keeps stale copies in its cache; pages that
# import a changed _macros.html then fail with "does not export the requested name".
app.config["TEMPLATES_AUTO_RELOAD"] = True

TS_FMT = "%Y-%m-%d %H:%M:%S"
GENDERS = ["Male", "Female", "Other"]
BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-", "Unknown"]
AGE_SQL = ("(strftime('%Y','now','localtime') - strftime('%Y', p.dob)) "
           "- (strftime('%m-%d','now','localtime') < strftime('%m-%d', p.dob))")

# Sidebar menu: (number, label, endpoint)
MENU = [
    ("1", "Dashboard", "dashboard"),
    ("2", "Register patient", "register"),
    ("3", "Patient intake", "intake"),
    ("4", "Current admissions", "admissions"),
    ("5", "Find patient", "find"),
    ("6", "Discharge patient", "discharge"),
    ("7", "Doctors & wards", "doctors"),
    ("8", "Reports", "reports"),
    ("9", "SQL console", "console"),
]
# Sub-pages highlight their parent menu entry.
MENU_PARENT = {"register_success": "register", "intake_analyse": "intake",
               "intake_confirm": "intake", "intake_success": "intake",
               "patient_profile": "find", "discharge_form": "discharge",
               "discharge_done": "discharge"}


# --------------------------------------------------------------------------
# Database connection per request
# --------------------------------------------------------------------------
def db():
    if "db" not in g:
        g.db = get_db(app.config["DATABASE"])
    return g.db


@app.teardown_appcontext
def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def friendly_db_error(exc):
    """Turn a sqlite3 error raised by a trigger or constraint into plain English."""
    text = str(exc)
    known = [
        ("Patient is already admitted",
         "This patient is already admitted. Discharge them before starting a new intake."),
        ("Bed is already occupied",
         "That bed has just been taken by another patient. Please choose a different bed."),
        ("Date of birth cannot be in the future", "Date of birth cannot be in the future."),
        ("UNIQUE constraint failed: patients.phone",
         "This phone number is already registered to another patient."),
        ("FOREIGN KEY constraint failed",
         "The selected doctor, department or bed no longer exists. Please choose again."),
        ("CHECK constraint failed",
         "One of the values is outside the allowed range. Please check the form."),
    ]
    for needle, message in known:
        if needle in text:
            return message
    return "The database rejected this change: " + text


# --------------------------------------------------------------------------
# Template helpers
# --------------------------------------------------------------------------
@app.context_processor
def inject_globals():
    return {
        "menu": MENU,
        "active_endpoint": MENU_PARENT.get(request.endpoint, request.endpoint),
        "triage_names": TRIAGE_NAMES,
        "now_str": datetime.now().strftime("%a, %d %b %Y  %H:%M"),
    }


@app.template_filter("ago")
def ago(ts):
    """'2026-12-03 01:19:00' -> '5m ago' / '3h ago' / '2d ago'."""
    try:
        seconds = (datetime.now() - datetime.strptime(ts, TS_FMT)).total_seconds()
    except (TypeError, ValueError):
        return ""
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


@app.template_filter("nicetime")
def nicetime(ts):
    try:
        return datetime.strptime(ts, TS_FMT).strftime("%d %b, %H:%M")
    except (TypeError, ValueError):
        return ts or ""


@app.template_filter("duration")
def duration(hours):
    """Short time-in-hospital: 0.4 -> '24m', 5.2 -> '5h', 51 -> '2d 3h'."""
    if hours is None:
        return "—"
    minutes = int(round(float(hours) * 60))
    if minutes < 60:
        return f"{minutes}m"
    if minutes < 24 * 60:
        return f"{minutes // 60}h"
    days, rest = divmod(minutes, 24 * 60)
    return f"{days}d {rest // 60}h"


@app.template_filter("stay")
def stay(hours):
    """Long length of stay: 52.3 -> '2 days 4 hours'."""
    if hours is None:
        return "—"
    minutes = int(round(float(hours) * 60))
    days, rest = divmod(minutes, 24 * 60)
    hrs, mins = divmod(rest, 60)

    def plural(n, word):
        return f"{n} {word}{'' if n == 1 else 's'}"

    if days:
        return plural(days, "day") + (" " + plural(hrs, "hour") if hrs else "")
    if hrs:
        return plural(hrs, "hour")
    return plural(mins, "minute")


def get_patient(conn, patient_id):
    return conn.execute(f"SELECT p.*, {AGE_SQL} AS age FROM patients p WHERE p.patient_id = ?",
                        (patient_id,)).fetchone()


def get_open_admission(conn, patient_id):
    return conn.execute(
        "SELECT i.*, b.bed_code, d.full_name AS doctor_name FROM intakes i "
        "LEFT JOIN beds b ON b.bed_id = i.bed_id LEFT JOIN doctors d ON d.doctor_id = i.doctor_id "
        "WHERE i.patient_id = ? AND i.status = 'admitted'", (patient_id,)).fetchone()


# --------------------------------------------------------------------------
# 1 Dashboard
# --------------------------------------------------------------------------
@app.route("/")
def dashboard():
    conn = db()

    def scalar(sql):
        return conn.execute(sql).fetchone()[0]

    stats = [
        {"label": "Total patients", "value": scalar("SELECT COUNT(*) FROM patients"),
         "sub": "registered", "kind": "accent"},
        {"label": "Admitted now", "value": scalar("SELECT COUNT(*) FROM intakes WHERE status = 'admitted'"),
         "sub": "currently in hospital", "kind": "accent"},
        {"label": "Critical cases", "value": scalar(
            "SELECT COUNT(*) FROM intakes WHERE status = 'admitted' AND triage_level <= 2"),
         "sub": "admitted, triage 1-2", "kind": "danger"},
        {"label": "Free beds", "value": scalar("SELECT COUNT(*) FROM beds WHERE status = 'free'"),
         "sub": f"of {scalar('SELECT COUNT(*) FROM beds')} beds", "kind": "success"},
        {"label": "Intakes (24 h)", "value": scalar(
            "SELECT COUNT(*) FROM intakes WHERE admitted_at >= datetime('now','localtime','-1 day')"),
         "sub": "admitted in last 24 hours", "kind": "accent"},
        {"label": "Discharges (7 days)", "value": scalar(
            "SELECT COUNT(*) FROM intakes WHERE status = 'discharged' "
            "AND discharged_at >= datetime('now','localtime','-7 days')"),
         "sub": "sent home this week", "kind": "success"},
    ]

    wards = conn.execute(
        "SELECT * FROM v_ward_occupancy "
        "ORDER BY CASE ward WHEN 'ICU' THEN 1 WHEN 'Emergency' THEN 2 ELSE 3 END"
    ).fetchall()

    counts = {r["triage_level"]: r["n"] for r in conn.execute(
        "SELECT triage_level, COUNT(*) AS n FROM intakes "
        "WHERE status = 'admitted' GROUP BY triage_level")}
    total_admitted = sum(counts.values())
    triage = [
        {"level": lvl, "name": TRIAGE_NAMES[lvl], "count": counts.get(lvl, 0),
         "pct": round(100 * counts.get(lvl, 0) / total_admitted, 1) if total_admitted else 0}
        for lvl in range(1, 6)
    ]

    activity = conn.execute(
        "SELECT * FROM activity_log ORDER BY logged_at DESC, log_id DESC LIMIT 12"
    ).fetchall()

    return render_template("dashboard.html", title="Dashboard", stats=stats,
                           wards=wards, triage=triage, activity=activity)


# --------------------------------------------------------------------------
# 2 Register patient
# --------------------------------------------------------------------------
PATIENT_FIELDS = ["full_name", "dob", "gender", "blood_group", "phone", "address",
                  "emergency_name", "emergency_phone", "allergies"]


def clean_patient_form(form):
    v = {f: (form.get(f) or "").strip() for f in PATIENT_FIELDS}
    v["full_name"] = re.sub(r"\s+", " ", v["full_name"])
    for f in ("phone", "emergency_phone"):
        v[f] = re.sub(r"[\s-]", "", v[f])  # allow "98450 12345" / "98450-12345"
    return v


def validate_patient(conn, v):
    errors = {}
    if len(v["full_name"]) < 2:
        errors["full_name"] = "Name must be at least 2 characters."

    try:
        dob = datetime.strptime(v["dob"], "%Y-%m-%d").date()
        if dob > date.today():
            errors["dob"] = "Date of birth cannot be in the future."
        elif dob < date(1900, 1, 1):
            errors["dob"] = "Date of birth cannot be before 1900."
    except ValueError:
        errors["dob"] = "Enter a valid date of birth."

    if v["gender"] not in GENDERS:
        errors["gender"] = "Choose a gender."
    if v["blood_group"] not in BLOOD_GROUPS:
        errors["blood_group"] = "Choose a blood group (or Unknown)."

    if not re.fullmatch(r"\d{10}", v["phone"]):
        errors["phone"] = "Phone must be exactly 10 digits."
    else:
        existing = conn.execute("SELECT patient_id, full_name FROM patients WHERE phone = ?",
                                (v["phone"],)).fetchone()
        if existing:
            errors["phone"] = (f"This phone is already registered to patient "
                               f"#{existing['patient_id']} ({existing['full_name']}).")

    if v["emergency_phone"] and not re.fullmatch(r"\d{10}", v["emergency_phone"]):
        errors["emergency_phone"] = "Emergency phone must be exactly 10 digits."
    return errors


def render_register(mode, v=None, errors=None, status=200):
    return render_template("register.html", title="Register patient", mode=mode,
                           v=v or {}, errors=errors or {}, genders=GENDERS,
                           blood_groups=BLOOD_GROUPS, fields=PATIENT_FIELDS,
                           today=date.today().isoformat()), status


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_register("form")

    conn = db()
    v = clean_patient_form(request.form)
    action = request.form.get("action", "review")
    if action == "edit":
        return render_register("form", v)

    errors = validate_patient(conn, v)
    if errors:
        return render_register("form", v, errors, 400)
    if action != "save":
        return render_register("review", v)

    try:
        cur = conn.execute(
            "INSERT INTO patients (full_name, dob, gender, blood_group, phone, address, "
            "emergency_name, emergency_phone, allergies) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (v["full_name"], v["dob"], v["gender"], v["blood_group"], v["phone"],
             v["address"] or None, v["emergency_name"] or None,
             v["emergency_phone"] or None, v["allergies"] or "None"),
        )
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        message = friendly_db_error(e)
        errors = {"_form": message}
        if "phone" in str(e):
            errors["phone"] = message
        return render_register("form", v, errors, 400)
    return redirect(url_for("register_success", patient_id=cur.lastrowid))


@app.route("/register/success/<int:patient_id>")
def register_success(patient_id):
    patient = get_patient(db(), patient_id)
    if patient is None:
        return redirect(url_for("register"))
    return render_template("register_success.html", title="Patient registered", p=patient)


# --------------------------------------------------------------------------
# 3 Patient intake
# --------------------------------------------------------------------------
# (field, label, type, min, max, required). weight is exclusive (0, 400).
VITALS = [
    ("bp_systolic", "BP systolic", int, 40, 300, True),
    ("bp_diastolic", "BP diastolic", int, 20, 200, True),
    ("pulse", "Pulse", int, 20, 250, True),
    ("temperature", "Temperature °C", float, 30, 45, True),
    ("spo2", "SpO2 %", int, 50, 100, True),
    ("weight", "Weight kg", float, 0, 400, False),
]


def validate_vitals(form):
    """Return (raw_values, typed_values, errors) for the intake form."""
    raw = {"complaint": (form.get("complaint") or "").strip()}
    vals = {"complaint": raw["complaint"]}
    errors = {}
    if len(raw["complaint"]) < 3:
        errors["complaint"] = "Describe the presenting complaint."
    for field, label, kind, lo, hi, required in VITALS:
        raw[field] = (form.get(field) or "").strip()
        if raw[field] == "":
            vals[field] = None
            if required:
                errors[field] = f"{label} is required."
            continue
        try:
            value = kind(raw[field])
        except ValueError:
            errors[field] = f"{label} must be a number."
            continue
        if field == "weight":
            ok = lo < value < hi
            rule = f"more than {lo} and less than {hi}"
        else:
            ok = lo <= value <= hi
            rule = f"between {lo} and {hi}"
        if not ok:
            errors[field] = f"{label} must be {rule}."
        vals[field] = value
    if ("bp_systolic" not in errors and "bp_diastolic" not in errors
            and vals.get("bp_systolic") and vals.get("bp_diastolic")
            and vals["bp_diastolic"] >= vals["bp_systolic"]):
        errors["bp_diastolic"] = "Diastolic must be lower than systolic."
    return raw, vals, errors


def find_patient(conn, query):
    """Patient by exact ID or exact 10-digit phone. Returns (row, error)."""
    q = query.strip().lstrip("#")
    if not q.isdigit():
        return None, "Enter a patient ID or a 10-digit phone number."
    if len(q) == 10:
        row = conn.execute("SELECT patient_id FROM patients WHERE phone = ?", (q,)).fetchone()
    else:
        row = conn.execute("SELECT patient_id FROM patients WHERE patient_id = ?", (int(q),)).fetchone()
    if row is None:
        return None, f"No patient found for “{query.strip()}”."
    return get_patient(conn, row["patient_id"]), None


def render_intake(patient=None, raw=None, errors=None, search_error=None, q="", status=200):
    conn = db()
    current = get_open_admission(conn, patient["patient_id"]) if patient else None
    return render_template("intake.html", title="Patient intake", patient=patient,
                           current=current, v=raw or {}, errors=errors or {},
                           search_error=search_error, q=q, vitals=VITALS), status


@app.route("/intake")
def intake():
    q = (request.args.get("q") or request.args.get("patient_id") or "").strip()
    if not q:
        return render_intake()
    patient, error = find_patient(db(), q)
    return render_intake(patient, search_error=error, q=q, status=404 if error else 200)


def intake_options(conn):
    departments = conn.execute("SELECT dept_id, name FROM departments ORDER BY name").fetchall()
    doctors = conn.execute(
        "SELECT d.doctor_id, d.full_name, d.specialization, d.dept_id, d.max_patients, "
        "dp.name AS dept_name, COUNT(i.intake_id) AS load "
        "FROM doctors d JOIN departments dp ON dp.dept_id = d.dept_id "
        "LEFT JOIN intakes i ON i.doctor_id = d.doctor_id AND i.status = 'admitted' "
        "WHERE d.is_active = 1 GROUP BY d.doctor_id ORDER BY dp.name, d.full_name").fetchall()
    beds = conn.execute(
        "SELECT bed_id, bed_code, ward FROM beds WHERE status = 'free' "
        "ORDER BY CASE ward WHEN 'ICU' THEN 1 WHEN 'Emergency' THEN 2 ELSE 3 END, bed_code"
    ).fetchall()
    return departments, doctors, beds


def render_review(patient, raw, vals, chosen=None, error=None, status=200):
    """Compute suggestions and show the review screen (step 3)."""
    conn = db()
    level, reasons = suggest_triage(vals)
    dept_name, dept_reason = suggest_department(patient["age"], level, vals["complaint"])
    dept = conn.execute("SELECT dept_id, name FROM departments WHERE name = ?", (dept_name,)).fetchone()
    doc = suggest_doctor(conn, dept["dept_id"]) if dept else None
    bed = suggest_bed(conn, level)
    suggestion = {
        "triage": level, "reasons": reasons,
        "dept_id": dept["dept_id"] if dept else None, "dept_name": dept_name,
        "dept_reason": dept_reason,
        "doctor_id": doc[0]["doctor_id"] if doc else None,
        "doctor_name": doc[0]["full_name"] if doc else None,
        "doctor_load": doc[1] if doc else None,
        "doctor_max": doc[0]["max_patients"] if doc else None,
        "bed_id": bed[0]["bed_id"] if bed else None,
        "bed_code": bed[0]["bed_code"] if bed else None,
        "ward": bed[1] if bed else None, "bed_note": bed[2] if bed else "Hospital is full - no free bed.",
    }
    selected = chosen or {k: suggestion[k] for k in ("triage", "dept_id", "doctor_id", "bed_id")}
    departments, doctors, beds = intake_options(conn)
    return render_template("intake_review.html", title="Patient intake", patient=patient,
                           raw=raw, s=suggestion, sel=selected, error=error,
                           departments=departments, doctors=doctors, beds=beds), status


def _patient_from_form(conn):
    try:
        return get_patient(conn, int(request.form.get("patient_id", "")))
    except ValueError:
        return None


@app.route("/intake/analyse", methods=["POST"])
def intake_analyse():
    conn = db()
    patient = _patient_from_form(conn)
    if patient is None:
        flash("Patient not found. Search again.", "error")
        return redirect(url_for("intake"))
    if get_open_admission(conn, patient["patient_id"]):
        return redirect(url_for("intake", patient_id=patient["patient_id"]))
    raw, vals, errors = validate_vitals(request.form)
    if errors:
        return render_intake(patient, raw, errors, status=400)
    return render_review(patient, raw, vals)


def _optional_int(name):
    value = (request.form.get(name) or "").strip()
    return int(value) if value else None


@app.route("/intake/confirm", methods=["POST"])
def intake_confirm():
    conn = db()
    patient = _patient_from_form(conn)
    if patient is None:
        flash("Patient not found. Search again.", "error")
        return redirect(url_for("intake"))
    raw, vals, errors = validate_vitals(request.form)
    if errors:
        return render_intake(patient, raw, errors, status=400)
    try:
        chosen = {"triage": int(request.form["triage_level"]),
                  "dept_id": _optional_int("dept_id"),
                  "doctor_id": _optional_int("doctor_id"),
                  "bed_id": _optional_int("bed_id")}
    except (KeyError, ValueError):
        return render_review(patient, raw, vals, error="Invalid selection. Please choose again.",
                             status=400)
    if chosen["triage"] not in TRIAGE_NAMES:
        return render_review(patient, raw, vals, error="Choose a triage level from 1 to 5.", status=400)

    level, reasons = suggest_triage(vals)
    reason = "; ".join(reasons)
    if chosen["triage"] != level:
        reason = f"Staff override to level {chosen['triage']} (system suggested {level}: {reason})"

    try:
        cur = conn.execute(
            "INSERT INTO intakes (patient_id, doctor_id, dept_id, bed_id, complaint, "
            "bp_systolic, bp_diastolic, pulse, temperature, spo2, weight, triage_level, triage_reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (patient["patient_id"], chosen["doctor_id"], chosen["dept_id"], chosen["bed_id"],
             vals["complaint"], vals["bp_systolic"], vals["bp_diastolic"], vals["pulse"],
             vals["temperature"], vals["spo2"], vals["weight"], chosen["triage"], reason),
        )
        conn.commit()
    except sqlite3.IntegrityError as e:
        conn.rollback()
        message = friendly_db_error(e)
        if "already admitted" in str(e):
            flash(message, "error")
            return redirect(url_for("intake", patient_id=patient["patient_id"]))
        if "Bed is already occupied" in str(e):
            chosen["bed_id"] = None  # make staff pick again from the refreshed list
        return render_review(patient, raw, vals, chosen, error=message, status=409)
    return redirect(url_for("intake_success", intake_id=cur.lastrowid))


@app.route("/intake/success/<int:intake_id>")
def intake_success(intake_id):
    row = db().execute(
        "SELECT i.*, p.full_name AS patient_name, d.full_name AS doctor_name, "
        "dp.name AS department, b.bed_code, b.ward "
        "FROM intakes i JOIN patients p ON p.patient_id = i.patient_id "
        "LEFT JOIN doctors d ON d.doctor_id = i.doctor_id "
        "LEFT JOIN departments dp ON dp.dept_id = i.dept_id "
        "LEFT JOIN beds b ON b.bed_id = i.bed_id WHERE i.intake_id = ?", (intake_id,)).fetchone()
    if row is None:
        return redirect(url_for("intake"))
    return render_template("intake_success.html", title="Patient admitted", i=row)


# --------------------------------------------------------------------------
# 4 Current admissions
# --------------------------------------------------------------------------
@app.route("/admissions")
def admissions():
    rows = db().execute(
        "SELECT * FROM v_current_admissions ORDER BY triage_level ASC, admitted_at ASC").fetchall()
    return render_template("admissions.html", title="Current admissions", rows=rows)


# --------------------------------------------------------------------------
# 5 Find patient + profile
# --------------------------------------------------------------------------
@app.route("/find")
def find():
    conn = db()
    q = (request.args.get("q") or "").strip()
    term = q.lstrip("#")
    if not q:
        rows = conn.execute("SELECT * FROM v_patient_summary ORDER BY patient_id DESC").fetchall()
        caption = f"All patients ({len(rows)}), newest first"
    elif term.isdigit() and len(term) == 10:
        rows = conn.execute("SELECT * FROM v_patient_summary WHERE phone = ?", (term,)).fetchall()
        caption = f"Phone {term}"
    elif term.isdigit():
        rows = conn.execute("SELECT * FROM v_patient_summary WHERE patient_id = ?", (int(term),)).fetchall()
        caption = f"Patient ID {term}"
    else:
        # LIKE is case-insensitive for ASCII; escape % and _ so they match literally
        pattern = "%" + re.sub(r"([\\%_])", r"\\\1", q) + "%"
        rows = conn.execute("SELECT * FROM v_patient_summary WHERE full_name LIKE ? ESCAPE '\\' "
                            "ORDER BY full_name", (pattern,)).fetchall()
        caption = f"Name contains “{q}”"
    return render_template("find.html", title="Find patient", q=q, rows=rows, caption=caption)


@app.route("/patient/<int:patient_id>")
def patient_profile(patient_id):
    conn = db()
    patient = get_patient(conn, patient_id)
    if patient is None:
        abort(404, f"There is no patient #{patient_id}.")
    current = get_open_admission(conn, patient_id)
    visits = conn.execute(
        "SELECT i.*, d.full_name AS doctor_name, dp.name AS department, b.bed_code, "
        "ROUND((julianday(COALESCE(i.discharged_at, datetime('now','localtime'))) "
        "       - julianday(i.admitted_at)) * 24, 1) AS stay_hours "
        "FROM intakes i LEFT JOIN doctors d ON d.doctor_id = i.doctor_id "
        "LEFT JOIN departments dp ON dp.dept_id = i.dept_id "
        "LEFT JOIN beds b ON b.bed_id = i.bed_id "
        "WHERE i.patient_id = ? ORDER BY i.admitted_at DESC", (patient_id,)).fetchall()
    return render_template("patient.html", title=f"Patient #{patient_id} · {patient['full_name']}",
                           p=patient, current=current, visits=visits,
                           latest=visits[0] if visits else None)


# --------------------------------------------------------------------------
# 6 Discharge patient (the bed is freed by trigger trg_free_bed_on_discharge)
# --------------------------------------------------------------------------
INTAKE_DETAIL_SQL = (
    f"SELECT i.*, p.full_name AS patient_name, p.allergies, {AGE_SQL} AS age, "
    "d.full_name AS doctor_name, dp.name AS department, b.bed_code, b.ward, b.status AS bed_status, "
    "ROUND((julianday(COALESCE(i.discharged_at, datetime('now','localtime'))) "
    "       - julianday(i.admitted_at)) * 24, 1) AS stay_hours "
    "FROM intakes i JOIN patients p ON p.patient_id = i.patient_id "
    "LEFT JOIN doctors d ON d.doctor_id = i.doctor_id "
    "LEFT JOIN departments dp ON dp.dept_id = i.dept_id "
    "LEFT JOIN beds b ON b.bed_id = i.bed_id WHERE i.intake_id = ?")


@app.route("/discharge")
def discharge():
    rows = db().execute(
        "SELECT * FROM v_current_admissions ORDER BY patient_name").fetchall()
    return render_template("discharge.html", title="Discharge patient", rows=rows)


@app.route("/discharge/<int:intake_id>", methods=["GET", "POST"])
def discharge_form(intake_id):
    conn = db()
    i = conn.execute(INTAKE_DETAIL_SQL, (intake_id,)).fetchone()
    if i is None:
        abort(404, f"There is no intake #{intake_id}.")
    if i["status"] == "discharged":
        flash(f"{i['patient_name']} was already discharged.", "info")
        return redirect(url_for("discharge_done", intake_id=intake_id))

    v = {"diagnosis": "", "discharge_notes": ""}
    errors = {}
    if request.method == "POST":
        v = {k: (request.form.get(k) or "").strip() for k in v}
        if len(v["diagnosis"]) < 2:
            errors["diagnosis"] = "Final diagnosis is required."
        else:
            cur = conn.execute(
                "UPDATE intakes SET status = 'discharged', "
                "discharged_at = datetime('now','localtime'), diagnosis = ?, discharge_notes = ? "
                "WHERE intake_id = ? AND status = 'admitted'",
                (v["diagnosis"], v["discharge_notes"] or None, intake_id))
            conn.commit()
            if cur.rowcount == 0:
                flash(f"{i['patient_name']} was already discharged.", "info")
            return redirect(url_for("discharge_done", intake_id=intake_id))
    return render_template("discharge_form.html", title="Discharge patient", i=i, v=v,
                           errors=errors), 400 if errors else 200


@app.route("/discharge/<int:intake_id>/done")
def discharge_done(intake_id):
    i = db().execute(INTAKE_DETAIL_SQL, (intake_id,)).fetchone()
    if i is None or i["status"] != "discharged":
        return redirect(url_for("discharge"))
    return render_template("discharge_done.html", title="Patient discharged", i=i)


# --------------------------------------------------------------------------
# 7 Doctors & wards
# --------------------------------------------------------------------------
WARD_ORDER = ["ICU", "Emergency", "General"]


@app.route("/doctors")
def doctors():
    conn = db()
    docs = conn.execute(
        "SELECT d.*, dp.name AS department, COUNT(i.intake_id) AS current_load, "
        "ROUND(100.0 * COUNT(i.intake_id) / d.max_patients, 0) AS load_pct "
        "FROM doctors d JOIN departments dp ON dp.dept_id = d.dept_id "
        "LEFT JOIN intakes i ON i.doctor_id = d.doctor_id AND i.status = 'admitted' "
        "GROUP BY d.doctor_id ORDER BY dp.name, d.full_name").fetchall()
    beds = conn.execute(
        "SELECT b.bed_code, b.ward, b.status, p.patient_id, p.full_name AS patient_name, "
        "i.triage_level, i.admitted_at "
        "FROM beds b LEFT JOIN intakes i ON i.bed_id = b.bed_id AND i.status = 'admitted' "
        "LEFT JOIN patients p ON p.patient_id = i.patient_id ORDER BY b.bed_code").fetchall()
    wards = [(w, [b for b in beds if b["ward"] == w]) for w in WARD_ORDER]
    return render_template("doctors.html", title="Doctors & wards", docs=docs, wards=wards)


# --------------------------------------------------------------------------
# 8 Reports (fixed SQL, run on a read-only connection)
# --------------------------------------------------------------------------
@app.route("/reports")
def reports():
    results = []
    conn = get_readonly_db(app.config["DATABASE"])
    try:
        for rep in REPORTS:
            try:
                columns, rows = run_report(conn, rep)
                results.append({**rep, "columns": columns, "rows": rows, "error": None})
            except sqlite3.Error as e:
                app.logger.exception("Report %s failed", rep["id"])
                results.append({**rep, "columns": [], "rows": [], "error": str(e)})
    finally:
        conn.close()
    return render_template("reports.html", title="Reports", reports=results)


# --------------------------------------------------------------------------
# 9 SQL console (read-only connection; same engine as db_shell.py)
# --------------------------------------------------------------------------
CONSOLE_EXAMPLES = [
    ("Tables", ".tables"),
    ("Triggers", ".triggers"),
    ("Schema of intakes", ".schema intakes"),
    ("Current admissions view", "SELECT * FROM v_current_admissions ORDER BY triage_level;"),
    ("Ward occupancy", "SELECT * FROM v_ward_occupancy;"),
    ("Free ICU beds", "SELECT bed_code, ward FROM beds WHERE ward = 'ICU' AND status = 'free';"),
    ("Latest audit log", "SELECT * FROM activity_log ORDER BY logged_at DESC LIMIT 15;"),
    ("Visits per patient (JOIN + GROUP BY)",
     "SELECT p.full_name, COUNT(i.intake_id) AS visits\nFROM patients p\n"
     "LEFT JOIN intakes i ON i.patient_id = p.patient_id\nGROUP BY p.patient_id\n"
     "ORDER BY visits DESC;"),
    ("Try a DELETE (blocked)", "DELETE FROM patients WHERE patient_id = 1;"),
]


@app.route("/console", methods=["GET", "POST"])
def console():
    sql = (request.form.get("sql") if request.method == "POST" else request.args.get("sql")) or ""
    result = None
    if sql.strip():
        conn = open_readonly(app.config["DATABASE"])
        try:
            result = run_query(conn, sql)
        finally:
            conn.close()
    return render_template("console.html", title="SQL console", sql=sql, result=result,
                           examples=CONSOLE_EXAMPLES, max_rows=MAX_ROWS)


# --------------------------------------------------------------------------
# R Reset demo data
# --------------------------------------------------------------------------
@app.route("/reset", methods=["POST"])
def reset():
    close_db()  # the file cannot be deleted while this request holds it open
    try:
        reset_db(app.config["DATABASE"])
    except PermissionError:
        flash("Could not reset: meditrack.db is open in another program "
              "(e.g. DB Browser for SQLite). Close it and try again.", "error")
        return redirect(url_for("dashboard"))
    conn = db()
    patients = conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
    doctors = conn.execute("SELECT COUNT(*) FROM doctors").fetchone()[0]
    beds = conn.execute("SELECT COUNT(*) FROM beds").fetchone()[0]
    flash(f"Demo data reloaded: {patients} patients, {doctors} doctors, {beds} beds", "success")
    return redirect(url_for("dashboard"))


# --------------------------------------------------------------------------
# Friendly errors (never a raw stack trace)
# --------------------------------------------------------------------------
def render_error(code, title, message):
    """Friendly error page. If error.html itself cannot render, fall back to plain
    HTML so the user still never sees a stack trace."""
    try:
        return render_template("error.html", title=title, code=code, message=message), code
    except Exception:  # noqa: BLE001 - last line of defence
        print("[MediTrack] error.html failed to render as well:", file=sys.stderr)
        traceback.print_exc()
        page = (f"<!DOCTYPE html><title>{escape(title)} · MediTrack</title>"
                "<body style='font-family:system-ui,sans-serif;background:#5b8def;color:#14234b;"
                "display:grid;place-items:center;min-height:100vh;margin:0'>"
                "<div style='background:#fff;padding:32px 40px;border-radius:24px;max-width:520px'>"
                f"<h1 style='margin:0 0 8px'>{escape(title)} · {code}</h1><p>{escape(message)}</p>"
                "<p><a href='/'>Back to dashboard</a></p></div></body>")
        return page, code


@app.errorhandler(HTTPException)
def http_error(e):
    return render_error(e.code, f"Error {e.code}", e.description)


@app.errorhandler(Exception)
def server_error(e):
    # Full traceback always goes to the server console; the user sees a friendly page.
    print(f"\n[MediTrack] 500 on {request.method} {request.full_path}", file=sys.stderr)
    traceback.print_exc()
    sys.stderr.flush()
    return render_error(500, "Something went wrong",
                        "An unexpected error occurred. The details were written to the server console.")


if __name__ == "__main__":
    if not DB_PATH.exists():
        print("meditrack.db not found - creating it with demo data...")
        reset_db()
    app.run(host="127.0.0.1", port=5000, debug=False)
