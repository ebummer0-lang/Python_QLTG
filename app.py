import sqlite3
from datetime import datetime, time, timedelta
from pathlib import Path

import streamlit as st


DATABASE_PATH = Path(__file__).with_name("student_planner.db")
ACTIVITY_TYPES = ["Học", "Hoạt động ngoài giờ", "Làm thêm"]
LEGACY_ACTIVITY_TYPES = {
    "Học trên lớp": "Học",
    "Tự học": "Học",
    "Hoạt động khác": "Hoạt động ngoài giờ",
}
ACTIVITY_COLORS = {
    "Học": "study",
    "Hoạt động ngoài giờ": "extracurricular",
    "Làm thêm": "work",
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
                weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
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
        activity_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(activities)")
        }
        if "weekday" not in activity_columns:
            connection.execute(
                """
                CREATE TABLE activities_weekday (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    student_id TEXT NOT NULL REFERENCES students(student_id),
                    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 0 AND 6),
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL,
                    category TEXT NOT NULL,
                    title TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT INTO activities_weekday
                    (id, student_id, weekday, start_time, end_time, category, title)
                SELECT id, student_id,
                    (CAST(strftime('%w', activity_date) AS INTEGER) + 6) % 7,
                    start_time, end_time, category, title
                FROM activities
                """
            )
            connection.execute("DROP TABLE activities")
            connection.execute(
                "ALTER TABLE activities_weekday RENAME TO activities"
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


def load_activities(student_id):
    with get_connection() as connection:
        return connection.execute(
            """
            SELECT * FROM activities
            WHERE student_id = ?
            ORDER BY weekday, start_time
            """,
            (student_id,),
        ).fetchall()


def hours_between(start_time, end_time):
    start = datetime.strptime(start_time, "%H:%M")
    end = datetime.strptime(end_time, "%H:%M")
    return (end - start).total_seconds() / 3600


def assess_student(student, activities, period_days=7):
    study_hours = sum(
        hours_between(item["start_time"], item["end_time"])
        for item in activities
        if item["category"] in ("Học", "Học trên lớp", "Tự học")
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
            "Thời gian học trung bình mỗi tuần có thể chưa tương xứng với số tín chỉ."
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
    courses = load_courses() if category == "Học" else []
    if category == "Học" and not courses:
        st.info("Hãy thêm mã và tên môn học vào danh mục trước khi lập lịch.")
        return

    with st.form("add_activity", clear_on_submit=True):
        weekday = st.selectbox(
            "Ngày trong tuần",
            range(len(WEEKDAY_LABELS)),
            format_func=lambda day: WEEKDAY_LABELS[day],
        )
        if category == "Học":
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
        if category != "Học" and not title.strip():
            st.error("Vui lòng nhập tên môn học hoặc hoạt động.")
            return
        if end <= start:
            st.error("Giờ kết thúc phải sau giờ bắt đầu trong cùng ngày.")
            return
        with get_connection() as connection:
            conflict = connection.execute(
                """
                SELECT 1 FROM activities
                WHERE student_id = ? AND weekday = ?
                    AND start_time < ? AND end_time > ?
                LIMIT 1
                """,
                (
                    student["student_id"],
                    weekday,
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
                    (student_id, weekday, start_time, end_time, category, title)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    student["student_id"],
                    weekday,
                    start.strftime("%H:%M"),
                    end.strftime("%H:%M"),
                    category,
                    title.strip(),
                ),
            )
        st.success("Đã thêm hoạt động vào lịch.")
        st.rerun()


def render_activity_card(activity, show_time=True):
    category = LEGACY_ACTIVITY_TYPES.get(activity["category"], activity["category"])
    color = ACTIVITY_COLORS.get(category, "extracurricular")
    with st.container(key=f"schedule-{color}-{activity['id']}", border=True):
        if show_time:
            st.markdown(f"**{activity['start_time']} – {activity['end_time']}**")
        st.text(activity["title"])
        if show_time:
            st.caption(category)


def render_schedule_list(student, activities=None):
    if activities is None:
        activities = load_activities(student["student_id"])
    st.subheader("Thời khóa biểu trong tuần (Thứ 2 – Chủ nhật)")
    if not activities:
        st.info("Chưa có hoạt động nào trong tuần.")
    day_columns = st.columns(len(WEEKDAY_LABELS), gap="small")
    activities_by_day = {}
    for activity in activities:
        activities_by_day.setdefault(activity["weekday"], []).append(activity)

    for day_index, (column, weekday) in enumerate(zip(day_columns, WEEKDAY_LABELS)):
        column.markdown(f"**{weekday}**")
        day_activities = activities_by_day.get(day_index, [])
        if day_activities:
            for activity in day_activities:
                with column:
                    render_activity_card(activity)
        else:
            column.caption("—")

    if not activities:
        return activities

    delete_options = {
        f"{WEEKDAY_LABELS[item['weekday']]} | {item['start_time']} | "
        f"{item['title']} | #{item['id']}": item["id"]
        for item in activities
    }
    with st.expander("Quản lý hoạt động"):
        selected = st.selectbox(
            "Chọn hoạt động cần xóa",
            list(delete_options),
            key=f"delete_{student['student_id']}",
        )
        if st.button(
            "Xóa hoạt động đã chọn", key=f"delete_button_{student['student_id']}"
        ):
            with get_connection() as connection:
                connection.execute(
                    "DELETE FROM activities WHERE id = ? AND student_id = ?",
                    (delete_options[selected], student["student_id"]),
                )
            st.success("Đã xóa hoạt động.")
            st.rerun()
    return activities


def render_time_distribution(study_hours, total_hours):
    st.subheader("Phân bổ thời gian")
    if total_hours <= 0:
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
        f"{student['full_name']} ({student['student_id']})": student
        for student in students
    }
    selected_name = st.selectbox("Chọn hồ sơ sinh viên", list(student_options))
    student = student_options[selected_name]

    activities = load_activities(student["student_id"])
    status, study_hours, work_hours, total_hours, warnings = assess_student(
        student, activities
    )

    st.caption(
        f"Mã ngành: {student['major_code']} · GPA: {student['current_gpa']:.2f}/4.00"
    )
    if student["learning_goal"]:
        st.caption(f"Mục tiêu: {student['learning_goal']}")

    metric_columns = st.columns(3)
    metric_columns[0].metric("Tổng giờ đã lên lịch", f"{total_hours:.1f} giờ")
    metric_columns[1].metric("Tín chỉ", student["credits"])
    metric_columns[2].metric("Hoạt động", len(activities))

    form_column, dashboard_column = st.columns([0.85, 1.9], gap="large")
    with form_column:
        render_schedule(student)

    with dashboard_column:
        render_schedule_list(student, activities)
        render_time_distribution(study_hours, total_hours)
        status_color = {"Đỏ": "red", "Vàng": "orange", "Xanh": "green"}[status]
        st.markdown(f"**Tình trạng kế hoạch:** :{status_color}[{status}]")
        if warnings:
            with st.expander("Gợi ý sắp xếp thời gian"):
                for warning in warnings:
                    st.write(f"- {warning}")


def render_advisor_page(students):
    st.subheader("Theo dõi sinh viên")
    if not students:
        st.info("Chưa có hồ sơ sinh viên.")
        return

    rows = []
    for student in students:
        activities = load_activities(student["student_id"])
        status, study_hours, work_hours, total_hours, _ = assess_student(student, activities)
        rows.append(
            {
                "Trạng thái": status,
                "Sinh viên": student["full_name"],
                "MSSV": student["student_id"],
                "Mã ngành": student["major_code"],
                "GPA": f"{student['current_gpa']:.2f}",
                "Tín chỉ": student["credits"],
                "Học (giờ/tuần)": round(study_hours, 1),
                "Làm thêm (giờ/tuần)": round(work_hours, 1),
                "Tổng lịch (giờ/tuần)": round(total_hours, 1),
            }
        )
    st.caption(
        "Tổng hợp lịch tuần từ thứ Hai đến Chủ nhật. "
        "Màu sắc là gợi ý sàng lọc, không thay thế đánh giá của cố vấn."
    )
    st.dataframe(rows, width="stretch", hide_index=True)

    st.subheader("Gợi ý trao đổi")
    for student in students:
        activities = load_activities(student["student_id"])
        status, _, _, _, warnings = assess_student(student, activities)
        if status != "Xanh" or student["current_gpa"] < student["target_gpa"]:
            with st.expander(
                f"{status} · {student['full_name']} ({student['student_id']})"
            ):
                for warning in warnings:
                    st.write(f"- {warning}")
                if student["learning_goal"]:
                    st.write(f"**Mục tiêu:** {student['learning_goal']}")


def apply_custom_styles():
    st.markdown(
        """
        <style>
        :root {
            color-scheme: light;
        }
        body {
            color: #3b2924;
        }
        [data-testid="stAppViewContainer"] {
            background: linear-gradient(120deg, #fff7f7 0%, #ffffff 58%, #fffafa 100%);
            color: #3b2924;
        }
        [data-testid="stHeader"] {
            background: rgba(255, 255, 255, 0.88);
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
        [data-testid="stSidebar"],
        [data-testid="stMetricLabel"],
        [data-testid="stMetricValue"],
        [data-testid="stMetricDelta"] {
            color: #3b2924 !important;
            font-weight: 700;
        }
        [data-testid="stWidgetLabel"],
        [data-testid="stWidgetLabel"] p,
        [data-testid="stRadio"] label,
        [data-testid="stCheckbox"] label,
        [data-testid="stExpander"] summary {
            color: #3b2924 !important;
            font-weight: 700;
        }
        [data-testid="stCaptionContainer"] p {
            font-size: 0.95rem;
            color: #3b2924 !important;
            font-weight: 700;
        }
        [data-testid="stTextInput"] input,
        [data-testid="stNumberInput"] input,
        [data-testid="stDateInput"] input,
        [data-testid="stTimeInput"] input,
        [data-testid="stTextArea"] textarea {
            color: #3b2924 !important;
            background-color: #ffffff !important;
            border: 1px solid #e5c7cb !important;
            border-radius: 8px;
            -webkit-text-fill-color: #3b2924 !important;
            font-weight: 600;
        }
        [data-testid="stTextInput"] input::placeholder,
        [data-testid="stTextArea"] textarea::placeholder {
            color: #3b2924 !important;
            opacity: 1;
            font-weight: 600;
        }
        [data-baseweb="select"] > div,
        [data-testid="stDateInput"] [data-baseweb="input"],
        [data-testid="stTimeInput"] [data-baseweb="input"],
        [data-testid="stNumberInput"] [data-baseweb="input"] {
            color: #3b2924 !important;
            background-color: #ffffff !important;
            border-color: #e5c7cb !important;
        }
        [data-baseweb="select"] * {
            color: #3b2924 !important;
            font-weight: 600;
        }
        [data-testid="stSelectbox"] .react-aria-ComboBox {
            color: #3b2924 !important;
            background-color: #ffffff !important;
            border: 1px solid #e5c7cb !important;
            border-radius: 8px;
        }
        [data-baseweb="select"] input {
            color: #3b2924 !important;
            -webkit-text-fill-color: #3b2924 !important;
        }
        [data-baseweb="popover"],
        [data-baseweb="menu"],
        [role="listbox"] {
            color: #3b2924 !important;
            background-color: #ffffff !important;
        }
        [data-baseweb="popover"] * {
            color: #3b2924 !important;
        }
        [data-baseweb="popover"] button,
        [role="option"] {
            color: #3b2924 !important;
            background-color: #ffffff !important;
        }
        [data-baseweb="popover"] button:hover,
        [role="option"]:hover {
            background-color: #fff0f1 !important;
        }
        h1 {
            color: #3b2924;
            font-weight: 800;
            letter-spacing: -0.035em;
        }
        h2, h3 {
            color: #4a302a;
            font-weight: 750;
            border-left: 3px solid #e8b5bc;
            padding-left: 0.55rem;
        }
        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #fff1f2 0%, #ffffff 62%, #fff7f7 100%);
            border-right: 1px solid rgba(166, 78, 90, 0.14);
        }
        [data-testid="stMetric"] {
            background: linear-gradient(145deg, #ffffff, #fff4f4);
            border: 1px solid rgba(216, 159, 167, 0.48);
            border-radius: 14px;
            padding: 1rem 1.1rem;
            box-shadow: 0 5px 18px rgba(132, 59, 50, 0.05);
        }
        [data-testid="stForm"] {
            background: linear-gradient(145deg, rgba(255, 255, 255, 0.98), rgba(255, 246, 246, 0.98));
            border: 1px solid rgba(166, 78, 90, 0.14);
            border-radius: 16px;
            padding: 1.25rem;
            box-shadow: 0 8px 24px rgba(132, 59, 50, 0.05);
        }
        [data-testid="stDataFrame"] {
            border: 1px solid rgba(166, 78, 90, 0.14);
            border-radius: 14px;
            overflow: hidden;
            box-shadow: 0 5px 18px rgba(132, 59, 50, 0.05);
        }
        div[class*="st-key-schedule-study"] {
            background: #e8f1fc;
            border-color: #bfd5f1;
            color: #28527d;
        }
        div[class*="st-key-schedule-extracurricular"] {
            background: #fff5d9;
            border-color: #f0dda0;
            color: #765914;
        }
        div[class*="st-key-schedule-work"] {
            background: #fdebed;
            border-color: #efc3c8;
            color: #8b3f49;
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
            color: #3b2924 !important;
            font-weight: 700;
        }
        div.stButton > button,
        div.stFormSubmitButton > button {
            border: 1px solid #e9c2c7;
            border-radius: 10px;
            color: #783c45 !important;
            -webkit-text-fill-color: #783c45;
            background: linear-gradient(120deg, #f8e3e5 0%, #f3d9dc 100%);
            font-weight: 600;
            transition: transform 120ms ease, box-shadow 120ms ease;
        }
        div.stButton > button *,
        div.stFormSubmitButton > button * {
            color: #783c45 !important;
            -webkit-text-fill-color: #783c45;
        }
        div.stButton > button:hover,
        div.stFormSubmitButton > button:hover {
            color: #71343d !important;
            background: linear-gradient(120deg, #f1d0d4 0%, #ecc3c8 100%);
            box-shadow: 0 5px 14px rgba(164, 71, 48, 0.12);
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
        page_icon="",
        layout="wide",
    )
    apply_custom_styles()
    initialize_database()

    students = load_students()
    with st.sidebar:
        st.caption("Quản lý lịch học và hoạt động")
        page = st.radio(
            "Điều hướng",
            ["Sinh viên", "Cố vấn học tập"],
            captions=["Lịch học và thống kê", "Theo dõi sinh viên"],
        )

    if page == "Sinh viên":
        if students:
            st.title("Quản lý thời gian học tập")
            with st.expander("Tạo hồ sơ sinh viên"):
                render_student_registration()
            render_student_page(students)
        else:
            st.title("Quản lý thời gian học tập")
            st.info("Tạo hồ sơ sinh viên để bắt đầu lập kế hoạch.")
            render_student_registration()
    else:
        st.title("Theo dõi sinh viên")
        render_advisor_page(students)


if __name__ == "__main__":
    main()
