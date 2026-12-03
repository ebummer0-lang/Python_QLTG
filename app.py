import hashlib
import html
import secrets
import sqlite3
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError


DATABASE_PATH = Path(__file__).with_name("student_planner.db")
PASSWORD_HASH_ITERATIONS = 600_000
ACTIVITY_TYPES = [
    "Học",
    "Học trên giảng đường",
    "Hoạt động ngoài giờ",
    "Làm thêm",
    "Cá nhân",
]
ACTIVITY_FORM_CATEGORIES = ("Học tập", "Làm thêm", "Ngoại khóa", "Cá nhân")
ACTIVITY_FORM_CATEGORY_MAP = {
    "Học tập": "Học",
    "Làm thêm": "Làm thêm",
    "Ngoại khóa": "Hoạt động ngoài giờ",
    "Cá nhân": "Cá nhân",
}
RECURRING_ACTIVITY_TYPE = "Học trên giảng đường"
DEFAULT_WEEK_ONE_START = date(2026, 9, 7)
LEGACY_WEEK_ONE_START = date(2026, 9, 6)
LEGACY_ACTIVITY_TYPES = {
    "Học trên lớp": "Học",
    "Tự học": "Học",
    "Hoạt động khác": "Hoạt động ngoài giờ",
}
ACTIVITY_COLORS = {
    "Học": "study",
    RECURRING_ACTIVITY_TYPE: "study",
    "Hoạt động ngoài giờ": "extracurricular",
    "Làm thêm": "work",
    "Cá nhân": "extracurricular",
}
WEEKDAY_LABELS = (
    "Thứ 2",
    "Thứ 3",
    "Thứ 4",
    "Thứ 5",
    "Thứ 6",
    "Thứ 7",
    "Chủ nhật",
)


def start_of_week(reference_date):
    return reference_date - timedelta(days=reference_date.weekday())


def semester_week_number(reference_date, week_one_start):
    week_number = (reference_date - week_one_start).days // 7 + 1
    return week_number if 1 <= week_number <= 19 else None


@contextmanager
def get_connection():
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database():
    with get_connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS students (
                student_id TEXT PRIMARY KEY,
                full_name TEXT NOT NULL,
                major_code TEXT NOT NULL,
                credits INTEGER NOT NULL DEFAULT 0,
                current_gpa REAL NOT NULL DEFAULT 0,
                target_gpa REAL NOT NULL DEFAULT 0,
                learning_goal TEXT NOT NULL DEFAULT '',
                failed_credits_term INTEGER NOT NULL DEFAULT 0,
                failed_credits_total INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS accounts (
                username TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('student', 'advisor')),
                student_id TEXT UNIQUE REFERENCES students(student_id),
                created_at TEXT NOT NULL,
                CHECK (
                    (role = 'student' AND student_id IS NOT NULL)
                    OR (role = 'advisor' AND student_id IS NULL)
                )
            );
            CREATE TABLE IF NOT EXISTS activities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id TEXT NOT NULL REFERENCES students(student_id),
                activity_date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS advisor_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id TEXT NOT NULL REFERENCES students(student_id),
                message TEXT NOT NULL,
                sent_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS recurring_activities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id TEXT NOT NULL REFERENCES students(student_id),
                weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS semester_settings (
                student_id TEXT PRIMARY KEY REFERENCES students(student_id),
                week_one_start_date TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS app_migrations (
                migration_id TEXT PRIMARY KEY
            );
            """
        )
        student_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(students)")
        }
        credit_columns = {
            "failed_credits_term": "INTEGER NOT NULL DEFAULT 0",
            "failed_credits_total": "INTEGER NOT NULL DEFAULT 0",
        }
        for column, definition in credit_columns.items():
            if column not in student_columns:
                connection.execute(
                    f"ALTER TABLE students ADD COLUMN {column} {definition}"
                )

        migration_id = "week_one_start_2026_09_07"
        migration = connection.execute(
            "SELECT 1 FROM app_migrations WHERE migration_id = ?",
            (migration_id,),
        ).fetchone()
        if migration is None:
            connection.execute(
                """
                UPDATE semester_settings
                SET week_one_start_date = ?
                WHERE week_one_start_date = ?
                """,
                (
                    DEFAULT_WEEK_ONE_START.isoformat(),
                    LEGACY_WEEK_ONE_START.isoformat(),
                ),
            )
            connection.execute(
                "INSERT INTO app_migrations (migration_id) VALUES (?)",
                (migration_id,),
            )

        activity_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(activities)")
        }
        if "activity_date" not in activity_columns:
            connection.execute(
                """
                INSERT INTO recurring_activities
                    (student_id, weekday, start_time, end_time, category, title)
                SELECT old.student_id, old.weekday, old.start_time,
                    old.end_time, old.category, old.title
                FROM activities
                AS old
                WHERE NOT EXISTS (
                    SELECT 1 FROM recurring_activities AS recurring
                    WHERE recurring.student_id = old.student_id
                        AND recurring.weekday = old.weekday
                        AND recurring.start_time = old.start_time
                        AND recurring.end_time = old.end_time
                        AND recurring.category = old.category
                        AND recurring.title = old.title
                )
                """
            )
            connection.execute(
                "DROP TABLE activities"
            )
            connection.execute(
                """
                CREATE TABLE activities (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id TEXT NOT NULL REFERENCES students(student_id),
                    activity_date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    category TEXT NOT NULL,
                    title TEXT NOT NULL
                )
                """
            )


def load_students():
    with get_connection() as connection:
        return connection.execute(
            "SELECT * FROM students ORDER BY full_name"
        ).fetchall()


def load_student(student_id):
    with get_connection() as connection:
        return connection.execute(
            "SELECT * FROM students WHERE student_id = ?", (student_id,)
        ).fetchone()


def load_account(username):
    with get_connection() as connection:
        return connection.execute(
            "SELECT * FROM accounts WHERE username = ?", (username,)
        ).fetchone()


def hash_password(password):
    salt = secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_HASH_ITERATIONS,
    )
    return (
        f"pbkdf2_sha256${PASSWORD_HASH_ITERATIONS}"
        f"${salt.hex()}${password_hash.hex()}"
    )


def verify_password(password, encoded_hash):
    try:
        algorithm, iterations, salt_hex, hash_hex = encoded_hash.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        iterations = int(iterations)
        if not 100_000 <= iterations <= 1_000_000:
            return False
        expected_hash = bytes.fromhex(hash_hex)
        actual_hash = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            iterations,
        )
    except (AttributeError, TypeError, ValueError):
        return False
    return secrets.compare_digest(actual_hash, expected_hash)


def register_student_account(student_id, full_name, password, profile=None):
    student_id = student_id.strip()
    full_name = " ".join(full_name.split())
    if not student_id or not full_name:
        return "Vui lòng nhập MSSV và họ tên."
    if len(password) < 8:
        return "Mật khẩu phải có ít nhất 8 ký tự."
    if profile is not None and not profile["major_code"].strip():
        return "Vui lòng nhập mã ngành."

    password_hash = hash_password(password)
    try:
        with get_connection() as connection:
            if connection.execute(
                "SELECT 1 FROM accounts WHERE username = ?", (student_id,)
            ).fetchone():
                return "MSSV này đã có tài khoản."

            existing_student = connection.execute(
                "SELECT full_name FROM students WHERE student_id = ?",
                (student_id,),
            ).fetchone()
            if profile is None:
                if existing_student is None:
                    return "Không tìm thấy hồ sơ. Hãy chọn tạo hồ sơ mới."
                if " ".join(existing_student["full_name"].split()).casefold() != (
                    full_name.casefold()
                ):
                    return "MSSV và họ tên không khớp với hồ sơ hiện có."
                linked_account = connection.execute(
                    "SELECT 1 FROM accounts WHERE student_id = ?",
                    (student_id,),
                ).fetchone()
                if linked_account:
                    return "Hồ sơ này đã được liên kết với một tài khoản."
            else:
                if existing_student is not None:
                    return "MSSV đã có hồ sơ. Hãy chọn liên kết hồ sơ hiện có."
                connection.execute(
                    """
                    INSERT INTO students
                        (student_id, full_name, major_code, credits, current_gpa,
                         target_gpa, learning_goal, failed_credits_term,
                         failed_credits_total)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        student_id,
                        full_name,
                        profile["major_code"].strip(),
                        profile["credits"],
                        profile["current_gpa"],
                        profile["target_gpa"],
                        profile["learning_goal"].strip(),
                        profile["failed_credits_term"],
                        profile["failed_credits_total"],
                    ),
                )

            connection.execute(
                """
                INSERT INTO accounts
                    (username, password_hash, role, student_id, created_at)
                VALUES (?, ?, 'student', ?, ?)
                """,
                (
                    student_id,
                    password_hash,
                    student_id,
                    datetime.now().astimezone().isoformat(timespec="seconds"),
                ),
            )
    except sqlite3.IntegrityError:
        return "Không thể tạo tài khoản: MSSV này đã được đăng ký hoặc liên kết."
    return None


