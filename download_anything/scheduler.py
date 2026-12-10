"""Background scheduler for timed downloads and post-queue OS shutdown."""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Callable, Optional

from db import Database
from engine import DownloadEngine
from utils import trigger_windows_shutdown


class DownloadScheduler:
    """Polls scheduled download timestamps and manages optional shutdown-on-complete."""

    def __init__(
        self,
        db: Database,
        engine: DownloadEngine,
        on_shutdown_pending: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.db = db
        self.engine = engine
        self.on_shutdown_pending = on_shutdown_pending
        self._stop_event = threading.Event()
        self._shutdown_triggered = False
        self._lock = threading.Lock()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="da-scheduler",
            daemon=True,
        )

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def reset_shutdown_arm(self) -> None:
        with self._lock:
            self._shutdown_triggered = False

    def handle_queue_idle(self) -> None:
        """Called by DownloadEngine when active & queued downloads hit zero."""
        enabled = self.db.get_setting("shutdown_on_complete", "false").lower() == "true"
        if not enabled:
            return
        scheduled = self.db.list_downloads("scheduled")
        if scheduled:
            return
        with self._lock:
            if self._shutdown_triggered:
                return
            self._shutdown_triggered = True
        ok, msg = trigger_windows_shutdown(delay_seconds=30)
        if self.on_shutdown_pending:
            self.on_shutdown_pending(msg if ok else f"Auto-shutdown skipped: {msg}")

    def _run_loop(self) -> None:
        while not self._stop_event.wait(1.0):
            try:
                now = datetime.now()
                scheduled_items = self.db.list_downloads("scheduled")
                for item in scheduled_items:
                    raw_ts = (item.get("scheduled_at") or "").strip()
                    if not raw_ts:
                        continue
                    try:
                        target_dt = datetime.fromisoformat(raw_ts)
                        # Compare naive local if target is naive, or aware if aware
                        now_cmp = datetime.now(target_dt.tzinfo) if target_dt.tzinfo else now
                        if now_cmp >= target_dt:
                            self.reset_shutdown_arm()
                            self.engine.start_or_resume(item["id"])
                    except ValueError:
                        continue
            except Exception:
                continue
