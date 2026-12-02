"""Core tests for MediTrack.

Run either way:
    python tests/test_core.py
    python -m pytest            (if pytest is installed - it is optional)

Every test works on its own freshly seeded temporary database, so the
committed meditrack.db is never touched.
"""
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import seed  # noqa: E402
from db import get_db, get_readonly_db, init_db  # noqa: E402
from db_shell import open_readonly, run_query  # noqa: E402
from logic import suggest_bed, suggest_department, suggest_triage  # noqa: E402


class FreshDB:
    """Context manager: a seeded database in a temp folder, deleted afterwards."""

    def __enter__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="meditrack_test_"))
        self.path = self.dir / "test.db"
        init_db(self.path)
        seed.seed(self.path)
        self.conn = get_db(self.path)
        return self

    def __exit__(self, *exc):
        self.conn.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def one(self, sql, *params):
        return self.conn.execute(sql, params).fetchone()


def expect_db_error(fn, text):
    """Assert fn() raises sqlite3.IntegrityError containing text."""
    try:
        fn()
    except sqlite3.IntegrityError as e:
        assert text in str(e), f"expected '{text}', got '{e}'"
        return str(e)
    raise AssertionError(f"expected IntegrityError '{text}', nothing was raised")


def insert_intake(conn, patient_id, bed_id, triage=3):
    conn.execute(
        "INSERT INTO intakes (patient_id, bed_id, complaint, triage_level) VALUES (?, ?, ?, ?)",
        (patient_id, bed_id, "Test complaint", triage))


# --------------------------------------------------------------------------
# Logic
# --------------------------------------------------------------------------
def test_triage_rules():
    normal = {"spo2": 98, "bp_systolic": 120, "pulse": 80, "temperature": 36.8}
    assert suggest_triage(normal) == (5, ["All vitals within normal range"])

    level, reasons = suggest_triage({**normal, "spo2": 82, "bp_systolic": 75})
    assert level == 1 and len(reasons) == 2          # every L1 rule that fired is listed
    assert suggest_triage({**normal, "pulse": 35})[0] == 1
    assert suggest_triage({**normal, "temperature": 41})[0] == 1
    assert suggest_triage({**normal, "spo2": 88})[0] == 2
    assert suggest_triage({**normal, "bp_systolic": 185})[0] == 2
    assert suggest_triage({**normal, "bp_systolic": 85})[0] == 2
    assert suggest_triage({**normal, "pulse": 135})[0] == 2
    assert suggest_triage({**normal, "spo2": 92})[0] == 3
    assert suggest_triage({**normal, "temperature": 38.5})[0] == 3
    assert suggest_triage({**normal, "pulse": 105})[0] == 4
    assert suggest_triage({**normal, "bp_systolic": 140})[0] == 4
    assert suggest_triage({**normal, "temperature": 37.8})[0] == 4

    # boundaries: first match wins from most severe down
    assert suggest_triage({**normal, "spo2": 85})[0] == 2     # 85 is not < 85
    assert suggest_triage({**normal, "spo2": 90})[0] == 3
    assert suggest_triage({**normal, "pulse": 150})[0] == 2   # 150 is not > 150

    # missing vitals are ignored rather than crashing
    assert suggest_triage({"spo2": None, "pulse": 80})[0] == 5


def test_department_rules():
    assert suggest_department(8, 1, "chest pain")[0] == "Pediatrics"   # child first
    assert suggest_department(40, 2, "chest pain")[0] == "Emergency"   # then critical
    assert suggest_department(40, 3, "CHEST pain")[0] == "Cardiology"  # case-insensitive
    assert suggest_department(40, 4, "Sprained ankle")[0] == "Orthopedics"
    assert suggest_department(40, 4, "feeling dizzy")[0] == "Neurology"
    assert suggest_department(40, 5, "mild cough")[0] == "General Medicine"


def test_bed_suggestion_and_fallback():
    with FreshDB() as t:
        bed, ward, _note = suggest_bed(t.conn, 1)
        assert ward == "ICU" and bed["status"] == "free"
        # fill every ICU bed -> a level-1 patient falls back to Emergency
        t.conn.execute("UPDATE beds SET status = 'occupied' WHERE ward = 'ICU'")
        bed, ward, note = suggest_bed(t.conn, 1)
        assert ward == "Emergency" and "fell back" in note
        t.conn.execute("UPDATE beds SET status = 'occupied'")
        assert suggest_bed(t.conn, 1) is None  # hospital full


