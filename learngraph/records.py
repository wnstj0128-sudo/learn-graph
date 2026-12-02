from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QListWidget, QListWidgetItem, QPlainTextEdit, QTabWidget,
    QTextBrowser, QVBoxLayout, QWidget,
)

from .data import KST, timestamp
from .knowledge import chat_record, import_chats, parse_export, text_messages
from .ui import (
    PALETTE, Page, button, card, clear, combo, edit_form, label, line, open_resource,
    plain, row, rule, scroll, yes,
)

DETAIL_TABS = ("개요", "학습 메모", "대화 기록", "자료", "관련 지식")


def item_list(store, table, space):
    return store.rows(f"SELECT * FROM {table} WHERE space_id=? ORDER BY id DESC", space)


def read_file(path):
    contents = Path(path).read_bytes()
    if contents.startswith((b"\xff\xfe", b"\xfe\xff")):
        return contents.decode("utf-16")
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return contents.decode(encoding)
        except UnicodeDecodeError:
            pass
    raise ValueError("UTF-8, UTF-16 또는 CP949로 저장한 텍스트 파일을 선택하세요.")


class Preview(QTextBrowser):
    def loadResource(self, kind, name):
        return super().loadResource(kind, name) if name.scheme() == "data" else None


class Spaces(Page):
    def __init__(self, app):
        super().__init__(app, "과목 / 프로젝트", "수업별 메모, 대화 기록, 자료를 모아 관리합니다.",
                         (button("＋ 프로젝트", lambda: self.edit("project")),
                          button("＋ 과목", lambda: self.edit("course"), "primary")))
        for kind, title in (("course", "내 과목"), ("project", "내 프로젝트")):
            section = self.section(title)
            records = self.store.spaces(kind)
            if not records:
                section.addWidget(label("등록된 항목이 없습니다.", "muted"))
            for index, entry in enumerate(records):
                if index:
                    section.addWidget(rule())
                color = label("●")
                color.setStyleSheet(f"color: {entry['color']};")
                open_space = lambda v=entry: app.go("spaces", space_id=v["id"])
                description = entry["semester"] or "프로젝트"
                section.addLayout(row(color, button(entry["name"], open_space, "quiet"), label(description, "muted"),
                                      None, button("열기 ↗", open_space, "quiet")))
        self.finish()

    def edit(self, kind, current=None):
        is_course = kind == "course"
        caption = "과목" if is_course else "프로젝트"
        semester = self.store.semester()
        if is_course and not semester:
            self.app.info("과목을 추가하려면 먼저 학기를 등록하세요.")
            self.app.go("settings")
            return
        item = current or {}
        fields = {
            "name": (f"{caption} 이름", line(item.get("name", ""))),
            "color": ("색상", combo(PALETTE, item.get("color"))),
            "description": ("설명", plain(item.get("description", ""), 3)),
        }
        if is_course:
            semesters = self.store.rows("SELECT * FROM semesters ORDER BY id DESC")
            fields["semester_id"] = ("학기", combo([(s["name"], s["id"]) for s in semesters],
                                                   item.get("semester_id", semester["id"])))
            fields["professor"] = ("담당 교수 (선택)", line(item.get("professor", "")))
            fields["room"] = ("강의실 (선택)", line(item.get("room", "")))

        def save(values):
            values["name"] = values["name"].strip()
            if not values["name"]:
                raise ValueError(f"{caption} 이름을 입력하세요.")
            values["kind"] = kind
            return self.store.save_space(values, item.get("id"))

        accepted, key = edit_form(self.app, f"{caption} {'수정' if current else '추가'}", fields, save)
        if accepted:
            self.app.go("spaces", space_id=key)


