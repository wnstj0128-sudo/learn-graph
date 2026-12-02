from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QBoxLayout, QCheckBox, QVBoxLayout, QWidget

from .data import DAYS, date_label, today, visible_status
from .ui import (
    MOCHA, Page, button, card, clear, combo, day_field, datetime_field, edit_form, label,
    line, open_resource, plain, row, rule, time_field, spin, yes,
)

PRIORITIES = ("낮음", "보통", "높음")
STATUSES = (("예정", "planned"), ("진행 중", "working"), ("완료", "done"))


def space_options(store, courses=False):
    return [
        (s["name"] + (f" · {s['semester']}" if s["semester"] else " · 프로젝트"), s["id"])
        for s in store.spaces("course" if courses else None)
    ]


def week_start(day):
    return day - timedelta(days=day.weekday())


def item_detail(item, clock=None):
    status = visible_status(item, clock)
    dates = item["due"].replace("T", " ")
    extra = (
        f"{item['week']}주차  ·  시작 {item['starts']}  ·  마감 {dates[:10]}" if item["kind"] == "lecture"
        else f"마감 {dates}  ·  우선순위 {PRIORITIES[item['priority']]}"
    )
    return status, f"{item['space']}  ·  {extra}" + ("  ·  매주 반복" if item["series_id"] else "")


def check_item(app, item, text=None, refresh=True):
    box = QCheckBox(text or "")
    box.setChecked(item["status"] == "done")

    def change(checked):
        if app.safe(lambda: (app.store.set_item_done(item["id"], checked), True)[1]) and refresh:
            app.refresh()
        else:
            refreshed = app.safe(lambda: app.store.get("items", item["id"]), lambda _message: None)
            if refreshed:
                box.blockSignals(True)
                box.setChecked(refreshed["status"] == "done")
                box.blockSignals(False)

    box.toggled.connect(change)
    return box


def agenda_entry(app, layout, title, detail, box=None):
    name = label(title, wrap=True)
    if box:
        box.setAccessibleName(title)
        if box.isChecked():
            font = name.font()
            font.setStrikeOut(True)
            name.setFont(font)
    line_layout = row(*([box] if box else []))
    names = QVBoxLayout()
    names.setSpacing(2)
    names.addWidget(name)
    names.addWidget(label(detail, "muted", True))
    line_layout.addLayout(names, 1)
    layout.addLayout(line_layout)


def date_classes(app, day):
    semester = app.store.semester()
    if not semester:
        return []
    return app.store.timetable(semester["id"], day.weekday())


def agenda(app, layout, day, items, all_active=False):
    classes = date_classes(app, day)
    checks = {r["session_id"] for r in app.store.rows("SELECT session_id FROM plan_checks WHERE day=?", day.isoformat())}
    matching = [item for item in items if item["due"][:10] == day.isoformat() or (
        item["kind"] == "lecture" and (item["starts"] == day.isoformat() or (
            all_active and item["starts"] <= day.isoformat() and item["status"] != "done"
        ))
    )]
    entries = 0
    for lesson in classes:
        if entries:
            layout.addWidget(rule())
        box = QCheckBox()
        box.setChecked(lesson["id"] in checks)

        def change(checked, key=lesson["id"], widget=box):
            if app.safe(lambda: (app.store.check_class(key, day, checked), True)[1]):
                app.refresh()
            else:
                widget.blockSignals(True)
                widget.setChecked(not checked)
                widget.blockSignals(False)

        box.toggled.connect(change)
        agenda_entry(app, layout, lesson["name"],
                     f"{lesson['starts']}–{lesson['ends']}  ·  {lesson['display_room'] or '수업'}", box)
        entries += 1
    for item in matching:
        if entries:
            layout.addWidget(rule())
        status, _ = item_detail(item)
        kind = f"온라인 강의 · {item['week']}주차" if item["kind"] == "lecture" else f"제출 {item['due'][11:16]}"
        agenda_entry(app, layout, item["title"], f"{item['space']}  ·  {kind}  ·  {status}", check_item(app, item))
        entries += 1
    if not entries:
        layout.addWidget(label("예정된 학습 일정이 없습니다.", "muted"))


