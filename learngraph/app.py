from __future__ import annotations

import logging
import json
import os
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QCoreApplication, QEvent, QLockFile, QPointF, QThreadPool, QTimer, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QMainWindow,
    QMessageBox, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from .data import Store, data_path, date_label, now, today
from .graph_pages import GraphPage, Portfolio, SearchPage
from .records import SpaceDetail, Spaces
from .schedule import Dashboard, Items, Planner, Timetable
from .ui import MOCHA, STYLES, Page, button, edit_form, label, line, row, rule, scroll, yes

NAV = (
    ("dashboard", "대시보드", "⌂"), ("planner", "스터디 플래너", "▤"),
    ("timetable", "내 시간표", "▦"), ("spaces", "과목 / 프로젝트", "◇"),
    ("tasks", "과제 관리", "✓"), ("lectures", "온라인 강의", "▷"),
    ("graph", "지식 그래프", "⟐"), ("search", "AI 학습 검색", "⌕"),
    ("portfolio", "학습 포트폴리오", "▣"), ("settings", "설정", "⚙"),
)


def app_icon():
    pixmap = QPixmap(80, 80)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(MOCHA))
    painter.drawRoundedRect(2, 2, 76, 76, 17, 17)
    points = [QPointF(24, 52), QPointF(39, 28), QPointF(57, 45)]
    painter.setPen(QPen(QColor("#FAE8D6"), 4))
    painter.drawLine(points[0], points[1])
    painter.drawLine(points[1], points[2])
    painter.setPen(Qt.PenStyle.NoPen)
    for index, position in enumerate(points):
        painter.setBrush(QColor("#D47E30" if index == 1 else "#FFFFFF"))
        painter.drawEllipse(position, 6.5, 6.5)
    painter.end()
    return QIcon(pixmap)


