-- MediTrack schema: 6 tables, 5 indexes, 6 triggers, 3 views.
-- Timestamps are TEXT 'YYYY-MM-DD HH:MM:SS' in local time.

PRAGMA foreign_keys = ON;

-- =====================================================================
-- TABLES
-- =====================================================================

CREATE TABLE IF NOT EXISTS departments (
    dept_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT    NOT NULL UNIQUE,
    floor     INTEGER NOT NULL DEFAULT 0 CHECK (floor >= 0)
);

CREATE TABLE IF NOT EXISTS doctors (
    doctor_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name      TEXT    NOT NULL,
    specialization TEXT    NOT NULL,
    dept_id        INTEGER NOT NULL REFERENCES departments(dept_id),
    phone          TEXT    NOT NULL UNIQUE CHECK (length(phone) = 10),
    max_patients   INTEGER NOT NULL DEFAULT 6 CHECK (max_patients > 0),
    is_active      INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS beds (
    bed_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    bed_code  TEXT    NOT NULL UNIQUE,
    ward      TEXT    NOT NULL CHECK (ward IN ('ICU', 'Emergency', 'General')),
    status    TEXT    NOT NULL DEFAULT 'free' CHECK (status IN ('free', 'occupied'))
);

CREATE TABLE IF NOT EXISTS patients (
    patient_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name       TEXT    NOT NULL CHECK (length(trim(full_name)) >= 2),
    dob             TEXT    NOT NULL,
    gender          TEXT    NOT NULL CHECK (gender IN ('Male', 'Female', 'Other')),
    blood_group     TEXT    NOT NULL CHECK (blood_group IN
                        ('A+','A-','B+','B-','AB+','AB-','O+','O-','Unknown')),
    phone           TEXT    NOT NULL UNIQUE
                        CHECK (length(phone) = 10 AND phone NOT GLOB '*[^0-9]*'),
    address         TEXT,
    emergency_name  TEXT,
    emergency_phone TEXT CHECK (emergency_phone IS NULL OR length(emergency_phone) = 10),
    allergies       TEXT    NOT NULL DEFAULT 'None',
    created_at      TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS intakes (
    intake_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id      INTEGER NOT NULL REFERENCES patients(patient_id),
    doctor_id       INTEGER REFERENCES doctors(doctor_id),
    dept_id         INTEGER REFERENCES departments(dept_id),
    bed_id          INTEGER REFERENCES beds(bed_id),
    complaint       TEXT    NOT NULL,
    bp_systolic     INTEGER CHECK (bp_systolic  BETWEEN 40 AND 300),
    bp_diastolic    INTEGER CHECK (bp_diastolic BETWEEN 20 AND 200),
    pulse           INTEGER CHECK (pulse        BETWEEN 20 AND 250),
    temperature     REAL    CHECK (temperature  BETWEEN 30 AND 45),
    spo2            INTEGER CHECK (spo2         BETWEEN 50 AND 100),
    weight          REAL    CHECK (weight > 0 AND weight < 400),
    triage_level    INTEGER NOT NULL CHECK (triage_level BETWEEN 1 AND 5),
    triage_reason   TEXT,
    status          TEXT    NOT NULL DEFAULT 'admitted'
                        CHECK (status IN ('admitted', 'discharged')),
    admitted_at     TEXT    NOT NULL DEFAULT (datetime('now', 'localtime')),
    discharged_at   TEXT,
    diagnosis       TEXT,
    discharge_notes TEXT,
    CHECK (status = 'admitted' OR discharged_at IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS activity_log (
    log_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    action    TEXT    NOT NULL CHECK (action IN ('REGISTER', 'ADMIT', 'DISCHARGE')),
    entity    TEXT    NOT NULL,
    entity_id INTEGER NOT NULL,
    details   TEXT,
    logged_at TEXT    NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- =====================================================================
-- INDEXES  (patients.phone is already indexed by its UNIQUE constraint)
-- =====================================================================

CREATE INDEX IF NOT EXISTS idx_patients_name          ON patients(full_name);
CREATE INDEX IF NOT EXISTS idx_intakes_patient_status ON intakes(patient_id, status);
CREATE INDEX IF NOT EXISTS idx_intakes_doctor_status  ON intakes(doctor_id, status);
CREATE INDEX IF NOT EXISTS idx_beds_ward_status       ON beds(ward, status);
CREATE INDEX IF NOT EXISTS idx_log_time               ON activity_log(logged_at);

-- =====================================================================
-- TRIGGERS
-- =====================================================================

-- 1. A patient can have only one open admission at a time.
CREATE TRIGGER IF NOT EXISTS trg_block_double_admission
BEFORE INSERT ON intakes
BEGIN
    SELECT RAISE(ABORT, 'Patient is already admitted')
    WHERE EXISTS (SELECT 1 FROM intakes
                  WHERE patient_id = NEW.patient_id AND status = 'admitted');
END;

-- 2. Cannot admit into a bed that is already occupied.
--    (Skipped when the patient is already admitted, so that case always reports
--    trigger 1's message - SQLite does not guarantee the order triggers fire in.)
CREATE TRIGGER IF NOT EXISTS trg_block_occupied_bed
BEFORE INSERT ON intakes
WHEN NEW.bed_id IS NOT NULL
 AND NOT EXISTS (SELECT 1 FROM intakes
                 WHERE patient_id = NEW.patient_id AND status = 'admitted')
BEGIN
    SELECT RAISE(ABORT, 'Bed is already occupied')
    WHERE (SELECT status FROM beds WHERE bed_id = NEW.bed_id) = 'occupied';
END;

-- 3. Date of birth cannot be in the future.
CREATE TRIGGER IF NOT EXISTS trg_block_future_dob
BEFORE INSERT ON patients
WHEN NEW.dob > date('now', 'localtime')
BEGIN
    SELECT RAISE(ABORT, 'Date of birth cannot be in the future');
END;

-- 4. Admission marks the bed occupied and writes the audit log.
CREATE TRIGGER IF NOT EXISTS trg_occupy_bed_on_admit
AFTER INSERT ON intakes
BEGIN
    UPDATE beds SET status = 'occupied' WHERE bed_id = NEW.bed_id;
    INSERT INTO activity_log (action, entity, entity_id, details, logged_at)
    VALUES ('ADMIT', 'intake', NEW.intake_id,
            'Patient #' || NEW.patient_id || ' admitted, triage ' || NEW.triage_level
            || ', bed ' || COALESCE((SELECT bed_code FROM beds WHERE bed_id = NEW.bed_id), 'none'),
            NEW.admitted_at);
END;

-- 5. Discharge frees the bed and writes the audit log.
CREATE TRIGGER IF NOT EXISTS trg_free_bed_on_discharge
AFTER UPDATE OF status ON intakes
WHEN OLD.status = 'admitted' AND NEW.status = 'discharged'
BEGIN
    UPDATE beds SET status = 'free' WHERE bed_id = NEW.bed_id;
    INSERT INTO activity_log (action, entity, entity_id, details, logged_at)
    VALUES ('DISCHARGE', 'intake', NEW.intake_id,
            'Patient #' || NEW.patient_id || ' discharged, bed '
            || COALESCE((SELECT bed_code FROM beds WHERE bed_id = NEW.bed_id), 'none') || ' freed',
            NEW.discharged_at);
END;

-- 6. Every new patient registration is audited.
CREATE TRIGGER IF NOT EXISTS trg_audit_patient_register
AFTER INSERT ON patients
BEGIN
    INSERT INTO activity_log (action, entity, entity_id, details, logged_at)
    VALUES ('REGISTER', 'patient', NEW.patient_id,
            'Registered ' || NEW.full_name, NEW.created_at);
END;

-- =====================================================================
-- VIEWS
-- =====================================================================

CREATE VIEW IF NOT EXISTS v_current_admissions AS
SELECT
    i.intake_id,
    p.patient_id,
    p.full_name AS patient_name,
    (strftime('%Y', 'now', 'localtime') - strftime('%Y', p.dob))
      - (strftime('%m-%d', 'now', 'localtime') < strftime('%m-%d', p.dob)) AS age,
    p.allergies,
    i.complaint,
    i.triage_level,
    d.full_name AS doctor_name,
    dp.name     AS department,
    b.bed_code,
    b.ward,
    i.admitted_at,
    ROUND((julianday('now', 'localtime') - julianday(i.admitted_at)) * 24, 1) AS hours_in_hospital
FROM intakes i
JOIN patients         p  ON p.patient_id = i.patient_id
LEFT JOIN doctors     d  ON d.doctor_id  = i.doctor_id
LEFT JOIN departments dp ON dp.dept_id   = i.dept_id
LEFT JOIN beds        b  ON b.bed_id     = i.bed_id
WHERE i.status = 'admitted';

CREATE VIEW IF NOT EXISTS v_ward_occupancy AS
SELECT
    ward,
    COUNT(*)                                                 AS total_beds,
    SUM(status = 'occupied')                                 AS occupied,
    SUM(status = 'free')                                     AS free,
    ROUND(100.0 * SUM(status = 'occupied') / COUNT(*), 1)    AS occupancy_pct
FROM beds
GROUP BY ward;

CREATE VIEW IF NOT EXISTS v_patient_summary AS
SELECT
    p.patient_id,
    p.full_name,
    (strftime('%Y', 'now', 'localtime') - strftime('%Y', p.dob))
      - (strftime('%m-%d', 'now', 'localtime') < strftime('%m-%d', p.dob)) AS age,
    p.gender,
    p.blood_group,
    p.phone,
    COUNT(i.intake_id) AS total_visits,
    MAX(i.admitted_at) AS last_visit,
    CASE WHEN SUM(i.status = 'admitted') > 0 THEN 'Admitted' ELSE 'Not admitted' END AS current_status
FROM patients p
LEFT JOIN intakes i ON i.patient_id = p.patient_id
GROUP BY p.patient_id;