class SpaceDetail(Spaces):
    def __init__(self, app, space_id, tab=0):
        self.space = app.store.get("spaces", space_id)
        if not self.space:
            Page.__init__(self, app, "과목 / 프로젝트", "삭제되었거나 이동한 항목입니다.",
                          (button("목록으로", lambda: app.go("spaces")),))
            self.finish()
            return
        entry = self.space
        super_title = "과목" if entry["kind"] == "course" else "프로젝트"
        Page.__init__(self, app, entry["name"], super_title,
                      (button("‹ 목록", lambda: app.go("spaces")),
                       button("정보 수정", lambda: self.edit(entry["kind"], entry)),
                       button("삭제", self.delete, "danger")))
        self.tabs = QTabWidget()
        self.layout.addWidget(self.tabs)
        self.tabs.addTab(self.overview(), DETAIL_TABS[0])
        self.tabs.addTab(self.records("notes"), DETAIL_TABS[1])
        self.tabs.addTab(self.records("chats"), DETAIL_TABS[2])
        self.tabs.addTab(self.records("materials"), DETAIL_TABS[3])
        related = QWidget()
        content = QVBoxLayout(related)
        content.setContentsMargins(18, 15, 18, 18)
        count = self.store.one("SELECT count(*) AS n FROM graph_nodes WHERE space_id=?", space_id)["n"]
        content.addLayout(row(label(f"저장된 그래프 노드 {count}개", "section"), None,
                              button("관련 그래프 열기", lambda: app.go("graph", scope=space_id), "primary")))
        content.addStretch()
        self.tabs.addTab(related, DETAIL_TABS[4])
        self.tabs.setCurrentIndex(tab)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.finish()

    def tab_changed(self, index):
        self.app.params["tab"] = index

    def overview(self):
        content, layout = card()
        details = []
        semester = self.store.get("semesters", self.space["semester_id"])
        if semester:
            details.append(semester["name"])
        details.extend(self.space[key] for key in ("professor", "room") if self.space[key])
        if details:
            layout.addWidget(label("  ·  ".join(details), "muted", True))
        layout.addWidget(label(self.space["description"] or "등록된 설명이 없습니다.", wrap=True))
        stats = []
        for table, title in (("notes", "학습 메모"), ("chats", "대화"), ("materials", "자료")):
            amount = self.store.one(f"SELECT count(*) AS n FROM {table} WHERE space_id=?", self.space["id"])["n"]
            stats.append(label(f"{title} {amount}개", "badge"))
        layout.addLayout(row(*stats, None))
        return content

    def records(self, table):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(17, 16, 17, 17)
        title = {"notes": "메모", "chats": "대화", "materials": "자료"}[table]
        create = {"notes": self.note, "chats": self.paste, "materials": self.material}[table]
        query = line(placeholder=f"{title} 검색")
        controls = row(query, button("＋ 직접 붙여넣기" if table == "chats" else f"＋ 새 {title}", create, "primary"))
        if table == "chats":
            controls.addWidget(button("파일 가져오기", self.import_file))
        layout.addLayout(controls)
        listing = QVBoxLayout()
        listing.setSpacing(9)
        layout.addLayout(listing)
        layout.addStretch()
        entries = item_list(self.store, table, self.space["id"])

        def populate():
            clear(listing)
            filter_text = query.text().strip().casefold()
            matches = [entry for entry in entries if filter_text in " ".join(
                str(entry.get(key, "")) for key in ("title", "body", "tags", "messages", "location")
            ).casefold()]
            if not matches:
                listing.addWidget(label(f"표시할 {title}가 없습니다.", "muted"))
            for entry in matches:
                title_button = button(entry["title"], lambda v=entry: self.open_entry(table, v), "quiet")
                meta = self.metadata(table, entry)
                listing.addLayout(row(title_button, label(meta, "muted", True), None,
                                       *self.actions(lambda v=entry: self.edit_record(table, v),
                                                     lambda v=entry: self.delete_record(table, v))))
                listing.addWidget(rule())

        populate()
        query.textChanged.connect(populate)
        return page

    @staticmethod
    def metadata(table, entry):
        if table == "notes":
            return f"작성 {entry['created'][:10]}  ·  수정 {entry['updated'][:10]}"
        if table == "chats":
            return " · ".join(filter(None, (entry["created"][:10], entry["tags"])))
        return entry["location"]

    def open_entry(self, table, entry):
        if table == "materials":
            self.app.safe(lambda: open_resource(self.app, entry["location"]))
        elif table == "notes":
            self.note(entry)
        else:
            show_chat(self.app, entry)

    def edit_record(self, table, entry):
        if table == "notes":
            self.note(entry)
        elif table == "materials":
            self.material(entry)
        else:
            fields = {"title": ("제목", line(entry["title"])), "tags": ("태그", line(entry["tags"]))}

            def save(values):
                if not values["title"].strip():
                    raise ValueError("제목을 입력하세요.")
                self.store.save("chats", values, entry["id"])

            accepted, _ = edit_form(self.app, "대화 정보 수정", fields, save)
            if accepted:
                self.app.refresh()

    def note(self, entry=None):
        editor = NoteEditor(self.app, self.space["id"], entry)
        editor.exec()
        if editor.changed:
            self.app.refresh()

    def material(self, entry=None):
        item = entry or {}
        chooser = QWidget()
        location = line(item.get("location", ""), "파일 경로 또는 https:// 링크")
        controls = row(location)
        controls.setContentsMargins(0, 0, 0, 0)
        chooser.setLayout(controls)
        title = line(item.get("title", ""))

        def browse():
            file, _ = QFileDialog.getOpenFileName(self, "자료 파일 선택")
            if file:
                location.setText(file)
                if not title.text().strip():
                    title.setText(Path(file).stem)

        controls.addWidget(button("찾아보기", browse))
        fields = {"title": ("자료 이름", title), "location": ("파일 또는 링크", chooser)}
        chooser.text = location.text

        def save(values):
            name, path = values["title"].strip(), values["location"].strip()
            if not name or not path:
                raise ValueError("자료 이름과 파일 경로 또는 링크를 입력하세요.")
            data = {"space_id": self.space["id"], "title": name, "location": path}
            if not item:
                data["added"] = timestamp()
            self.store.save("materials", data, item.get("id"))

        accepted, _ = edit_form(self.app, "자료 수정" if entry else "자료 등록", fields, save)
        if accepted:
            self.app.refresh()

    def delete_record(self, table, entry):
        if yes(self.app, "기록 삭제", f"‘{entry['title']}’ 기록을 삭제합니다. 이 기록에서 생성한 그래프 관계도 정리됩니다."):
            self.app.mutate(lambda: self.store.delete(table, entry["id"]))

    def paste(self, original="", title=""):
        fields = {
            "title": ("대화 제목", line(title)),
            "tags": ("태그", line(placeholder="예: 실습, 머신러닝")),
            "body": ("대화 원문", plain(original, 9)),
        }

        def save(values):
            raw = original if original and not fields["body"][1].document().isModified() else values["body"]
            if not raw.strip():
                raise ValueError("대화 원문을 입력하세요.")
            record = chat_record(values["title"], raw, text_messages(raw))
            return import_chats(self.store, self.space["id"], [record], values["tags"])

        accepted, added = edit_form(self.app, "대화 기록 저장", fields, save,
                                    "User: / Assistant: 또는 사용자: / 어시스턴트: 표시가 있는 원문은 역할별로 읽을 수 있습니다.")
        if accepted:
            self.app.info("대화 1건을 저장했습니다." if added else "같은 공간에 이미 저장된 대화입니다.")
            self.app.refresh()

    def import_file(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "ChatGPT 대화 파일 가져오기", "", "대화 파일 (*.json *.txt *.md);;모든 파일 (*.*)"
        )
        if filename:
            self.app.safe(lambda: self.read_import(filename))

    def read_import(self, filename):
        original = read_file(filename)
        if Path(filename).suffix.lower() != ".json":
            self.paste(original, Path(filename).stem)
            return
        records = parse_export(original)
        existing = {entry["fingerprint"] for entry in item_list(self.store, "chats", self.space["id"])}
        unique = {}
        for record in records:
            unique.setdefault(record["fingerprint"], record)
        dialog = QDialog(self)
        dialog.setWindowTitle("가져올 대화 선택")
        dialog.resize(610, 470)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("가져올 대화 선택", "section"))
        layout.addWidget(label("선택을 해제하면 해당 대화를 제외합니다. 같은 공간에 이미 있는 대화는 건너뜁니다.", "muted", True))
        listing = QListWidget()
        for record in unique.values():
            known = record["fingerprint"] in existing
            item = QListWidgetItem(record["title"] + (" · 저장됨" if known else ""))
            item.setData(Qt.ItemDataRole.UserRole, record["fingerprint"])
            item.setCheckState(Qt.CheckState.Unchecked if known else Qt.CheckState.Checked)
            if known:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            listing.addItem(item)
        layout.addWidget(listing)
        layout.addLayout(row(None, button("취소", dialog.reject), button("선택한 대화 저장", dialog.accept, "primary")))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            selected = [unique[listing.item(i).data(Qt.ItemDataRole.UserRole)] for i in range(listing.count())
                        if listing.item(i).checkState() == Qt.CheckState.Checked]
            added = import_chats(self.store, self.space["id"], selected)
            self.app.info(f"대화 {added}건을 저장했습니다.")
            self.app.refresh()

    def delete(self):
        title = self.space["name"]
        if yes(self.app, "과목 / 프로젝트 삭제",
               f"‘{title}’과 연결된 수업, 과제, 강의, 반복 설정, 메모, 대화, 자료 정보 및 그래프를 삭제합니다. 원본 자료 파일은 유지됩니다."):
            if self.app.safe(lambda: (self.store.delete("spaces", self.space["id"]), True)[1]):
                self.app.go("spaces")