class Settings(Page):
    def __init__(self, app):
        super().__init__(app, "설정", "사용자 정보, 학기, 데이터 저장과 AI 연결을 관리합니다.")
        profile = self.section("사용자 정보")
        name = line(self.store.setting("name"), "사용자 이름")
        alerts = QCheckBox("Windows 알림")
        alerts.setChecked(self.store.setting("tray_alerts") == "1")
        profile.addLayout(row(name, button("이름 저장", lambda: app.update_settings(name=name.text().strip()), "primary")))
        profile.addLayout(row(alerts, None, label("날짜가 바뀌거나 미수강 개수가 증가하면 알립니다.", "muted", True)))
        alerts.toggled.connect(lambda enabled: app.update_settings(tray_alerts=str(int(enabled))))

        semesters = self.section("학기 관리")
        current = self.store.semester()
        semesters.addLayout(row(label(f"현재 학기  {current['name']}" if current else "등록된 학기가 없습니다.", "muted"),
                                None, button("＋ 학기 추가", self.semester, "primary")))
        for entry in self.store.rows("SELECT * FROM semesters ORDER BY id DESC"):
            active = current and entry["id"] == current["id"]
            controls = row(label(entry["name"], wrap=True), None)
            controls.addWidget(label("현재 학기", "badge") if active else button(
                "현재 학기로 설정", lambda v=entry: app.select_semester(v["id"]), "quiet"))
            for action in self.actions(lambda v=entry: self.semester(v), lambda v=entry: self.delete_semester(v)):
                controls.addWidget(action)
            semesters.addLayout(controls)

        data = self.section("로컬 데이터")
        data.addWidget(label(str(self.store.path), "muted", True))
        data.addLayout(row(button("저장 폴더 열기", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.store.path.parent)))), None,
            button("백업 저장", self.backup), button("백업 복원", self.restore)))
        data.addWidget(label("백업은 SQLite 데이터와 자료 경로를 저장합니다. 외부 첨부 파일은 별도로 보관하세요.", "muted", True))

        ai = self.section("AI API 연결")
        endpoint = line(self.store.setting("llm_endpoint"), "https://api.openai.com/v1/chat/completions")
        model = line(self.store.setting("llm_model"), "모델 이름")
        key = line(app.api_key)
        key.setEchoMode(QLineEdit.EchoMode.Password)
        key.setPlaceholderText("현재 실행에만 적용되는 API 키")
        ai.addLayout(row(label("API 주소"), endpoint))
        ai.addLayout(row(label("모델 이름"), model))
        ai.addLayout(row(label("API 키"), key))
        ai.addWidget(label(
            "Chat Completions 호환 API를 사용합니다. 키는 현재 실행 중 메모리에만 보관하거나 LEARNGRAPH_API_KEY 환경 변수에서 읽습니다.",
            "muted", True,
        ))
        ai.addLayout(row(None, button("연결 설정 저장", lambda: self.save_ai(endpoint.text(), model.text(), key.text()), "primary")))
        self.finish()

    def semester(self, existing=None):
        entry = existing or {}
        fields = {"name": ("학기 이름", line(entry.get("name", ""), "예: 2026년 2학기"))}

        def save(values):
            title = values["name"].strip()
            if not title:
                raise ValueError("학기 이름을 입력하세요.")
            if self.store.one("SELECT id FROM semesters WHERE name=? AND id<>?", title, entry.get("id", -1)):
                raise ValueError("이미 같은 이름의 학기가 있습니다.")
            return self.store.save("semesters", {"name": title}, entry.get("id"))

        accepted, key = edit_form(self.app, "학기 수정" if existing else "학기 추가", fields, save)
        if accepted:
            if existing:
                self.app.refresh()
            else:
                self.app.select_semester(key)

    def delete_semester(self, entry):
        assigned = self.store.one("SELECT count(*) AS n FROM spaces WHERE semester_id=?", entry["id"])["n"]
        if assigned:
            self.app.info("이 학기에 등록된 과목을 다른 학기로 옮긴 후 삭제할 수 있습니다.")
            return
        if yes(self.app, "학기 삭제", f"‘{entry['name']}’을 삭제합니다."):
            self.app.mutate(lambda: self.store.delete("semesters", entry["id"]))

    def save_ai(self, endpoint, model, key):
        endpoint, model = endpoint.strip(), model.strip()

        def write():
            if bool(endpoint) != bool(model):
                raise ValueError("API 주소와 모델 이름을 함께 입력하세요.")
            if endpoint:
                host = urlsplit(endpoint)
                if not host.hostname or host.username or host.password or host.query or host.fragment or (
                    host.scheme != "https" and not (host.scheme == "http" and host.hostname in ("localhost", "127.0.0.1", "::1"))
                ):
                    raise ValueError("HTTPS API 주소를 입력하세요. 로컬 서버는 HTTP도 사용할 수 있습니다.")
            self.store.settings(llm_endpoint=endpoint, llm_model=model)
            self.app.api_key = key.strip()
            return True

        if self.app.safe(write):
            self.app.info("AI 연결 설정을 저장했습니다.")
            self.app.refresh()

    def backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "SQLite 백업 저장", f"LearnGraph-{today()}.sqlite3",
                                             "SQLite 데이터 (*.sqlite3)")
        if not path:
            return
        if not Path(path).suffix:
            path += ".sqlite3"
        if self.app.safe(lambda: (self.store.backup(path), True)[1]):
            self.app.info("백업 파일을 저장했습니다.")

    def restore(self):
        path, _ = QFileDialog.getOpenFileName(self, "SQLite 백업 열기", "", "SQLite 데이터 (*.sqlite3 *.db);;모든 파일 (*.*)")
        if path and yes(self.app, "SQLite 백업 복원", "현재 데이터를 선택한 백업으로 교체합니다. 기존 데이터의 복구 사본을 자동으로 저장합니다."):
            backup = self.app.safe(lambda: self.store.restore(path))
            if backup:
                self.app.info(f"복원했습니다.\n이전 데이터 복구 사본\n{backup}")
                self.app.mutate(self.store.generate)