class Dashboard(Page):
    def __init__(self, app):
        super().__init__(app, "")
        day = today()
        iso = day.isoformat()
        anchor = week_start(day)
        semester = self.store.semester()
        items = self.store.items()
        pending = self.store.active_lectures(day)
        tasks = [item for item in items if item["kind"] == "task" and item["status"] != "done"]
        hero, interior = card("hero", (25, 22, 25, 22))
        interior.addLayout(row(label(f"{day.year}년 {date_label(day)}", "caption"), None,
                               label(semester["name"], "badge") if semester else button("학기 설정", lambda: app.go("settings"))))
        greeting = self.store.setting("name").strip()
        interior.addWidget(label(f"{greeting}님, 안녕하세요" if greeting else "오늘의 학습 대시보드", "greeting", True))
        interior.addLayout(row(label("오늘 해야 할 학습을 확인하세요.", "muted"), None,
                               button("＋ 과제 추가", lambda: self.quick_add("task"), "primary")))
        self.layout.addWidget(hero)

        metrics = row()
        for title, count, annotation, page, params in (
            ("오늘 수업", len(date_classes(app, day)), "현재 학기 시간표", "timetable", {"weekday": day.weekday()}),
            ("미완료 과제", len(tasks), f"오늘 마감 {sum(x['due'][:10] == iso for x in tasks)}개", "tasks", {"filter_by": "open"}),
            ("미수강 강의", len(pending), "수강 시작일이 된 강의", "lectures", {"filter_by": "active"}),
        ):
            tile, inside = card(margins=(16, 13, 16, 13))
            inside.addLayout(row(label(title, "caption"), None,
                                 button("↗", lambda p=page, v=params: app.go(p, **v), "quiet")))
            inside.addWidget(label(f"{count}개", "metric"))
            inside.addWidget(label(annotation, "muted", True))
            metrics.addWidget(tile, 1)
        self.layout.addLayout(metrics)

        columns = row()
        today_card, today_layout = card()
        today_layout.addLayout(row(label("오늘의 학습 일정", "section"), None,
                                   button("플래너 보기", lambda: app.go("planner"), "quiet")))
        agenda(app, today_layout, day, items, all_active=True)
        today_layout.addStretch()
        alerts, alerts_layout = card()
        alerts_layout.addWidget(label("학습 알림", "section"))
        if pending:
            alerts_layout.addWidget(label(f"미수강 강의 {len(pending)}개", "badge"))
            for item in pending[:4]:
                alerts_layout.addWidget(label(f"• {item['space']} · {item['title']}", wrap=True))
            alerts_layout.addWidget(button("미수강 강의 확인", lambda: app.go("lectures", filter_by="active"), "accent"))
        else:
            message = (
                "오늘 예정된 온라인 강의를 모두 완료했습니다."
                if any(item["kind"] == "lecture" and item["starts"] <= iso for item in items)
                else "오늘 확인할 온라인 강의가 없습니다."
            )
            alerts_layout.addWidget(label(message, "muted", True))
        alerts_layout.addWidget(rule())
        tomorrow = (day + timedelta(days=1)).isoformat()
        end = (anchor + timedelta(days=6)).isoformat()
        for title, count, status in (
            ("오늘 마감", sum(x["due"][:10] == iso for x in tasks), "today"),
            ("내일 마감", sum(x["due"][:10] == tomorrow for x in tasks), "tomorrow"),
            ("이번 주 마감", sum(anchor.isoformat() <= x["due"][:10] <= end for x in tasks), "week"),
            ("기한 초과", sum(visible_status(x) == "기한 초과" for x in tasks), "over"),
        ):
            count_label = label(f"{count}개", "dangerText" if count and status in ("today", "over") else "muted")
            alerts_layout.addLayout(row(label(title), None, count_label,
                                        button("보기", lambda f=status: app.go("tasks", filter_by=f), "quiet")))
        alerts_layout.addStretch()
        columns.addWidget(today_card, 3)
        columns.addWidget(alerts, 2)
        self.columns = columns
        self.layout.addLayout(columns)
        week = self.section("이번 주 학습 일정")
        week.addWidget(label(f"{date_label(anchor)} – {date_label(anchor + timedelta(days=6))}", "muted"))
        strip = row()
        for offset in range(7):
            current = anchor + timedelta(days=offset)
            key = current.isoformat()
            count = len(date_classes(app, current)) + sum(
                item["due"][:10] == key or (item["kind"] == "lecture" and item["starts"] == key) for item in items
            )
            chip = button(f"{DAYS[offset]} {current.day}\n{count}개", lambda d=current: app.go("planner", focus=d),
                          "primary" if current == day else "")
            chip.setStyleSheet("padding-left: 4px; padding-right: 4px;")
            strip.addWidget(chip, 1)
        week.addLayout(strip)
        self.finish()
        self.adjust_columns()

    def adjust_columns(self):
        available = self.app.main_scroll.viewport().width()
        direction = QBoxLayout.Direction.TopToBottom if available < 690 else QBoxLayout.Direction.LeftToRight
        if self.columns.direction() != direction:
            self.columns.setDirection(direction)

    def resizeEvent(self, event):
        self.adjust_columns()
        super().resizeEvent(event)

    def quick_add(self, kind):
        self.app.go("tasks" if kind == "task" else "lectures")
        self.app.page.edit()


