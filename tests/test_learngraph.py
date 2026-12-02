from __future__ import annotations

import json
import logging
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QCheckBox, QListWidget, QPushButton

from learngraph.app import Window, configure_application
from learngraph.data import KST, Store, today, timestamp, visible_status
from learngraph.graph_pages import Portfolio
from learngraph.knowledge import (
    chat_record, extract_relationships, import_chats, llm_answer, parse_export, put_edge,
    rebuild_graph, search, text_messages,
)
from learngraph.records import NoteEditor, read_file

CLOCK = datetime(2026, 11, 19, 11, 0, tzinfo=KST)
DAY = CLOCK.date()


def lesson(space, start="09:00", end="10:00", weekday=3):
    return {"space_id": space, "day": weekday, "starts": start, "ends": end, "room": "", "professor": ""}


def item(space, kind="task", start=DAY, days=0, title="실습"):
    return {"space_id": space, "kind": kind, "title": title, "status": "planned",
            "starts": start.isoformat(), "due": f"{start + timedelta(days=days)}T23:59"}


def note(store, space):
    return store.save("notes", {
        "space_id": space, "title": "ArcFace 유사도 실습",
        "body": "## ArcFace\n문제: 유사도 임계값 오류\n해결 방법: 코사인 임계값 조정\n\n"
                + chr(96) * 3 + "py\nprint(1)\n" + chr(96) * 3,
        "created": timestamp(), "updated": timestamp(),
    })


def example_export():
    return json.dumps([{"id": "conversation-1", "title": "ArcFace 개념", "current_node": "answer", "mapping": {
        "answer": {"parent": "ask", "message": {"author": {"role": "assistant"}, "content": {"parts": ["원본 답변\n두 번째 줄"]}}},
        "alt": {"parent": "ask", "message": {"author": {"role": "assistant"}, "content": {"parts": ["다른 분기"]}}},
        "ask": {"parent": "root", "message": {"author": {"role": "user"}, "content": {"parts": ["원본 질문"]}}},
        "root": {"parent": None, "message": None},
    }}], ensure_ascii=False)


class DataTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="learngraph-test-")
        self.path = Path(self.folder.name) / "learn.sqlite3"
        self.store = Store(self.path)
        self.semester = self.store.save("semesters", {"name": "2026년 2학기"})
        self.course = self.store.save_space({
            "name": "컴퓨터 비전", "kind": "course", "semester_id": self.semester, "color": "#6F4E37",
        })

    def tearDown(self):
        self.store.close()
        self.folder.cleanup()

    def project(self):
        return self.store.save_space({"name": "얼굴 인식 프로젝트", "kind": "project", "color": "#A65446"})

    def test_01_course_and_project_persist_after_reopen(self):
        project = self.project()
        self.store.settings(name="테스트", semester=str(self.semester))
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.store.get("spaces", self.course)["name"], "컴퓨터 비전")
        self.assertEqual(self.store.get("spaces", project)["kind"], "project")
        self.assertEqual(self.store.setting("name"), "테스트")

    def test_02_multiple_sessions_and_per_date_checks(self):
        first = self.store.save_session(lesson(self.course))
        self.store.save_session(lesson(self.course, weekday=0))
        self.store.check_class(first, DAY, True)
        self.assertEqual(len(self.store.timetable(self.semester)), 2)
        self.assertEqual(self.store.rows("SELECT day FROM plan_checks"), [{"day": DAY.isoformat()}])
        self.store.check_class(first, DAY, False)
        self.assertEqual(self.store.rows("SELECT day FROM plan_checks"), [])

    def test_03_conflicting_sessions_disallowed_including_move(self):
        self.store.save_session(lesson(self.course))
        other = self.store.save_space({
            "name": "네트워크", "kind": "course", "semester_id": self.semester, "color": "#A65446",
        })
        with self.assertRaisesRegex(ValueError, "겹칩니다"):
            self.store.save_session(lesson(other, "09:30", "10:30"))
        self.store.save_session(lesson(other, "10:00", "10:30"))
        semester2 = self.store.save("semesters", {"name": "2027년 1학기"})
        self.store.save_space({"semester_id": semester2}, other)
        self.store.save_session(lesson(other))
        with self.assertRaisesRegex(ValueError, "겹칩니다"):
            self.store.save_space({"semester_id": self.semester}, other)
        self.assertEqual(self.store.get("spaces", other)["semester_id"], semester2)

    def test_04_weekly_recurrence_and_deleted_occurrence(self):
        start = today()
        key = self.store.save_item(item(self.course, start=start), repeat_end=(start + timedelta(weeks=7)).isoformat())
        self.store.generate(start)
        series = self.store.get("items", key)["series_id"]
        first = self.store.items("task")
        self.assertEqual([r["occurrence"] for r in first], list(range(5)))
        self.store.delete("items", first[1]["id"])
        self.store.generate(start + timedelta(weeks=3))
        occurrences = self.store.rows("SELECT occurrence FROM items WHERE series_id=? ORDER BY occurrence", series)
        self.assertEqual([r["occurrence"] for r in occurrences], [0, 2, 3, 4, 5, 6, 7])

    def test_05_completion_is_independent_for_each_week(self):
        start = today()
        first = self.store.save_item(item(self.course, start=start), repeat_end=(start + timedelta(weeks=2)).isoformat())
        self.store.set_item_done(first, True)
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual([r["status"] for r in self.store.items("task")], ["done", "planned", "planned"])
        self.assertIsNotNone(self.store.get("items", first)["completed_at"])

    def test_06_completed_lectures_disappear_and_week_numbers_increment(self):
        start = today()
        first = self.store.save_item(item(self.course, "lecture", start=start),
                                     repeat_end=(start + timedelta(weeks=2)).isoformat())
        self.assertEqual([r["week"] for r in self.store.items("lecture")], [1, 2, 3])
        self.assertEqual([r["id"] for r in self.store.active_lectures(start)], [first])
        self.store.set_item_done(first, True)
        self.assertEqual(self.store.active_lectures(start), [])

    def test_07_future_and_overdue_lecture_states(self):
        future = self.store.save_item(item(self.course, "lecture", DAY + timedelta(days=1)))
        past = self.store.save_item(item(self.course, "lecture", DAY - timedelta(days=1)))
        self.assertEqual([r["id"] for r in self.store.active_lectures(DAY)], [past])
        self.assertEqual(visible_status(self.store.get("items", future), CLOCK), "예정")
        self.assertEqual(visible_status(self.store.get("items", past), CLOCK), "기한 초과")
        task = self.store.save_item(item(self.course))
        self.assertEqual(visible_status(self.store.get("items", task), CLOCK + timedelta(days=1)), "기한 초과")

    def test_08_new_date_reveals_unwatched_lecture(self):
        start = DAY + timedelta(days=1)
        first = self.store.save_item(item(self.course, "lecture", start))
        self.assertFalse(self.store.active_lectures(DAY))
        self.assertEqual(self.store.active_lectures(start)[0]["id"], first)

    def test_09_project_note_persists(self):
        project = self.project()
        identifier = note(self.store, project)
        self.store.close()
        self.store = Store(self.path)
        row = self.store.get("notes", identifier)
        self.assertEqual(row["space_id"], project)
        self.assertIn("print(1)", row["body"])

    def test_10_chat_active_branch_and_text_original(self):
        source = example_export()
        imported = parse_export(source)[0]
        messages = json.loads(imported["messages"])
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
        self.assertEqual([m["text"] for m in messages], ["원본 질문", "원본 답변\n두 번째 줄"])
        self.assertEqual(json.loads(imported["original"]), json.loads(source)[0])
        raw = "User: 안녕\r\nAssistant: 답변  \r\n"
        path = Path(self.folder.name) / "대화.md"
        path.write_bytes(raw.encode("utf-8"))
        transcript = read_file(path)
        import_chats(self.store, self.course, [chat_record("텍스트", transcript, text_messages(transcript))])
        stored = self.store.one("SELECT * FROM chats")
        self.assertEqual(stored["original"], raw)
        self.assertEqual(json.loads(stored["messages"])[1]["text"], "답변  \r\n")

    def test_11_import_dedupe_and_selection(self):
        payload = json.loads(example_export())
        extra = dict(payload[0], id="conversation-2", title="가져오지 않을 대화")
        incoming = parse_export(json.dumps(payload + [extra], ensure_ascii=False))
        self.assertEqual(import_chats(self.store, self.course, [incoming[0]]), 1)
        self.assertEqual(import_chats(self.store, self.course, [incoming[0]]), 0)
        self.assertEqual(self.store.rows("SELECT title FROM chats"), [{"title": "ArcFace 개념"}])
        self.assertEqual(import_chats(self.store, self.project(), [incoming[0]]), 1)

    def test_12_graph_provenance_manual_relations_and_search(self):
        identifier = note(self.store, self.course)
        source = f"note:{identifier}"
        rebuild_graph(self.store)
        problem = self.store.one("SELECT * FROM graph_nodes WHERE kind='problem'")
        self.assertIn("임계값 오류", problem["label"])
        self.assertTrue(self.store.one("SELECT id FROM graph_edges WHERE src=? AND source_id=?", problem["id"], source))
        with self.store.db:
            put_edge(self.store.db, source, problem["id"], "관련", "직접", source)
        rebuild_graph(self.store)
        self.assertTrue(self.store.one("SELECT id FROM graph_edges WHERE origin='직접'"))
        records, nodes = search(self.store, "내가 ArcFace를 공부하면서 어떤 오류를 겪었지?")
        self.assertEqual(records[0]["node"], source)
        self.assertTrue(nodes)
        self.assertEqual(search(self.store, "ZZnoRecordQQ"), ([], []))
        self.store.delete("notes", identifier)
        rebuild_graph(self.store)
        self.assertIsNone(self.store.get("graph_nodes", problem["id"]))

    def test_13_backup_restore_keeps_a_previous_copy_and_rejects_invalid(self):
        target = Path(self.folder.name) / "backup.sqlite3"
        self.store.settings(name="백업 사용자")
        self.store.backup(target)
        self.store.settings(name="현재 사용자")
        previous = self.store.restore(target)
        self.assertEqual(self.store.setting("name"), "백업 사용자")
        with closing(sqlite3.connect(previous)) as connection:
            self.assertEqual(connection.execute("SELECT value FROM settings WHERE key='name'").fetchone()[0], "현재 사용자")
        source = Path(self.folder.name) / "invalid.sqlite3"
        source.write_bytes(b"invalid")
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.restore(source)
        self.assertEqual(self.store.setting("name"), "백업 사용자")

    def test_14_cascading_delete_and_series_end(self):
        start = today()
        first = self.store.save_item(item(self.course, start=start), repeat_end=(start + timedelta(weeks=3)).isoformat())
        self.store.set_item_done(first, True)
        self.store.end_series(self.store.get("items", first)["series_id"], start)
        self.store.generate()
        self.assertEqual([row["id"] for row in self.store.items("task")], [first])
        self.store.save_session(lesson(self.course))
        note(self.store, self.course)
        rebuild_graph(self.store)
        self.store.delete("spaces", self.course)
        for table in ("items", "sessions", "notes", "graph_nodes", "graph_edges"):
            self.assertEqual(self.store.rows(f"SELECT * FROM {table}"), [])


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = configure_application()

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="learngraph-gui-")
        self.store = Store(Path(self.folder.name) / "verify.sqlite3")
        self.window = Window(self.store)
        self.window.timer.stop()
        self.window.info = lambda text: self.fail(text)
        self.window.show()
        self.qt.processEvents()

    def tearDown(self):
        self.assertTrue(QThreadPool.globalInstance().waitForDone(5000))
        self.window.close()
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.qt.processEvents()
        self.store.close()
        self.folder.cleanup()

    def button(self, owner, text):
        result = next((b for b in owner.findChildren(QPushButton) if b.text() == text and b.isVisible()), None)
        self.assertIsNotNone(result, text)
        return result

    def form_change(self, fn):
        failure = []

        def fill():
            modal = self.qt.activeModalWidget()
            try:
                fn(modal)
            except Exception as error:
                failure.append(error)
                if modal:
                    modal.reject()

        QTimer.singleShot(40, fill)
        return failure

    def test_15_crud_forms_navigation_and_markdown_autosave_without_key(self):
        self.window.go("settings")
        errors = self.form_change(lambda modal: self.set_field(modal, "예: 2026년 2학기", "테스트 학기"))
        self.button(self.window.page, "＋ 학기 추가").click()
        self.assertFalse(errors, errors)
        self.window.go("spaces")
        errors = self.form_change(lambda modal: self.set_field(modal, "", "컴퓨터 비전"))
        self.button(self.window.page, "＋ 과목").click()
        self.assertFalse(errors, errors)
        course = self.store.spaces("course")[0]
        self.window.go("timetable")
        errors = self.form_change(lambda modal: self.button(modal, "저장").click())
        self.button(self.window.page, "＋ 수업 등록").click()
        self.assertFalse(errors, errors)
        self.assertEqual(len(self.store.timetable(course["semester_id"])), 1)
        blocks = [b for b in self.window.page.findChildren(QPushButton) if "09:00–10:00" in b.text()]
        self.assertEqual(len(blocks), 1)
        self.assertTrue(blocks[0].isVisible())
        self.window.go("tasks")
        errors = self.form_change(lambda modal: self.set_field(modal, "", "UI 과제"))
        self.button(self.window.page, "＋ 과제 추가").click()
        self.assertFalse(errors, errors)
        self.assertEqual(self.store.items("task")[0]["title"], "UI 과제")
        self.window.go("spaces", space_id=course["id"], tab=1)

        def fill_note(modal):
            modal.title.setText("시험 메모")
            modal.body.setPlainText("# 제목\n\n    print(1)")
            modal.render()
            self.assertIn("print(1)", modal.preview.toPlainText())
            self.button(modal, "닫기").click()

        errors = self.form_change(fill_note)
        self.button(self.window.page, "＋ 새 메모").click()
        self.assertFalse(errors, errors)
        record = self.store.one("SELECT * FROM notes")
        self.assertIn("print(1)", record["body"])
        opened = []
        errors = self.form_change(lambda modal: (opened.append(modal.body.toPlainText()), modal.accept()))
        self.button(self.window.page, "시험 메모").click()
        self.assertFalse(errors, errors)
        self.assertEqual(opened, [record["body"]])
        for target in self.window.nav_buttons:
            self.window.nav_buttons[target].click()
            self.assertEqual(self.window.current, target)

    def set_field(self, modal, placeholder, value):
        from PySide6.QtWidgets import QLineEdit

        edit = next(field for field in modal.findChildren(QLineEdit) if field.placeholderText() == placeholder)
        edit.setText(value)
        self.button(modal, "저장").click()

    def test_16_midnight_refresh_lecture_toggle_and_dashboard_navigation(self):
        project = self.store.save_space({"name": "Test", "kind": "project", "color": "#6F4E37"})
        start = today()
        first = self.store.save_item(item(project, "lecture", start=start + timedelta(days=1)))
        self.window.go("dashboard")
        self.assertEqual(self.window.alert_button.text(), "온라인 강의")
        from learngraph import app as window_module
        from learngraph import schedule
        moment = datetime.combine(start, CLOCK.timetz()).replace(hour=23, minute=59)
        next_day = moment + timedelta(minutes=1)
        with patch.object(window_module, "now", return_value=moment):
            self.window.tick()
        with patch.object(window_module, "now", return_value=next_day), \
             patch.object(window_module, "today", return_value=next_day.date()), \
             patch.object(schedule, "today", return_value=next_day.date()):
            self.window.tick()
            self.assertIn("1개", self.window.alert_button.text())
            self.button(self.window.page, "미수강 강의 확인").click()
            self.assertEqual(self.window.current, "lectures")
            box = self.window.page.findChild(QCheckBox)
            self.assertIsNotNone(box)
            box.click()
            self.assertEqual(self.window.alert_button.text(), "온라인 강의")
        self.assertEqual(self.store.get("items", first)["status"], "done")

    def test_17_graph_click_opens_related_note_and_exports_pdf_html(self):
        project = self.store.save_space({"name": "FaceSecurity", "kind": "project", "color": "#6F4E37"})
        identifier = note(self.store, project)
        self.window.go("graph", scope=project)
        self.qt.processEvents()
        page = self.window.page
        box = page.view.boxes[f"note:{identifier}"]
        page.view.centerOn(box)
        point = page.view.mapFromScene(box.sceneBoundingRect().center())
        QTest.mouseClick(page.view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.qt.processEvents()
        self.assertEqual(page.selected_key, f"note:{identifier}")
        errors = self.form_change(lambda modal: (
            self.assertIsInstance(modal, NoteEditor), self.assertIn("print(1)", modal.body.toPlainText()), modal.accept(),
        ))
        self.button(page, "원본 기록 열기").click()
        self.assertFalse(errors, errors)
        self.window.go("portfolio", scope=project)
        self.assertIsInstance(self.window.page, Portfolio)
        for suffix in ("pdf", "html"):
            out = Path(self.folder.name) / f"report.{suffix}"
            self.window.page.save_export(out, suffix == "pdf")
            if suffix == "pdf":
                self.assertTrue(out.read_bytes().startswith(b"%PDF-"))
            else:
                self.assertIn("ArcFace 유사도 실습", out.read_text(encoding="utf-8"))

    def test_18_database_error_reports_message_and_window_stays_open(self):
        errors = []
        self.window.info = errors.append

        def failure():
            raise sqlite3.OperationalError("test failure")

        with self.assertLogs(level=logging.ERROR):
            self.window.mutate(failure)
        self.assertTrue(errors)
        self.assertTrue(self.window.isVisible())
        self.window.go("planner")
        self.assertEqual(self.window.current, "planner")

    def test_20_selective_json_import_uses_selected_dialog_entries(self):
        project = self.store.save_space({"name": "FaceSecurity", "kind": "project", "color": "#6F4E37"})
        original = json.loads(example_export())
        original.append(dict(original[0], id="exclude", title="제외할 대화"))
        export = Path(self.folder.name) / "export.json"
        export.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
        self.window.info = lambda _message: None
        self.window.go("spaces", space_id=project, tab=2)

        def deselect(modal):
            listing = modal.findChild(QListWidget)
            listing.item(1).setCheckState(Qt.CheckState.Unchecked)
            self.button(modal, "선택한 대화 저장").click()

        errors = self.form_change(deselect)
        self.window.page.read_import(str(export))
        self.assertFalse(errors, errors)
        self.assertEqual(self.store.rows("SELECT title FROM chats"), [{"title": "ArcFace 개념"}])

    def test_21_graph_ai_import_respects_source_and_refreshes(self):
        project = self.store.save_space({"name": "FaceSecurity", "kind": "project", "color": "#6F4E37"})
        source = note(self.store, project)
        self.store.settings(llm_endpoint="http://localhost:9999/v1/chat/completions", llm_model="test")
        self.window.go("graph", scope=project)
        self.qt.processEvents()
        trigger = self.button(self.window.page, "AI 관계 추출")
        errors = self.form_change(lambda dialog: self.button(dialog, "분석 요청").click())
        with patch("learngraph.graph_pages.extract_relationships",
                   return_value=[("코사인", "임계값", "관련", "코사인 임계값 조정")]):
            trigger.click()
            self.assertFalse(errors, errors)
            for _ in range(50):
                QTest.qWait(20)
                if self.store.one("SELECT id FROM graph_edges WHERE origin='AI'"):
                    break
        recorded = self.store.rows("SELECT evidence,source_id FROM graph_edges WHERE origin='AI'")
        self.assertEqual(recorded, [{"evidence": "코사인 임계값 조정", "source_id": f"note:{source}"}] * 2)
        self.store.save("notes", {"body": "새 원본"}, source)
        rebuild_graph(self.store)
        self.assertEqual(self.store.rows("SELECT * FROM graph_edges WHERE origin='AI'"), [])

    def test_22_dashboard_adapts_and_reveals_the_sidebar_toggle(self):
        self.window.resize(765, 620)
        self.qt.processEvents()
        self.assertEqual(self.window.sidebar.width(), 65)
        self.assertEqual(self.window.main_scroll.horizontalScrollBar().maximum(), 0)
        self.window.toggle_sidebar()
        self.qt.processEvents()
        self.assertEqual(self.window.sidebar.width(), 229)
        self.assertEqual(self.window.main_scroll.horizontalScrollBar().maximum(), 0)
        self.window.resize(1200, 850)
        self.qt.processEvents()
        self.assertEqual(self.window.sidebar.width(), 229)


class ApiTests(unittest.TestCase):
    def test_19_reference_answer_through_compatible_local_api(self):
        outgoing = []

        class Stub(BaseHTTPRequestHandler):
            response = "ArcFace 실습 기록이 있습니다. [1]"

            def log_message(self, *_args):
                pass

            def do_POST(self):
                outgoing.append((self.path, self.headers.get("Authorization"),
                                 json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                body = json.dumps({"choices": [{"message": {"content": self.response}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with HTTPServer(("127.0.0.1", 0), Stub) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/v1/chat/completions"
                records = [{"title": "ArcFace", "excerpt": "유사도 임계값 실습", "body": "전송되지 않는 전체 원문"}]
                self.assertIn("[1]", llm_answer(url, "test-model", "test-key", "ArcFace?", records))
                self.assertEqual(outgoing[0][1], "Bearer test-key")
                prompt = outgoing[0][2]["messages"][1]["content"]
                self.assertIn("유사도 임계값 실습", prompt)
                self.assertNotIn("전송되지 않는 전체 원문", prompt)
                Stub.response = "출처 없는 답변"
                with self.assertRaisesRegex(ValueError, "출처"):
                    llm_answer(url, "test-model", "", "ArcFace?", records)
                evidence = "ArcFace는 코사인 유사도를 사용한다."
                Stub.response = json.dumps([
                    {"from": "ArcFace", "to": "코사인 유사도", "relation": "사용", "evidence": evidence},
                    {"from": "가짜 용어", "to": "ArcFace", "relation": "관련", "evidence": evidence},
                ], ensure_ascii=False)
                self.assertEqual(extract_relationships(url, "test-model", "", evidence),
                                 [("ArcFace", "코사인 유사도", "사용", evidence)])
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()