class Window(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.api_key = ""
        self.current = "dashboard"
        self.params = {}
        self.page = None
        self.setWindowTitle("LearnGraph")
        self.setWindowIcon(app_icon())
        self.resize(1200, 850)
        self.setMinimumSize(760, 550)
        self.last_tick = None
        self.last_alert_count = None
        self.last_alert_date = None
        self.pending_refresh = False
        self.preferred_collapsed = self.store.setting("sidebar") == "collapsed"
        self.narrow_override = False

        root = QWidget()
        main = QHBoxLayout(root)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        self.setCentralWidget(root)
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(229)
        nav = QVBoxLayout(self.sidebar)
        nav.setContentsMargins(15, 19, 15, 12)
        nav.setSpacing(5)
        self.brand = label("LearnGraph", "brand")
        self.subbrand = label("AI Learning Workspace", "caption")
        self.logo = label("")
        self.logo.setFixedSize(35, 35)
        self.logo.setPixmap(self.windowIcon().pixmap(35, 35))
        self.logo.setToolTip("LearnGraph")
        nav.addLayout(row(self.logo, self.brand, None))
        nav.addWidget(self.subbrand)
        nav.addSpacing(11)
        nav.addWidget(rule())
        nav.addSpacing(5)
        self.nav_buttons = {}
        for route, title, icon in NAV:
            if route == "settings":
                nav.addStretch()
                nav.addWidget(rule())
            control = button(f"{icon}    {title}", lambda value=route: self.go(value), "nav")
            control.setCheckable(True)
            control.setAccessibleName(title)
            control.setToolTip(title)
            nav.addWidget(control)
            self.nav_buttons[route] = control
        main.addWidget(self.sidebar)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        topbar = QFrame()
        topbar.setObjectName("topbar")
        topbar.setFixedHeight(59)
        header = row()
        header.setContentsMargins(20, 0, 24, 0)
        header.addWidget(button("☰", self.toggle_sidebar, "quiet"))
        self.caption = label("", "caption")
        header.addWidget(self.caption)
        header.addStretch()
        self.alert_button = button("", lambda: self.go("lectures", filter_by="active"), "quiet")
        self.alert_button.setAccessibleName("미수강 강의 확인")
        header.addWidget(self.alert_button)
        self.calendar = label("", "muted")
        header.addWidget(self.calendar)
        topbar.setLayout(header)
        layout.addWidget(topbar)
        self.main_scroll = scroll(QWidget(), "mainScroll")
        layout.addWidget(self.main_scroll, 1)
        main.addWidget(content, 1)
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.messageClicked.connect(self.tray_clicked)
        self.timer = QTimer(self)
        self.timer.setInterval(15000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        if self.preferred_collapsed:
            self.set_sidebar(True)
        self.safe(self.store.generate)
        self.go("dashboard")
        self.startup_timer = QTimer(self)
        self.startup_timer.setSingleShot(True)
        self.startup_timer.timeout.connect(self.tick)
        self.startup_timer.start(900)

    @staticmethod
    def factories(app, route, params):
        if route == "dashboard":
            return Dashboard(app)
        if route == "planner":
            return Planner(app, **params)
        if route == "timetable":
            return Timetable(app, **params)
        if route == "spaces":
            return SpaceDetail(app, **params) if params.get("space_id") else Spaces(app)
        if route in ("tasks", "lectures"):
            return Items(app, "task" if route == "tasks" else "lecture", **params)
        if route == "graph":
            return GraphPage(app, **params)
        if route == "search":
            return SearchPage(app)
        if route == "portfolio":
            return Portfolio(app, **params)
        return Settings(app)

    def safe(self, action, on_error=None):
        try:
            return action()
        except (sqlite3.Error, ValueError, OSError) as error:
            logging.exception("LearnGraph operation failed")
            if isinstance(error, sqlite3.Error):
                message = "데이터베이스 작업에 실패했습니다. 파일 상태와 접근 권한을 확인하세요."
            elif isinstance(error, OSError) and error.errno is not None:
                message = "파일을 열거나 저장할 수 없습니다. 파일 위치와 접근 권한을 확인하세요."
            else:
                message = str(error)
            (on_error or self.info)(message)
            return None

    def info(self, message):
        QMessageBox.information(self, "LearnGraph", message)

    def go(self, route, **params):
        previous = self.current, self.params
        self.current, self.params = route, params
        page = self.safe(lambda: self.factories(self, route, params))
        if page is None:
            self.current, self.params = previous
        else:
            old = self.main_scroll.takeWidget()
            if old:
                old.hide()
                old.deleteLater()
            self.page = page
            self.main_scroll.setWidget(page)
        for key, control in self.nav_buttons.items():
            control.setChecked(self.current == key)
        self.caption.setText(next(title for key, title, _ in NAV if key == self.current))
        self.safe(self.update_alerts)

    def refresh(self):
        position = self.main_scroll.verticalScrollBar().value()
        self.go(self.current, **self.params)
        bar = self.main_scroll.verticalScrollBar()
        bar.setValue(min(position, bar.maximum()))

    def mutate(self, action):
        def apply():
            action()
            return True
        if self.safe(apply):
            self.refresh()

    def update_settings(self, **values):
        self.mutate(lambda: self.store.settings(**values))

    def select_semester(self, key):
        self.update_settings(semester=str(key))

    def toggle_sidebar(self):
        collapsed = self.sidebar.width() != 65
        self.preferred_collapsed = collapsed
        self.narrow_override = self.width() < 920
        self.set_sidebar(collapsed)
        self.safe(lambda: self.store.settings(sidebar="collapsed" if collapsed else "expanded"))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = event.size().width() < 920
        if not narrow:
            self.narrow_override = False
        self.set_sidebar(self.preferred_collapsed or (narrow and not self.narrow_override))

    def set_sidebar(self, collapsed):
        self.sidebar.setFixedWidth(65 if collapsed else 229)
        self.brand.setVisible(not collapsed)
        self.subbrand.setVisible(not collapsed)
        for route, title, icon in NAV:
            self.nav_buttons[route].setText(icon if collapsed else f"{icon}    {title}")

    def update_alerts(self):
        day = today()
        count = len(self.store.active_lectures(day))
        self.alert_button.setText(f"미수강 {count}개" if count else "온라인 강의")
        self.calendar.setText(date_label(day))
        return count

    def tick(self):
        clock = now()
        minute = clock.replace(second=0, microsecond=0)
        day = clock.date()
        if self.last_tick != minute:
            changed_date = self.last_tick is None or self.last_tick.date() != day
            self.last_tick = minute
            if changed_date:
                self.safe(lambda: self.store.generate(day))
                self.pending_refresh = True
            if self.current in ("dashboard", "tasks", "lectures"):
                self.pending_refresh = True
        if self.pending_refresh and not QApplication.activeModalWidget():
            self.pending_refresh = False
            if self.current in ("dashboard", "planner"):
                self.refresh()
            elif self.current in ("tasks", "lectures") and isinstance(self.page, Items):
                self.safe(self.page.populate)
        count = self.safe(self.update_alerts, lambda _message: None)
        if count is None:
            return
        enabled = self.safe(lambda: self.store.setting("tray_alerts") == "1", lambda _message: None)
        if enabled and self.tray.isSystemTrayAvailable():
            if not self.tray.isVisible():
                self.tray.show()
                self.last_alert_count = None
            if count and (self.last_alert_date != day or self.last_alert_count is None or count > self.last_alert_count):
                self.tray.showMessage("LearnGraph 학습 알림", f"확인할 미수강 강의가 {count}개 있습니다.",
                                      QSystemTrayIcon.MessageIcon.Information, 6000)
        elif self.tray.isVisible():
            self.tray.hide()
        self.last_alert_date, self.last_alert_count = day, count

    def tray_clicked(self):
        self.showNormal()
        self.activateWindow()
        self.go("lectures", filter_by="active")

    def closeEvent(self, event):
        self.timer.stop()
        self.startup_timer.stop()
        self.tray.hide()
        super().closeEvent(event)


def configure_application():
    application = QApplication(sys.argv)
    application.setApplicationName("LearnGraph")
    application.setOrganizationName("LearnGraph")
    application.setStyle("Fusion")
    application.setStyleSheet(STYLES)
    application.setWindowIcon(app_icon())
    return application


def main():
    app = configure_application()
    lock = None
    store = None
    window = None
    verify = "--verify-startup" in sys.argv
    if verify and not os.environ.get("LEARNGRAPH_DATA_DIR"):
        return 2
    try:
        location = data_path()
        location.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=location.parent / "learngraph.log", encoding="utf-8", level=logging.WARNING,
            format="%(asctime)s %(levelname)s %(message)s",
        )
        lock = QLockFile(str(location.with_suffix(".lock")))
        lock.setStaleLockTime(0)
        if not lock.tryLock(100):
            QMessageBox.warning(None, "LearnGraph", "이 데이터 폴더를 사용 중인 LearnGraph가 이미 실행 중입니다.")
            return 2
        store = Store(location)
        window = Window(store)
        window.show()
        if verify:
            QTimer.singleShot(200, lambda: verify_startup(app, window))
        return app.exec()
    except (sqlite3.Error, ValueError, OSError):
        logging.exception("LearnGraph could not start")
        if not verify:
            QMessageBox.critical(None, "LearnGraph", f"앱을 시작할 수 없습니다.\n데이터 폴더 접근 권한과 로그를 확인하세요.\n{data_path().parent}")
        return 1
    finally:
        if window is not None:
            QThreadPool.globalInstance().waitForDone()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if store:
            store.close()
        if lock and lock.isLocked():
            lock.unlock()


def verify_startup(app, window):
    try:
        if not (window.isVisible() and window.current == "dashboard" and isinstance(window.page, Dashboard)):
            raise ValueError("Dashboard was not displayed.")
        store = window.store
        snapshot = {
            "dashboard": window.current,
            "database": str(store.path),
            "quick_check": store.rows("PRAGMA quick_check"),
            "task_titles": [row["title"] for row in store.items("task")],
            "series_count": store.one("SELECT COUNT(*) AS n FROM series")["n"],
        }
        (store.path.parent / "exe-startup.json").write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
    except (sqlite3.Error, ValueError, OSError):
        logging.exception("Packaged startup check failed")
        app.exit(1)
    else:
        window.close()

