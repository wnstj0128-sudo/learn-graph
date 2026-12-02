from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QDate, QDateTime, QTime, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDateEdit, QDateTimeEdit, QDialog, QDialogButtonBox, QFormLayout,
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSizePolicy, QSpinBox, QTimeEdit, QVBoxLayout, QWidget,
)

from .data import today

MOCHA, ORANGE, CREAM, ESPRESSO = "#6F4E37", "#D47E30", "#F5F5DC", "#6D3B07"
PALETTE = (
    ("모카 브라운", MOCHA), ("스파이스 오렌지", ORANGE), ("에스프레소", ESPRESSO),
    ("시나몬", "#A65446"), ("라벤더", "#78648A"), ("슬레이트", "#4C6A82"), ("샌드", "#9A7658"),
)
STYLES = """
QWidget { background: #FFFFFF; color: #2D241E; font-family: "Malgun Gothic", "맑은 고딕"; font-size: 13px; }
QWidget#workspace, QScrollArea#mainScroll { background: #FFFFFF; }
QFrame#sidebar { background: #FFFFFF; border-right: 1px solid #EDE5DB; }
QFrame#topbar { background: #FFFFFF; border-bottom: 1px solid #EDE5DB; }
QLabel { background: transparent; }
QLabel#brand { font-size: 24px; font-weight: 800; color: #37261E; }
QLabel#logo { color: white; font-family: "Segoe UI"; font-size: 20px; font-weight: 800;
    background: #6F4E37; border-radius: 11px; }
QLabel#muted { color: #78685D; }
QLabel#caption { color: #816B5C; font-size: 11px; font-weight: 700; }
QLabel#title { color: #36261E; font-size: 32px; font-weight: 800; }
QLabel#greeting { color: #36261E; font-size: 34px; font-weight: 800; }
QLabel#section { color: #3B2C22; font-size: 18px; font-weight: 800; }
QLabel#metric { color: #4A3124; font-size: 32px; font-weight: 800; }
QLabel#badge { color: #754210; background: #FAE9D7; border-radius: 7px; padding: 4px 9px; font-size: 11px; font-weight: 700; }
QLabel#dangerText { color: #9D3D2D; font-weight: 700; }
QLabel#tableHead { color: #755C4C; background: #F8F2EB; border: 1px solid #F1E7DC; padding: 5px; font-weight: 700; }
QFrame#card { background: #FFFFFF; border: 1px solid #ECE3D9; border-radius: 15px; }
QFrame#hero { background: #F5F5DC; border: 1px solid #E9E7C8; border-radius: 17px; }
QFrame#soft { background: #FCF4EA; border: 1px solid #FAE8D6; border-radius: 14px; }
QFrame#rule { background: #EFE8E0; min-height: 1px; max-height: 1px; border: 0; }
QPushButton { background: #FFFFFF; color: #5B3D2C; border: 1px solid #DACEBF;
    border-radius: 8px; padding: 8px 13px; font-weight: 700; }
QPushButton:hover { background: #F5F5DC; border-color: #B7A18F; }
QPushButton:pressed { background: #F1E5D8; }
QPushButton:disabled { color: #9D9189; background: #F7F4EF; border-color: #E8DFD5; }
QPushButton#primary { color: white; background: #6F4E37; border-color: #6F4E37; }
QPushButton#primary:hover { background: #593C2B; }
QPushButton#primary:disabled { background: #A69486; border-color: #A69486; }
QPushButton#accent { color: #2D1A0D; background: #D47E30; border-color: #D47E30; }
QPushButton#accent:hover { background: #E1914B; }
QPushButton#danger { color: #9D3429; border-color: #E8C9C2; }
QPushButton#danger:hover { background: #FCE9E6; }
QPushButton#quiet { border-color: transparent; background: transparent; padding: 5px 8px; }
QPushButton#quiet:hover { background: #F5F5DC; }
QPushButton#nav { background: transparent; border: 0; text-align: left; min-height: 23px;
    padding: 9px 13px; border-radius: 9px; color: #5E4C40; }
QPushButton#nav:hover { background: #F5F5DC; }
QPushButton#nav:checked { color: white; background: #6F4E37; }
QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QDateEdit, QDateTimeEdit, QTimeEdit, QSpinBox {
    background: white; border: 1px solid #E3D7CB; border-radius: 8px; padding: 7px 9px;
    selection-background-color: #6F4E37; selection-color: white; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QDateEdit:focus, QTimeEdit:focus,
QSpinBox:focus, QDateTimeEdit:focus { border: 1px solid #A56D42; }
QComboBox { min-width: 102px; padding-right: 25px; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 24px; border: 0; }
QComboBox::down-arrow { image: url("__CHEVRON__"); width: 14px; height: 14px; }
QComboBox QAbstractItemView, QListWidget { background: white; border: 1px solid #E7DBCE;
    selection-background-color: #F1E4D8; selection-color: #402A1D; border-radius: 8px; }
QListWidget::item { padding: 9px; }
QCheckBox { background: transparent; spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #A78C77; border-radius: 4px; background: white; }
QCheckBox::indicator:hover { border-color: #6F4E37; background: #F5F5DC; }
QCheckBox::indicator:checked { border-color: #6F4E37; background: #6F4E37; image: url("__CHECK__"); }
QTabWidget::pane { border: 1px solid #EBE1D6; border-radius: 10px; background: white; }
QTabBar::tab { background: #F6F0E9; padding: 9px 16px; color: #6C5545; }
QTabBar::tab:selected { background: #6F4E37; color: white; }
QScrollArea { border: 0; background: transparent; }
QScrollBar:vertical { background: #F7F2ED; width: 10px; margin: 0; border: 0; }
QScrollBar::handle:vertical { background: #DBCBBD; min-height: 26px; border-radius: 5px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: #F7F2ED; height: 10px; margin: 0; border: 0; }
QScrollBar::handle:horizontal { background: #DBCBBD; min-width: 26px; border-radius: 5px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QToolTip { background: #FFEFD9; color: #4B3424; border: 1px solid #E9D8C5; }
"""

