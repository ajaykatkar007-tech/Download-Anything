"""Thread-safe SQLite persistence layer for Download Anything."""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from utils import get_app_data_dir, get_default_download_dir


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


DEFAULT_SETTINGS: dict[str, str] = {
    "save_folder": str(get_default_download_dir()),
    "segments_count": "16",
    "global_speed_limit_kbps": "0",
    "max_parallel_downloads": "3",
    "proxy_url": "",
    "theme": "dark",
    "start_with_windows": "false",
    "auto_categorize": "true",
    "clipboard_monitor": "true",
    "shutdown_on_complete": "false",
    "completion_hook_enabled": "false",
    "completion_hook_cmd": "",
}


class Database:
    """Thread-safe SQLite repository with per-thread connections and WAL journaling."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = db_path or (get_app_data_dir() / "download_anything.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._local = threading.local()
        self._connections: list[sqlite3.Connection] = []
        self._init_schema()

    def _get_conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(
                str(self.db_path),
                timeout=30.0,
                check_same_thread=False,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            self._local.conn = conn
            with self._lock:
                self._connections.append(conn)
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._get_conn()
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS downloads (
                    id TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    save_dir TEXT NOT NULL,
                    final_path TEXT,
                    part_path TEXT,
                    category TEXT NOT NULL DEFAULT 'Others',
                    total_size INTEGER NOT NULL DEFAULT 0,
                    downloaded_bytes INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'queued',
                    error_message TEXT DEFAULT '',
                    accept_ranges INTEGER NOT NULL DEFAULT 0,
                    segments_count INTEGER NOT NULL DEFAULT 8,
                    speed_limit_bps INTEGER NOT NULL DEFAULT 0,
                    headers_json TEXT NOT NULL DEFAULT '{}',
                    cookies_json TEXT NOT NULL DEFAULT '{}',
                    user_agent TEXT DEFAULT '',
                    referer TEXT DEFAULT '',
                    basic_auth_user TEXT DEFAULT '',
                    basic_auth_pass TEXT DEFAULT '',
                    is_media INTEGER NOT NULL DEFAULT 0,
                    media_format_id TEXT DEFAULT '',
                    scheduled_at TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS segments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    download_id TEXT NOT NULL,
                    segment_index INTEGER NOT NULL,
                    start_byte INTEGER NOT NULL,
                    end_byte INTEGER NOT NULL,
                    downloaded_bytes INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    UNIQUE(download_id, segment_index),
                    FOREIGN KEY(download_id) REFERENCES downloads(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            for key, default_val in DEFAULT_SETTINGS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                    (key, default_val),
                )
            # Generate persistent local HTTP bridge auth token on first run
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                ("server_token", secrets.token_urlsafe(32)),
            )
            conn.commit()

    def close(self) -> None:
        with self._lock:
            for conn in self._connections:
                try:
                    conn.close()
                except Exception:
                    pass
            self._connections.clear()

    # ── Settings ─────────────────────────────────────────────────────────────

    def get_setting(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT value FROM settings WHERE key = ?",
                (key,),
            ).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
            conn.commit()

    def get_all_settings(self) -> dict[str, str]:
        with self._lock:
            rows = self._get_conn().execute("SELECT key, value FROM settings").fetchall()
            result = dict(DEFAULT_SETTINGS)
            for row in rows:
                result[row["key"]] = row["value"]
            return result

    def regenerate_server_token(self) -> str:
        token = secrets.token_urlsafe(32)
        self.set_setting("server_token", token)
        return token

    # ── Downloads ────────────────────────────────────────────────────────────

    def create_download(self, record: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        data = {
            "id": record["id"],
            "url": record["url"],
            "filename": record["filename"],
            "save_dir": record["save_dir"],
            "final_path": record.get("final_path") or "",
            "part_path": record.get("part_path") or "",
            "category": record.get("category") or "Others",
            "total_size": int(record.get("total_size", 0)),
            "downloaded_bytes": int(record.get("downloaded_bytes", 0)),
            "status": record.get("status", "queued"),
            "error_message": record.get("error_message", ""),
            "accept_ranges": 1 if record.get("accept_ranges") else 0,
            "segments_count": int(record.get("segments_count", 8)),
            "speed_limit_bps": int(record.get("speed_limit_bps", 0)),
            "headers_json": json.dumps(record.get("headers") or {}),
            "cookies_json": json.dumps(record.get("cookies") or {}),
            "user_agent": record.get("user_agent") or "",
            "referer": record.get("referer") or "",
            "basic_auth_user": record.get("basic_auth_user") or "",
            "basic_auth_pass": record.get("basic_auth_pass") or "",
            "is_media": 1 if record.get("is_media") else 0,
            "media_format_id": record.get("media_format_id") or "",
            "scheduled_at": record.get("scheduled_at") or "",
            "created_at": now,
            "updated_at": now,
            "completed_at": "",
        }
        cols = ", ".join(data.keys())
        placeholders = ", ".join("?" for _ in data)
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                f"INSERT INTO downloads ({cols}) VALUES ({placeholders})",
                list(data.values()),
            )
            conn.commit()
        return self.get_download(data["id"]) or data

    def update_download(self, download_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = utc_now_iso()
        if "headers" in fields:
            fields["headers_json"] = json.dumps(fields.pop("headers") or {})
        if "cookies" in fields:
            fields["cookies_json"] = json.dumps(fields.pop("cookies") or {})
        if "accept_ranges" in fields:
            fields["accept_ranges"] = 1 if fields["accept_ranges"] else 0
        if "is_media" in fields:
            fields["is_media"] = 1 if fields["is_media"] else 0

        assignments = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [download_id]
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                f"UPDATE downloads SET {assignments} WHERE id = ?",
                values,
            )
            conn.commit()

    def get_download(self, download_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._get_conn().execute(
                "SELECT * FROM downloads WHERE id = ?",
                (download_id,),
            ).fetchone()
            return self._row_to_download(row) if row else None

    def list_downloads(self, status_filter: Optional[str] = None) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            if status_filter and status_filter.lower() != "all":
                rows = conn.execute(
                    "SELECT * FROM downloads WHERE status = ? ORDER BY created_at DESC",
                    (status_filter.lower(),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM downloads ORDER BY created_at DESC"
                ).fetchall()
            return [self._row_to_download(r) for r in rows]

    def delete_download(self, download_id: str) -> None:
        with self._lock:
            conn = self._get_conn()
            conn.execute("DELETE FROM downloads WHERE id = ?", (download_id,))
            conn.commit()

    def reset_interrupted_downloads(self) -> int:
        """Convert any stale 'downloading' rows from a previous crash into 'paused'."""
        with self._lock:
            conn = self._get_conn()
            cur = conn.execute(
                "UPDATE downloads SET status = 'paused', updated_at = ? "
                "WHERE status = 'downloading'",
                (utc_now_iso(),),
            )
            conn.execute(
                "UPDATE segments SET status = 'pending' WHERE status = 'downloading'"
            )
            conn.commit()
            return cur.rowcount

    # ── Segments ─────────────────────────────────────────────────────────────

    def replace_segments(
        self,
        download_id: str,
        segments: list[tuple[int, int, int]],
    ) -> None:
        """Store initial (segment_index, start_byte, end_byte) tuples."""
        with self._lock:
            conn = self._get_conn()
            conn.execute("DELETE FROM segments WHERE download_id = ?", (download_id,))
            conn.executemany(
                """
                INSERT INTO segments (
                    download_id, segment_index, start_byte, end_byte, downloaded_bytes, status
                ) VALUES (?, ?, ?, ?, 0, 'pending')
                """,
                [(download_id, idx, start, end) for idx, start, end in segments],
            )
            conn.commit()

    def get_segments(self, download_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._get_conn().execute(
                "SELECT * FROM segments WHERE download_id = ? ORDER BY segment_index ASC",
                (download_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_segment_progress(
        self,
        download_id: str,
        segment_index: int,
        downloaded_bytes: int,
        status: Optional[str] = None,
    ) -> None:
        with self._lock:
            conn = self._get_conn()
            if status is not None:
                conn.execute(
                    """
                    UPDATE segments
                    SET downloaded_bytes = ?, status = ?
                    WHERE download_id = ? AND segment_index = ?
                    """,
                    (int(downloaded_bytes), status, download_id, segment_index),
                )
            else:
                conn.execute(
                    """
                    UPDATE segments
                    SET downloaded_bytes = ?
                    WHERE download_id = ? AND segment_index = ?
                    """,
                    (int(downloaded_bytes), download_id, segment_index),
                )
            conn.commit()

    def update_segments_batch(
        self,
        download_id: str,
        segments_progress: list[tuple[int, int, Optional[str]]],
        total_downloaded_bytes: int,
    ) -> None:
        """Persist all segments' progress and downloaded_bytes in one transaction."""
        now = utc_now_iso()
        with self._lock:
            conn = self._get_conn()
            for seg_idx, downloaded_bytes, status in segments_progress:
                if status is not None:
                    conn.execute(
                        """
                        UPDATE segments
                        SET downloaded_bytes = ?, status = ?
                        WHERE download_id = ? AND segment_index = ?
                        """,
                        (int(downloaded_bytes), status, download_id, int(seg_idx)),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE segments
                        SET downloaded_bytes = ?
                        WHERE download_id = ? AND segment_index = ?
                        """,
                        (int(downloaded_bytes), download_id, int(seg_idx)),
                    )
            conn.execute(
                "UPDATE downloads SET downloaded_bytes = ?, updated_at = ? WHERE id = ?",
                (int(total_downloaded_bytes), now, download_id),
            )
            conn.commit()

    def sync_segments_snapshot(
        self,
        download_id: str,
        segments_snapshot: list[tuple[int, int, int, int, str]],
        total_downloaded_bytes: int,
    ) -> None:
        """Upsert full segment ranges/progress (supports dynamic splits) in one transaction."""
        now = utc_now_iso()
        with self._lock:
            conn = self._get_conn()
            conn.executemany(
                """
                INSERT INTO segments (
                    download_id, segment_index, start_byte, end_byte, downloaded_bytes, status
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(download_id, segment_index) DO UPDATE SET
                    start_byte = excluded.start_byte,
                    end_byte = excluded.end_byte,
                    downloaded_bytes = excluded.downloaded_bytes,
                    status = excluded.status
                """,
                [
                    (download_id, int(idx), int(start), int(end), int(done), str(status))
                    for idx, start, end, done, status in segments_snapshot
                ],
            )
            conn.execute(
                "UPDATE downloads SET downloaded_bytes = ?, updated_at = ? WHERE id = ?",
                (int(total_downloaded_bytes), now, download_id),
            )
            conn.commit()

    @staticmethod
    def _row_to_download(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["headers"] = json.loads(d.get("headers_json") or "{}")
        except Exception:
            d["headers"] = {}
        try:
            d["cookies"] = json.loads(d.get("cookies_json") or "{}")
        except Exception:
            d["cookies"] = {}
        d["accept_ranges"] = bool(d.get("accept_ranges"))
        d["is_media"] = bool(d.get("is_media"))
        return d
