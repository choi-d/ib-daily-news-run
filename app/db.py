"""SQLite 저장소.

- 연결은 호출마다 짧게 열고 닫는다(스레드 안전, 연결 누수 방지).
- 모든 쿼리는 파라미터 바인딩(?)만 사용한다(SQL Injection 방지).
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

log = logging.getLogger(__name__)

_SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS quotes (
    key     TEXT NOT NULL,
    date    TEXT NOT NULL,           -- YYYY-MM-DD (거래일)
    close   REAL NOT NULL,
    source  TEXT NOT NULL,
    PRIMARY KEY (key, date)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS snapshots (
    report_date TEXT PRIMARY KEY,    -- YYYY-MM-DD (KST 보고서 일자)
    payload     TEXT NOT NULL,       -- JSON
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

_db_path: Path | None = None
_init_lock = threading.Lock()


def init_db(path: Path) -> None:
    global _db_path
    with _init_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        _db_path = path
        with connect() as conn:
            conn.executescript(_SCHEMA)
    log.info("DB 초기화 완료: %s", path)


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    if _db_path is None:
        raise RuntimeError("DB가 초기화되지 않았습니다. init_db() 를 먼저 호출하세요.")
    conn = sqlite3.connect(_db_path, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=30000")
        yield conn
    finally:
        conn.close()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------- quotes ----------------
def upsert_quotes(key: str, rows: Iterable[tuple[str, float]], source: str) -> int:
    data = [(key, d, float(c), source) for d, c in rows if c is not None]
    if not data:
        return 0
    with connect() as conn:
        conn.execute("BEGIN")
        try:
            conn.executemany(
                "INSERT INTO quotes(key,date,close,source) VALUES(?,?,?,?) "
                "ON CONFLICT(key,date) DO UPDATE SET close=excluded.close, source=excluded.source",
                data,
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    return len(data)


def get_history(key: str, since: str, until: str | None = None) -> list[tuple[str, float]]:
    sql = "SELECT date, close FROM quotes WHERE key=? AND date>=?"
    params: list = [key, since]
    if until:
        sql += " AND date<=?"
        params.append(until)
    sql += " ORDER BY date"
    with connect() as conn:
        return [(r["date"], r["close"]) for r in conn.execute(sql, params)]


# ---------------- snapshots ----------------
def save_snapshot(report_date: str, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    with connect() as conn:
        conn.execute(
            "INSERT INTO snapshots(report_date,payload,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(report_date) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
            (report_date, body, _now()),
        )


def load_snapshot(report_date: str) -> tuple[dict, str] | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT payload, updated_at FROM snapshots WHERE report_date=?", (report_date,)
        ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row["payload"]), row["updated_at"]
    except json.JSONDecodeError:
        log.exception("스냅샷 JSON 손상: %s", report_date)
        return None


def latest_snapshot_date() -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT MAX(report_date) AS d FROM snapshots").fetchone()
    return row["d"] if row else None


def list_snapshot_dates(limit: int = 60) -> list[str]:
    with connect() as conn:
        return [r["report_date"] for r in conn.execute(
            "SELECT report_date FROM snapshots ORDER BY report_date DESC LIMIT ?", (int(limit),))]


# ---------------- meta (캐시) ----------------
def meta_get(k: str) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return row["v"] if row else None


def meta_set(k: str, v: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO meta(k,v,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(k) DO UPDATE SET v=excluded.v, updated_at=excluded.updated_at",
            (k, v, _now()),
        )


def prune_snapshots(keep: int) -> int:
    """최근 keep 개를 제외한 오래된 스냅샷 삭제(DB 크기 관리)."""
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM snapshots WHERE report_date NOT IN "
            "(SELECT report_date FROM snapshots ORDER BY report_date DESC LIMIT ?)", (int(keep),))
        return cur.rowcount
