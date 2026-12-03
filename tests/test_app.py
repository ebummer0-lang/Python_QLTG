import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import app


class StudentAssessmentTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "student_planner.db"
        self.database_patch = patch.object(app, "DATABASE_PATH", self.database_path)
        self.database_patch.start()
        app.initialize_database()

    def tearDown(self):
        self.database_patch.stop()
        self.temp_dir.cleanup()

    @staticmethod
    def student(**overrides):
        student = {
            "credits": 10,
            "current_gpa": 3.0,
            "target_gpa": 3.0,
            "failed_credits_term": 0,
            "failed_credits_total": 0,
        }
        student.update(overrides)
        return student

    @staticmethod
    def activity(category, start_time, end_time):
        return {
            "category": category,
            "start_time": start_time,
            "end_time": end_time,
        }

    def test_academic_warning_thresholds_and_priority(self):
        self.assertEqual(
            app.get_academic_warning_level(
                self.student(failed_credits_term=7, failed_credits_total=23)
            ),
            "Không",
        )
        self.assertEqual(
            app.get_academic_warning_level(
                self.student(failed_credits_term=8, failed_credits_total=23)
            ),
            "Mức 1",
        )
        self.assertEqual(
            app.get_academic_warning_level(
                self.student(failed_credits_term=16, failed_credits_total=23)
            ),
            "Mức 2",
        )
        self.assertEqual(
            app.get_academic_warning_level(
                self.student(failed_credits_term=8, failed_credits_total=24)
            ),
            "Mức 3",
        )

    def test_status_rules_cover_red_yellow_and_green(self):
        study_ten = [self.activity("Học", "08:00", "18:00")]
        self.assertEqual(
            app.assess_student(
                self.student(failed_credits_term=8), []
            )[0],
            "Đỏ",
        )
        self.assertEqual(
            app.assess_student(
                self.student(current_gpa=1.99), study_ten
            )[0],
            "Đỏ",
        )
        self.assertEqual(
            app.assess_student(
                self.student(),
                [
                    self.activity("Học", "08:00", "17:00"),
                    self.activity("Làm thêm", "00:00", "16:00"),
                ],
            )[0],
            "Đỏ",
        )
        self.assertEqual(
            app.assess_student(
                self.student(current_gpa=2.0), study_ten
            )[0],
            "Vàng",
        )
        self.assertEqual(
            app.assess_student(
                self.student(), [self.activity("Học", "08:00", "17:00")]
            )[0],
            "Vàng",
        )
        self.assertEqual(
            app.assess_student(
                self.student(),
                study_ten + [self.activity("Hoạt động ngoài giờ", "00:00", "16:00")],
            )[0],
            "Vàng",
        )
        self.assertEqual(
            app.assess_student(self.student(), study_ten)[0],
            "Xanh",
        )

    def test_personal_activities_count_as_outside_hours(self):
        hours = app.weekly_activity_hours(
            [self.activity("Cá nhân", "08:00", "10:00")]
        )

        self.assertEqual(hours["outside"], 2)
        self.assertEqual(hours["study"], 0)

    def test_existing_database_migrates_without_losing_students(self):
        legacy_path = Path(self.temp_dir.name) / "legacy.db"
        connection = sqlite3.connect(legacy_path)
        try:
            connection.execute(
                """
                CREATE TABLE students (
                    student_id TEXT PRIMARY KEY,
                    full_name TEXT NOT NULL,
                    major_code TEXT NOT NULL,
                    credits INTEGER NOT NULL DEFAULT 0,
                    current_gpa REAL NOT NULL DEFAULT 0,
                    target_gpa REAL NOT NULL DEFAULT 0,
                    learning_goal TEXT NOT NULL DEFAULT '',
                    accumulated_credits INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            connection.execute(
                """
                INSERT INTO students
                    (student_id, full_name, major_code, credits, current_gpa,
                     target_gpa, learning_goal, accumulated_credits)
                VALUES ('OLD-001', 'Sinh viên cũ', 'OLD', 12, 3.0, 3.5, 'Mục tiêu', 42)
                """
            )
            connection.commit()
        finally:
            connection.close()

        with patch.object(app, "DATABASE_PATH", legacy_path):
            app.initialize_database()
            app.initialize_database()
            with app.get_connection() as connection:
                student = connection.execute(
                    "SELECT * FROM students WHERE student_id = 'OLD-001'"
                ).fetchone()

        self.assertEqual(student["full_name"], "Sinh viên cũ")
        self.assertEqual(student["accumulated_credits"], 42)
        self.assertEqual(student["failed_credits_term"], 0)
        self.assertEqual(student["failed_credits_total"], 0)

    def test_new_database_does_not_create_accumulated_credits_column(self):
        with app.get_connection() as connection:
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(students)")
            }

        self.assertNotIn("accumulated_credits", columns)

    def test_recurring_conflict_reports_single_activity_in_another_week(self):
        semester_start = date(2026, 9, 7)
        conflicting_date = date(2026, 9, 16)
        occurrence_dates = [
            semester_start + timedelta(days=2 + week * 7)
            for week in range(19)
        ]
        with app.get_connection() as connection:
            connection.execute(
                """
                INSERT INTO students (student_id, full_name, major_code)
                VALUES ('S001', 'Sinh viên kiểm thử', 'CS')
                """
            )
            connection.execute(
                """
                INSERT INTO activities
                    (student_id, activity_date, start_time, end_time, category, title)
                VALUES ('S001', ?, '07:30', '08:00', 'Làm thêm', 'Ca làm')
                """,
                (conflicting_date.isoformat(),),
            )
            conflict = app.find_activity_conflict(
                connection,
                "S001",
                app.RECURRING_ACTIVITY_TYPE,
                None,
                2,
                "06:45",
                "09:00",
                occurrence_dates,
                semester_start,
            )

        self.assertEqual(conflict["activity_date"], conflicting_date.isoformat())
        self.assertEqual(conflict["schedule_kind"], "single")
        self.assertEqual(conflict["title"], "Ca làm")

    def test_recurring_schedule_has_no_conflict_when_database_is_empty(self):
        semester_start = date(2026, 9, 7)
        occurrence_dates = [
            semester_start + timedelta(days=2 + week * 7)
            for week in range(19)
        ]
        with app.get_connection() as connection:
            connection.execute(
                """
                INSERT INTO students (student_id, full_name, major_code)
                VALUES ('S001', 'Sinh viên kiểm thử', 'CS')
                """
            )
            conflict = app.find_activity_conflict(
                connection,
                "S001",
                app.RECURRING_ACTIVITY_TYPE,
                None,
                2,
                "06:45",
                "09:00",
                occurrence_dates,
                semester_start,
            )

        self.assertIsNone(conflict)

    def test_student_registration_links_matching_existing_profile(self):
        with app.get_connection() as connection:
            connection.execute(
                """
                INSERT INTO students (student_id, full_name, major_code)
                VALUES ('S001', 'Sinh viên cũ', 'CS')
                """
            )

        error = app.register_student_account(
            "S001", "  Sinh viên   cũ ", "student-pass-123"
        )

        self.assertIsNone(error)
        account = app.load_account("S001")
        self.assertEqual(account["role"], "student")
        self.assertEqual(account["student_id"], "S001")
        self.assertTrue(
            app.verify_password("student-pass-123", account["password_hash"])
        )

    def test_student_registration_rejects_mismatched_profile_name(self):
        with app.get_connection() as connection:
            connection.execute(
                """
                INSERT INTO students (student_id, full_name, major_code)
                VALUES ('S001', 'Sinh viên cũ', 'CS')
                """
            )

        error = app.register_student_account(
            "S001", "Người khác", "student-pass-123"
        )

        self.assertIn("không khớp", error)
        self.assertIsNone(app.load_account("S001"))

    def test_streamlit_secrets_create_and_sync_advisor_account(self):
        advisor_secrets = {
            "advisor": {"username": "cloud-advisor", "password": "first-pass-123"}
        }
        with patch.object(app.st, "secrets", advisor_secrets):
            self.assertIsNone(app.provision_advisor_from_secrets())

        account = app.load_account("cloud-advisor")
        self.assertEqual(account["role"], "advisor")
        self.assertTrue(app.verify_password("first-pass-123", account["password_hash"]))

        advisor_secrets["advisor"]["password"] = "updated-pass-456"
        with patch.object(app.st, "secrets", advisor_secrets):
            self.assertIsNone(app.provision_advisor_from_secrets())

        account = app.load_account("cloud-advisor")
        self.assertTrue(app.verify_password("updated-pass-456", account["password_hash"]))

    def test_missing_streamlit_advisor_secrets_reports_setup_requirement(self):
        with patch.object(app.st, "secrets", {}):
            message = app.provision_advisor_from_secrets()

        self.assertIn("Streamlit Secrets", message)
        self.assertIsNone(app.load_account("advisor"))


if __name__ == "__main__":
    unittest.main()
