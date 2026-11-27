"""SQLite storage. One connection, one lock; columns ending in _json are decoded on read."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

DATA_DIR = Path(os.environ.get("LOOPWISE_DATA", Path(__file__).resolve().parent.parent / "data"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS courses (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, code TEXT NOT NULL UNIQUE, created REAL
);
CREATE TABLE IF NOT EXISTS students (
  id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL, name TEXT NOT NULL, simulated INTEGER DEFAULT 0, token TEXT
);
CREATE TABLE IF NOT EXISTS lessons (
  id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL, title TEXT NOT NULL,
  stage TEXT DEFAULT 'setup', round INTEGER DEFAULT 0, threshold REAL DEFAULT 0.65,
  busy TEXT, error TEXT, sim_plan_json TEXT, report_json TEXT, created REAL
);
CREATE TABLE IF NOT EXISTS slides (
  id INTEGER PRIMARY KEY, lesson_id INTEGER NOT NULL, position INTEGER NOT NULL,
  title TEXT, body TEXT, origin TEXT DEFAULT 'original', misconception_id INTEGER, added_round INTEGER
);
CREATE TABLE IF NOT EXISTS quizzes (
  id INTEGER PRIMARY KEY, lesson_id INTEGER NOT NULL, kind TEXT DEFAULT 'main', round INTEGER DEFAULT 0,
  title TEXT, status TEXT DEFAULT 'draft', questions_json TEXT, audience_json TEXT
);
CREATE TABLE IF NOT EXISTS submissions (
  id INTEGER PRIMARY KEY, quiz_id INTEGER NOT NULL, student_id INTEGER NOT NULL,
  answers_json TEXT, graded_json TEXT, score REAL, created REAL, UNIQUE(quiz_id, student_id)
);
CREATE TABLE IF NOT EXISTS misconceptions (
  id INTEGER PRIMARY KEY, lesson_id INTEGER NOT NULL, key TEXT, label TEXT, description TEXT,
  signals_json TEXT, analysis_json TEXT, status TEXT DEFAULT 'open', history_json TEXT,
  baseline REAL, created_round INTEGER
);
CREATE TABLE IF NOT EXISTS student_misconceptions (
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL, misconception_id INTEGER NOT NULL,
  status TEXT DEFAULT 'active', evidence_json TEXT, resolved_round INTEGER,
  UNIQUE(student_id, misconception_id)
);
CREATE TABLE IF NOT EXISTS proposals (
  id INTEGER PRIMARY KEY, lesson_id INTEGER NOT NULL, round INTEGER, misconception_id INTEGER,
  kind TEXT, title TEXT, payload_json TEXT, status TEXT DEFAULT 'pending', teacher_note TEXT,
  revision INTEGER DEFAULT 1, edited INTEGER DEFAULT 0, created REAL
);
CREATE TABLE IF NOT EXISTS help (
  id INTEGER PRIMARY KEY, lesson_id INTEGER NOT NULL, student_id INTEGER NOT NULL,
  misconception_id INTEGER NOT NULL, round INTEGER, approach TEXT, payload_json TEXT,
  results_json TEXT, chat_json TEXT, created REAL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, lesson_id INTEGER NOT NULL, ts REAL, round INTEGER, agent TEXT, kind TEXT,
  title TEXT, detail TEXT, data_json TEXT
);
CREATE TABLE IF NOT EXISTS programs (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, status TEXT DEFAULT 'reading', manifest_json TEXT, stats_json TEXT, map_json TEXT, created REAL
);
CREATE TABLE IF NOT EXISTS program_docs (
  id INTEGER PRIMARY KEY, program_id INTEGER NOT NULL, course_code TEXT, course_name TEXT, semester INTEGER, kind TEXT, ord INTEGER,
  title TEXT, pages INTEGER, extract_json TEXT
);
CREATE TABLE IF NOT EXISTS program_findings (
  id INTEGER PRIMARY KEY, program_id INTEGER NOT NULL, kind TEXT, priority TEXT, confidence TEXT, title TEXT, finding TEXT, action TEXT,
  proposal TEXT, evidence_json TEXT, status TEXT DEFAULT 'pending', note TEXT
);
CREATE TABLE IF NOT EXISTS memory (
  id INTEGER PRIMARY KEY, course_id INTEGER NOT NULL, lesson_id INTEGER, kind TEXT, title TEXT,
  content TEXT, data_json TEXT, created REAL
);
"""

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(DATA_DIR / "loopwise.db", check_same_thread=False, isolation_level=None)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript(SCHEMA)
        for table, column in (("slides", "page INTEGER"), ("slides", "extra_json TEXT")):  # added after the first release
            if column.split()[0] not in {row["name"] for row in _conn.execute(f"PRAGMA table_info({table})")}:
                _conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
    return _conn


def reset_connection() -> None:
    """Tests point LOOPWISE_DATA somewhere else and reopen."""
    global _conn, DATA_DIR
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = None
        DATA_DIR = Path(os.environ.get("LOOPWISE_DATA", DATA_DIR))


def _decode(row: sqlite3.Row) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in row.keys():
        value = row[key]
        if key.endswith("_json"):
            out[key[:-5]] = json.loads(value) if value else None
        else:
            out[key] = value
    return out


def _encode(values: dict[str, Any]) -> dict[str, Any]:
    return {k: (json.dumps(v, ensure_ascii=False) if k.endswith("_json") and v is not None else v) for k, v in values.items()}


def q(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    with _lock:
        return [_decode(r) for r in conn().execute(sql, params).fetchall()]


def one(sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
    rows = q(sql, params)
    return rows[0] if rows else None


def run(sql: str, params: tuple | list = ()) -> int:
    with _lock:
        cur = conn().execute(sql, params)
        return cur.lastrowid or 0


def insert(table: str, **values: Any) -> int:
    values = _encode(values)
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    return run(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(values.values()))


def update(table: str, row_id: int, **values: Any) -> None:
    values = _encode(values)
    sets = ", ".join(f"{k} = ?" for k in values)
    run(f"UPDATE {table} SET {sets} WHERE id = ?", [*values.values(), row_id])


def get(table: str, row_id: int) -> dict[str, Any] | None:
    return one(f"SELECT * FROM {table} WHERE id = ?", (row_id,))


def now() -> float:
    return time.time()


def log(lesson_id: int, agent: str, title: str, detail: str = "", kind: str = "step", data: Any = None) -> None:
    """One line on the lesson's agent timeline."""
    lesson = get("lessons", lesson_id)
    insert(
        "events",
        lesson_id=lesson_id,
        ts=now(),
        round=lesson["round"] if lesson else 0,
        agent=agent,
        kind=kind,
        title=title,
        detail=detail,
        data_json=data,
    )
