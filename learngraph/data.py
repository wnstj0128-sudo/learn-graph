from __future__ import annotations

import logging
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
DAYS = ("월", "화", "수", "목", "금", "토", "일")
SCHEMA = Path(__file__).resolve().parent.parent / "schema.sql"
TABLES = frozenset((
    "settings", "semesters", "spaces", "sessions", "plan_checks", "series",
    "items", "notes", "chats", "materials", "graph_nodes", "graph_edges",
))
ITEM_FIELDS = ("kind", "space_id", "title", "body", "starts", "due", "priority", "week", "resource")


def now():
    return datetime.now(KST)


def today():
    return now().date()


def timestamp():
    return now().isoformat(timespec="seconds")


def data_path():
    override = os.environ.get("LEARNGRAPH_DATA_DIR")
    base = Path(override) if override else Path(os.environ.get("LOCALAPPDATA", Path.home())) / "LearnGraph"
    return base / "learngraph.sqlite3"


def date_label(day):
    return f"{day.month}월 {day.day}일 ({DAYS[day.weekday()]})"


def visible_status(row, clock=None):
    clock = clock or now()
    if row["status"] == "done":
        return "완료"
    if row["kind"] == "lecture":
        if row["starts"] > clock.date().isoformat():
            return "예정"
        return "기한 초과" if row["due"][:10] < clock.date().isoformat() else "미수강"
    if datetime.fromisoformat(row["due"]).replace(tzinfo=KST) < clock:
        return "기한 초과"
    return "진행 중" if row["status"] == "working" else "예정"


