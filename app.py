import html
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path

import streamlit as st


DATABASE_PATH = Path(__file__).with_name("student_planner.db")
ACTIVITY_TYPES = ["Học", "Học trên giảng đường", "Hoạt động ngoài giờ", "Làm thêm"]
RECURRING_ACTIVITY_TYPE = "Học trên giảng đường"
WEEKDAY_LABELS = (
    "Chủ nhật",
    "Thứ 2",
    "Thứ 3",
    "Thứ 4",
    "Thứ 5",
    "Thứ 6",
    "Thứ 7",
)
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
}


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
            CREATE TABLE IF NOT EXISTS advisor_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id TEXT NOT NULL REFERENCES students(student_id),
                message TEXT NOT NULL,
                sent_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS semester_settings (
                student_id TEXT PRIMARY KEY REFERENCES students(student_id),
                week_one_start_date TEXT NOT NULL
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
            """
        )


def load_students():
    with get_connection() as connection:
        return connection.execute(
            "SELECT * FROM students ORDER BY full_name"
        ).fetchall()


def load_activities(student_id, start_date, end_date):
    with get_connection() as connection:
        activities = [
            dict(activity, schedule_kind="single")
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
            weekday = (activity_date.weekday() + 1) % 7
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


def assess_student(student, activities, period_days=7):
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
    category = st.selectbox(
        "Loại hoạt động",
        ACTIVITY_TYPES,
        key=f"activity_category_{student['student_id']}",
    )
    with st.form("add_activity", clear_on_submit=True):
        title = st.text_input("Tên môn học / hoạt động")
        if category == RECURRING_ACTIVITY_TYPE:
            weekday = WEEKDAY_LABELS.index(
                st.selectbox(
                    "Thứ học",
                    WEEKDAY_LABELS,
                    key=f"activity_weekday_{student['student_id']}",
                )
            )
            activity_date = None
            st.caption("Lịch này lặp lại hằng tuần từ tuần 1 đến tuần 19.")
        else:
            weekday = None
            activity_date = st.date_input(
                "Ngày",
                value=date.today(),
                key=f"activity_date_{student['student_id']}",
            )
        time_columns = st.columns(2)
        start = time_columns[0].time_input(
            "Bắt đầu", value=time(8, 0), step=timedelta(minutes=30)
        )
        end = time_columns[1].time_input(
            "Kết thúc", value=time(9, 0), step=timedelta(minutes=30)
        )
        submitted = st.form_submit_button("Thêm hoạt động")

    if submitted:
        if not title.strip():
            st.error("Vui lòng nhập tên môn học hoặc hoạt động.")
            return
        if end <= start:
            st.error("Giờ kết thúc phải sau giờ bắt đầu trong cùng ngày.")
            return

        semester_start = load_semester_start_date(student["student_id"])
        if category == RECURRING_ACTIVITY_TYPE and semester_start is None:
            st.error("Vui lòng thiết lập ngày bắt đầu tuần 1 của học kỳ trước.")
            return

        if category == RECURRING_ACTIVITY_TYPE:
            week_one_weekday = (semester_start.weekday() + 1) % 7
            first_offset = (weekday - week_one_weekday) % 7
            occurrence_dates = [
                semester_start + timedelta(days=first_offset + week * 7)
                for week in range(19)
            ]
        else:
            occurrence_dates = []

        with get_connection() as connection:
            if category == RECURRING_ACTIVITY_TYPE:
                conflict = connection.execute(
                    """
                    SELECT 1 FROM recurring_activities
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
                if not conflict:
                    for occurrence_date in occurrence_dates:
                        conflict = connection.execute(
                            """
                            SELECT 1 FROM activities
                            WHERE student_id = ? AND activity_date = ?
                                AND start_time < ? AND end_time > ?
                            LIMIT 1
                            """,
                            (
                                student["student_id"],
                                occurrence_date.isoformat(),
                                end.strftime("%H:%M"),
                                start.strftime("%H:%M"),
                            ),
                        ).fetchone()
                        if conflict:
                            break
            else:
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
                if (
                    not conflict
                    and semester_start is not None
                    and 1
                    <= (activity_date - semester_start).days // 7 + 1
                    <= 19
                ):
                    weekday = (activity_date.weekday() + 1) % 7
                    conflict = connection.execute(
                        """
                        SELECT 1 FROM recurring_activities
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
            if category == RECURRING_ACTIVITY_TYPE:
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
                        category,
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
                        category,
                        title.strip(),
                    ),
                )
        if category == RECURRING_ACTIVITY_TYPE:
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
    days = [start_date + timedelta(days=offset) for offset in range(7)]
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
    today = date.today()

    weekday_short = ("CN", "Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7")
    header_cells = [
        '<div class="calendar-heading calendar-time-heading"></div>'
    ]
    day_columns = []
    for day in days:
        today_class = " is-today" if day == today else ""
        date_label = (
            f'<span class="calendar-date{today_class}">{day.day}</span>'
            if day == today
            else f'<span class="calendar-date">{day.day}</span>'
        )
        header_cells.append(
            f'<div class="calendar-heading{today_class}">'
            f'<span class="calendar-weekday">{weekday_short[(day.weekday() + 1) % 7]}</span>'
            f"{date_label}</div>"
        )

        day_events = []
        for activity in activities:
            if activity["activity_date"] != day.isoformat():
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

        today_class = " is-today" if day == today else ""
        day_columns.append(
            f'<div class="calendar-day{today_class}">'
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
        .calendar-heading.is-today {{ background: #ffe9ee; }}
        .calendar-weekday {{ white-space: nowrap; }}
        .calendar-date {{
            display: flex;
            align-items: center;
            justify-content: center;
            width: 28px;
            height: 28px;
            border-radius: 50%;
            background: #fcebf0;
            color: var(--ink);
            font-size: 14px;
            font-weight: 650;
        }}
        .calendar-date.is-today {{
            background: #d94f73;
            color: #fff;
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
        .calendar-day.is-today {{ background-color: #fff7f8; }}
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


def render_schedule_list(student, start_date, end_date, activities=None):
    if activities is None:
        activities = load_activities(student["student_id"], start_date, end_date)
    is_week = (end_date - start_date).days == 6
    if is_week:
        render_week_calendar(start_date, activities)
    else:
        st.subheader(f"Lịch từ {start_date:%d/%m/%Y} đến {end_date:%d/%m/%Y}")
    if not activities:
        st.info("Chưa có hoạt động nào trong khoảng thời gian này.")
        if not is_week:
            return activities

    if not is_week:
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
    if not activities:
        return activities

    delete_options = {}
    for item in activities:
        if item["schedule_kind"] == "recurring":
            label = (
                f"Cả học kỳ · {WEEKDAY_LABELS[item['weekday']]} · "
                f"{item['start_time']} · {item['title']}"
            )
        else:
            label = (
                f"{item['activity_date']} · {item['start_time']} · {item['title']}"
            )
        delete_options[label] = (item["schedule_kind"], item["id"])
    with st.expander("Quản lý hoạt động"):
        selected = st.selectbox(
            "Chọn lịch hoặc hoạt động cần xóa",
            list(delete_options),
            key=f"delete_{student['student_id']}",
        )
        if st.button(
            "Xóa mục đã chọn", key=f"delete_button_{student['student_id']}"
        ):
            schedule_kind, activity_id = delete_options[selected]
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
        f"{student['full_name']} ({student['student_id']})": student
        for student in students
    }
    selected_name = st.selectbox(
        "Chọn hồ sơ sinh viên", list(student_options)
    )
    student = student_options[selected_name]

    week_one_start = load_semester_start_date(student["student_id"])
    semester_key = f"semester_week_one_{student['student_id']}"
    if semester_key not in st.session_state:
        st.session_state[semester_key] = week_one_start or date.today()
    with st.expander("Thiết lập học kỳ"):
        selected_week_one_start = st.date_input(
            "Ngày bắt đầu tuần 1",
            key=semester_key,
        )
        st.caption(
            "Thời khóa biểu giảng đường sẽ lặp lại từ ngày này trong 19 tuần."
        )
    if selected_week_one_start != week_one_start:
        save_semester_start_date(student["student_id"], selected_week_one_start)

    render_student_messages(student)

    reference_key = f"reference_{student['student_id']}"
    controls = st.columns([3.4, 0.6, 1, 0.6, 2], vertical_alignment="center")
    period = controls[4].radio(
        "Xem kế hoạch",
        ["Tuần", "Tháng"],
        horizontal=True,
        label_visibility="collapsed",
        key=f"period_{student['student_id']}",
    )
    reference_date = st.session_state.setdefault(reference_key, date.today())

    if period == "Tuần":
        start_date = start_of_week(reference_date)
        end_date = start_date + timedelta(days=6)
        period_label = (
            f"{start_date.day} – {end_date.day} tháng {end_date.month}, "
            f"{end_date.year}"
            if start_date.month == end_date.month
            else (
                f"{start_date.day} tháng {start_date.month} – "
                f"{end_date.day} tháng {end_date.month}, {end_date.year}"
                if start_date.year == end_date.year
                else f"{start_date.day} tháng {start_date.month}, {start_date.year} – "
                f"{end_date.day} tháng {end_date.month}, {end_date.year}"
            )
        )
        heading = (
            "Kế hoạch tuần này"
            if start_date <= date.today() <= end_date
            else "Kế hoạch tuần"
        )
        step_days = 7
    else:
        start_date = reference_date.replace(day=1)
        next_month = (start_date.replace(day=28) + timedelta(days=4)).replace(day=1)
        end_date = next_month - timedelta(days=1)
        period_label = f"Tháng {start_date.month}, {start_date.year}"
        heading = (
            "Kế hoạch tháng này"
            if (start_date.year, start_date.month)
            == (date.today().year, date.today().month)
            else "Kế hoạch tháng"
        )
        step_days = 0

    controls[0].markdown(
        f'<div style="font-size:22px;font-weight:650;line-height:1.25;color:#203541">'
        f"{html.escape(heading)}</div>"
        f'<div style="font-size:12px;color:#748697;margin-top:5px">'
        f"{html.escape(period_label)}</div>",
        unsafe_allow_html=True,
    )
    if controls[1].button("‹", key=f"calendar_previous_{student['student_id']}"):
        if period == "Tuần":
            reference_date -= timedelta(days=step_days)
        else:
            reference_date = (
                reference_date.replace(day=1) - timedelta(days=1)
            ).replace(day=1)
        st.session_state[reference_key] = reference_date
        st.rerun()
    if controls[2].button("Hôm nay", key=f"calendar_today_{student['student_id']}"):
        st.session_state[reference_key] = date.today()
        st.rerun()
    if controls[3].button("›", key=f"calendar_next_{student['student_id']}"):
        if period == "Tuần":
            reference_date += timedelta(days=step_days)
        else:
            reference_date = (
                reference_date.replace(day=28) + timedelta(days=4)
            ).replace(day=1)
        st.session_state[reference_key] = reference_date
        st.rerun()

    activities = load_activities(student["student_id"], start_date, end_date)
    status, study_hours, work_hours, total_hours, warnings = assess_student(
        student, activities, (end_date - start_date).days + 1
    )

    st.caption(
        f"Mã ngành: {student['major_code']} · GPA: {student['current_gpa']:.2f}/4.00"
    )
    if student["learning_goal"]:
        st.caption(f"Mục tiêu: {student['learning_goal']}")

    with st.expander("Thêm hoạt động"):
        render_schedule(student)

    render_schedule_list(student, start_date, end_date, activities)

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
    recipient_activities = load_activities(
        recipient["student_id"], start_date, end_date
    )
    _, _, _, _, recipient_warnings = assess_student(
        recipient, recipient_activities
    )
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

    sent_messages = load_advisor_messages(recipient["student_id"])
    if sent_messages:
        with st.expander(
            f"Tin nhắn đã gửi cho {recipient['full_name']} "
            f"({len(sent_messages)})"
        ):
            for item in sent_messages:
                sent_at = datetime.fromisoformat(item["sent_at"])
                st.caption(f"Đã gửi · {sent_at:%d/%m/%Y %H:%M}")
                st.write(item["message"])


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
            background: #e8f5f1;
            border-color: #b7ddd3;
            color: #3b2924;
        }
        div[class*="st-key-schedule-extracurricular"] {
            background: #eaf0fc;
            border-color: #c5d4f1;
            color: #3b2924;
        }
        div[class*="st-key-schedule-work"] {
            background: #fff3df;
            border-color: #f0d7ad;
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
