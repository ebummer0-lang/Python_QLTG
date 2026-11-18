import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path

import streamlit as st


DATABASE_PATH = Path(__file__).with_name("student_planner.db")
ACTIVITY_TYPES = ["Học trên lớp", "Tự học", "Làm thêm", "Hoạt động khác"]


def get_connection():
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    return connection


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
                learning_goal TEXT NOT NULL DEFAULT ''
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
            CREATE TABLE IF NOT EXISTS courses (
                course_code TEXT PRIMARY KEY,
                course_name TEXT NOT NULL
            );
            """
        )


def load_students():
    with get_connection() as connection:
        return connection.execute(
            "SELECT * FROM students ORDER BY full_name"
        ).fetchall()


def load_courses():
    with get_connection() as connection:
        return connection.execute(
            "SELECT course_code, course_name FROM courses ORDER BY course_code"
        ).fetchall()


def load_activities(student_id, start_date, end_date):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT * FROM activities
            WHERE student_id = ? AND activity_date BETWEEN ? AND ?
            ORDER BY activity_date, start_time
            """,
            (student_id, start_date.isoformat(), end_date.isoformat()),
        ).fetchall()


def hours_between(start_time, end_time):
    start = datetime.strptime(start_time, "%H:%M")
    end = datetime.strptime(end_time, "%H:%M")
    return (end - start).total_seconds() / 3600