ASSETS = Path(__file__).resolve().parent.parent / "assets"
STYLES = STYLES.replace("__CHECK__", (ASSETS / "check.png").as_posix())
STYLES = STYLES.replace("__CHEVRON__", (ASSETS / "chevron.png").as_posix())


def label(text, role="", wrap=False):
    result = QLabel(str(text))
    result.setTextFormat(Qt.TextFormat.PlainText)
    result.setWordWrap(wrap)
    if role:
        result.setObjectName(role)
    return result


def button(text, action=None, role=""):
    result = QPushButton(text)
    result.setCursor(Qt.CursorShape.PointingHandCursor)
    if action:
        result.clicked.connect(lambda _checked=False: action())
    if role:
        result.setObjectName(role)
    return result


def row(*widgets):
    result = QHBoxLayout()
    result.setSpacing(9)
    for widget in widgets:
        if widget is None:
            result.addStretch(1)
        else:
            result.addWidget(widget)
    return result


def card(role="card", margins=(20, 17, 20, 17)):
    widget = QFrame()
    widget.setObjectName(role)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(*margins)
    layout.setSpacing(8)
    return widget, layout


def rule():
    widget = QFrame()
    widget.setObjectName("rule")
    widget.setFrameShape(QFrame.Shape.HLine)
    return widget


def clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear(item.layout())


def scroll(widget, name=""):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(widget)
    if name:
        area.setObjectName(name)
    return area


def line(value="", placeholder=""):
    field = QLineEdit(value)
    field.setPlaceholderText(placeholder)
    return field


def plain(value="", rows=5):
    field = QPlainTextEdit(value)
    field.setMinimumHeight(26 * rows)
    return field


def combo(options, selected=None):
    field = QComboBox()
    for name, value in options:
        field.addItem(str(name), value)
    index = field.findData(selected)
    if index >= 0:
        field.setCurrentIndex(index)
    return field


def spin(value=1, minimum=1, maximum=999):
    field = QSpinBox()
    field.setRange(minimum, maximum)
    field.setValue(value)
    return field


def day_field(value=None):
    result = QDateEdit(QDate.fromString(value or today().isoformat(), "yyyy-MM-dd"))
    result.setDisplayFormat("yyyy-MM-dd")
    result.setCalendarPopup(True)
    return result