class Planner(Page):
    def __init__(self, app, focus=None):
        focus = focus or today()
        start = week_start(focus)
        end = start + timedelta(days=6)
        super().__init__(app, "스터디 플래너", "수업, 과제, 온라인 강의를 날짜별로 확인합니다.",
                         (button("오늘", lambda: app.go("planner", focus=today())),))
        if end > today() + timedelta(days=28):
            self.store.generate(end - timedelta(days=28))
        week = self.section(f"{date_label(start)} – {date_label(end)}")
        week.addLayout(row(button("‹ 이전 주", lambda: app.go("planner", focus=focus - timedelta(weeks=1))),
                           None,
                           button("다음 주 ›", lambda: app.go("planner", focus=focus + timedelta(weeks=1)))))
        strip = row()
        for offset in range(7):
            current = start + timedelta(days=offset)
            chip = button(f"{DAYS[offset]} {current.day}", lambda d=current: app.go("planner", focus=d),
                          "primary" if current == focus else "")
            chip.setToolTip(date_label(current))
            strip.addWidget(chip, 1)
        week.addLayout(strip)
        listing = self.section(f"{date_label(focus)} 학습 일정")
        agenda(app, listing, focus, self.store.items(), all_active=(focus == today()))
        self.finish()


def minutes(value):
    hours, mins = map(int, value.split(":"))
    return hours * 60 + mins


