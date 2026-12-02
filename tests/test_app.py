import sqlite3
import tempfile
import unittest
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
                    learning_goal TEXT NOT NULL DEFAULT ''
                )
                """
            )
            connection.execute(
                """
                INSERT INTO students
                    (student_id, full_name, major_code, credits, current_gpa,
                     target_gpa, learning_goal)
                VALUES ('OLD-001', 'Sinh viên cũ', 'OLD', 12, 3.0, 3.5, 'Mục tiêu')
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
        self.assertEqual(student["accumulated_credits"], 0)
        self.assertEqual(student["failed_credits_term"], 0)
        self.assertEqual(student["failed_credits_total"], 0)

    def test_demo_records_and_weekly_schedules_are_idempotent(self):
        self.assertEqual(app.create_demo_students(), 3)
        self.assertEqual(app.create_demo_students(), 0)

        with app.get_connection() as connection:
            student_count = connection.execute(
                "SELECT COUNT(*) FROM students"
            ).fetchone()[0]
            activity_count = connection.execute(
                "SELECT COUNT(*) FROM recurring_activities"
            ).fetchone()[0]

        self.assertEqual(student_count, 3)
        self.assertEqual(activity_count, 15)
        statuses = {
            student["student_id"]: app.assess_student(
                student, app.load_activities(student["student_id"])
            )[0]
            for student in app.load_students()
        }
        self.assertEqual(statuses["DEMO-RED-001"], "Đỏ")
        self.assertEqual(statuses["DEMO-YELLOW-001"], "Vàng")
        self.assertEqual(statuses["DEMO-GREEN-001"], "Xanh")


if __name__ == "__main__":
    unittest.main()
