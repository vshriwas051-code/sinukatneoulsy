"""The 9 MediTrack reports. Each one is plain SQL shown on the Reports page."""

REPORTS = [
    {
        "id": 1,
        "title": "Department load",
        "description": "Patients admitted right now and all-time intakes per department "
                       "(LEFT JOIN keeps departments with no intakes).",
        "sql": """\
SELECT dp.name                                             AS department,
       dp.floor                                            AS floor,
       COUNT(CASE WHEN i.status = 'admitted' THEN 1 END)   AS admitted_now,
       COUNT(i.intake_id)                                  AS total_intakes
FROM departments dp
LEFT JOIN intakes i ON i.dept_id = dp.dept_id
GROUP BY dp.dept_id
ORDER BY admitted_now DESC, total_intakes DESC;""",
    },
    {
        "id": 2,
        "title": "Doctor workload",
        "description": "Current patients, total intakes and how full each active doctor's "
                       "capacity (max_patients) is.",
        "sql": """\
SELECT d.full_name                                          AS doctor,
       dp.name                                              AS department,
       COUNT(CASE WHEN i.status = 'admitted' THEN 1 END)    AS current_patients,
       COUNT(i.intake_id)                                   AS total_intakes,
       d.max_patients                                       AS capacity,
       ROUND(100.0 * COUNT(CASE WHEN i.status = 'admitted' THEN 1 END)
             / d.max_patients, 1)                           AS capacity_pct
FROM doctors d
JOIN departments dp ON dp.dept_id = d.dept_id
LEFT JOIN intakes i ON i.doctor_id = d.doctor_id
WHERE d.is_active = 1
GROUP BY d.doctor_id
ORDER BY capacity_pct DESC, total_intakes DESC;""",
    },
    {
        "id": 3,
        "title": "Critical vitals alert",
        "description": "Admitted patients with SpO2 < 92, systolic >= 180 or < 90, "
                       "pulse > 120 or temperature >= 39.",
        "sql": """\
SELECT p.full_name                              AS patient,
       b.bed_code                               AS bed,
       i.triage_level                           AS triage,
       i.spo2                                   AS spo2,
       i.bp_systolic || '/' || i.bp_diastolic   AS bp,
       i.pulse                                  AS pulse,
       i.temperature                            AS temp,
       RTRIM(CASE WHEN i.spo2 < 92 THEN 'Low SpO2, ' ELSE '' END
          || CASE WHEN i.bp_systolic >= 180 THEN 'High BP, ' ELSE '' END
          || CASE WHEN i.bp_systolic < 90 THEN 'Low BP, ' ELSE '' END
          || CASE WHEN i.pulse > 120 THEN 'Tachycardia, ' ELSE '' END
          || CASE WHEN i.temperature >= 39 THEN 'High fever, ' ELSE '' END, ', ') AS alerts
FROM intakes i
JOIN patients p ON p.patient_id = i.patient_id
LEFT JOIN beds b ON b.bed_id = i.bed_id
WHERE i.status = 'admitted'
  AND (i.spo2 < 92 OR i.bp_systolic >= 180 OR i.bp_systolic < 90
       OR i.pulse > 120 OR i.temperature >= 39)
ORDER BY i.triage_level, i.spo2;""",
    },
    {
        "id": 4,
        "title": "Allergy alert",
        "description": "Admitted patients with a recorded allergy, so ward staff can check "
                       "medication orders.",
        "sql": """\
SELECT p.full_name   AS patient,
       p.allergies   AS allergies,
       b.bed_code    AS bed,
       d.full_name   AS doctor,
       dp.name       AS department
FROM intakes i
JOIN patients p          ON p.patient_id = i.patient_id
LEFT JOIN beds b         ON b.bed_id     = i.bed_id
LEFT JOIN doctors d      ON d.doctor_id  = i.doctor_id
LEFT JOIN departments dp ON dp.dept_id   = i.dept_id
WHERE i.status = 'admitted'
  AND p.allergies <> 'None'
ORDER BY p.full_name;""",
    },
    {
        "id": 5,
        "title": "Average length of stay per department",
        "description": "Discharged visits only, in days (1 decimal), with the shortest and "
                       "longest stay.",
        "sql": """\
SELECT dp.name                                                          AS department,
       COUNT(*)                                                         AS discharged_stays,
       ROUND(AVG(julianday(i.discharged_at) - julianday(i.admitted_at)), 1) AS avg_stay_days,
       ROUND(MIN(julianday(i.discharged_at) - julianday(i.admitted_at)), 1) AS shortest_days,
       ROUND(MAX(julianday(i.discharged_at) - julianday(i.admitted_at)), 1) AS longest_days
FROM intakes i
JOIN departments dp ON dp.dept_id = i.dept_id
WHERE i.status = 'discharged'
GROUP BY dp.dept_id
ORDER BY avg_stay_days DESC;""",
    },
    {
        "id": 6,
        "title": "Repeat patients",
        "description": "Patients with more than one visit (GROUP BY ... HAVING COUNT(*) > 1).",
        "sql": """\
SELECT p.patient_id        AS id,
       p.full_name         AS patient,
       COUNT(*)            AS visits,
       MIN(i.admitted_at)  AS first_visit,
       MAX(i.admitted_at)  AS last_visit
FROM intakes i
JOIN patients p ON p.patient_id = i.patient_id
GROUP BY p.patient_id
HAVING COUNT(*) > 1
ORDER BY visits DESC, patient;""",
    },
    {
        "id": 7,
        "title": "Doctors busier than average",
        "description": "Doctors whose total intakes exceed the hospital average "
                       "(subquery computes the average per doctor).",
        "sql": """\
SELECT d.full_name           AS doctor,
       dp.name               AS department,
       COUNT(i.intake_id)    AS total_intakes,
       (SELECT ROUND(AVG(n), 1)
        FROM (SELECT COUNT(i2.intake_id) AS n
              FROM doctors d2
              LEFT JOIN intakes i2 ON i2.doctor_id = d2.doctor_id
              GROUP BY d2.doctor_id))                 AS hospital_average
FROM doctors d
JOIN departments dp ON dp.dept_id = d.dept_id
LEFT JOIN intakes i ON i.doctor_id = d.doctor_id
GROUP BY d.doctor_id
HAVING COUNT(i.intake_id) > (SELECT AVG(n)
                             FROM (SELECT COUNT(i2.intake_id) AS n
                                   FROM doctors d2
                                   LEFT JOIN intakes i2 ON i2.doctor_id = d2.doctor_id
                                   GROUP BY d2.doctor_id))
ORDER BY total_intakes DESC;""",
    },
    {
        "id": 8,
        "title": "Patients by age group",
        "description": "Registered patients bucketed with CASE: Child 0-13, Teen 14-17, "
                       "Adult 18-40, Middle-aged 41-60, Senior 61+.",
        "sql": """\
SELECT CASE
         WHEN age <= 13 THEN 'Child (0-13)'
         WHEN age <= 17 THEN 'Teen (14-17)'
         WHEN age <= 40 THEN 'Adult (18-40)'
         WHEN age <= 60 THEN 'Middle-aged (41-60)'
         ELSE 'Senior (61+)'
       END                                                         AS age_group,
       COUNT(*)                                                    AS patients,
       ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM patients), 1) AS percentage
FROM v_patient_summary
GROUP BY age_group
ORDER BY MIN(age);""",
    },
    {
        "id": 9,
        "title": "Blood group distribution",
        "description": "Number and percentage of registered patients per blood group.",
        "sql": """\
SELECT blood_group,
       COUNT(*)                                                    AS patients,
       ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM patients), 1) AS percentage
FROM patients
GROUP BY blood_group
ORDER BY patients DESC, blood_group;""",
    },
]


def run_report(conn, report):
    """Run one report. Returns (columns, rows)."""
    cur = conn.execute(report["sql"])
    columns = [c[0] for c in cur.description]
    return columns, cur.fetchall()