class NoteEditor(QDialog):
    def __init__(self, app, space_id, entry=None):
        super().__init__(app)
        self.setWindowTitle("학습 메모")
        self.resize(795, 575)
        self.app, self.store, self.space_id = app, app.store, space_id
        item = entry or {}
        self.key = item.get("id")
        self.previous = item.get("title", ""), item.get("body", "")
        self.changed = False
        self.title = line(self.previous[0], "메모 제목")
        self.body = plain(self.previous[1], 8)
        self.body.setPlaceholderText("Markdown으로 메모를 작성하세요.")
        self.preview = Preview()
        self.status = label(
            f"작성 {item['created'][:16].replace('T', ' ')}  ·  수정 {item['updated'][:16].replace('T', ' ')}"
            if item else "작성하면 자동으로 저장됩니다.", "muted", True,
        )
        tabs = QTabWidget()
        tabs.addTab(self.body, "Markdown 편집")
        tabs.addTab(self.preview, "미리보기")
        tabs.currentChanged.connect(self.render)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(label("학습 메모", "section"))
        layout.addWidget(self.title)
        layout.addWidget(tabs)
        layout.addLayout(row(self.status, None, button("닫기", self.accept, "primary")))
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.save)
        self.title.textChanged.connect(self.queue_save)
        self.body.textChanged.connect(self.queue_save)

    def queue_save(self):
        self.status.setText("저장 대기 중…")
        self.timer.start(500)

    def render(self, _index=None):
        self.preview.setMarkdown(self.body.toPlainText())

    def save(self):
        title, body = self.title.text().strip(), self.body.toPlainText()
        if not self.key and not (title or body.strip()):
            self.status.setText("작성하면 자동으로 저장됩니다.")
            return True
        title = title or "제목 없는 메모"
        if (title, body) == self.previous:
            return True

        def write():
            stamp = timestamp()
            values = {"space_id": self.space_id, "title": title, "body": body, "updated": stamp}
            if not self.key:
                values["created"] = stamp
            self.key = self.store.save("notes", values, self.key)
            self.previous = title, body
            self.changed = True
            self.status.setText(f"저장됨  ·  {stamp[:19].replace('T', ' ')}")
            return True

        return self.app.safe(write, lambda message: self.status.setText(f"저장 실패  ·  {message}"))

    def done(self, code):
        self.timer.stop()
        if self.save():
            super().done(code)

    def closeEvent(self, event):
        self.timer.stop()
        if self.save():
            super().closeEvent(event)
        else:
            event.ignore()


