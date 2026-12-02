"""Local storage: settings/tokens in data/settings.json, posts in data/posts.db."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
MEDIA_DIR = DATA_DIR / "media"
SETTINGS_PATH = DATA_DIR / "settings.json"
DB_PATH = DATA_DIR / "posts.db"

MEDIA_DIR.mkdir(parents=True, exist_ok=True)
_lock = threading.RLock()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- settings

def get_settings() -> dict:
    with _lock:
        if SETTINGS_PATH.exists():
            return json.loads(SETTINGS_PATH.read_text("utf-8"))
        return {}


def section(name: str) -> dict:
    return get_settings().get(name, {})


def update_settings(name: str, **values) -> None:
    """Merge values into a settings section. A value of None removes the key."""
    with _lock:
        settings = get_settings()
        sec = settings.setdefault(name, {})
        for key, value in values.items():
            if value is None:
                sec.pop(key, None)
            else:
                sec[key] = value
        tmp = SETTINGS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(settings, indent=2), "utf-8")
        tmp.replace(SETTINGS_PATH)


def clear_settings(name: str, keep: tuple[str, ...]) -> None:
    """Drop everything in a section except the listed keys (used for disconnect)."""
    with _lock:
        sec = section(name)
        update_settings(name, **{k: None for k in sec if k not in keep})


# ------------------------------------------------------------------- posts

@contextmanager
def _db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with _db() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS posts (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at   TEXT NOT NULL,
                scheduled_at TEXT NOT NULL,
                status       TEXT NOT NULL,          -- queued | publishing | done | partial | failed
                caption      TEXT NOT NULL DEFAULT '',
                title        TEXT NOT NULL DEFAULT '',
                tags         TEXT NOT NULL DEFAULT '',
                privacy      TEXT NOT NULL DEFAULT 'public',
                media_path   TEXT,
                media_name   TEXT,
                media_type   TEXT NOT NULL DEFAULT 'none',  -- image | video | none
                results      TEXT NOT NULL DEFAULT '{}'      -- {platform: {status, detail, error, url}}
            )"""
        )
        # A crash mid-publish leaves posts stuck; requeue them (finished platforms are skipped).
        c.execute("UPDATE posts SET status='queued' WHERE status='publishing'")


def _row(row) -> dict | None:
    if row is None:
        return None
    post = dict(row)
    post["results"] = json.loads(post["results"])
    post["scheduled"] = post["status"] == "queued" and post["scheduled_at"] > now_iso()
    return post


def create_post(platforms: list[str], **fields) -> int:
    results = {p: {"status": "pending"} for p in platforms}
    fields.update(created_at=now_iso(), status="queued", results=json.dumps(results))
    cols = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    with _lock, _db() as c:
        return c.execute(f"INSERT INTO posts ({cols}) VALUES ({marks})", list(fields.values())).lastrowid


def get_post(pid: int) -> dict | None:
    with _db() as c:
        return _row(c.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone())


def list_posts(limit: int = 100) -> list[dict]:
    with _db() as c:
        rows = c.execute("SELECT * FROM posts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [_row(r) for r in rows]


def due_post_ids() -> list[int]:
    with _db() as c:
        rows = c.execute(
            "SELECT id FROM posts WHERE status='queued' AND scheduled_at<=? ORDER BY scheduled_at",
            (now_iso(),),
        ).fetchall()
    return [r["id"] for r in rows]


def claim(pid: int) -> bool:
    """Atomically move a queued post to publishing. False if someone else got it."""
    with _lock, _db() as c:
        return c.execute(
            "UPDATE posts SET status='publishing' WHERE id=? AND status='queued'", (pid,)
        ).rowcount == 1


def set_status(pid: int, status: str) -> None:
    with _lock, _db() as c:
        c.execute("UPDATE posts SET status=? WHERE id=?", (status, pid))


def set_result(pid: int, platform: str, result: dict) -> None:
    with _lock, _db() as c:
        row = c.execute("SELECT results FROM posts WHERE id=?", (pid,)).fetchone()
        if row is None:
            return
        results = json.loads(row["results"])
        results[platform] = result
        c.execute("UPDATE posts SET results=? WHERE id=?", (json.dumps(results), pid))


def requeue(pid: int, publish_now: bool = True) -> None:
    """Queue a post again; platforms that failed go back to pending."""
    with _lock, _db() as c:
        row = c.execute("SELECT results FROM posts WHERE id=?", (pid,)).fetchone()
        if row is None:
            return
        results = {
            p: (r if r.get("status") == "ok" else {"status": "pending"})
            for p, r in json.loads(row["results"]).items()
        }
        sql = "UPDATE posts SET status='queued', results=?"
        args = [json.dumps(results)]
        if publish_now:
            sql += ", scheduled_at=?"
            args.append(now_iso())
        c.execute(sql + " WHERE id=?", (*args, pid))


def delete_post(pid: int) -> None:
    with _lock, _db() as c:
        c.execute("DELETE FROM posts WHERE id=?", (pid,))