def time_field(value="09:00"):
    result = QTimeEdit(QTime.fromString(value, "HH:mm"))
    result.setDisplayFormat("HH:mm")
    return result


def datetime_field(value=None):
    value = value or today().isoformat() + "T23:59"
    result = QDateTimeEdit(QDateTime.fromString(value[:16], "yyyy-MM-ddTHH:mm"))
    result.setDisplayFormat("yyyy-MM-dd HH:mm")
    result.setCalendarPopup(True)
    return result


def values(fields):
    result = {}
    for key, (_, field) in fields.items():
        if isinstance(field, QComboBox):
            result[key] = field.currentData()
        elif isinstance(field, QCheckBox):
            result[key] = field.isChecked()
        elif isinstance(field, QPlainTextEdit):
            result[key] = field.toPlainText()
        elif isinstance(field, QDateEdit):
            result[key] = field.date().toString("yyyy-MM-dd")
        elif isinstance(field, QTimeEdit):
            result[key] = field.time().toString("HH:mm")
        elif isinstance(field, QDateTimeEdit):
            result[key] = field.dateTime().toString("yyyy-MM-ddTHH:mm")
        elif isinstance(field, QSpinBox):
            result[key] = field.value()
        else:
            result[key] = field.text()
    return result


class Form(QDialog):
    def __init__(self, app, title, fields, save, help_text="", confirm="저장"):
        super().__init__(app)
        self.setWindowTitle(title)
        self.resize(535, 240)
        self.result_value = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(21, 18, 21, 18)
        outer.setSpacing(11)
        outer.addWidget(label(title, "section"))
        if help_text:
            outer.addWidget(label(help_text, "muted", True))
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for name, widget in fields.values():
            form.addRow(name, widget)
        outer.addLayout(form)
        error = label("", "dangerText", True)
        error.hide()
        outer.addWidget(error)
        controls = QDialogButtonBox()
        save_button = controls.addButton(confirm, QDialogButtonBox.ButtonRole.AcceptRole)
        save_button.setObjectName("primary")
        save_button.setDefault(True)
        controls.addButton("취소", QDialogButtonBox.ButtonRole.RejectRole)
        outer.addWidget(controls)

        def commit():
            def apply():
                self.result_value = save(values(fields))
                self.accept()
                return True
            if not app.safe(apply, lambda message: (error.setText(message), error.show())):
                return

        controls.accepted.connect(commit)
        controls.rejected.connect(self.reject)


def edit_form(app, title, fields, save, hint="", confirm="저장"):
    dialog = Form(app, title, fields, save, hint, confirm)
    return dialog.exec() == QDialog.DialogCode.Accepted, dialog.result_value


def yes(app, title, message):
    box = QMessageBox(QMessageBox.Icon.Warning, title, message, parent=app)
    confirm = box.addButton("계속", QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.exec()
    return box.clickedButton() is confirm


def open_resource(app, value):
    if not value:
        return
    parsed = urlsplit(value)
    if parsed.scheme in ("https", "http") and parsed.hostname:
        target = QUrl(value)
    else:
        path = Path(value)
        if not path.is_file():
            raise ValueError("파일을 찾을 수 없습니다.")
        target = QUrl.fromLocalFile(str(path.resolve()))
    if not QDesktopServices.openUrl(target):
        raise ValueError("기본 프로그램에서 자료를 열 수 없습니다.")


class Page(QWidget):
    def __init__(self, app, title, subtitle="", toolbar=()):
        super().__init__()
        self.setObjectName("workspace")
        self.app = app
        self.store = app.store
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(30, 25, 30, 28)
        self.layout.setSpacing(15)
        if title:
            self.layout.addLayout(row(label(title, "title", True), None, *toolbar))
        if subtitle:
            self.layout.addWidget(label(subtitle, "muted", True))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

    def section(self, title, role="card"):
        widget, layout = card(role)
        layout.addWidget(label(title, "section"))
        self.layout.addWidget(widget)
        return layout

    def finish(self):
        self.layout.addStretch()

    def actions(self, edit, delete):
        return (button("수정", edit, "quiet"), button("삭제", delete, "danger"))

