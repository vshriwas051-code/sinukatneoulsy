"""MediTrack - Hospital Patient Intake Management (Flask routes)."""
import os
from datetime import datetime

from flask import Flask, flash, g, redirect, render_template, url_for
from werkzeug.exceptions import HTTPException

from db import DB_PATH, get_db, reset_db
from logic import TRIAGE_NAMES

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("MEDITRACK_SECRET", "meditrack-dev-secret")

TS_FMT = "%Y-%m-%d %H:%M:%S"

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


# --------------------------------------------------------------------------
# Database connection per request
# --------------------------------------------------------------------------
def db():
    if "db" not in g:
        g.db = get_db()
    return g.db


@app.teardown_appcontext
def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


# --------------------------------------------------------------------------
# Template helpers
# --------------------------------------------------------------------------
@app.context_processor
def inject_globals():
    return {
        "menu": MENU,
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
# Placeholder pages (replaced in later stages)
# --------------------------------------------------------------------------
def _placeholder(endpoint, rule, title):
    def view():
        return render_template("placeholder.html", title=title)
    app.add_url_rule(rule, endpoint, view)


for _num, _label, _endpoint in MENU[1:]:
    _placeholder(_endpoint, "/" + _endpoint, _label)


# --------------------------------------------------------------------------
# R Reset demo data
# --------------------------------------------------------------------------
@app.route("/reset", methods=["POST"])
def reset():
    close_db()  # the file cannot be deleted while this request holds it open
    try:
        reset_db()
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
@app.errorhandler(HTTPException)
def http_error(e):
    return render_template("error.html", title=f"Error {e.code}", code=e.code,
                           message=e.description), e.code


@app.errorhandler(Exception)
def server_error(e):
    app.logger.exception("Unhandled error")
    return render_template("error.html", title="Something went wrong", code=500,
                           message="An unexpected error occurred. The details were written "
                                   "to the server console."), 500


if __name__ == "__main__":
    if not DB_PATH.exists():
        print("meditrack.db not found - creating it with demo data...")
        reset_db()
    app.run(host="127.0.0.1", port=5000, debug=False)