# --------------------------------------------------------------------------
# Triggers and constraints
# --------------------------------------------------------------------------
def test_double_admission_blocked():
    with FreshDB() as t:
        admitted = t.one("SELECT patient_id FROM intakes WHERE status = 'admitted' LIMIT 1")[0]
        free_bed = t.one("SELECT bed_id FROM beds WHERE status = 'free' LIMIT 1")[0]
        expect_db_error(lambda: insert_intake(t.conn, admitted, free_bed), "Patient is already admitted")
        # also with an occupied bed: the double-admission message must still win
        own_bed = t.one("SELECT bed_id FROM intakes WHERE patient_id = ? AND status = 'admitted'",
                        admitted)[0]
        expect_db_error(lambda: insert_intake(t.conn, admitted, own_bed), "Patient is already admitted")


def test_occupied_bed_blocked():
    with FreshDB() as t:
        free_patient = t.one("SELECT patient_id FROM v_patient_summary "
                             "WHERE current_status = 'Not admitted' LIMIT 1")[0]
        occupied = t.one("SELECT bed_id FROM beds WHERE status = 'occupied' LIMIT 1")[0]
        expect_db_error(lambda: insert_intake(t.conn, free_patient, occupied), "Bed is already occupied")


def test_future_dob_blocked():
    with FreshDB() as t:
        expect_db_error(lambda: t.conn.execute(
            "INSERT INTO patients (full_name, dob, gender, blood_group, phone) "
            "VALUES ('Future Baby', date('now','localtime','+1 day'), 'Female', 'O+', '9000000001')"),
            "Date of birth cannot be in the future")


def test_duplicate_phone_blocked():
    with FreshDB() as t:
        phone = t.one("SELECT phone FROM patients LIMIT 1")[0]
        expect_db_error(lambda: t.conn.execute(
            "INSERT INTO patients (full_name, dob, gender, blood_group, phone) "
            "VALUES ('Copy Cat', '1990-01-01', 'Male', 'A+', ?)", (phone,)),
            "UNIQUE constraint failed: patients.phone")

        # and the register page shows a friendly inline error instead of crashing
        from app import app
        app.config["DATABASE"] = t.path
        client = app.test_client()
        resp = client.post("/register", data={
            "full_name": "Copy Cat", "dob": "1990-01-01", "gender": "Male",
            "blood_group": "A+", "phone": phone, "action": "save"})
        body = resp.get_data(as_text=True)
        assert resp.status_code == 400 and "already registered" in body


def test_check_constraints():
    with FreshDB() as t:
        patient = t.one("SELECT patient_id FROM v_patient_summary "
                        "WHERE current_status = 'Not admitted' LIMIT 1")[0]
        expect_db_error(lambda: t.conn.execute(
            "INSERT INTO intakes (patient_id, complaint, triage_level, spo2) VALUES (?, 'x', 3, 120)",
            (patient,)), "CHECK constraint failed")
        expect_db_error(lambda: t.conn.execute(
            "INSERT INTO intakes (patient_id, complaint, triage_level) VALUES (?, 'x', 9)",
            (patient,)), "CHECK constraint failed")
        expect_db_error(lambda: t.conn.execute(
            "INSERT INTO patients (full_name, dob, gender, blood_group, phone) "
            "VALUES ('Bad Phone', '1990-01-01', 'Male', 'A+', '98450abcde')"), "CHECK constraint failed")
        expect_db_error(lambda: t.conn.execute(
            "INSERT INTO intakes (patient_id, complaint, triage_level) VALUES (99999, 'x', 3)"),
            "FOREIGN KEY constraint failed")


def test_admit_occupies_bed_and_logs():
    with FreshDB() as t:
        patient = t.one("SELECT patient_id FROM v_patient_summary "
                        "WHERE current_status = 'Not admitted' LIMIT 1")[0]
        bed = t.one("SELECT bed_id, bed_code FROM beds WHERE status = 'free' LIMIT 1")
        insert_intake(t.conn, patient, bed["bed_id"])
        assert t.one("SELECT status FROM beds WHERE bed_id = ?", bed["bed_id"])[0] == "occupied"
        log = t.one("SELECT action, details FROM activity_log ORDER BY log_id DESC LIMIT 1")
        assert log["action"] == "ADMIT" and bed["bed_code"] in log["details"]