def create_advisor_account(username, password):
    username = username.strip()
    if not username:
        return "Vui lòng nhập tên đăng nhập cố vấn."
    if len(password) < 8:
        return "Mật khẩu phải có ít nhất 8 ký tự."

    try:
        with get_connection() as connection:
            connection.execute(
                """
                INSERT INTO accounts
                    (username, password_hash, role, student_id, created_at)
                VALUES (?, ?, 'advisor', NULL, ?)
                """,
                (
                    username,
                    hash_password(password),
                    datetime.now().astimezone().isoformat(timespec="seconds"),
                ),
            )
    except sqlite3.IntegrityError:
        return "Tên đăng nhập này đã tồn tại."
    return None


def ensure_advisor_account(username, password):
    username = username.strip()
    if not username:
        return "Vui lòng cấu hình tên đăng nhập cố vấn."
    if len(password) < 8:
        return "Mật khẩu cố vấn phải có ít nhất 8 ký tự."

    with get_connection() as connection:
        account = connection.execute(
            "SELECT role, password_hash FROM accounts WHERE username = ?",
            (username,),
        ).fetchone()
        if account is not None and account["role"] != "advisor":
            return "Tên đăng nhập đã được sử dụng bởi tài khoản không phải cố vấn."
        if account is not None and verify_password(
            password, account["password_hash"]
        ):
            return None

        password_hash = hash_password(password)
        if account is None:
            connection.execute(
                """
                INSERT INTO accounts
                    (username, password_hash, role, student_id, created_at)
                VALUES (?, ?, 'advisor', NULL, ?)
                """,
                (
                    username,
                    password_hash,
                    datetime.now().astimezone().isoformat(timespec="seconds"),
                ),
            )
        else:
            connection.execute(
                """
                UPDATE accounts SET password_hash = ?
                WHERE username = ? AND role = 'advisor'
                """,
                (password_hash, username),
            )
    return None


def provision_advisor_from_secrets():
    try:
        advisor_secrets = st.secrets["advisor"]
    except StreamlitSecretNotFoundError:
        advisor_secrets = None
    except KeyError:
        advisor_secrets = None

    if advisor_secrets is None:
        with get_connection() as connection:
            account_exists = connection.execute(
                "SELECT 1 FROM accounts WHERE role = 'advisor' LIMIT 1"
            ).fetchone()
        if account_exists:
            return None
        return (
            "Chưa có tài khoản cố vấn trên môi trường này. "
            "Hãy cấu hình [advisor] trong Streamlit Secrets."
        )

    if not isinstance(advisor_secrets, Mapping):
        return "Cấu hình advisor trong Streamlit Secrets không hợp lệ."

    username = advisor_secrets.get("username")
    password = advisor_secrets.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        return "Streamlit Secrets cần có advisor.username và advisor.password."

    return ensure_advisor_account(username, password)


def find_activity_conflict(
    connection,
    student_id,
    category,
    activity_date,
    weekday,
    start_time,
    end_time,
    occurrence_dates,
    semester_start,
):
    if category == RECURRING_ACTIVITY_TYPE:
        conflict = connection.execute(
            """
            SELECT title, start_time, end_time, weekday,
                NULL AS activity_date, 'recurring' AS schedule_kind
            FROM recurring_activities
            WHERE student_id = ? AND weekday = ?
                AND start_time < ? AND end_time > ?
            LIMIT 1
            """,
            (student_id, weekday, end_time, start_time),
        ).fetchone()
        if conflict:
            return conflict

        for occurrence_date in occurrence_dates:
            conflict = connection.execute(
                """
                SELECT title, start_time, end_time, NULL AS weekday,
                    activity_date, 'single' AS schedule_kind
                FROM activities
                WHERE student_id = ? AND activity_date = ?
                    AND start_time < ? AND end_time > ?
                LIMIT 1
                """,
                (student_id, occurrence_date.isoformat(), end_time, start_time),
            ).fetchone()
            if conflict:
                return conflict
        return None

    conflict = connection.execute(
        """
        SELECT title, start_time, end_time, NULL AS weekday,
            activity_date, 'single' AS schedule_kind
        FROM activities
        WHERE student_id = ? AND activity_date = ?
            AND start_time < ? AND end_time > ?
        LIMIT 1
        """,
        (student_id, activity_date.isoformat(), end_time, start_time),
    ).fetchone()
    if (
        conflict
        or semester_start is None
        or semester_week_number(activity_date, semester_start) is None
    ):
        return conflict

    return connection.execute(
        """
        SELECT title, start_time, end_time, weekday,
            NULL AS activity_date, 'recurring' AS schedule_kind
        FROM recurring_activities
        WHERE student_id = ? AND weekday = ?
            AND start_time < ? AND end_time > ?
        LIMIT 1
        """,
        (
            student_id,
            activity_date.weekday(),
            end_time,
            start_time,
        ),
    ).fetchone()


def load_activities(student_id, start_date=None, end_date=None):
    if start_date is None and end_date is None:
        start_date = start_of_week(date.today())
        end_date = start_date + timedelta(days=6)
    elif start_date is None or end_date is None:
        raise ValueError("start_date and end_date must be provided together")

    with get_connection() as connection:
        activities = [
            dict(
                activity,
                schedule_kind="single",
                weekday=date.fromisoformat(activity["activity_date"]).weekday(),
            )
            for activity in connection.execute(
                """
                SELECT * FROM activities
                WHERE student_id = ? AND activity_date BETWEEN ? AND ?
                """,
                (student_id, start_date.isoformat(), end_date.isoformat()),
            ).fetchall()
        ]
        semester_settings = connection.execute(
            """
            SELECT week_one_start_date FROM semester_settings
            WHERE student_id = ?
            """,
            (student_id,),
        ).fetchone()
        recurring_activities = connection.execute(
            """
            SELECT * FROM recurring_activities
            WHERE student_id = ?
            """,
            (student_id,),
        ).fetchall()

    if semester_settings:
        week_one_start = date.fromisoformat(
            semester_settings["week_one_start_date"]
        )
        for day_offset in range((end_date - start_date).days + 1):
            activity_date = start_date + timedelta(days=day_offset)
            semester_week = (activity_date - week_one_start).days // 7 + 1
            if not 1 <= semester_week <= 19:
                continue
            weekday = activity_date.weekday()
            for recurring in recurring_activities:
                if recurring["weekday"] == weekday:
                    activities.append(
                        {
                            "id": recurring["id"],
                            "student_id": student_id,
                            "activity_date": activity_date.isoformat(),
                            "start_time": recurring["start_time"],
                            "end_time": recurring["end_time"],
                            "category": recurring["category"],
                            "title": recurring["title"],
                            "schedule_kind": "recurring",
                            "weekday": recurring["weekday"],
                        }
                    )

    return sorted(
        activities, key=lambda activity: (activity["activity_date"], activity["start_time"])
    )


def load_semester_start_date(student_id):
    with get_connection() as connection:
        settings = connection.execute(
            """
            SELECT week_one_start_date FROM semester_settings
            WHERE student_id = ?
            """,
            (student_id,),
        ).fetchone()
    if settings:
        return date.fromisoformat(settings["week_one_start_date"])
    return None


def save_semester_start_date(student_id, week_one_start_date):
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO semester_settings (student_id, week_one_start_date)
            VALUES (?, ?)
            ON CONFLICT(student_id) DO UPDATE SET
                week_one_start_date = excluded.week_one_start_date
            """,
            (student_id, week_one_start_date.isoformat()),
        )


def load_advisor_messages(student_id, limit=20):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT message, sent_at FROM advisor_messages
            WHERE student_id = ?
            ORDER BY sent_at DESC, id DESC
            LIMIT ?
            """,
            (student_id, limit),
        ).fetchall()