class Store:
    def __init__(self, path=None):
        self.path = Path(path or data_path()).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = None
        self.reopen()

    def reopen(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                connection.executescript("BEGIN;\n" + SCHEMA.read_text(encoding="utf-8") + "\nCOMMIT;")
            elif version != 1:
                raise ValueError("이 버전에서 열 수 없는 LearnGraph 데이터베이스입니다.")
            self.db = connection
        except Exception:
            connection.close()
            raise

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None

    def rows(self, sql, *args):
        return [dict(row) for row in self.db.execute(sql, args)]

    def one(self, sql, *args):
        row = self.db.execute(sql, args).fetchone()
        return dict(row) if row else None

    def get(self, table, key):
        if table not in TABLES:
            raise ValueError("알 수 없는 데이터 종류입니다.")
        return self.one(f"SELECT * FROM {table} WHERE id = ?", key)

    def save(self, table, values, key=None):
        if table not in TABLES or not values or any(not name.isidentifier() for name in values):
            raise ValueError("저장할 필드를 확인하세요.")
        fields = list(values)
        params = tuple(values.values())
        with self.db:
            if key is None:
                marks = ", ".join("?" for _ in fields)
                return self.db.execute(
                    f"INSERT INTO {table} ({', '.join(fields)}) VALUES ({marks})", params
                ).lastrowid
            assignments = ", ".join(f"{field} = ?" for field in fields)
            updated = self.db.execute(f"UPDATE {table} SET {assignments} WHERE id = ?", (*params, key))
            if not updated.rowcount:
                raise ValueError("이미 삭제된 항목입니다.")
            return key

    def delete(self, table, key):
        if table not in TABLES:
            raise ValueError("삭제할 데이터 유형을 확인하세요.")
        with self.db:
            if table == "spaces":
                self.db.execute(
                    "DELETE FROM graph_edges WHERE source_id IN (SELECT id FROM graph_nodes WHERE space_id=?)",
                    (key,),
                )
            if table in ("notes", "chats"):
                prefix = "note" if table == "notes" else "chat"
                source = f"{prefix}:{key}"
                self.db.execute("DELETE FROM graph_edges WHERE source_id = ?", (source,))
                self.db.execute("DELETE FROM graph_nodes WHERE id = ?", (source,))
            self.db.execute(f"DELETE FROM {table} WHERE id = ?", (key,))

    def setting(self, key, default=""):
        row = self.one("SELECT value FROM settings WHERE key = ?", key)
        return row["value"] if row else default

    def settings(self, **values):
        with self.db:
            self.db.executemany(
                "INSERT INTO settings(key, value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", values.items()
            )

    def semester(self):
        selected = self.setting("semester")
        active = self.get("semesters", selected) if selected else None
        return active or self.one("SELECT * FROM semesters ORDER BY id DESC LIMIT 1")

    def spaces(self, kind=None, semester=None):
        return self.rows(
            "SELECT s.*, m.name AS semester FROM spaces s LEFT JOIN semesters m ON m.id=s.semester_id "
            "WHERE (? IS NULL OR s.kind=?) AND (? IS NULL OR s.semester_id=?) ORDER BY s.name, s.id",
            kind, kind, semester, semester,
        )

    def timetable(self, semester, day=None):
        return self.rows(
            "SELECT t.*, s.name, s.color, s.semester_id, "
            "COALESCE(NULLIF(t.room,''),s.room) AS display_room, "
            "COALESCE(NULLIF(t.professor,''),s.professor) AS display_professor "
            "FROM sessions t JOIN spaces s ON s.id=t.space_id WHERE s.semester_id=? "
            "AND (? IS NULL OR t.day=?) ORDER BY t.day,t.starts", semester, day, day,
        )

    def save_space(self, values, key=None):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            before = self.get("spaces", key) if key else None
            target = values.get("semester_id")
            if before and target is not None and target != before["semester_id"]:
                conflict = self.one(
                    "SELECT s.name,t.starts,t.ends FROM sessions previous "
                    "JOIN sessions t ON t.day=previous.day AND t.starts<previous.ends AND t.ends>previous.starts "
                    "JOIN spaces s ON s.id=t.space_id "
                    "WHERE previous.space_id=? AND s.semester_id=? LIMIT 1", key, target,
                )
                if conflict:
                    raise ValueError(f"옮길 학기의 {conflict['name']} ({conflict['starts']}–{conflict['ends']}) 수업과 겹칩니다.")
            return self.save("spaces", values, key)

    def save_session(self, values, key=None):
        if values["starts"] >= values["ends"]:
            raise ValueError("종료 시간은 시작 시간보다 늦어야 합니다.")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            course = self.get("spaces", values["space_id"])
            if not course or course["kind"] != "course":
                raise ValueError("학기와 과목을 먼저 등록하세요.")
            conflict = self.one(
                "SELECT s.name,t.starts,t.ends FROM sessions t JOIN spaces s ON s.id=t.space_id "
                "WHERE s.semester_id=? AND t.day=? AND t.starts<? AND t.ends>? AND t.id<>? LIMIT 1",
                course["semester_id"], values["day"], values["ends"], values["starts"], key or -1,
            )
            if conflict:
                raise ValueError(f"{conflict['name']} ({conflict['starts']}–{conflict['ends']}) 수업과 시간이 겹칩니다.")
            return self.save("sessions", values, key)

    def check_class(self, session, day, checked):
        with self.db:
            if checked:
                self.db.execute("INSERT OR IGNORE INTO plan_checks VALUES(?, ?)", (session, day.isoformat()))
            else:
                self.db.execute("DELETE FROM plan_checks WHERE session_id=? AND day=?", (session, day.isoformat()))

    def set_item_done(self, key, done):
        row = self.get("items", key)
        if row:
            status = "done" if done else ("working" if row["kind"] == "task" else "planned")
            self.save("items", {"status": status, "completed_at": timestamp() if done else None}, key)

    def save_item(self, values, key=None, repeat_end=None):
        if not values["title"].strip():
            raise ValueError("제목을 입력하세요.")
        starts = date.fromisoformat(values["starts"])
        due = date.fromisoformat(values["due"][:10])
        if due < starts:
            raise ValueError("마감일은 시작일 이후로 설정하세요.")
        if repeat_end is not None and date.fromisoformat(repeat_end) < due:
            raise ValueError("반복 종료일은 첫 마감일 이후여야 합니다.")
        values = {"body": "", "priority": 1, "week": 1, "resource": "", **values}
        previous = self.get("items", key) if key else None
        values["completed_at"] = (
            (previous["completed_at"] if previous else None) or timestamp()
            if values["status"] == "done" else None
        )
        if repeat_end is None or key is not None:
            return self.save("items", values, key)
        with self.db:
            columns = (*ITEM_FIELDS, "repeat_end")
            marks = ",".join("?" for _ in columns)
            rule = self.db.execute(
                f"INSERT INTO series({','.join(columns)}) VALUES({marks})",
                (*(values[name] for name in ITEM_FIELDS), repeat_end),
            ).lastrowid
            self._generate(rule, max(due, today() + timedelta(days=28)))
            row = self.one("SELECT id FROM items WHERE series_id=? AND occurrence=0", rule)
            self.db.execute(
                "UPDATE items SET status=?,completed_at=? WHERE id=?",
                (values["status"], values["completed_at"], row["id"]),
            )
            return row["id"]

    def _generate(self, only, horizon):
        rules = self.rows("SELECT * FROM series WHERE (? IS NULL OR id=?)", only, only)
        columns = (*ITEM_FIELDS, "status", "series_id", "occurrence")
        marks = ",".join("?" for _ in columns)
        for rule in rules:
            starts = date.fromisoformat(rule["starts"])
            due = date.fromisoformat(rule["due"][:10])
            end = min(horizon, date.fromisoformat(rule["repeat_end"])) if rule["repeat_end"] else horizon
            last = (end - due).days // 7
            if last <= rule["generated_until"]:
                continue
            for index in range(rule["generated_until"] + 1, last + 1):
                shift = timedelta(weeks=index)
                values = dict(rule)
                values.update(starts=(starts + shift).isoformat(), due=(due + shift).isoformat() + rule["due"][10:])
                if rule["kind"] == "lecture":
                    values["week"] += index
                self.db.execute(
                    f"INSERT INTO items({','.join(columns)}) VALUES({marks}) "
                    "ON CONFLICT(series_id,occurrence) DO NOTHING",
                    (*(values[name] for name in ITEM_FIELDS), "planned", rule["id"], index),
                )
            self.db.execute("UPDATE series SET generated_until=? WHERE id=?", (last, rule["id"]))

    def generate(self, day=None):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            self._generate(None, (day or today()) + timedelta(days=28))

    def end_series(self, key, cutoff):
        with self.db:
            rule = self.get("series", key)
            if not rule:
                return
            self.db.execute(
                "DELETE FROM items WHERE series_id=? AND due>=? AND status<>'done'",
                (key, cutoff.isoformat()),
            )
            self.db.execute("DELETE FROM series WHERE id=?", (key,))

    def items(self, kind=None):
        return self.rows(
            "SELECT i.*, s.name AS space, s.color FROM items i JOIN spaces s ON s.id=i.space_id "
            "WHERE (? IS NULL OR i.kind=?) ORDER BY i.due, i.id", kind, kind,
        )

    def active_lectures(self, day=None):
        day = (day or today()).isoformat()
        return [row for row in self.items("lecture") if row["status"] != "done" and row["starts"] <= day]

    def backup(self, destination):
        destination = Path(destination).resolve()
        if destination == self.path:
            raise ValueError("현재 데이터 파일과 다른 위치를 선택하세요.")
        scratch = destination.with_name(destination.name + ".tmp")
        if scratch.exists():
            raise ValueError("백업용 임시 파일이 이미 있습니다. 다른 파일 이름을 선택하세요.")
        try:
            with closing(sqlite3.connect(scratch)) as target:
                self.db.backup(target)
            scratch.replace(destination)
        finally:
            scratch.unlink(missing_ok=True)

    def restore(self, source):
        source = Path(source).resolve()
        if source == self.path:
            raise ValueError("현재 데이터 파일은 이미 열려 있습니다.")
        safety = self.path.with_name(f"before-restore-{now():%Y%m%d-%H%M%S-%f}.sqlite3")
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as incoming:
            tables = {row[0] for row in incoming.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            version = incoming.execute("PRAGMA user_version").fetchone()[0]
            if (
                not TABLES <= tables or version != 1
                or incoming.execute("PRAGMA quick_check").fetchone()[0] != "ok"
                or incoming.execute("PRAGMA foreign_key_check").fetchone()
            ):
                raise ValueError("유효한 LearnGraph 백업 파일을 선택하세요.")
            self.backup(safety)
            incoming.backup(self.db)
        logging.info("Database restored. Recovery copy: %s", safety)
        return safety

