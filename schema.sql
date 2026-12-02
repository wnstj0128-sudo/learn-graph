PRAGMA user_version = 1;

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS semesters (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE CHECK(length(trim(name)) > 0)
);
CREATE TABLE IF NOT EXISTS spaces (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('course', 'project')),
    name TEXT NOT NULL CHECK(length(trim(name)) > 0),
    semester_id INTEGER REFERENCES semesters(id) ON DELETE RESTRICT,
    professor TEXT NOT NULL DEFAULT '',
    room TEXT NOT NULL DEFAULT '',
    color TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    CHECK(kind <> 'course' OR semester_id IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    day INTEGER NOT NULL CHECK(day BETWEEN 0 AND 6),
    starts TEXT NOT NULL,
    ends TEXT NOT NULL CHECK(ends > starts),
    room TEXT NOT NULL DEFAULT '',
    professor TEXT NOT NULL DEFAULT '',
    UNIQUE(space_id, day, starts, ends)
);
CREATE TABLE IF NOT EXISTS plan_checks (
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    day TEXT NOT NULL,
    PRIMARY KEY(session_id, day)
);
CREATE TABLE IF NOT EXISTS series (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('task','lecture')),
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    starts TEXT NOT NULL,
    due TEXT NOT NULL CHECK(substr(due, 1, 10) >= starts),
    priority INTEGER NOT NULL DEFAULT 1 CHECK(priority BETWEEN 0 AND 2),
    week INTEGER NOT NULL DEFAULT 1 CHECK(week >= 1),
    resource TEXT NOT NULL DEFAULT '',
    repeat_end TEXT CHECK(repeat_end IS NULL OR repeat_end >= substr(due, 1, 10)),
    generated_until INTEGER NOT NULL DEFAULT -1
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('task','lecture')),
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    title TEXT NOT NULL CHECK(length(trim(title)) > 0),
    body TEXT NOT NULL DEFAULT '',
    starts TEXT NOT NULL,
    due TEXT NOT NULL CHECK(substr(due, 1, 10) >= starts),
    priority INTEGER NOT NULL DEFAULT 1 CHECK(priority BETWEEN 0 AND 2),
    week INTEGER NOT NULL DEFAULT 1 CHECK(week >= 1),
    resource TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('planned','working','done')),
    completed_at TEXT,
    series_id INTEGER REFERENCES series(id) ON DELETE SET NULL,
    occurrence INTEGER,
    UNIQUE(series_id, occurrence)
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chats (
    id INTEGER PRIMARY KEY,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    title TEXT NOT NULL CHECK(length(trim(title)) > 0),
    tags TEXT NOT NULL DEFAULT '',
    original TEXT NOT NULL,
    messages TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    created TEXT NOT NULL,
    UNIQUE(space_id, fingerprint)
);
CREATE TABLE IF NOT EXISTS materials (
    id INTEGER PRIMARY KEY,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    title TEXT NOT NULL CHECK(length(trim(title)) > 0),
    location TEXT NOT NULL CHECK(length(trim(location)) > 0),
    added TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS graph_nodes (
    id TEXT PRIMARY KEY,
    space_id INTEGER NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    label TEXT NOT NULL,
    record_id INTEGER
);
CREATE TABLE IF NOT EXISTS graph_edges (
    id INTEGER PRIMARY KEY,
    src TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
    dst TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
    relation TEXT NOT NULL,
    origin TEXT NOT NULL CHECK(origin IN ('구조','자동','AI','직접')),
    source_id TEXT NOT NULL DEFAULT '',
    evidence TEXT NOT NULL DEFAULT '',
    UNIQUE(src, dst, relation, origin, source_id)
);
CREATE INDEX IF NOT EXISTS idx_items_kind_due ON items(kind, due);
CREATE INDEX IF NOT EXISTS idx_sessions_space_day ON sessions(space_id, day);
CREATE INDEX IF NOT EXISTS idx_graph_space ON graph_nodes(space_id);