def send_advisor_message(student_id, message):
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO advisor_messages (student_id, message, sent_at)
            VALUES (?, ?, ?)
            """,
            (
                student_id,
                message,
                datetime.now().astimezone().isoformat(timespec="seconds"),
            ),
        )


def render_student_messages(student):
    messages = load_advisor_messages(student["student_id"])
    st.subheader("Tin nhắn từ cố vấn học tập")
    if not messages:
        st.info("Bạn chưa có tin nhắn nào từ cố vấn học tập.")
        return

    for item in messages:
        sent_at = datetime.fromisoformat(item["sent_at"])
        with st.container(border=True):
            st.caption(f"Cố vấn học tập · {sent_at:%d/%m/%Y %H:%M}")
            st.write(item["message"])


def hours_between(start_time, end_time):
    start = datetime.strptime(start_time, "%H:%M")
    end = datetime.strptime(end_time, "%H:%M")
    return (end - start).total_seconds() / 3600


def get_academic_warning_level(student):
    if student["failed_credits_total"] >= 24:
        return "Mức 3"
    if student["failed_credits_term"] >= 16:
        return "Mức 2"
    if student["failed_credits_term"] >= 8:
        return "Mức 1"
    return "Không"


def weekly_activity_hours(activities, period_days=7):
    if period_days <= 0:
        raise ValueError("period_days must be greater than zero")

    study_hours = sum(
        hours_between(item["start_time"], item["end_time"])
        for item in activities
        if item["category"] in (
            "Học",
            "Học trên lớp",
            "Tự học",
            RECURRING_ACTIVITY_TYPE,
        )
    )
    outside_hours = sum(
        hours_between(item["start_time"], item["end_time"])
        for item in activities
        if item["category"] in ("Hoạt động ngoài giờ", "Cá nhân")
    )
    work_hours = sum(
        hours_between(item["start_time"], item["end_time"])
        for item in activities
        if item["category"] == "Làm thêm"
    )
    total_hours = sum(
        hours_between(item["start_time"], item["end_time"])
        for item in activities
    )
    weekly_factor = 7 / period_days
    return {
        "study": study_hours * weekly_factor,
        "outside": outside_hours * weekly_factor,
        "work": work_hours * weekly_factor,
        "total": total_hours * weekly_factor,
    }


def assess_student(student, activities, period_days=7):
    hours = weekly_activity_hours(activities, period_days)
    warning_level = get_academic_warning_level(student)
    study_is_insufficient = hours["study"] < student["credits"]
    outside_and_work_hours = hours["outside"] + hours["work"]
    outside_and_work_are_high = outside_and_work_hours > 15
    gpa = student["current_gpa"]

    if (
        warning_level != "Không"
        or gpa < 2.0
        or (outside_and_work_are_high and study_is_insufficient)
    ):
        status = "Đỏ"
    elif gpa < 2.5 or study_is_insufficient or outside_and_work_are_high:
        status = "Vàng"
    else:
        status = "Xanh"

    warnings = []
    if warning_level != "Không":
        warnings.append(
            f"Cảnh báo học tập {warning_level}: "
            f"nợ {student['failed_credits_term']} tín chỉ trong kỳ, "
            f"{student['failed_credits_total']} tín chỉ từ đầu khóa."
        )
    if gpa < 2.0:
        warnings.append("Điểm trung bình dưới 2.0; nên trao đổi với cố vấn và tăng giờ tự học.")
    elif gpa < 2.5:
        warnings.append("GPA dưới 2.5; hãy theo dõi kết quả và trao đổi kế hoạch học tập.")
    if outside_and_work_are_high:
        warnings.append(
            f"Tổng giờ làm thêm và hoạt động ngoài giờ là "
            f"{outside_and_work_hours:.1f} giờ/tuần; hãy cân nhắc giảm tải."
        )
    if study_is_insufficient:
        warnings.append(
            "Thời gian học dưới 1 giờ/tuần cho mỗi tín chỉ đăng ký; "
            "hãy sắp xếp thêm giờ học."
        )
    if student["target_gpa"] > student["current_gpa"]:
        warnings.append(
            f"Mục tiêu GPA {student['target_gpa']:.2f} cao hơn hiện tại "
            f"{student['current_gpa']:.2f}; hãy chia mục tiêu thành các mốc nhỏ."
        )
    if not warnings:
        warnings.append("Lịch hiện tại tương đối cân bằng; tiếp tục theo dõi tiến độ.")

    return status, hours["study"], hours["work"], hours["total"], warnings


def render_auth_page():
    st.title("Quản lý thời gian học tập")
    student_tab, registration_tab, advisor_tab = st.tabs(
        ["Sinh viên", "Đăng ký sinh viên", "Cố vấn học tập"]
    )

    with student_tab:
        with st.form("student_login_form"):
            student_username = st.text_input("Mã số sinh viên (MSSV)")
            student_password = st.text_input(
                "Mật khẩu", type="password", key="student_login_password"
            )
            student_login_submitted = st.form_submit_button("Đăng nhập")

        if student_login_submitted:
            account = load_account(student_username.strip())
            if (
                account is None
                or account["role"] != "student"
                or not verify_password(
                    student_password, account["password_hash"]
                )
            ):
                st.error("Mã số sinh viên hoặc mật khẩu không đúng.")
            else:
                st.session_state["authenticated_username"] = account["username"]
                st.rerun()

    with registration_tab:
        st.caption(
            "Bạn có thể liên kết hồ sơ hiện có bằng MSSV và họ tên, "
            "hoặc tạo hồ sơ mới."
        )
        profile_mode = st.radio(
            "Hồ sơ sinh viên",
            ["Liên kết hồ sơ hiện có", "Tạo hồ sơ mới"],
            horizontal=True,
            key="student_registration_mode",
        )
        with st.form("student_account_registration"):
            full_name = st.text_input("Họ và tên")
            student_id = st.text_input("Mã số sinh viên (MSSV)")
            profile = None
            if profile_mode == "Tạo hồ sơ mới":
                major_code = st.text_input("Mã ngành")
                credits = st.number_input(
                    "Tín chỉ đăng ký trong kỳ",
                    min_value=0,
                    max_value=60,
                    step=1,
                )
                failed_credits_term = st.number_input(
                    "Tín chỉ không đạt trong kỳ",
                    min_value=0,
                    max_value=60,
                    step=1,
                )
                failed_credits_total = st.number_input(
                    "Tổng tín chỉ không đạt từ đầu khóa",
                    min_value=0,
                    max_value=300,
                    step=1,
                )
                current_gpa = st.number_input(
                    "GPA hiện tại (thang 4)",
                    min_value=0.0,
                    max_value=4.0,
                    step=0.01,
                )
                target_gpa = st.number_input(
                    "GPA mục tiêu (thang 4)",
                    min_value=0.0,
                    max_value=4.0,
                    step=0.01,
                )
                learning_goal = st.text_area("Mục tiêu học tập")
                profile = {
                    "major_code": major_code,
                    "credits": credits,
                    "failed_credits_term": failed_credits_term,
                    "failed_credits_total": failed_credits_total,
                    "current_gpa": current_gpa,
                    "target_gpa": target_gpa,
                    "learning_goal": learning_goal,
                }
            password = st.text_input(
                "Mật khẩu (ít nhất 8 ký tự)",
                type="password",
                key="student_registration_password",
            )
            password_confirmation = st.text_input(
                "Nhập lại mật khẩu",
                type="password",
                key="student_registration_password_confirmation",
            )
            registration_submitted = st.form_submit_button("Đăng ký")

        if registration_submitted:
            if not full_name.strip() or not student_id.strip():
                st.error("Vui lòng nhập họ tên và MSSV.")
            elif password != password_confirmation:
                st.error("Hai mật khẩu không khớp.")
            else:
                error = register_student_account(
                    student_id,
                    full_name,
                    password,
                    profile,
                )
                if error:
                    st.error(error)
                else:
                    st.session_state["authenticated_username"] = (
                        student_id.strip()
                    )
                    st.rerun()

    with advisor_tab:
        with st.form("advisor_login_form"):
            advisor_username = st.text_input("Tên đăng nhập")
            advisor_password = st.text_input(
                "Mật khẩu", type="password", key="advisor_login_password"
            )
            advisor_login_submitted = st.form_submit_button("Đăng nhập")

        if advisor_login_submitted:
            account = load_account(advisor_username.strip())
            if (
                account is None
                or account["role"] != "advisor"
                or not verify_password(
                    advisor_password, account["password_hash"]
                )
            ):
                st.error("Tên đăng nhập hoặc mật khẩu không đúng.")
            else:
                st.session_state["authenticated_username"] = account["username"]
                st.rerun()


def render_schedule(student):
    st.subheader("Thêm hoạt động mới")
    category = st.pills(
        "Chọn loại hoạt động",
        ACTIVITY_FORM_CATEGORIES,
        selection_mode="single",
        default="Học tập",
        required=True,
        key=f"activity_category_pills_{student['student_id']}",
    )
    recurring_key = f"activity_recurring_{student['student_id']}"
    if category == "Học tập":
        recurring = st.checkbox(
            "Lịch học cố định mỗi tuần trong học kỳ",
            key=recurring_key,
        )
    else:
        st.session_state[recurring_key] = False
        recurring = False

    with st.form("add_activity", clear_on_submit=True):
        title_label = (
            "Tên môn học / hoạt động"
            if category == "Học tập"
            else "Tên hoạt động"
        )
        title = st.text_input(title_label, placeholder="Nhập tên hoạt động")
        date_time_columns = st.columns(3)
        if recurring:
            weekday = WEEKDAY_LABELS.index(
                date_time_columns[0].selectbox(
                    "Ngày học",
                    WEEKDAY_LABELS,
                    key=f"activity_weekday_{student['student_id']}",
                )
            )
            activity_date = None
        else:
            weekday = None
            activity_date = date_time_columns[0].date_input(
                "Ngày hoạt động",
                key=f"activity_date_{student['student_id']}",
            )
        start = date_time_columns[1].time_input(
            "Bắt đầu", value=time(8, 0), step=timedelta(minutes=30)
        )
        end = date_time_columns[2].time_input(
            "Kết thúc", value=time(9, 0), step=timedelta(minutes=30)
        )
        submit_columns = st.columns([1.5, 1])
        submitted = submit_columns[1].form_submit_button(
            "Lưu hoạt động vào lịch",
            type="primary",
            width="stretch",
        )

    if submitted:
        if not title.strip():
            st.error("Vui lòng nhập tên môn học hoặc hoạt động.")
            return
        if end <= start:
            st.error("Giờ kết thúc phải sau giờ bắt đầu trong cùng ngày.")
            return

        stored_category = (
            RECURRING_ACTIVITY_TYPE
            if recurring
            else ACTIVITY_FORM_CATEGORY_MAP[category]
        )
        semester_start = load_semester_start_date(student["student_id"])
        if recurring and semester_start is None:
            st.error("Vui lòng thiết lập ngày bắt đầu tuần 1 của học kỳ trước.")
            return

        if recurring:
            week_one_weekday = semester_start.weekday()
            first_offset = (weekday - week_one_weekday) % 7
            occurrence_dates = [
                semester_start + timedelta(days=first_offset + week * 7)
                for week in range(19)
            ]
        else:
            occurrence_dates = []

        with get_connection() as connection:
            conflict = find_activity_conflict(
                connection,
                student["student_id"],
                stored_category,
                activity_date,
                weekday,
                start.strftime("%H:%M"),
                end.strftime("%H:%M"),
                occurrence_dates,
                semester_start,
            )
            if conflict:
                if conflict["schedule_kind"] == "recurring":
                    conflict_when = (
                        f"{WEEKDAY_LABELS[conflict['weekday']]} hằng tuần"
                    )
                else:
                    conflict_date = date.fromisoformat(conflict["activity_date"])
                    conflict_when = (
                        f"{WEEKDAY_LABELS[conflict_date.weekday()]} "
                        f"{conflict_date:%d/%m/%Y}"
                    )
                st.error(
                    "Hoạt động bị trùng giờ với lịch "
                    f"{conflict_when} "
                    f"({conflict['start_time']}–{conflict['end_time']})."
                )
                return
            if recurring:
                connection.execute(
                    """
                    INSERT INTO recurring_activities
                        (student_id, weekday, start_time, end_time, category, title)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        student["student_id"],
                        weekday,
                        start.strftime("%H:%M"),
                        end.strftime("%H:%M"),
                        stored_category,
                        title.strip(),
                    ),
                )
            else:
                connection.execute(
                    """
                    INSERT INTO activities
                        (student_id, activity_date, start_time, end_time, category, title)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        student["student_id"],
                        activity_date.isoformat(),
                        start.strftime("%H:%M"),
                        end.strftime("%H:%M"),
                        stored_category,
                        title.strip(),
                    ),
                )
        if recurring:
            st.success("Đã thêm thời khóa biểu cố định cho 19 tuần của học kỳ.")
        else:
            st.success("Đã thêm hoạt động vào lịch.")
        st.rerun()


def render_activity_card(activity, show_time=True):
    category = LEGACY_ACTIVITY_TYPES.get(activity["category"], activity["category"])
    color = ACTIVITY_COLORS.get(category, "extracurricular")
    with st.container(
        key=(
            f"schedule-{color}-{activity['schedule_kind']}-{activity['id']}"
        ),
        border=True,
    ):
        if show_time:
            st.markdown(f"**{activity['start_time']} – {activity['end_time']}**")
        st.text(activity["title"])
        if show_time:
            st.caption(category)


def render_week_calendar(start_date, activities):
    start_minutes = min(
        [8 * 60]
        + [
            datetime.strptime(item["start_time"], "%H:%M").hour * 60
            for item in activities
        ]
    )
    end_minutes = max(
        [18 * 60]
        + [
            datetime.strptime(item["end_time"], "%H:%M").hour * 60
            + datetime.strptime(item["end_time"], "%H:%M").minute
            for item in activities
        ]
    )
    start_hour = start_minutes // 60
    end_hour = min(24, (end_minutes + 59) // 60)
    if end_hour <= start_hour:
        end_hour = min(24, start_hour + 1)
    pixels_per_hour = 52
    calendar_height = (end_hour - start_hour) * pixels_per_hour
    weekday_short = WEEKDAY_LABELS
    header_cells = [
        '<div class="calendar-heading calendar-time-heading"></div>'
    ]
    day_columns = []
    for weekday_index, weekday in enumerate(weekday_short):
        day_date = start_date + timedelta(days=weekday_index)
        today_class = " is-today" if day_date == date.today() else ""
        header_cells.append(
            f'<div class="calendar-heading{today_class}">'
            f'<span class="calendar-weekday">{html.escape(weekday)}</span>'
            f'<span class="calendar-date{today_class}">'
            f'{day_date.strftime("%d/%m")}</span></div>'
        )

        day_events = []
        for activity in activities:
            if activity["weekday"] != weekday_index:
                continue
            category = LEGACY_ACTIVITY_TYPES.get(
                activity["category"], activity["category"]
            )
            color = ACTIVITY_COLORS.get(category, "extracurricular")
            start = datetime.strptime(activity["start_time"], "%H:%M")
            end = datetime.strptime(activity["end_time"], "%H:%M")
            top = (
                (start.hour * 60 + start.minute - start_hour * 60)
                * pixels_per_hour
                / 60
            )
            height = max(
                28,
                (end - start).total_seconds() / 3600 * pixels_per_hour - 4,
            )
            title = html.escape(activity["title"])
            start_label = html.escape(activity["start_time"])
            end_label = html.escape(activity["end_time"])
            day_events.append(
                f'<div class="calendar-event {color}" '
                f'style="top:{top:.1f}px;height:{height:.1f}px">'
                f'<strong>{title}</strong>'
                f'<span>{start_label} – {end_label}</span></div>'
            )

        day_columns.append(
            '<div class="calendar-day">'
            f'{"".join(day_events)}</div>'
        )

    time_labels = "".join(
        f'<span class="calendar-hour-label" style="top:{(hour - start_hour) * pixels_per_hour}px">'
        f"{hour:02d}:00</span>"
        for hour in range(start_hour, end_hour + 1)
    )
    activity_columns = "".join(day_columns)
    calendar_html = f"""
        <style>
        .week-calendar {{
            --line: #e2e8eb;
            --ink: #203541;
            --muted: #748697;
            overflow-x: auto;
            border-bottom: 1px solid var(--line);
            background: #fff;
            color: var(--ink);
            font-family: inherit;
        }}
        .calendar-grid {{
            display: grid;
            grid-template-columns: 48px repeat(7, minmax(100px, 1fr));
            min-width: 800px;
        }}
        .calendar-heading {{
            height: 62px;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            gap: 4px;
            border-bottom: 1px solid var(--line);
            color: var(--muted);
            font-size: 11px;
        }}
        .calendar-heading {{ background: #fff7f8; }}
        .calendar-weekday {{ white-space: nowrap; }}
        .calendar-heading.is-today {{ background: #ffe4ea; color: #b83255; }}
        .calendar-date {{
            display: flex;
            align-items: center;
            justify-content: center;
            width: 24px;
            height: 24px;
            border-radius: 50%;
            font-size: 11px;
        }}
        .calendar-date.is-today {{
            background: #f05d76;
            color: #fff;
            font-weight: 700;
        }}
        .calendar-time-axis {{
            position: relative;
            height: {calendar_height}px;
        }}
        .calendar-hour-label {{
            position: absolute;
            right: 7px;
            color: var(--muted);
            font-size: 10px;
            line-height: 16px;
            white-space: nowrap;
        }}
        .calendar-day {{
            position: relative;
            height: {calendar_height}px;
            border-left: 1px solid var(--line);
            background-image: repeating-linear-gradient(
                to bottom,
                transparent 0,
                transparent {pixels_per_hour - 1}px,
                var(--line) {pixels_per_hour - 1}px,
                var(--line) {pixels_per_hour}px
            );
        }}
        .calendar-event {{
            position: absolute;
            z-index: 1;
            left: 4px;
            right: 4px;
            box-sizing: border-box;
            display: flex;
            flex-direction: column;
            gap: 4px;
            overflow: hidden;
            padding: 6px 6px 4px;
            border-left: 3px solid;
            border-radius: 5px;
            font-size: 10px;
            line-height: 1.3;
        }}
        .calendar-event strong {{
            overflow: hidden;
            font-size: 10px;
            font-weight: 650;
            text-overflow: ellipsis;
        }}
        .calendar-event span {{
            font-size: 9px;
            white-space: nowrap;
        }}
        .calendar-event.study {{ border-color: #138878; background: #e8f5f1; color: #087c70; }}
        .calendar-event.work {{ border-color: #b47420; background: #fff3df; color: #965b12; }}
        .calendar-event.extracurricular {{ border-color: #537bc0; background: #eaf0fc; color: #3e68ae; }}
        .calendar-legend {{
            display: flex;
            flex-wrap: wrap;
            gap: 28px;
            padding: 16px 4px 8px;
            color: var(--muted);
            font-size: 11px;
        }}
        .calendar-legend-item {{ display: flex; align-items: center; gap: 7px; }}
        .calendar-legend-dot {{ width: 8px; height: 8px; border-radius: 2px; }}
        .calendar-legend-dot.study {{ background: #138878; }}
        .calendar-legend-dot.work {{ background: #d09537; }}
        .calendar-legend-dot.extracurricular {{ background: #537bc0; }}
        @media (max-width: 700px) {{
            .calendar-grid {{ grid-template-columns: 42px repeat(7, minmax(90px, 1fr)); }}
        }}
        </style>
        <div class="week-calendar">
          <div class="calendar-grid">
            {"".join(header_cells)}
            <div class="calendar-time-axis">{time_labels}</div>
            {activity_columns}
          </div>
          <div class="calendar-legend">
            <span class="calendar-legend-item"><i class="calendar-legend-dot study"></i>Học tập</span>
            <span class="calendar-legend-item"><i class="calendar-legend-dot work"></i>Làm thêm</span>
            <span class="calendar-legend-item"><i class="calendar-legend-dot extracurricular"></i>Ngoại khóa</span>
          </div>
        </div>
    """
    st.markdown(calendar_html, unsafe_allow_html=True)


def render_schedule_list(
    student,
    activities=None,
    start_date=None,
    reference_key=None,
    reference_date=None,
):
    if start_date is None:
        start_date = start_of_week(date.today())
    if reference_key is None:
        reference_key = f"reference_{student['student_id']}"
    if reference_date is None:
        reference_date = st.session_state.get(reference_key, date.today())
    if activities is None:
        activities = load_activities(
            student["student_id"], start_date, start_date + timedelta(days=6)
        )
    controls = st.columns([0.6, 0.6, 3.8, 1], vertical_alignment="center")
    if controls[0].button("‹", key=f"calendar_previous_{student['student_id']}"):
        st.session_state[reference_key] = reference_date - timedelta(days=7)
        st.rerun()
    if controls[1].button("›", key=f"calendar_next_{student['student_id']}"):
        st.session_state[reference_key] = reference_date + timedelta(days=7)
        st.rerun()
    controls[2].markdown("**Thời khóa biểu trong tuần**")
    if controls[3].button("Tuần này", key=f"calendar_today_{student['student_id']}"):
        st.session_state[reference_key] = date.today()
        st.rerun()
    render_week_calendar(start_date, activities)
    if not activities:
        st.info("Chưa có hoạt động nào trong tuần.")
        return activities

    activity_options = {}
    for item in activities:
        prefix = (
            "Học kỳ · "
            if item["schedule_kind"] == "recurring"
            else ""
        )
        label = (
            f"{prefix}{WEEKDAY_LABELS[item['weekday']]} · "
            f"{item['start_time']} · {item['title']} · #{item['id']}"
        )
        activity_options[label] = item
    with st.expander("Quản lý hoạt động"):
        selected = st.selectbox(
            "Chọn hoạt động cần sửa hoặc xóa",
            list(activity_options),
            key=f"manage_activity_{student['student_id']}",
        )
        activity = activity_options[selected]
        schedule_kind = activity["schedule_kind"]
        activity_id = activity["id"]
        edit_key = f"{student['student_id']}_{schedule_kind}_{activity_id}"

        with st.form(f"edit_activity_{edit_key}"):
            title = st.text_input("Tên môn học / hoạt động", value=activity["title"])
            if schedule_kind == "recurring":
                recurring_category = LEGACY_ACTIVITY_TYPES.get(
                    activity["category"], activity["category"]
                )
                st.caption(f"Loại hoạt động: {recurring_category}")
                weekday = WEEKDAY_LABELS.index(
                    st.selectbox(
                        "Ngày học",
                        WEEKDAY_LABELS,
                        index=activity["weekday"],
                        key=f"edit_weekday_{edit_key}",
                    )
                )
                activity_date = None
                category = RECURRING_ACTIVITY_TYPE
            else:
                category_options = [
                    item
                    for item in ACTIVITY_TYPES
                    if item != RECURRING_ACTIVITY_TYPE
                ]
                current_category = LEGACY_ACTIVITY_TYPES.get(
                    activity["category"], activity["category"]
                )
                category = st.selectbox(
                    "Loại hoạt động",
                    category_options,
                    index=category_options.index(current_category),
                    key=f"edit_category_{edit_key}",
                )
                activity_date = st.date_input(
                    "Ngày hoạt động",
                    value=date.fromisoformat(activity["activity_date"]),
                    key=f"edit_date_{edit_key}",
                )
                weekday = None
            time_columns = st.columns(2)
            start = time_columns[0].time_input(
                "Bắt đầu",
                value=datetime.strptime(activity["start_time"], "%H:%M").time(),
                step=timedelta(minutes=30),
                key=f"edit_start_{edit_key}",
            )
            end = time_columns[1].time_input(
                "Kết thúc",
                value=datetime.strptime(activity["end_time"], "%H:%M").time(),
                step=timedelta(minutes=30),
                key=f"edit_end_{edit_key}",
            )
            save_edit = st.form_submit_button("Lưu chỉnh sửa")

        if save_edit:
            if not title.strip():
                st.error("Vui lòng nhập tên môn học hoặc hoạt động.")
            elif end <= start:
                st.error("Giờ kết thúc phải sau giờ bắt đầu trong cùng ngày.")
            else:
                start_value = start.strftime("%H:%M")
                end_value = end.strftime("%H:%M")
                with get_connection() as connection:
                    if schedule_kind == "recurring":
                        connection.execute(
                            """
                            UPDATE recurring_activities
                            SET weekday = ?, start_time = ?, end_time = ?, title = ?
                            WHERE id = ? AND student_id = ?
                            """,
                            (
                                weekday,
                                start_value,
                                end_value,
                                title.strip(),
                                activity_id,
                                student["student_id"],
                            ),
                        )
                    else:
                        connection.execute(
                            """
                            UPDATE activities
                            SET activity_date = ?, start_time = ?, end_time = ?,
                                category = ?, title = ?
                            WHERE id = ? AND student_id = ?
                            """,
                            (
                                activity_date.isoformat(),
                                start_value,
                                end_value,
                                category,
                                title.strip(),
                                activity_id,
                                student["student_id"],
                            ),
                        )
                st.success("Đã cập nhật hoạt động.")
                st.rerun()

        if st.button(
            "Xóa mục đã chọn", key=f"delete_button_{student['student_id']}"
        ):
            table = (
                "recurring_activities"
                if schedule_kind == "recurring"
                else "activities"
            )
            with get_connection() as connection:
                connection.execute(
                    f"DELETE FROM {table} WHERE id = ? AND student_id = ?",
                    (activity_id, student["student_id"]),
                )
            st.success(
                "Đã xóa lịch cố định trong học kỳ."
                if schedule_kind == "recurring"
                else "Đã xóa hoạt động."
            )
            st.rerun()
    return activities


def render_time_distribution(study_hours, total_hours):
    st.subheader("Phân bổ thời gian")
    if total_hours <= 0:
        with st.container(key="distribution-empty-state"):
            st.info("Thêm hoạt động để xem phân bổ thời gian.")
        return

    other_hours = total_hours - study_hours
    chart_data = []
    if study_hours > 0:
        chart_data.append({"Nhóm": "Học", "Số giờ": study_hours})
    if other_hours > 0:
        chart_data.append({"Nhóm": "Hoạt động khác", "Số giờ": other_hours})
    color_by_group = {"Học": "#F05D76", "Hoạt động khác": "#D7D9E0"}
    chart_spec = {
        "mark": {"type": "arc", "innerRadius": 58, "outerRadius": 82},
        "encoding": {
            "theta": {"field": "Số giờ", "type": "quantitative"},
            "color": {
                "field": "Nhóm",
                "type": "nominal",
                "scale": {
                    "domain": [item["Nhóm"] for item in chart_data],
                    "range": [color_by_group[item["Nhóm"]] for item in chart_data],
                },
                "legend": {"orient": "bottom", "title": None},
            },
            "tooltip": [
                {"field": "Nhóm", "type": "nominal"},
                {"field": "Số giờ", "type": "quantitative", "format": ".1f"},
            ],
        },
        "config": {
            "view": {"stroke": "transparent"},
            "axis": {"labelColor": "#3B2924", "titleColor": "#3B2924"},
            "legend": {"labelColor": "#3B2924", "titleColor": "#3B2924"},
        },
    }
    st.vega_lite_chart(
        chart_data,
        chart_spec,
        width="stretch",
        key="time_distribution",
    )


def render_student_page(students):
    student_options = {
        student["student_id"]: student for student in students
    }
    selector_columns = st.columns([12, 1], vertical_alignment="bottom")
    selected_student_id = selector_columns[0].selectbox(
        "Chọn hồ sơ sinh viên",
        list(student_options),
        format_func=lambda student_id: (
            f"{student_options[student_id]['full_name']} ({student_id})"
        ),
        key="student_profile_selector",
    )
    student = student_options[selected_student_id]
    edit_student_key = "editing_student_profile_id"
    if selector_columns[1].button(
        "✏️",
        help="Sửa hồ sơ sinh viên",
        key="edit_selected_student_profile",
    ):
        st.session_state[edit_student_key] = selected_student_id

    if st.session_state.get(edit_student_key) == selected_student_id:
        with st.container(border=True):
            st.subheader("Sửa hồ sơ sinh viên")
            with st.form(f"edit_student_profile_{selected_student_id}"):
                st.text_input(
                    "Mã số sinh viên (MSSV)",
                    value=student["student_id"],
                    disabled=True,
                    help="MSSV không thể thay đổi vì đang liên kết với lịch học.",
                )
                full_name = st.text_input(
                    "Họ và tên", value=student["full_name"]
                )
                major_code = st.text_input(
                    "Mã ngành", value=student["major_code"]
                )
                credits = st.number_input(
                    "Tín chỉ đăng ký trong kỳ",
                    min_value=0,
                    max_value=60,
                    step=1,
                    value=student["credits"],
                )
                failed_credits_term = st.number_input(
                    "Tín chỉ không đạt trong kỳ",
                    min_value=0,
                    max_value=60,
                    step=1,
                    value=student["failed_credits_term"],
                )
                failed_credits_total = st.number_input(
                    "Tổng tín chỉ không đạt từ đầu khóa",
                    min_value=0,
                    max_value=300,
                    step=1,
                    value=student["failed_credits_total"],
                )
                current_gpa = st.number_input(
                    "GPA hiện tại (thang 4)",
                    min_value=0.0,
                    max_value=4.0,
                    step=0.01,
                    value=student["current_gpa"],
                )
                target_gpa = st.number_input(
                    "GPA mục tiêu (thang 4)",
                    min_value=0.0,
                    max_value=4.0,
                    step=0.01,
                    value=student["target_gpa"],
                )
                learning_goal = st.text_area(
                    "Mục tiêu học tập", value=student["learning_goal"]
                )
                save_profile = st.form_submit_button("Lưu thay đổi")

            if st.button(
                "Hủy sửa", key=f"cancel_student_edit_{selected_student_id}"
            ):
                st.session_state[edit_student_key] = None
                st.rerun()

            if save_profile:
                if not full_name.strip() or not major_code.strip():
                    st.error("Vui lòng nhập họ tên và mã ngành.")
                else:
                    with get_connection() as connection:
                        connection.execute(
                            """
                            UPDATE students
                            SET full_name = ?, major_code = ?, credits = ?,
                                current_gpa = ?, target_gpa = ?, learning_goal = ?,
                                failed_credits_term = ?, failed_credits_total = ?
                            WHERE student_id = ?
                            """,
                            (
                                full_name.strip(),
                                major_code.strip(),
                                credits,
                                current_gpa,
                                target_gpa,
                                learning_goal.strip(),
                                failed_credits_term,
                                failed_credits_total,
                                selected_student_id,
                            ),
                        )
                    st.session_state[edit_student_key] = None
                    st.success("Đã cập nhật hồ sơ sinh viên.")
                    st.rerun()

    week_one_start = load_semester_start_date(student["student_id"])
    semester_key = f"semester_week_one_{student['student_id']}"
    if semester_key not in st.session_state:
        st.session_state[semester_key] = week_one_start or DEFAULT_WEEK_ONE_START
    elif (
        week_one_start == DEFAULT_WEEK_ONE_START
        and st.session_state[semester_key] == LEGACY_WEEK_ONE_START
    ):
        st.session_state[semester_key] = DEFAULT_WEEK_ONE_START
    with st.expander("Thiết lập học kỳ"):
        selected_week_one_start = st.date_input(
            "Ngày bắt đầu tuần 1",
            key=semester_key,
        )
    if selected_week_one_start != week_one_start:
        save_semester_start_date(student["student_id"], selected_week_one_start)

    render_student_messages(student)

    reference_key = f"reference_{student['student_id']}"
    reference_date = st.session_state.setdefault(reference_key, date.today())
    start_date = start_of_week(reference_date)
    end_date = start_date + timedelta(days=6)

    activities = load_activities(student["student_id"], start_date, end_date)
    today = date.today()
    current_week = semester_week_number(today, selected_week_one_start)
    displayed_week = semester_week_number(reference_date, selected_week_one_start)
    current_week_label = (
        f"Tuần {current_week}/19" if current_week is not None else "Ngoài học kỳ"
    )
    displayed_week_label = (
        f"Tuần {displayed_week}/19"
        if displayed_week is not None
        else "Ngoài học kỳ"
    )
    st.markdown(
        f"**Hôm nay: {WEEKDAY_LABELS[today.weekday()]}, {today:%d/%m/%Y} · "
        f"Tuần hiện tại: {current_week_label} · "
        f"Đang xem: {displayed_week_label}**"
    )
    status, study_hours, work_hours, total_hours, warnings = assess_student(
        student, activities
    )

    st.markdown(
        f"**Mã ngành: {student['major_code']} · "
        f"GPA: {student['current_gpa']:.2f}/4.00**"
    )
    if student["learning_goal"]:
        st.caption(f"Mục tiêu: {student['learning_goal']}")

    with st.container(border=True):
        render_schedule(student)

    render_schedule_list(
        student,
        activities,
        start_date,
        reference_key,
        reference_date,
    )

    metric_columns = st.columns(3)
    metric_columns[0].metric("Tổng giờ đã lên lịch", f"{total_hours:.1f} giờ")
    metric_columns[1].metric("Tín chỉ", student["credits"])
    metric_columns[2].metric("Hoạt động", len(activities))

    render_time_distribution(study_hours, total_hours)
    st.markdown(f"**Tình trạng kế hoạch:** {status}")
    if warnings:
        with st.expander("Gợi ý sắp xếp thời gian"):
            for warning in warnings:
                st.write(f"- {warning}")


def render_advisor_page(students):
    st.subheader("Theo dõi sinh viên")
    if not students:
        st.info("Chưa có hồ sơ sinh viên.")
        return

    assessed_students = []
    for student in students:
        activities = load_activities(student["student_id"])
        status, study_hours, work_hours, total_hours, warnings = assess_student(
            student, activities
        )
        hours = weekly_activity_hours(activities)
        assessed_students.append(
            {
                "student": student,
                "activities": activities,
                "status": status,
                "study_hours": study_hours,
                "outside_hours": hours["outside"],
                "work_hours": work_hours,
                "total_hours": total_hours,
                "warning_level": get_academic_warning_level(student),
                "warnings": warnings,
            }
        )

    status_order = {"Đỏ": 0, "Vàng": 1, "Xanh": 2}
    warning_order = {"Mức 3": 0, "Mức 2": 1, "Mức 1": 2, "Không": 3}
    assessed_students.sort(
        key=lambda item: (
            status_order[item["status"]],
            warning_order[item["warning_level"]],
            item["student"]["full_name"],
        )
    )

    filter_columns = st.columns(2)
    selected_status = filter_columns[0].selectbox(
        "Lọc theo Màu trạng thái",
        ["Tất cả", "Đỏ", "Vàng", "Xanh"],
        key="advisor_status_filter",
    )
    selected_warning = filter_columns[1].selectbox(
        "Lọc theo Mức cảnh báo",
        ["Tất cả", "Mức 3", "Mức 2", "Mức 1", "Không"],
        key="advisor_warning_filter",
    )
    filtered_students = [
        item
        for item in assessed_students
        if (selected_status == "Tất cả" or item["status"] == selected_status)
        and (
            selected_warning == "Tất cả"
            or item["warning_level"] == selected_warning
        )
    ]

    columns = [
        "Trạng thái",
        "Sinh viên",
        "MSSV",
        "Mã ngành",
        "GPA",
        "Tín chỉ ĐK",
        "TC nợ (Kỳ/Tổng)",
        "Cảnh báo học tập",
        "Học (giờ/tuần)",
        "Ngoài giờ (giờ/tuần)",
        "Làm thêm (giờ/tuần)",
        "Tổng lịch (giờ/tuần)",
    ]
    rows = [
        {
            "Trạng thái": item["status"],
            "Sinh viên": item["student"]["full_name"],
            "MSSV": item["student"]["student_id"],
            "Mã ngành": item["student"]["major_code"],
            "GPA": round(item["student"]["current_gpa"], 2),
            "Tín chỉ ĐK": item["student"]["credits"],
            "TC nợ (Kỳ/Tổng)": (
                f"{item['student']['failed_credits_term']} / "
                f"{item['student']['failed_credits_total']}"
            ),
            "Cảnh báo học tập": item["warning_level"],
            "Học (giờ/tuần)": round(item["study_hours"], 1),
            "Ngoài giờ (giờ/tuần)": round(item["outside_hours"], 1),
            "Làm thêm (giờ/tuần)": round(item["work_hours"], 1),
            "Tổng lịch (giờ/tuần)": round(item["total_hours"], 1),
        }
        for item in filtered_students
    ]
    table = pd.DataFrame(rows, columns=columns)
    status_styles = {
        "Đỏ": "background-color: #fee2e2; color: #991b1b; font-weight: bold",
        "Vàng": "background-color: #fef3c7; color: #92400e; font-weight: bold",
        "Xanh": "background-color: #dcfce7; color: #166534; font-weight: bold",
    }
    warning_styles = {
        "Mức 3": "background-color: #fecaca; color: #7f1d1d; font-weight: bold",
        "Mức 2": "background-color: #fed7aa; color: #9a3412; font-weight: bold",
        "Mức 1": "background-color: #fef3c7; color: #92400e; font-weight: bold",
        "Không": "background-color: #f3f4f6; color: #374151",
    }
    styled_table = table.style
    for column, styles in (
        ("Trạng thái", status_styles),
        ("Cảnh báo học tập", warning_styles),
    ):
        style_function = lambda value, palette=styles: palette.get(value, "")
        if hasattr(styled_table, "map"):
            styled_table = styled_table.map(style_function, subset=[column])
        else:
            styled_table = styled_table.applymap(style_function, subset=[column])
    styled_table = styled_table.format(
        {
            "GPA": "{:.2f}",
            "Học (giờ/tuần)": "{:.1f}",
            "Ngoài giờ (giờ/tuần)": "{:.1f}",
            "Làm thêm (giờ/tuần)": "{:.1f}",
            "Tổng lịch (giờ/tuần)": "{:.1f}",
        }
    )

    st.caption(
        "Tổng hợp lịch tuần từ thứ Hai đến Chủ nhật. "
        "Sinh viên Đỏ và mức cảnh báo cao được ưu tiên hiển thị."
    )
    st.dataframe(styled_table, width="stretch", hide_index=True)

    st.subheader("Gợi ý trao đổi")
    for item in assessed_students:
        student = item["student"]
        if item["status"] != "Xanh" or student["current_gpa"] < student["target_gpa"]:
            with st.expander(
                f"{item['status']} · {student['full_name']} ({student['student_id']})"
            ):
                for warning in item["warnings"]:
                    st.write(f"- {warning}")
                if student["learning_goal"]:
                    st.write(f"**Mục tiêu:** {student['learning_goal']}")

    st.subheader("Gửi tin nhắn gợi ý trao đổi")
    student_options = {
        f"{student['full_name']} ({student['student_id']})": student
        for student in students
    }
    recipient_label = st.selectbox(
        "Sinh viên nhận tin nhắn",
        list(student_options),
        key="advisor_message_recipient",
    )
    recipient = student_options[recipient_label]
    recipient_activities = load_activities(recipient["student_id"])
    _, _, _, _, recipient_warnings = assess_student(
        recipient, recipient_activities
    )
    with st.expander("Xem chi tiết lịch tuần của sinh viên"):
        schedule_rows = [
            {
                "Thứ": WEEKDAY_LABELS[activity["weekday"]],
                "Khung giờ": (
                    f"{activity['start_time']}–{activity['end_time']}"
                ),
                "Loại hoạt động": activity["category"],
                "Tên môn/hoạt động": activity["title"],
            }
            for activity in recipient_activities
        ]
        if schedule_rows:
            st.dataframe(
                pd.DataFrame(
                    schedule_rows,
                    columns=[
                        "Thứ",
                        "Khung giờ",
                        "Loại hoạt động",
                        "Tên môn/hoạt động",
                    ],
                ),
                width="stretch",
                hide_index=True,
            )
        else:
            st.info("Sinh viên chưa có hoạt động nào trong lịch tuần này.")

    suggested_topic = (
        recipient_warnings[0]
        if recipient_warnings
        else "Mình muốn hỏi thăm tiến độ học tập và kế hoạch trong tuần này của bạn."
    )
    draft_key = f"advisor_message_draft_{recipient['student_id']}"
    if draft_key not in st.session_state:
        st.session_state[draft_key] = (
            f"Chào {recipient['full_name']}, {suggested_topic} "
            "Bạn có thể chia sẻ thêm về những khó khăn hiện tại và thời gian "
            "phù hợp để mình cùng trao đổi kế hoạch hỗ trợ không?"
        )
    with st.form(f"advisor_message_form_{recipient['student_id']}"):
        message = st.text_area(
            "Nội dung tin nhắn",
            key=draft_key,
            max_chars=2000,
            height=130,
        )
        submitted = st.form_submit_button(
            "Gửi tin nhắn", key="send_advisor_message_submit"
        )
    if submitted:
        if not message.strip():
            st.error("Vui lòng nhập nội dung tin nhắn.")
        else:
            send_advisor_message(recipient["student_id"], message.strip())
            st.success(f"Đã gửi tin nhắn cho {recipient['full_name']}.")

    st.markdown("**Lịch sử tin nhắn đã gửi**")
    sent_messages = load_advisor_messages(recipient["student_id"])
    if sent_messages:
        with st.expander(
            f"{recipient['full_name']} · {len(sent_messages)} tin nhắn",
            expanded=True,
        ):
            for item in sent_messages:
                sent_at = datetime.fromisoformat(item["sent_at"])
                st.caption(f"Đã gửi · {sent_at:%d/%m/%Y %H:%M}")
                st.write(item["message"])
    else:
        st.info("Chưa có tin nhắn nào được gửi cho sinh viên này.")

def apply_custom_styles():
    st.markdown(
        """
        <style>
        :root {
            color-scheme: light;
            --rose: #ee9fb3;
            --rose-dark: #a94e69;
            --rose-light: #fff0f4;
            --rose-border: #f1d5dc;
            --leaf: #dce8aa;
            --ink: #594650;
            --muted: #8c7c84;
        }
        html, body {
            font-family: "Segoe UI", "Aptos", sans-serif;
            color: var(--ink);
        }
        [data-testid="stAppViewContainer"] {
            background: #fffdfd;
            color: var(--ink);
        }
        [data-testid="stMain"] {
            background:
                radial-gradient(ellipse at 92% 2%, rgba(245, 204, 215, 0.18), transparent 34%),
                #fffafa;
        }
        [data-testid="stHeader"] {
            background: rgba(255, 253, 253, 0.94);
        }
        [data-testid="stMain"] .block-container {
            max-width: 1400px;
            padding-top: 2rem;
            padding-bottom: 3rem;
        }
        [data-testid="stMarkdownContainer"],
        [data-testid="stMarkdownContainer"] p,
        [data-testid="stWidgetLabel"],
        [data-testid="stWidgetLabel"] p,
        [data-testid="stCaptionContainer"],
        [data-testid="stCaptionContainer"] p,
        [data-testid="stMetricLabel"],
        [data-testid="stMetricValue"],
        [data-testid="stMetricDelta"] {
            color: var(--ink) !important;
        }
        [data-testid="stWidgetLabel"],
        [data-testid="stWidgetLabel"] p,
        [data-testid="stRadio"] label,
        [data-testid="stCheckbox"] label,
        [data-testid="stExpander"] summary {
            color: var(--ink) !important;
            font-weight: 650;
        }
        [data-testid="stCaptionContainer"] p {
            font-size: 0.9rem;
            color: var(--muted) !important;
            font-weight: 500;
        }
        div[class*="st-key-schedule-period"] [data-testid="stCaptionContainer"] p {
            color: var(--ink) !important;
            font-size: 0.92rem;
            font-weight: 400;
            line-height: 1.5;
        }
        div[class*="st-key-distribution-empty-state"] [data-testid="stAlert"] {
            background: linear-gradient(120deg, #fff0f4, #fffafb);
            border: 1px solid var(--rose-border);
            border-radius: 16px;
        }
        div[class*="st-key-distribution-empty-state"] [data-testid="stAlert"] p {
            color: var(--ink) !important;
            font-weight: 400;
        }
        [data-testid="stTextInput"] input,
        [data-testid="stNumberInput"] input,
        [data-testid="stDateInput"] input,
        [data-testid="stTimeInput"] input,
        [data-testid="stTextArea"] textarea {
            color: var(--ink) !important;
            background-color: #ffffff !important;
            border: 1px solid var(--rose-border) !important;
            border-radius: 12px;
            -webkit-text-fill-color: var(--ink) !important;
            font-weight: 500;
            transition: border-color 140ms ease, box-shadow 140ms ease;
        }
        [data-testid="stTextInput"] input:focus,
        [data-testid="stNumberInput"] input:focus,
        [data-testid="stDateInput"] input:focus,
        [data-testid="stTimeInput"] input:focus,
        [data-testid="stTextArea"] textarea:focus {
            border-color: var(--rose) !important;
            box-shadow: 0 0 0 3px rgba(238, 159, 179, 0.16) !important;
        }
        [data-testid="stTextInput"] input::placeholder,
        [data-testid="stTextArea"] textarea::placeholder {
            color: #aa9ba2 !important;
            opacity: 1;
            font-weight: 400;
        }
        [data-baseweb="select"] > div,
        [data-testid="stDateInput"] [data-baseweb="input"],
        [data-testid="stTimeInput"] [data-baseweb="input"],
        [data-testid="stNumberInput"] [data-baseweb="input"] {
            color: var(--ink) !important;
            background-color: #ffffff !important;
            border-color: var(--rose-border) !important;
            border-radius: 12px !important;
        }
        [data-baseweb="select"] * {
            color: var(--ink) !important;
            font-weight: 500;
        }
        [data-testid="stSelectbox"] .react-aria-ComboBox {
            color: var(--ink) !important;
            background-color: #ffffff !important;
            border: 1px solid var(--rose-border) !important;
            border-radius: 12px;
        }
        [data-baseweb="select"] input {
            color: var(--ink) !important;
            -webkit-text-fill-color: var(--ink) !important;
        }
        [data-baseweb="popover"],
        [data-baseweb="menu"],
        [role="listbox"] {
            color: var(--ink) !important;
            background-color: #ffffff !important;
        }
        [data-baseweb="popover"] * {
            color: var(--ink) !important;
        }
        [data-baseweb="popover"] button,
        [role="option"] {
            color: var(--ink) !important;
            background-color: #ffffff !important;
        }
        [data-baseweb="popover"] button:hover,
        [role="option"]:hover {
            background-color: var(--rose-light) !important;
        }
        h1 {
            color: var(--rose-dark) !important;
            -webkit-text-fill-color: var(--rose-dark) !important;
            font-weight: 800;
            letter-spacing: -0.035em;
            line-height: 1.15;
            text-align: center;
        }
        h2, h3 {
            color: #725361;
            font-weight: 700;
            border-left: 3px solid var(--rose);
            padding-left: 0.65rem;
        }
        [data-testid="stSidebar"] {
            background: #ffffff;
            border-right: 1px solid #f4e7eb;
            box-shadow: 5px 0 22px rgba(111, 69, 84, 0.035);
        }
        [data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {
            color: #563440 !important;
            font-size: 0.96rem;
            font-weight: 800;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] p {
            color: #563440 !important;
            font-weight: 750;
        }
        [data-testid="stSidebar"] [data-testid="stWidgetLabel"],
        [data-testid="stSidebar"] [data-testid="stWidgetLabel"] p {
            color: #594650 !important;
            font-weight: 750;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label {
            border-radius: 999px;
            padding: 0.55rem 0.8rem;
            color: #594650 !important;
            font-weight: 700;
            transition: background 140ms ease, color 140ms ease, box-shadow 140ms ease;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label:hover {
            background: #fff4f6;
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) {
            background: linear-gradient(110deg, #f8c5d2, #f3a9bc);
            box-shadow: 0 4px 12px rgba(216, 125, 151, 0.17);
        }
        [data-testid="stSidebar"] [data-testid="stRadio"] label:has(input:checked) * {
            color: #633344 !important;
            -webkit-text-fill-color: #633344 !important;
            font-weight: 750;
        }
        [data-testid="stMetric"] {
            background: linear-gradient(145deg, #ffffff, #fff6f8);
            border: 1px solid var(--rose-border);
            border-radius: 18px;
            padding: 1rem 1.15rem;
            box-shadow: 0 7px 22px rgba(111, 69, 84, 0.055);
        }
        [data-testid="stMetricLabel"] {
            color: var(--muted) !important;
            font-weight: 600;
        }
        [data-testid="stMetricValue"] {
            color: var(--rose-dark) !important;
            font-weight: 750;
        }
        [data-testid="stForm"] {
            background: linear-gradient(145deg, #ffffff, #fffafb);
            border: 1px solid #f1e1e6;
            border-radius: 20px;
            padding: 1.3rem;
            box-shadow: 0 8px 26px rgba(111, 69, 84, 0.05);
        }
        [data-testid="stExpander"] {
            background: rgba(255, 255, 255, 0.9);
            border: 1px solid #f1e1e6;
            border-radius: 16px;
            box-shadow: 0 4px 15px rgba(111, 69, 84, 0.035);
        }
        [data-testid="stExpander"] summary:hover {
            color: var(--rose-dark) !important;
        }
        [data-testid="stDataFrame"] {
            border: 1px solid #f1e1e6;
            border-radius: 16px;
            overflow: hidden;
            box-shadow: 0 6px 20px rgba(111, 69, 84, 0.045);
        }
        div[class*="st-key-schedule-study"] {
            background: #eef4d8;
            border-color: #d8e4ae;
            color: var(--ink);
        }
        div[class*="st-key-schedule-extracurricular"] {
            background: #f1edfb;
            border-color: #ddd4f0;
            color: var(--ink);
        }
        div[class*="st-key-schedule-work"] {
            background: #fff0e7;
            border-color: #f3d4c3;
            color: var(--ink);
        }
        div[class*="st-key-schedule-study-"],
        div[class*="st-key-schedule-extracurricular-"],
        div[class*="st-key-schedule-work-"] {
            min-width: 0;
            padding: 0.25rem !important;
        }
        div[class*="st-key-schedule-study-"] .stText span,
        div[class*="st-key-schedule-extracurricular-"] .stText span,
        div[class*="st-key-schedule-work-"] .stText span {
            display: block;
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap !important;
            font-family: inherit;
            font-size: 0.78rem;
            color: var(--ink) !important;
            font-weight: 700;
        }
        div.stButton > button,
        div.stFormSubmitButton > button {
            border: 1px solid #f0c6d1;
            border-radius: 999px;
            color: #784b5b !important;
            -webkit-text-fill-color: #784b5b;
            background: linear-gradient(110deg, #ffe5eb, #f8c4d1);
            font-weight: 650;
            transition: transform 140ms ease, box-shadow 140ms ease, background 140ms ease;
        }
        div.stButton > button *,
        div.stFormSubmitButton > button * {
            color: #784b5b !important;
            -webkit-text-fill-color: #784b5b;
        }
        div.stButton > button:hover,
        div.stFormSubmitButton > button:hover {
            color: #704052 !important;
            background: linear-gradient(110deg, #f9d1db, #f2adbf);
            box-shadow: 0 6px 16px rgba(216, 125, 151, 0.2);
            transform: translateY(-1px);
        }
        div.stButton > button:focus-visible,
        div.stFormSubmitButton > button:focus-visible {
            outline: 3px solid rgba(238, 159, 179, 0.42);
            outline-offset: 2px;
        }
        [data-testid="stAlert"] {
            border-radius: 16px;
        }
        [data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) {
            background: #fff0f4 !important;
        }
        [data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {
            background: #f0f5df !important;
        }
        [data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {
            background: #fff4e2 !important;
        }
        [data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {
            background: #fff0ee !important;
        }
        @media (max-width: 768px) {
            [data-testid="stMain"] .block-container {
                padding: 1.25rem 1rem 2rem;
            }
            [data-testid="stForm"] {
                padding: 1rem;
                border-radius: 16px;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def main():
    st.set_page_config(
        page_title="Quản lý thời gian học tập",
        page_icon="",
        layout="wide",
    )
    apply_custom_styles()
    initialize_database()
    advisor_setup_error = provision_advisor_from_secrets()
    if advisor_setup_error:
        st.warning(advisor_setup_error)

    username = st.session_state.get("authenticated_username")
    account = load_account(username) if username else None
    if account is None:
        st.session_state.pop("authenticated_username", None)
        render_auth_page()
        return

    with st.sidebar:
        role_label = (
            "Sinh viên" if account["role"] == "student" else "Cố vấn học tập"
        )
        st.caption(f"Đăng nhập: {account['username']} · {role_label}")
        if st.button("Đăng xuất", key="logout"):
            st.session_state.pop("authenticated_username", None)
            st.rerun()

    if account["role"] == "student":
        student = load_student(account["student_id"])
        if student is None:
            st.error("Không tìm thấy hồ sơ sinh viên được liên kết.")
            st.session_state.pop("authenticated_username", None)
            return
        st.title("Quản lý thời gian học tập")
        render_student_page([student])
    elif account["role"] == "advisor":
        students = load_students()
        st.title("Theo dõi sinh viên")
        render_advisor_page(students)
    else:
        st.error("Tài khoản có vai trò không hợp lệ.")
        st.session_state.pop("authenticated_username", None)


if __name__ == "__main__":
    main()