def message_stamp(value):
    if not isinstance(value, (int, float)):
        return ""
    try:
        return datetime.fromtimestamp(value, UTC).astimezone(KST).strftime("%Y-%m-%d %H:%M")
    except (ValueError, OverflowError, OSError):
        return ""


def show_chat(app, entry):
    dialog = QDialog(app)
    dialog.setWindowTitle(entry["title"])
    dialog.resize(810, 620)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 18, 20, 18)
    layout.addWidget(label(entry["title"], "section", True))
    if entry["tags"]:
        layout.addWidget(label(entry["tags"], "muted", True))
    tabs = QTabWidget()
    payload = json.loads(entry["messages"])
    if payload:
        content = QWidget()
        items = QVBoxLayout(content)
        roles = {"user": "User · 사용자", "assistant": "Assistant · 답변", "system": "System", "tool": "Tool"}
        for message in payload:
            panel, body = card()
            role = roles.get(message["role"], message["role"])
            body.addLayout(row(label(role, "badge"), None, label(message_stamp(message.get("time")), "muted")))
            text = label(message["text"], wrap=True)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.addWidget(text)
            items.addWidget(panel)
        items.addStretch()
        tabs.addTab(scroll(content), "시간순 대화")
    original = QPlainTextEdit(entry["original"])
    original.setReadOnly(True)
    tabs.addTab(original, "저장된 원문")
    layout.addWidget(tabs)
    layout.addLayout(row(None, button("닫기", dialog.accept, "primary")))
    dialog.exec()


def show_record(app, kind, key):
    if kind == "note":
        note = app.store.get("notes", key)
        if note:
            editor = NoteEditor(app, note["space_id"], note)
            editor.exec()
    elif kind == "chat":
        chat = app.store.get("chats", key)
        if chat:
            show_chat(app, chat)