class CalendarGrid(QWidget):
    def __init__(self, sessions, days, edit):
        super().__init__()
        self.sessions = sessions
        self.days = days
        self.first = min([8 * 60] + [minutes(r["starts"]) // 60 * 60 for r in sessions])
        self.last = max([18 * 60] + [(minutes(r["ends"]) + 59) // 60 * 60 for r in sessions])
        self.scale = 46 / 60
        self.setMinimumSize(65 + 74 * len(days), round((self.last - self.first) * self.scale) + 53)
        self.cards = []
        for session in sessions:
            title = f"{session['name']}\n{session['starts']}–{session['ends']}"
            block = button(title, lambda s=session: edit(s))
            block.setParent(self)
            color = QColor(session["color"])
            if not color.isValid():
                color = QColor(MOCHA)
            background = color.lighter(210).name()
            block.setStyleSheet(
                f"background: {background}; color: #291C16; border: 1px solid {color.name()};"
                f"border-left: 4px solid {color.name()}; border-radius: 7px; text-align: left; padding: 0 4px;"
            )
            block.setToolTip(f"{title}\n{session['display_room']} {session['display_professor']}".strip())
            self.cards.append((session, block))

    def column_width(self):
        return (self.width() - 64) / len(self.days)

    def resizeEvent(self, event):
        width = self.column_width()
        for session, block in self.cards:
            x = 63 + self.days.index(session["day"]) * width
            y = 38 + (minutes(session["starts"]) - self.first) * self.scale
            h = (minutes(session["ends"]) - minutes(session["starts"])) * self.scale
            block.setGeometry(round(x + 3), round(y + 1), round(width - 6), max(5, round(h - 2)))
        super().resizeEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        width = self.column_width()
        painter.fillRect(0, 0, self.width(), 37, QColor("#F8F2EB"))
        rect = self.rect()
        painter.setPen(QPen(QColor("#725746")))
        for index, weekday in enumerate(self.days):
            x = round(64 + width * index)
            painter.drawText(x, 0, round(width), 36, Qt.AlignmentFlag.AlignCenter, f"{DAYS[weekday]}요일")
        for hour in range(self.first, self.last + 1, 60):
            y = round(38 + (hour - self.first) * self.scale)
            painter.setPen(QPen(QColor("#EEE5DB")))
            painter.drawLine(62, y, rect.right(), y)
            painter.setPen(QPen(QColor("#846E60")))
            painter.drawText(5, y - 8, 51, 18, Qt.AlignmentFlag.AlignCenter, f"{hour // 60:02d}:00")
        painter.setPen(QPen(QColor("#EEE5DB")))
        for index in range(len(self.days) + 1):
            x = round(63 + width * index)
            painter.drawLine(x, 37, x, rect.bottom())


class Timetable(Page):
    def __init__(self, app, weekday=None):
        super().__init__(app, "내 시간표", "학기별 수업을 등록하고 수업 시간을 확인합니다.",
                         (button("＋ 수업 등록", self.edit, "primary"),))
        semester = self.store.semester()
        sidebar = self.section("시간표 보기")
        if not semester:
            sidebar.addLayout(row(label("시간표를 만들려면 학기와 과목을 추가하세요.", "muted", True), None,
                                  button("학기 추가", lambda: app.go("settings"))))
            self.finish()
            return
        picker = combo([(s["name"], s["id"]) for s in self.store.rows("SELECT * FROM semesters ORDER BY id DESC")],
                       semester["id"])
        picker.currentIndexChanged.connect(lambda _: app.select_semester(picker.currentData()))
        weekend = QCheckBox("주말 표시")
        weekend.setChecked(self.store.setting("weekend") == "1")
        weekend.toggled.connect(lambda value: app.update_settings(weekend=str(int(value))))
        days = combo([("전체 요일", None)] + [(f"{name}요일", index) for index, name in enumerate(DAYS)], weekday)
        days.currentIndexChanged.connect(lambda _: app.go("timetable", weekday=days.currentData()))
        sidebar.addLayout(row(label("현재 학기", "caption"), picker, days, weekend, None))
        subset = [weekday] if weekday is not None else list(range(7 if weekend.isChecked() else 5))
        sessions = [entry for entry in self.store.timetable(semester["id"], weekday) if entry["day"] in subset]
        listing, body = card(margins=(9, 9, 9, 9))
        body.addWidget(CalendarGrid(sessions, subset, self.edit))
        self.layout.addWidget(listing)
        if sessions:
            details = self.section("등록된 수업")
            for entry in sessions:
                self.add_lesson(details, entry)
        self.finish()

    def add_lesson(self, layout, entry):
        details = f"{DAYS[entry['day']]}요일 {entry['starts']}–{entry['ends']}"
        if entry["display_room"] or entry["display_professor"]:
            details += f"  ·  {entry['display_room']} {entry['display_professor']}".rstrip()
        layout.addLayout(row(label(entry["name"], wrap=True), label(details, "muted", True), None,
                             *self.actions(lambda: self.edit(entry), lambda: self.delete(entry))))

    def edit(self, existing=None):
        semester = self.store.semester()
        if not semester:
            self.app.go("settings")
            return
        courses = self.store.spaces("course", semester["id"])
        if not courses:
            self.app.info("현재 학기에 등록된 과목이 없습니다. 과목을 먼저 추가하세요.")
            self.app.go("spaces")
            return
        entry = existing or {}
        fields = {
            "space_id": ("과목", combo([(s["name"], s["id"]) for s in courses], entry.get("space_id"))),
            "day": ("요일", combo([(f"{name}요일", i) for i, name in enumerate(DAYS)], entry.get("day"))),
            "starts": ("시작 시간", time_field(entry.get("starts", "09:00"))),
            "ends": ("종료 시간", time_field(entry.get("ends", "10:00"))),
            "room": ("강의실 (선택)", line(entry.get("room", ""))),
            "professor": ("담당 교수 (선택)", line(entry.get("professor", ""))),
        }
        accepted, _ = edit_form(self.app, "수업 수정" if existing else "수업 등록", fields,
                                lambda values: self.store.save_session(values, entry.get("id")),
                                f"현재 학기  {semester['name']}")
        if accepted:
            self.app.refresh()

    def delete(self, entry):
        if yes(self.app, "수업 삭제", f"‘{entry['name']}’의 이 수업 시간과 해당 시간의 체크 기록을 삭제합니다."):
            self.app.mutate(lambda: self.store.delete("sessions", entry["id"]))


class Items(Page):
    def __init__(self, app, kind, filter_by="all"):
        self.kind = kind
        self.is_task = kind == "task"
        self.description = "과제" if self.is_task else "온라인 강의"
        super().__init__(
            app, "과제 관리" if self.is_task else "온라인 강의",
            "마감일과 우선순위를 확인하고 과제 진행 상태를 관리합니다." if self.is_task
            else "등록한 강의의 수강 완료 여부를 체크합니다. 강의 링크는 등록할 때 추가할 수 있습니다.",
            (button("＋ 과제 추가" if self.is_task else "＋ 강의 등록", self.edit, "primary"),),
        )
        filters = (
            [("전체", "all"), ("미완료", "open"), ("오늘 마감", "today"), ("내일 마감", "tomorrow"),
             ("이번 주 마감", "week"), ("기한 초과", "over"), ("완료", "done")] if self.is_task
            else [("전체", "all"), ("미수강", "active"), ("예정", "future"), ("기한 초과", "over"), ("완료", "done")]
        )
        self.query = line(placeholder="제목 또는 과목 검색")
        self.filter = combo(filters, filter_by)
        self.layout.addLayout(row(self.query, self.filter))
        listing = QWidget()
        listing.setObjectName("workspace")
        self.listing = QVBoxLayout(listing)
        self.listing.setContentsMargins(0, 0, 0, 0)
        self.listing.setSpacing(9)
        self.layout.addWidget(listing)
        self.query.textChanged.connect(self.populate)
        self.filter.currentIndexChanged.connect(self.filter_changed)
        self.populate()
        self.finish()

    def filter_changed(self):
        self.app.params["filter_by"] = self.filter.currentData()
        self.populate()

    def populate(self, *_args):
        clear(self.listing)
        mode = self.filter.currentData()
        day = today()
        iso = day.isoformat()
        beginning = week_start(day)
        end = beginning + timedelta(days=6)
        query = self.query.text().strip().casefold()
        matches = []
        for item in self.store.items(self.kind):
            due = item["due"][:10]
            done = item["status"] == "done"
            status, details = item_detail(item)
            passes = {
                "all": True, "open": not done, "active": not done and item["starts"] <= iso,
                "future": status == "예정", "over": status == "기한 초과", "done": done,
                "today": not done and due == iso, "tomorrow": not done and due == (day + timedelta(days=1)).isoformat(),
                "week": not done and beginning.isoformat() <= due <= end.isoformat(),
            }
            if passes[mode] and query in f"{item['title']} {item['space']}".casefold():
                matches.append((item, status, details))
        if not matches:
            empty, content = card()
            content.addWidget(label(f"표시할 {self.description} 항목이 없습니다.", "muted"))
            self.listing.addWidget(empty)
        for item, status, details in matches:
            panel, content = card()
            content.addLayout(row(label(item["title"], "section", True), None,
                                  label(status, "dangerText" if status == "기한 초과" else "badge"),
                                  *self.actions(lambda v=item: self.edit(v), lambda v=item: self.delete(v))))
            content.addWidget(label(details, "muted", True))
            if item["body"]:
                content.addWidget(label(item["body"], wrap=True))
            controls = row(check_item(self.app, item, "완료" if self.is_task else "수강 완료"), None)
            if item["resource"]:
                controls.addWidget(button("자료 열기", lambda v=item["resource"]: self.app.safe(
                    lambda: open_resource(self.app, v)), "quiet"))
            if item["series_id"]:
                controls.addWidget(button("반복 종료", lambda v=item: self.stop_series(v), "quiet"))
            content.addLayout(controls)
            self.listing.addWidget(panel)

    def edit(self, current=None):
        options = space_options(self.store, courses=not self.is_task)
        if not options:
            self.app.info("과목 또는 프로젝트를 먼저 추가하세요." if self.is_task else "과목을 먼저 추가하세요.")
            self.app.go("spaces")
            return
        entry = current or {}
        recurrence = QCheckBox("매주 같은 요일")
        end = day_field((today() + timedelta(weeks=12)).isoformat())
        end.setEnabled(False)
        recurrence.toggled.connect(end.setEnabled)
        fields = {
            "title": ("제목", line(entry.get("title", ""))),
            "space_id": ("과목 / 프로젝트" if self.is_task else "과목", combo(options, entry.get("space_id"))),
        }
        if self.is_task:
            fields["body"] = ("설명", plain(entry.get("body", ""), 3))
        else:
            fields["week"] = ("주차", spin(entry.get("week", 1)))
        fields["starts"] = ("등록일" if self.is_task else "수강 시작일", day_field(entry.get("starts")))
        if self.is_task:
            fields["due"] = ("마감일 및 시간", datetime_field(entry.get("due")))
            fields["priority"] = ("우선순위", combo(list(zip(PRIORITIES, range(3))), entry.get("priority", 1)))
            fields["status"] = ("진행 상태", combo(STATUSES, entry.get("status")))
            fields["status"][1].setToolTip("기한 초과 상태는 마감 시간이 지나면 자동으로 표시됩니다.")
        else:
            fields["due"] = ("수강 마감일", day_field(entry["due"][:10] if current else None))
            done = QCheckBox("수강 완료")
            done.setChecked(entry.get("status") == "done")
            fields["done"] = ("수강 상태", done)
        fields["resource"] = ("관련 파일 경로 또는 링크" if self.is_task else "강의 링크 (선택)",
                              line(entry.get("resource", ""), "https://…"))
        if not current:
            fields["repeat"] = ("반복", recurrence)
            fields["repeat_end"] = ("반복 종료일", end)

        def save(values):
            values["kind"] = self.kind
            finish = values.pop("repeat_end", None)
            if not values.pop("repeat", False):
                finish = None
            if not self.is_task:
                values["status"] = "done" if values.pop("done") else "planned"
                values["due"] += "T23:59"
            for key in ("title", "resource"):
                values[key] = values[key].strip()
            return self.store.save_item(values, entry.get("id"), finish)

        hint = "이 주차만 수정합니다." if entry.get("series_id") else ""
        accepted, _ = edit_form(self.app, f"{self.description} {'수정' if current else '등록'}", fields, save, hint)
        if accepted:
            self.app.refresh()

    def delete(self, entry):
        if yes(self.app, "항목 삭제", f"‘{entry['title']}’의 이 항목과 완료 기록을 삭제합니다."):
            self.app.mutate(lambda: self.store.delete("items", entry["id"]))

    def stop_series(self, entry):
        if yes(self.app, "반복 종료", "오늘부터 이후의 미완료 반복 항목을 삭제하고 새 항목 생성을 종료합니다. 과거 항목과 완료 기록은 보존합니다."):
            self.app.mutate(lambda: self.store.end_series(entry["series_id"], today()))