def test_discharge_frees_bed():
    with FreshDB() as t:
        intake = t.one("SELECT intake_id, bed_id FROM intakes "
                       "WHERE status = 'admitted' AND bed_id IS NOT NULL LIMIT 1")
        assert t.one("SELECT status FROM beds WHERE bed_id = ?", intake["bed_id"])[0] == "occupied"
        logs_before = t.one("SELECT COUNT(*) FROM activity_log WHERE action = 'DISCHARGE'")[0]

        # same statement the app runs - the bed is freed by the trigger, not by Python
        t.conn.execute(
            "UPDATE intakes SET status = 'discharged', discharged_at = datetime('now','localtime'), "
            "diagnosis = ?, discharge_notes = ? WHERE intake_id = ? AND status = 'admitted'",
            ("Test diagnosis", "Test notes", intake["intake_id"]))

        assert t.one("SELECT status FROM beds WHERE bed_id = ?", intake["bed_id"])[0] == "free"
        assert t.one("SELECT COUNT(*) FROM activity_log WHERE action = 'DISCHARGE'")[0] == logs_before + 1
        # discharged without discharged_at violates the table CHECK
        other = t.one("SELECT intake_id FROM intakes WHERE status = 'admitted' LIMIT 1")[0]
        expect_db_error(lambda: t.conn.execute(
            "UPDATE intakes SET status = 'discharged' WHERE intake_id = ?", (other,)),
            "CHECK constraint failed")


# --------------------------------------------------------------------------
# Read-only console
# --------------------------------------------------------------------------
def test_console_rejects_writes():
    with FreshDB() as t:
        t.conn.commit()
        conn = open_readonly(t.path)
        try:
            res = run_query(conn, "SELECT COUNT(*) AS n FROM patients")
            assert res["ok"] and res["rows"] == [(28,)]
            for sql in ("DELETE FROM patients", "UPDATE beds SET status = 'free'",
                        "DROP TABLE intakes", "INSERT INTO departments (name) VALUES ('X')"):
                res = run_query(conn, sql)
                assert not res["ok"] and "read-only" in res["message"].lower(), sql
            assert not run_query(conn, "PRAGMA query_only = OFF")["ok"]
            assert not run_query(conn, "SELECT 1; DELETE FROM patients")["ok"]
            assert run_query(conn, ".triggers")["row_count"] == 6
            assert run_query(conn, ".views")["row_count"] == 3
            assert run_query(conn, ".tables")["row_count"] == 6
        finally:
            conn.close()
        # get_readonly_db on its own also refuses writes
        ro = get_readonly_db(t.path)
        try:
            ro.execute("DELETE FROM patients")
            raise AssertionError("write on read-only connection succeeded")
        except sqlite3.OperationalError as e:
            assert "readonly" in str(e)
        finally:
            ro.close()
        assert t.one("SELECT COUNT(*) FROM patients")[0] == 28


# --------------------------------------------------------------------------
# Every page loads
# --------------------------------------------------------------------------
def test_every_page_loads():
    with FreshDB() as t:
        t.conn.commit()
        from app import app
        app.config["DATABASE"] = t.path
        client = app.test_client()
        intake_id = t.one("SELECT intake_id FROM intakes WHERE status = 'admitted' LIMIT 1")[0]
        for url in ["/", "/register", "/intake", "/intake?patient_id=1", "/admissions",
                    "/find", "/find?q=sharma", "/patient/1", "/discharge",
                    f"/discharge/{intake_id}", "/doctors", "/reports", "/console",
                    "/console?sql=.tables"]:
            resp = client.get(url)
            assert resp.status_code == 200, f"{url} -> {resp.status_code}"
        assert client.get("/patient/99999").status_code == 404


# --------------------------------------------------------------------------
# Plain runner: python tests/test_core.py
# --------------------------------------------------------------------------
if __name__ == "__main__":
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith("test_") and callable(fn)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS  {name}")
        except Exception as e:  # noqa: BLE001 - report every failure, keep going
            failed += 1
            print(f"FAIL  {name}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} tests passed")
    sys.exit(1 if failed else 0)
