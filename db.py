import json
import sqlite3
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent / "interview_grader.db"

DEFAULT_MEMBERS = ["이정원", "이정로", "천희재", "이정수"]

DEFAULT_DELIVERY_MAX = {
    "fit": 3.0,
    "structure_conciseness": 3.0,
    "clarity": 2.0,
    "followup": 2.0,
}


def _normalize_delivery_max(raw: dict[str, Any]) -> dict[str, float]:
    """구버전 7항목 DB 설정을 새 4항목(3/3/2/2) 기준으로 안전하게 변환한다."""
    if set(raw.keys()) == set(DEFAULT_DELIVERY_MAX.keys()):
        return {k: float(raw[k]) for k in DEFAULT_DELIVERY_MAX}
    return dict(DEFAULT_DELIVERY_MAX)


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS members (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL
            );

            CREATE TABLE IF NOT EXISTS weeks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                week_no INTEGER NOT NULL,
                topic TEXT NOT NULL DEFAULT '',
                questions TEXT NOT NULL DEFAULT '',
                extra_prompt TEXT NOT NULL DEFAULT '',
                delivery_max_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS evaluations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                week_id INTEGER NOT NULL,
                candidate TEXT NOT NULL,
                audio_filename TEXT NOT NULL DEFAULT '',
                transcript TEXT NOT NULL DEFAULT '',
                ai_json TEXT NOT NULL,
                interviewers_json TEXT NOT NULL,
                accuracy_score REAL NOT NULL,
                delivery_ai_score REAL NOT NULL,
                delivery_final_score REAL NOT NULL,
                total_score REAL NOT NULL,
                html_path TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (week_id) REFERENCES weeks(id)
            );

            CREATE TABLE IF NOT EXISTS winners (
                week_id INTEGER PRIMARY KEY,
                week_no INTEGER NOT NULL,
                topic TEXT NOT NULL,
                names_json TEXT NOT NULL,
                total_score REAL NOT NULL,
                accuracy_score REAL NOT NULL,
                delivery_score REAL NOT NULL,
                reason TEXT NOT NULL,
                announced_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (week_id) REFERENCES weeks(id)
            );
            """
        )
        cur = conn.execute("SELECT COUNT(*) AS cnt FROM members")
        if cur.fetchone()["cnt"] == 0:
            for name in DEFAULT_MEMBERS:
                conn.execute("INSERT OR IGNORE INTO members (name) VALUES (?)", (name,))

        cur = conn.execute("SELECT COUNT(*) AS cnt FROM weeks")
        if cur.fetchone()["cnt"] == 0:
            conn.execute(
                """
                INSERT INTO weeks (week_no, topic, questions, extra_prompt, delivery_max_json)
                VALUES (1, '', '', '', ?)
                """,
                (json.dumps(DEFAULT_DELIVERY_MAX, ensure_ascii=False),),
            )


def list_members() -> list[str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT name FROM members ORDER BY id").fetchall()
    return [r["name"] for r in rows]


def add_member(name: str) -> None:
    cleaned = name.strip()
    if not cleaned:
        return
    with get_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO members (name) VALUES (?)", (cleaned,))


def delete_member(name: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM members WHERE name = ?", (name,))


def list_weeks() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM weeks ORDER BY week_no DESC, id DESC").fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["delivery_max"] = _normalize_delivery_max(json.loads(d["delivery_max_json"]))
        result.append(d)
    return result


def create_week(topic: str = "", questions: str = "") -> int:
    with get_conn() as conn:
        row = conn.execute("SELECT COALESCE(MAX(week_no), 0) AS mx FROM weeks").fetchone()
        next_no = int(row["mx"]) + 1
        cur = conn.execute(
            """
            INSERT INTO weeks (week_no, topic, questions, extra_prompt, delivery_max_json)
            VALUES (?, ?, ?, '', ?)
            """,
            (next_no, topic, questions, json.dumps(DEFAULT_DELIVERY_MAX, ensure_ascii=False)),
        )
        return int(cur.lastrowid)


def delete_week(week_id: int) -> bool:
    """주차와 그 주차의 채점 기록·1등 기록을 DB에서 삭제한다. 마지막 남은 주차는 삭제하지 않는다."""
    with get_conn() as conn:
        if conn.execute("SELECT COUNT(*) AS cnt FROM weeks").fetchone()["cnt"] <= 1:
            return False
        conn.execute("DELETE FROM evaluations WHERE week_id = ?", (week_id,))
        conn.execute("DELETE FROM winners WHERE week_id = ?", (week_id,))
        conn.execute("DELETE FROM weeks WHERE id = ?", (week_id,))
    return True


def update_week(
    week_id: int,
    week_no: int,
    topic: str,
    questions: str,
    extra_prompt: str,
    delivery_max: dict[str, float],
) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE weeks
            SET week_no = ?, topic = ?, questions = ?, extra_prompt = ?, delivery_max_json = ?
            WHERE id = ?
            """,
            (
                week_no,
                topic.strip(),
                questions,
                extra_prompt.strip(),
                json.dumps(delivery_max, ensure_ascii=False),
                week_id,
            ),
        )


def save_evaluation(record: dict[str, Any]) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO evaluations (
                week_id, candidate, audio_filename, transcript, ai_json,
                interviewers_json, accuracy_score, delivery_ai_score,
                delivery_final_score, total_score, html_path
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["week_id"],
                record["candidate"],
                record["audio_filename"],
                record["transcript"],
                json.dumps(record["ai_data"], ensure_ascii=False),
                json.dumps(record["interviewers"], ensure_ascii=False),
                record["accuracy_score"],
                record["delivery_ai_score"],
                record["delivery_final_score"],
                record["total_score"],
                record["html_path"],
            ),
        )
        return int(cur.lastrowid)


def set_html_path(eval_id: int, html_path: str) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE evaluations SET html_path = ? WHERE id = ?", (html_path, eval_id))


def list_evaluations_for_week(week_id: int) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT *, datetime(created_at, 'localtime') AS local_created_at FROM evaluations WHERE week_id = ? ORDER BY id DESC",
            (week_id,),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["ai_data"] = json.loads(d["ai_json"])
        d["interviewers"] = json.loads(d["interviewers_json"])
        d["created_at"] = d.pop("local_created_at")  # DB에는 UTC로 저장되므로 PC 시간으로 바꿔 보여준다
        out.append(d)
    return out


def latest_evaluations_by_candidate(week_id: int) -> list[dict[str, Any]]:
    rows = list_evaluations_for_week(week_id)
    seen: set[str] = set()
    latest: list[dict[str, Any]] = []
    for r in rows:
        if r["candidate"] not in seen:
            seen.add(r["candidate"])
            latest.append(r)
    return latest


def save_winner(winner: dict[str, Any]) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO winners (
                week_id, week_no, topic, names_json,
                total_score, accuracy_score, delivery_score, reason
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                winner["week_id"],
                winner["week_no"],
                winner["topic"],
                json.dumps(winner["names"], ensure_ascii=False),
                winner["total_score"],
                winner["accuracy_score"],
                winner["delivery_score"],
                winner["reason"],
            ),
        )


def list_winners() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM winners ORDER BY week_no DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["names"] = json.loads(d["names_json"])
        out.append(d)
    return out