def assess_student(student, activities, period_days=7):
    study_hours = sum(
        hours_between(item["start_time"], item["end_time"])
        for item in activities
        if item["category"] == "Tự học"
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
    weekly_study_hours = study_hours * weekly_factor
    weekly_work_hours = work_hours * weekly_factor
    weekly_total_hours = total_hours * weekly_factor

    warnings = []
    if student["current_gpa"] < 2.0 and weekly_work_hours >= 10:
        status = "Đỏ"
        warnings.append(
            "Kết quả học tập thấp trong khi giờ làm thêm cao; nên ưu tiên giảm ca làm."
        )
    elif student["current_gpa"] < 2.0:
        status = "Đỏ"
        warnings.append("Điểm trung bình thấp; nên trao đổi với cố vấn và tăng giờ tự học.")
    elif weekly_work_hours > 20 or weekly_total_hours > 50:
        status = "Vàng"
        warnings.append("Lịch khá dày; hãy dành khoảng nghỉ và kiểm tra lại ưu tiên.")
    else:
        status = "Xanh"

    if weekly_study_hours < max(5, student["credits"] * 1.5):
        warnings.append(
            "Thời gian tự học trung bình mỗi tuần có thể chưa tương xứng với số tín chỉ."
        )
    if student["target_gpa"] > student["current_gpa"]:
        warnings.append(
            f"Mục tiêu GPA {student['target_gpa']:.2f} cao hơn hiện tại "
            f"{student['current_gpa']:.2f}; hãy chia mục tiêu thành các mốc nhỏ."
        )
    if not warnings:
        warnings.append("Lịch hiện tại tương đối cân bằng; tiếp tục theo dõi tiến độ.")

    return status, study_hours, work_hours, total_hours, warnings


def render_student_registration():
    st.subheader("Tạo hồ sơ sinh viên")
    with st.form("register_student", clear_on_submit=True):
        full_name = st.text_input("Họ và tên")
        student_id = st.text_input("Mã số sinh viên (MSSV)")
        major_code = st.text_input("Mã ngành")
        credits = st.number_input("Số tín chỉ hiện tại", min_value=0, max_value=60, step=1)
        current_gpa = st.number_input(
            "GPA hiện tại (thang 4)", min_value=0.0, max_value=4.0, step=0.01
        )
        target_gpa = st.number_input(
            "GPA mục tiêu (thang 4)", min_value=0.0, max_value=4.0, step=0.01
        )
        learning_goal = st.text_area("Mục tiêu học tập")
        submitted = st.form_submit_button("Lưu hồ sơ")

    if submitted:
        if not all(value.strip() for value in (full_name, student_id, major_code)):
            st.error("Vui lòng nhập họ tên, MSSV và mã ngành.")
            return
        with get_connection() as connection:
            existing = connection.execute(
                "SELECT 1 FROM students WHERE student_id = ?", (student_id.strip(),)
            ).fetchone()
            if existing:
                st.error("MSSV này đã có hồ sơ.")
                return
            connection.execute(
                """
                INSERT INTO students
                    (student_id, full_name, major_code, credits, current_gpa,
                     target_gpa, learning_goal)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    student_id.strip(),
                    full_name.strip(),
                    major_code.strip(),
                    credits,
                    current_gpa,
                    target_gpa,
                    learning_goal.strip(),
                ),
            )
        st.success("Đã tạo hồ sơ sinh viên.")
        st.rerun()


def render_schedule(student):
    with st.expander("Quản lý danh mục môn học"):
        with st.form("add_course", clear_on_submit=True):
            course_code = st.text_input("Mã môn học")
            course_name = st.text_input("Tên môn học")
            course_submitted = st.form_submit_button("Thêm môn học")

        if course_submitted:
            course_code = course_code.strip().upper()
            course_name = course_name.strip()
            if not course_code or not course_name:
                st.error("Vui lòng nhập cả mã và tên môn học.")
            else:
                with get_connection() as connection:
                    existing = connection.execute(
                        "SELECT 1 FROM courses WHERE course_code = ?",
                        (course_code,),
                    ).fetchone()
                    if existing:
                        st.error("Mã môn học này đã có trong danh mục.")
                    else:
                        connection.execute(
                            "INSERT INTO courses (course_code, course_name) VALUES (?, ?)",
                            (course_code, course_name),
                        )
                if not existing:
                    st.success("Đã thêm môn học vào danh mục.")
                    st.rerun()

        courses = load_courses()
        if courses:
            st.dataframe(
                [
                    {"Mã môn": course["course_code"], "Tên môn": course["course_name"]}
                    for course in courses
                ],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.caption(
                "Danh mục đang trống. Hãy thêm môn học trước khi lập lịch học trên lớp."
            )

    st.subheader("Thêm hoạt động")
    category = st.selectbox(
        "Loại hoạt động",
        ACTIVITY_TYPES,
        key=f"activity_category_{student['student_id']}",
    )
    courses = load_courses() if category == "Học trên lớp" else []
    if category == "Học trên lớp" and not courses:
        st.info("Hãy thêm mã và tên môn học vào danh mục trước khi lập lịch.")
        return

    with st.form("add_activity", clear_on_submit=True):
        activity_date = st.date_input("Ngày", value=date.today())
        if category == "Học trên lớp":
            course_options = {
                f"{course['course_code']} - {course['course_name']}": course
                for course in courses
            }
            selected_course = st.selectbox("Môn học (mã - tên)", list(course_options))
            title = (
                f"{course_options[selected_course]['course_code']} - "
                f"{course_options[selected_course]['course_name']}"
            )
        else:
            title = st.text_input("Tên hoạt động")
        time_columns = st.columns(2)
        start = time_columns[0].time_input("Bắt đầu", value=time(8, 0), step=timedelta(minutes=30))
        end = time_columns[1].time_input("Kết thúc", value=time(9, 0), step=timedelta(minutes=30))
        submitted = st.form_submit_button("Thêm hoạt động")

    if submitted:
        if category != "Học trên lớp" and not title.strip():
            st.error("Vui lòng nhập tên môn học hoặc hoạt động.")
            return
        if end <= start:
            st.error("Giờ kết thúc phải sau giờ bắt đầu trong cùng ngày.")
            return
        with get_connection() as connection:
            conflict = connection.execute(
                """
                SELECT 1 FROM activities
                WHERE student_id = ? AND activity_date = ?
                    AND start_time < ? AND end_time > ?
                LIMIT 1
                """,
                (
                    student["student_id"],
                    activity_date.isoformat(),
                    end.strftime("%H:%M"),
                    start.strftime("%H:%M"),
                ),
            ).fetchone()
            if conflict:
                st.error("Hoạt động bị trùng giờ với một mục khác trong lịch.")
                return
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
                    category,
                    title.strip(),
                ),
            )
        st.success("Đã thêm hoạt động vào lịch.")
        st.rerun()


def build_weekly_schedule(activities, start_date, end_date):
    days = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    time_slots = sorted(
        {(item["start_time"], item["end_time"]) for item in activities}
    )
    day_columns = {
        day.isoformat(): (
            f"{('T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN')[day.weekday()]} · "
            f"{day:%d/%m}"
        )
        for day in days
    }
    activity_cells = {}
    for item in activities:
        key = (
            item["activity_date"],
            item["start_time"],
            item["end_time"],
        )
        activity_cells.setdefault(key, []).append(
            f"{item['title']}\n{item['category']}"
        )

    rows = []
    for start_time, end_time in time_slots:
        row = {"Khung giờ": f"{start_time}–{end_time}"}
        for day in days:
            row[day_columns[day.isoformat()]] = "\n".join(
                activity_cells.get((day.isoformat(), start_time, end_time), [])
            )
        rows.append(row)
    return rows


def render_schedule_list(student, start_date, end_date):
    activities = load_activities(student["student_id"], start_date, end_date)
    is_week = (end_date - start_date).days == 6
    if is_week:
        st.subheader("Thời khóa biểu trong tuần")
        st.caption(
            f"Tuần {start_date:%d/%m}–{end_date:%d/%m/%Y} · "
            "Mỗi dòng là một khung giờ, mỗi cột là một ngày."
        )
    else:
        st.subheader(f"Lịch từ {start_date:%d/%m/%Y} đến {end_date:%d/%m/%Y}")
    if not activities:
        st.info("Chưa có hoạt động nào trong khoảng thời gian này.")
        return activities

    if is_week:
        schedule_rows = build_weekly_schedule(activities, start_date, end_date)
    else:
        schedule_rows = [
            {
                "Ngày": datetime.strptime(item["activity_date"], "%Y-%m-%d").strftime(
                    "%d/%m/%Y"
                ),
                "Thời gian": f"{item['start_time']}–{item['end_time']}",
                "Loại": item["category"],
                "Hoạt động": item["title"],
            }
            for item in activities
        ]
    st.dataframe(schedule_rows, use_container_width=True, hide_index=True)
    delete_options = {
        f"{item['activity_date']} | {item['start_time']} | {item['title']}": item["id"]
        for item in activities
    }
    selected = st.selectbox(
        "Chọn hoạt động cần xóa", list(delete_options), key=f"delete_{student['student_id']}"
    )
    if st.button("Xóa hoạt động đã chọn", key=f"delete_button_{student['student_id']}"):
        with get_connection() as connection:
            connection.execute(
                "DELETE FROM activities WHERE id = ? AND student_id = ?",
                (delete_options[selected], student["student_id"]),
            )
        st.success("Đã xóa hoạt động.")
        st.rerun()
    return activities


def render_student_page(students):
    student_options = {
        f"{student['full_name']} ({student['student_id']})": student
        for student in students
    }
    selected_name = st.selectbox("Chọn hồ sơ sinh viên", list(student_options))
    student = student_options[selected_name]

    st.markdown(
        f"**Mã ngành:** {student['major_code']}　·　"
        f"**Tín chỉ:** {student['credits']}　·　"
        f"**GPA:** {student['current_gpa']:.2f}/4.00"
    )
    if student["learning_goal"]:
        st.caption(f"Mục tiêu: {student['learning_goal']}")

    period = st.radio(
        "Xem kế hoạch theo",
        ["Tuần", "Tháng"],
        horizontal=True,
        key=f"period_{student['student_id']}",
    )
    reference_date = st.date_input(
        "Chọn ngày trong giai đoạn",
        value=date.today(),
        key=f"reference_{student['student_id']}",
    )
    if period == "Tuần":
        start_date = reference_date - timedelta(days=reference_date.weekday())
        end_date = start_date + timedelta(days=6)
    else:
        start_date = reference_date.replace(day=1)
        next_month = (start_date.replace(day=28) + timedelta(days=4)).replace(day=1)
        end_date = next_month - timedelta(days=1)

    render_schedule(student)
    activities = render_schedule_list(student, start_date, end_date)
    status, study_hours, work_hours, total_hours, warnings = assess_student(
        student, activities, (end_date - start_date).days + 1
    )

    st.subheader("Đánh giá kế hoạch")
    metrics = st.columns(3)
    metrics[0].metric("Tự học", f"{study_hours:.1f} giờ")
    metrics[1].metric("Làm thêm", f"{work_hours:.1f} giờ")
    metrics[2].metric("Tổng lịch", f"{total_hours:.1f} giờ")
    status_color = {"Đỏ": "red", "Vàng": "orange", "Xanh": "green"}[status]
    st.markdown(f"### Trạng thái: :{status_color}[{status}]")
    for warning in warnings:
        st.warning(warning)


def render_advisor_page(students):
    st.subheader("Theo dõi sinh viên")
    if not students:
        st.info("Chưa có hồ sơ sinh viên.")
        return

    reference_date = st.date_input("Ngày xem", value=date.today(), key="advisor_reference")
    start_date = reference_date - timedelta(days=reference_date.weekday())
    end_date = start_date + timedelta(days=6)
    rows = []
    for student in students:
        activities = load_activities(student["student_id"], start_date, end_date)
        status, study_hours, work_hours, total_hours, _ = assess_student(student, activities)
        rows.append(
            {
                "Trạng thái": {"Đỏ": "🔴 Đỏ", "Vàng": "🟡 Vàng", "Xanh": "🟢 Xanh"}[
                    status
                ],
                "Sinh viên": student["full_name"],
                "MSSV": student["student_id"],
                "Mã ngành": student["major_code"],
                "GPA": f"{student['current_gpa']:.2f}",
                "Tín chỉ": student["credits"],
                "Tự học (giờ/tuần)": round(study_hours, 1),
                "Làm thêm (giờ/tuần)": round(work_hours, 1),
                "Tổng lịch (giờ/tuần)": round(total_hours, 1),
            }
        )
    st.caption(
        f"Tổng hợp lịch tuần {start_date:%d/%m}–{end_date:%d/%m}. "
        "Màu sắc là gợi ý sàng lọc, không thay thế đánh giá của cố vấn."
    )
    st.dataframe(rows, use_container_width=True, hide_index=True)

    st.subheader("Gợi ý trao đổi")
    for student in students:
        activities = load_activities(student["student_id"], start_date, end_date)
        status, _, _, _, warnings = assess_student(student, activities)
        if status != "Xanh" or student["current_gpa"] < student["target_gpa"]:
            with st.expander(
                f"{'🔴' if status == 'Đỏ' else '🟡'} "
                f"{student['full_name']} ({student['student_id']})"
            ):
                for warning in warnings:
                    st.write(f"- {warning}")
                if student["learning_goal"]:
                    st.write(f"**Mục tiêu:** {student['learning_goal']}")


def apply_custom_styles():
    st.markdown(
        """
        <style>
        [data-testid="stAppViewContainer"] {
            background: linear-gradient(135deg, #f8fafc 0%, #edf4ff 100%);
        }
        [data-testid="stMain"] .block-container {
            max-width: 1400px;
            padding-top: 2rem;
            padding-bottom: 3rem;
        }
        h1 {
            color: #16345c;
            font-weight: 800;
            letter-spacing: -0.035em;
        }
        h2, h3 {
            color: #23466f;
            font-weight: 700;
        }
        [data-testid="stSidebar"] {
            background: #f1f5fb;
            border-right: 1px solid #dce6f2;
        }
        [data-testid="stMetric"] {
            background: #ffffff;
            border: 1px solid #e1eaf4;
            border-radius: 14px;
            padding: 1rem 1.1rem;
            box-shadow: 0 5px 18px rgba(31, 65, 108, 0.06);
        }
        [data-testid="stForm"] {
            background: rgba(255, 255, 255, 0.9);
            border: 1px solid #e1eaf4;
            border-radius: 16px;
            padding: 1.25rem;
            box-shadow: 0 8px 24px rgba(31, 65, 108, 0.05);
        }
        [data-testid="stDataFrame"] {
            border: 1px solid #e1eaf4;
            border-radius: 14px;
            overflow: hidden;
            box-shadow: 0 5px 18px rgba(31, 65, 108, 0.05);
        }
        div.stButton > button,
        div.stFormSubmitButton > button {
            border: 0;
            border-radius: 10px;
            color: #ffffff;
            background: linear-gradient(135deg, #2563eb, #3978e8);
            font-weight: 600;
            transition: transform 120ms ease, box-shadow 120ms ease;
        }
        div.stButton > button:hover,
        div.stFormSubmitButton > button:hover {
            color: #ffffff;
            background: linear-gradient(135deg, #1d4ed8, #2563eb);
            box-shadow: 0 5px 14px rgba(37, 99, 235, 0.22);
            transform: translateY(-1px);
        }
        [data-testid="stAlert"] {
            border-radius: 12px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def main():
    st.set_page_config(
        page_title="Quản lý thời gian học tập",
        page_icon="📚",
        layout="wide",
    )
    apply_custom_styles()
    initialize_database()
    st.title("📚 Quản lý thời gian học tập")
    st.caption("Lập kế hoạch học tập, cân bằng hoạt động và theo dõi tiến độ.")

    students = load_students()
    with st.sidebar:
        st.header("Điều hướng")
        page = st.radio("Chế độ", ["Sinh viên", "Cố vấn học tập"])

    if page == "Sinh viên":
        render_student_registration()
        if students:
            st.divider()
            render_student_page(students)
        else:
            st.info("Tạo hồ sơ để bắt đầu lập kế hoạch.")
    else:
        render_advisor_page(students)


if __name__ == "__main__":
    main()
