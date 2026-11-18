import sqlite3
from datetime import date, datetime, time, timedelta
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
    "Chủ nhật",
    "Thứ 2",
    "Thứ 3",
    "Thứ 4",
    "Thứ 5",
    "Thứ 6",
    "Thứ 7",
)


def start_of_week(reference_date):
    return reference_date - timedelta(days=(reference_date.weekday() + 1) % 7)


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
            """
        )


def load_students():
    with get_connection() as connection:
        return connection.execute(
            "SELECT * FROM students ORDER BY full_name"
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
    st.subheader("Thêm hoạt động")
    with st.form("add_activity", clear_on_submit=True):
        title = st.text_input("Tên môn học / hoạt động")
        category = st.selectbox("Loại hoạt động", ACTIVITY_TYPES)
        activity_date = st.date_input("Ngày", value=date.today())
        time_columns = st.columns(2)
        start = time_columns[0].time_input("Bắt đầu", value=time(8, 0), step=timedelta(minutes=30))
        end = time_columns[1].time_input("Kết thúc", value=time(9, 0), step=timedelta(minutes=30))
        submitted = st.form_submit_button("Thêm hoạt động")

    if submitted:
        if not title.strip():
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


def render_activity_card(activity, show_time=True):
    category = LEGACY_ACTIVITY_TYPES.get(activity["category"], activity["category"])
    color = ACTIVITY_COLORS.get(category, "extracurricular")
    with st.container(key=f"schedule-{color}-{activity['id']}", border=True):
        if show_time:
            st.markdown(f"**{activity['start_time']} – {activity['end_time']}**")
        st.text(activity["title"])
        if show_time:
            st.caption(category)


def render_schedule_list(student, start_date, end_date, activities=None):
    if activities is None:
        activities = load_activities(student["student_id"], start_date, end_date)
    is_week = (end_date - start_date).days == 6
    if is_week:
        st.subheader("Thời khóa biểu trong tuần")
        with st.container(key="schedule-period"):
            st.caption(
                f"Tuần {start_date:%d/%m}–{end_date:%d/%m/%Y} · "
                "Cột là ngày trong tuần, hàng là giờ bắt đầu."
            )
    else:
        st.subheader(f"Lịch từ {start_date:%d/%m/%Y} đến {end_date:%d/%m/%Y}")
    if not activities:
        st.info("Chưa có hoạt động nào trong khoảng thời gian này.")
        return activities

    if is_week:
        activities_by_slot = {}
        for activity in activities:
            key = (activity["start_time"], activity["activity_date"])
            activities_by_slot.setdefault(key, []).append(activity)
        days = [
            start_date + timedelta(days=offset)
            for offset in range((end_date - start_date).days + 1)
        ]
        day_columns = st.columns([0.8] + [1] * len(days), gap="small")
        day_columns[0].caption("Giờ")
        for column, day in zip(day_columns[1:], days):
            weekday = WEEKDAY_LABELS[(day.weekday() + 1) % 7]
            column.markdown(f"**{weekday}**")
            column.caption(f"{day:%d/%m}")
        time_slots = sorted({item["start_time"] for item in activities})
        for start_time in time_slots:
            row = st.columns([0.8] + [1] * len(days), gap="small")
            row[0].markdown(f"**{start_time}**")
            for column, day in zip(row[1:], days):
                slot_activities = activities_by_slot.get(
                    (start_time, day.isoformat()), []
                )
                with column:
                    if slot_activities:
                        for activity in slot_activities:
                            render_activity_card(activity, show_time=False)
                    else:
                        st.caption("—")
    else:
        activities_by_day = {}
        for activity in activities:
            activities_by_day.setdefault(activity["activity_date"], []).append(activity)
        for activity_date, day_activities in activities_by_day.items():
            day = datetime.strptime(activity_date, "%Y-%m-%d")
            day_label, day_schedule = st.columns([1, 5], vertical_alignment="center")
            day_label.markdown(f"**{day:%d/%m/%Y}**")
            with day_schedule:
                activity_columns = st.columns(
                    len(day_activities), vertical_alignment="center"
                )
                for column, activity in zip(activity_columns, day_activities):
                    with column:
                        render_activity_card(activity)
    delete_options = {
        f"{item['activity_date']} | {item['start_time']} | {item['title']}": item["id"]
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
        f"{student['full_name']} ({student['student_id']})": student
        for student in students
    }
    profile_column, period_column, date_column = st.columns([1.5, 0.8, 1])
    selected_name = profile_column.selectbox(
        "Chọn hồ sơ sinh viên", list(student_options)
    )
    student = student_options[selected_name]

    period = period_column.radio(
        "Xem kế hoạch",
        ["Tuần", "Tháng"],
        horizontal=True,
        key=f"period_{student['student_id']}",
    )
    reference_date = date_column.date_input(
        "Ngày xem",
        value=date.today(),
        key=f"reference_{student['student_id']}",
    )

    if period == "Tuần":
        start_date = start_of_week(reference_date)
        end_date = start_date + timedelta(days=6)
    else:
        start_date = reference_date.replace(day=1)
        next_month = (start_date.replace(day=28) + timedelta(days=4)).replace(day=1)
        end_date = next_month - timedelta(days=1)

    activities = load_activities(student["student_id"], start_date, end_date)
    status, study_hours, work_hours, total_hours, warnings = assess_student(
        student, activities, (end_date - start_date).days + 1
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
        render_schedule_list(student, start_date, end_date, activities)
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

    reference_date = st.date_input("Ngày xem", value=date.today(), key="advisor_reference")
    start_date = start_of_week(reference_date)
    end_date = start_date + timedelta(days=6)
    rows = []
    for student in students:
        activities = load_activities(student["student_id"], start_date, end_date)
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
        f"Tổng hợp lịch tuần {start_date:%d/%m}–{end_date:%d/%m}. "
        "Màu sắc là gợi ý sàng lọc, không thay thế đánh giá của cố vấn."
    )
    st.dataframe(rows, width="stretch", hide_index=True)

    st.subheader("Gợi ý trao đổi")
    for student in students:
        activities = load_activities(student["student_id"], start_date, end_date)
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
            background: linear-gradient(135deg, #fff1f3 0%, #fff7f8 52%, #ffeff2 100%);
            color: #3b2924;
        }
        [data-testid="stMain"] {
            background: linear-gradient(135deg, #fff1f3 0%, #fff7f8 52%, #ffeff2 100%);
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
        div[class*="st-key-schedule-period"] [data-testid="stCaptionContainer"] p {
            color: #3b2924 !important;
            font-size: 0.92rem;
            font-weight: 400;
            line-height: 1.5;
        }
        div[class*="st-key-distribution-empty-state"] [data-testid="stAlert"] {
            background: linear-gradient(120deg, #fff0f2 0%, #fff7f8 100%);
            border: 1px solid #f0c5cc;
            border-radius: 12px;
        }
        div[class*="st-key-distribution-empty-state"] [data-testid="stAlert"] p {
            color: #3b2924 !important;
            font-weight: 400;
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
            color: #a84355 !important;
            -webkit-text-fill-color: #a84355 !important;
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
            color: #3b2924;
        }
        div[class*="st-key-schedule-extracurricular"] {
            background: #fff5d9;
            border-color: #f0dda0;
            color: #3b2924;
        }
        div[class*="st-key-schedule-work"] {
            background: #fdebed;
            border-color: #efc3c8;
            color: #3b2924;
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
            color: #3b2924 !important;
            -webkit-text-fill-color: #3b2924;
            background: linear-gradient(120deg, #f8e3e5 0%, #f3d9dc 100%);
            font-weight: 600;
            transition: transform 120ms ease, box-shadow 120ms ease;
        }
        div.stButton > button *,
        div.stFormSubmitButton > button * {
            color: #3b2924 !important;
            -webkit-text-fill-color: #3b2924;
        }
        div.stButton > button:hover,
        div.stFormSubmitButton > button:hover {
            color: #3b2924 !important;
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
