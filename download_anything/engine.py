"""Multi-segment HTTP/HTTPS download engine with pause/resume, backoff, and rate limiting."""

from __future__ import annotations

import os
import random
import re
import shutil
import socket
import sys
import threading
import time
import uuid
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FuturesTimeoutError, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import requests
from requests.adapters import HTTPAdapter
from requests.auth import HTTPBasicAuth
from urllib3.connection import HTTPConnection

from db import Database, utc_now_iso
from media import MediaCancelledOrPaused, download_media
from utils import (
    TokenBucketRateLimiter,
    categorize_filename,
    dlog,
    extract_filename_from_cd,
    extract_filename_from_url,
    resolve_unique_path,
    run_completion_hook,
    sanitize_filename,
)

CHUNK_SIZE = 524288  # 512 KB network read buffer
WRITE_BUFFER_SIZE = 2 * 1024 * 1024  # 2 MB buffered disk writer per worker
MIN_SEGMENT_BYTES = 512 * 1024  # smallest initial segment, so big files get all workers
MIN_STEAL_BYTES = 2 * 1024 * 1024  # split only when the largest segment has >= 4 MB left
MAX_SEGMENTS = 32
DEFAULT_SEGMENTS = 16
SPEED_WINDOW_SECONDS = 3.0  # rolling average window for the displayed rate
SOCKET_RCVBUF_BYTES = 1024 * 1024  # 1 MB TCP receive buffer per socket
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36 DownloadAnything/1.0"
)
MAX_RETRIES = 3


class DownloadError(Exception):
    """Domain error with user-facing diagnostic message."""


@dataclass
class ProbeResult:
    url: str
    final_url: str
    filename: str
    total_size: int
    accept_ranges: bool
    content_type: str = ""


@dataclass
class RuntimeTransferState:
    download_id: str
    pause_event: threading.Event = field(default_factory=threading.Event)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    speed_limiter: TokenBucketRateLimiter = field(default_factory=lambda: TokenBucketRateLimiter(0))
    lock: threading.Lock = field(default_factory=threading.Lock)
    downloaded_bytes: int = 0
    total_size: int = 0
    speed_bps: float = 0.0
    eta_seconds: Optional[float] = None
    stage: str = ""
    started_at: float = field(default_factory=time.monotonic)
    segment_timings: dict[int, tuple[float, float, int]] = field(default_factory=dict)
    _speed_samples: deque[tuple[float, int]] = field(default_factory=deque)

    def add_bytes(self, delta: int) -> None:
        """Track progress and keep a rolling-average speed.

        A 3-second sliding window keeps the displayed rate steady, the way IDM's
        does. The previous 0.45s EWMA reacted to every stall and segment re-split,
        so the number jumped between 3 and 6 MB/s on a link that was actually flat.
        """
        with self.lock:
            self.downloaded_bytes += delta
            now = time.monotonic()
            self._speed_samples.append((now, delta))
            cutoff = now - SPEED_WINDOW_SECONDS
            while self._speed_samples and self._speed_samples[0][0] < cutoff:
                self._speed_samples.popleft()
            span = now - self._speed_samples[0][0]
            if span >= 0.25:
                window_bytes = sum(b for _t, b in self._speed_samples)
                self.speed_bps = window_bytes / span
                if self.total_size > 0 and self.speed_bps > 1:
                    remaining = max(0, self.total_size - self.downloaded_bytes)
                    self.eta_seconds = remaining / self.speed_bps
                else:
                    self.eta_seconds = None

    def snapshot_metrics(self) -> tuple[float, Optional[float], int]:
        """Speed, ETA and byte count for the UI, with a stalled transfer shown as 0 B/s."""
        with self.lock:
            if self._speed_samples and (time.monotonic() - self._speed_samples[-1][0]) > 1.0:
                # Stalled: no bytes are arriving, so the previous rate and the ETA derived
                # from it are both meaningless. Report them as unknown ("--" in the UI)
                # instead of leaving a frozen estimate next to a zero speed.
                return 0.0, None, self.downloaded_bytes
            return self.speed_bps, self.eta_seconds, self.downloaded_bytes


class _TunedHTTPAdapter(HTTPAdapter):
    """HTTPAdapter configured with larger connection pools, TCP_NODELAY, and 1 MB SO_RCVBUF."""

    def init_poolmanager(self, connections: int, maxsize: int, block: bool = False, **pool_kwargs: Any) -> Any:
        socket_opts = list(HTTPConnection.default_socket_options)
        socket_opts.append((socket.SOL_SOCKET, socket.SO_RCVBUF, SOCKET_RCVBUF_BYTES))
        pool_kwargs["socket_options"] = socket_opts
        try:
            return super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)
        except TypeError:
            pool_kwargs.pop("socket_options", None)
            return super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)


def _iter_fast_chunks(resp: requests.Response, chunk_size: int = CHUNK_SIZE):
    """Read directly from urllib3 raw stream for identity-encoded bodies to avoid iter_content overhead."""
    enc = (resp.headers.get("Content-Encoding") or "").strip().lower()
    if enc in {"", "identity"} and getattr(resp, "raw", None) is not None:
        raw = resp.raw
        while True:
            chunk = raw.read(chunk_size, decode_content=False)
            if not chunk:
                break
            yield chunk
    else:
        for chunk in resp.iter_content(chunk_size=chunk_size):
            if chunk:
                yield chunk


def _build_session(
    headers: Optional[dict[str, str]] = None,
    cookies: Optional[dict[str, str]] = None,
    user_agent: str = "",
    referer: str = "",
    basic_auth_user: str = "",
    basic_auth_pass: str = "",
    proxy_url: str = "",
    pool_size: int = 8,
) -> requests.Session:
    session = requests.Session()
    session.max_redirects = 10

    adapter = _TunedHTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
    session.mount("http://", adapter)
    session.mount("https://", adapter)

    merged_headers: dict[str, str] = {
        "User-Agent": user_agent.strip() or DEFAULT_USER_AGENT,
        "Accept": "*/*",
        "Accept-Encoding": "identity",
        "Connection": "keep-alive",
    }
    if referer.strip():
        merged_headers["Referer"] = referer.strip()
    if headers:
        for k, v in headers.items():
            if k and v is not None:
                merged_headers[str(k)] = str(v)
    session.headers.update(merged_headers)

    if cookies:
        for k, v in cookies.items():
            if k and v is not None:
                session.cookies.set(str(k), str(v))

    if basic_auth_user:
        session.auth = HTTPBasicAuth(basic_auth_user, basic_auth_pass or "")

    if proxy_url.strip():
        p = proxy_url.strip()
        session.proxies = {"http": p, "https": p}
    return session


def _classify_http_error(status_code: int) -> str:
    if status_code == 401:
        return "Authentication required (HTTP 401). Add Basic Auth or cookies."
    if status_code == 403:
        return "Access forbidden (HTTP 403). Check cookies, referer, or User-Agent."
    if status_code == 404:
        return "File not found on server (HTTP 404)."
    if status_code == 416:
        return "Server rejected byte-range request (HTTP 416)."
    if status_code == 429:
        return "Rate-limited by server (HTTP 429)."
    if 500 <= status_code < 600:
        return f"Remote server error (HTTP {status_code})."
    return f"HTTP request failed with status {status_code}."


def _classify_exception(exc: Exception) -> str:
    if isinstance(exc, DownloadError):
        return str(exc)
    if isinstance(exc, requests.exceptions.TooManyRedirects):
        return "Redirect loop detected while resolving URL."
    if isinstance(exc, requests.exceptions.Timeout):
        return "Connection timed out while contacting the server."
    if isinstance(exc, requests.exceptions.ProxyError):
        return f"Proxy connection failed: {exc}"
    if isinstance(exc, requests.exceptions.SSLError):
        return f"TLS/SSL verification failed: {exc}"
    if isinstance(exc, requests.exceptions.ConnectionError):
        return f"Network connection error: {exc}"
    if isinstance(exc, OSError):
        if getattr(exc, "errno", None) == 28 or "No space left" in str(exc):
            return "Disk is full. Free up storage space and resume."
        return f"File system error: {exc}"
    return str(exc)


def probe_url(
    url: str,
    headers: Optional[dict[str, str]] = None,
    cookies: Optional[dict[str, str]] = None,
    user_agent: str = "",
    referer: str = "",
    basic_auth_user: str = "",
    basic_auth_pass: str = "",
    proxy_url: str = "",
) -> ProbeResult:
    """Inspect remote resource via HEAD, falling back to GET Range: bytes=0-0."""
    session = _build_session(
        headers=headers,
        cookies=cookies,
        user_agent=user_agent,
        referer=referer,
        basic_auth_user=basic_auth_user,
        basic_auth_pass=basic_auth_pass,
        proxy_url=proxy_url,
    )
    try:
        resp = None
        use_range_get = False
        head_session = _build_session(
            headers=headers,
            cookies=cookies,
            user_agent=user_agent,
            referer=referer,
            basic_auth_user=basic_auth_user,
            basic_auth_pass=basic_auth_pass,
            proxy_url=proxy_url,
        )
        head_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="da-head")
        try:
            head_fut = head_pool.submit(
                head_session.head,
                url,
                allow_redirects=True,
                timeout=(5, 8),
            )
            try:
                resp = head_fut.result(timeout=5.0)
                if resp.status_code in {403, 405, 501} or (
                    resp.ok and "content-length" not in {k.lower() for k in resp.headers}
                ):
                    use_range_get = True
                    resp.close()
                    resp = None
            except (FuturesTimeoutError, requests.RequestException):
                use_range_get = True
        finally:
            head_pool.shutdown(wait=False)
            if use_range_get:
                threading.Thread(target=head_session.close, daemon=True).start()
            elif resp is not None:
                # Close head_session after reading headers below
                pass

        if use_range_get:
            resp = session.get(
                url,
                headers={"Range": "bytes=0-0"},
                stream=True,
                allow_redirects=True,
                timeout=(5, 8),
            )

        assert resp is not None
        try:
            if resp.status_code >= 400:
                raise DownloadError(_classify_http_error(resp.status_code))

            final_url = resp.url or url
            cd = resp.headers.get("Content-Disposition")
            filename = extract_filename_from_cd(cd) or extract_filename_from_url(final_url)

            total_size = 0
            accept_ranges = False

            content_range = resp.headers.get("Content-Range", "")
            # e.g. "bytes 0-0/1048576"
            cr_match = re.search(r"bytes\s+\d+-\d+/(\d+|\*)", content_range, re.IGNORECASE)
            if cr_match and cr_match.group(1) != "*":
                total_size = int(cr_match.group(1))
                accept_ranges = True
            elif resp.status_code == 206:
                accept_ranges = True
                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit():
                    total_size = int(cl)
            else:
                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit():
                    total_size = int(cl)
                ar = resp.headers.get("Accept-Ranges", "").lower()
                if "bytes" in ar:
                    accept_ranges = True

            return ProbeResult(
                url=url,
                final_url=final_url,
                filename=sanitize_filename(filename),
                total_size=total_size,
                accept_ranges=accept_ranges,
                content_type=resp.headers.get("Content-Type", ""),
            )
        finally:
            resp.close()
            if not use_range_get:
                head_session.close()
    except Exception as exc:
        raise DownloadError(_classify_exception(exc)) from exc
    finally:
        session.close()


class DownloadEngine:
    """Coordinates queued, multi-segmented HTTP and yt-dlp media downloads."""

    def __init__(
        self,
        db: Database,
        on_update: Optional[Callable[[str], None]] = None,
        on_complete: Optional[Callable[[dict[str, Any]], None]] = None,
        on_queue_idle: Optional[Callable[[], None]] = None,
    ) -> None:
        self.db = db
        self.on_update = on_update
        self.on_complete = on_complete
        self.on_queue_idle = on_queue_idle

        self._lock = threading.RLock()
        self._active_futures: dict[str, Future[Any]] = {}
        self._states: dict[str, RuntimeTransferState] = {}
        self._stop_all = threading.Event()

        global_kbps = int(self.db.get_setting("global_speed_limit_kbps", "0") or 0)
        self.global_limiter = TokenBucketRateLimiter(global_kbps * 1024 if global_kbps > 0 else 0)

        max_workers = max(1, min(16, int(self.db.get_setting("max_parallel_downloads", "3") or 3)))
        self._executor = ThreadPoolExecutor(max_workers=max(16, max_workers + 4), thread_name_prefix="da-job")

        # Ensure interrupted transfers from prior runs are cleanly paused
        self.db.reset_interrupted_downloads()

    def set_global_speed_limit_kbps(self, kbps: int) -> None:
        self.db.set_setting("global_speed_limit_kbps", str(max(0, kbps)))
        self.global_limiter.set_rate(kbps * 1024 if kbps > 0 else 0)

    def set_per_download_speed_limit_kbps(self, download_id: str, kbps: int) -> None:
        bps = max(0, int(kbps)) * 1024
        self.db.update_download(download_id, speed_limit_bps=bps)
        with self._lock:
            state = self._states.get(download_id)
            if state:
                state.speed_limiter.set_rate(bps)

    def get_runtime_metrics(self, download_id: str) -> tuple[float, Optional[float], int]:
        """Return (speed_bps, eta_seconds, live_downloaded_bytes)."""
        with self._lock:
            state = self._states.get(download_id)
        if not state:
            return 0.0, None, 0
        return state.snapshot_metrics()

    def get_stage(self, download_id: str) -> str:
        """Return current in-memory connection/retry stage text for a download."""
        with self._lock:
            state = self._states.get(download_id)
            if not state:
                return ""
            with state.lock:
                return state.stage

    def _set_stage(self, state: RuntimeTransferState, text: str) -> None:
        with state.lock:
            changed = state.stage != text
            state.stage = text
        if changed:
            self._notify_update(state.download_id)

    def add_download(
        self,
        url: str,
        filename: Optional[str] = None,
        save_dir: Optional[str] = None,
        segments_count: Optional[int] = None,
        speed_limit_kbps: int = 0,
        headers: Optional[dict[str, str]] = None,
        cookies: Optional[dict[str, str]] = None,
        user_agent: str = "",
        referer: str = "",
        basic_auth_user: str = "",
        basic_auth_pass: str = "",
        is_media: bool = False,
        media_format_id: str = "",
        scheduled_at: str = "",
        start_immediately: bool = True,
    ) -> dict[str, Any]:
        """Create a download record and optionally start it immediately."""
        dlog(f"add_download url={url}")
        settings = self.db.get_all_settings()
        target_dir = Path(save_dir or settings["save_folder"])
        target_dir.mkdir(parents=True, exist_ok=True)

        seg_count = segments_count if segments_count is not None else int(settings.get("segments_count", DEFAULT_SEGMENTS))
        seg_count = max(1, min(MAX_SEGMENTS, int(seg_count)))

        resolved_name = sanitize_filename(filename or extract_filename_from_url(url))
        category = categorize_filename(resolved_name)
        if is_media and category == "Others":
            category = "Video"

        status = "scheduled" if scheduled_at else ("queued" if start_immediately else "paused")
        download_id = str(uuid.uuid4())
        part_path = str(target_dir / f".{download_id}.part")

        record = self.db.create_download(
            {
                "id": download_id,
                "url": url.strip(),
                "filename": resolved_name,
                "save_dir": str(target_dir),
                "part_path": part_path,
                "category": category,
                "total_size": 0,
                "downloaded_bytes": 0,
                "status": status,
                "segments_count": seg_count,
                "speed_limit_bps": max(0, int(speed_limit_kbps)) * 1024,
                "headers": headers or {},
                "cookies": cookies or {},
                "user_agent": user_agent,
                "referer": referer,
                "basic_auth_user": basic_auth_user,
                "basic_auth_pass": basic_auth_pass,
                "is_media": is_media,
                "media_format_id": media_format_id,
                "scheduled_at": scheduled_at,
            }
        )
        self._notify_update(download_id)
        if start_immediately and not scheduled_at:
            with self._lock:
                if not self._stop_all.is_set():
                    self._launch_download(download_id)
        return record

    def process_queue(self) -> None:
        """Start queued downloads up to `max_parallel_downloads`."""
        with self._lock:
            if self._stop_all.is_set():
                return
            max_parallel = max(
                1,
                min(10, int(self.db.get_setting("max_parallel_downloads", "3") or 3)),
            )
            running_count = len(self._active_futures)
            queued = [
                d for d in self.db.list_downloads("queued")
                if d["id"] not in self._active_futures
            ]
            dlog(f"process_queue running={running_count} queued={len(queued)} max_parallel={max_parallel}")
            if running_count >= max_parallel:
                return

            # Oldest queued first
            queued.sort(key=lambda item: item["created_at"])

            for item in queued[: max_parallel - running_count]:
                self._launch_download(item["id"])

    def start_or_resume(self, download_id: str) -> None:
        """Queue or resume a paused/failed/scheduled download."""
        row = self.db.get_download(download_id)
        if not row or row["status"] == "completed":
            return
        with self._lock:
            if download_id in self._active_futures:
                return
            self.db.update_download(
                download_id,
                status="queued",
                error_message="",
                scheduled_at="",
            )
        self._notify_update(download_id)
        self.process_queue()

    def pause(self, download_id: str) -> None:
        with self._lock:
            state = self._states.get(download_id)
            if state:
                state.pause_event.set()
            else:
                row = self.db.get_download(download_id)
                if row and row["status"] in {"queued", "scheduled"}:
                    self.db.update_download(download_id, status="paused")
        self._notify_update(download_id)

    def cancel(self, download_id: str, delete_files: bool = False) -> None:
        with self._lock:
            state = self._states.get(download_id)
            if state:
                state.cancel_event.set()
        row = self.db.get_download(download_id)
        if not row:
            return
        if delete_files:
            for key in ("part_path", "final_path"):
                p = row.get(key)
                if p and Path(p).exists():
                    try:
                        Path(p).unlink()
                    except OSError:
                        pass
            self.db.delete_download(download_id)
        else:
            if not state:
                self.db.update_download(download_id, status="cancelled")
        self._notify_update(download_id)

    def pause_all(self) -> None:
        for d in self.db.list_downloads():
            if d["status"] in {"downloading", "queued"}:
                self.pause(d["id"])

    def resume_all(self) -> None:
        for d in self.db.list_downloads():
            if d["status"] in {"paused", "failed"}:
                self.start_or_resume(d["id"])

    def _launch_download(self, download_id: str) -> None:
        row = self.db.get_download(download_id)
        if not row:
            return
        state = RuntimeTransferState(
            download_id=download_id,
            downloaded_bytes=int(row.get("downloaded_bytes") or 0),
            total_size=int(row.get("total_size") or 0),
            speed_limiter=TokenBucketRateLimiter(int(row.get("speed_limit_bps") or 0)),
        )
        self._states[download_id] = state
        self.db.update_download(download_id, status="downloading", error_message="")
        self._notify_update(download_id)

        future = self._executor.submit(self._run_download_job, download_id, state)
        self._active_futures[download_id] = future
        dlog(f"_launch_download submitted id={download_id}")
        future.add_done_callback(lambda _f, did=download_id: self._on_job_finished(did))

    def _on_job_finished(self, download_id: str) -> None:
        with self._lock:
            self._active_futures.pop(download_id, None)
            self._states.pop(download_id, None)
        self._notify_update(download_id)
        self.process_queue()

        # Check if nothing is actively downloading or queued anymore
        with self._lock:
            active_or_queued = (
                len(self._active_futures) > 0
                or len(self.db.list_downloads("queued")) > 0
            )
        if not active_or_queued and self.on_queue_idle:
            self.on_queue_idle()

    def _run_download_job(self, download_id: str, state: RuntimeTransferState) -> None:
        row = self.db.get_download(download_id)
        if not row:
            return

        proxy_url = self.db.get_setting("proxy_url", "")
        try:
            if row["is_media"]:
                self._execute_media_download(row, state, proxy_url)
            else:
                self._execute_http_download(row, state, proxy_url)
        except Exception as exc:
            if state.cancel_event.is_set() or self._stop_all.is_set():
                self.db.update_download(download_id, status="cancelled")
                return
            if state.pause_event.is_set():
                self.db.update_download(
                    download_id,
                    status="paused",
                    downloaded_bytes=state.downloaded_bytes,
                )
                return
            msg = _classify_exception(exc)
            self.db.update_download(
                download_id,
                status="failed",
                downloaded_bytes=state.downloaded_bytes,
                error_message=msg,
            )

    # ── Media (yt-dlp) Execution ─────────────────────────────────────────────

    def _execute_media_download(
        self,
        row: dict[str, Any],
        state: RuntimeTransferState,
        proxy_url: str,
    ) -> None:
        download_id = row["id"]
        save_dir = Path(row["save_dir"])
        auto_cat = self.db.get_setting("auto_categorize", "true").lower() == "true"
        dest_dir = save_dir / "Video" if auto_cat else save_dir
        dest_dir.mkdir(parents=True, exist_ok=True)

        last_db_flush = [time.monotonic()]

        def _progress(info: dict[str, Any]) -> None:
            downloaded = int(info.get("downloaded_bytes") or 0)
            total = int(info.get("total_bytes") or 0)
            speed = float(info.get("speed") or 0.0)
            eta = info.get("eta")
            with state.lock:
                state.downloaded_bytes = downloaded
                if total > 0:
                    state.total_size = total
                state.speed_bps = speed
                state.eta_seconds = float(eta) if eta is not None else None
            now = time.monotonic()
            if now - last_db_flush[0] >= 0.5:
                last_db_flush[0] = now
                self.db.update_download(
                    download_id,
                    downloaded_bytes=downloaded,
                    total_size=total if total > 0 else row["total_size"],
                )
                self._notify_update(download_id)

        t_media = time.monotonic()
        dlog(f"media extract_info start id={download_id}")
        self._set_stage(state, "Connecting...")
        try:
            final_file = download_media(
                url=row["url"],
                format_id=row.get("media_format_id") or "bestvideo+bestaudio/best",
                output_dir=dest_dir,
                progress_callback=_progress,
                pause_event=state.pause_event,
                cancel_event=state.cancel_event,
                headers=row.get("headers"),
                cookies=row.get("cookies"),
                user_agent=row.get("user_agent") or DEFAULT_USER_AGENT,
                referer=row.get("referer") or "",
                proxy_url=proxy_url,
            )
            dlog(f"media extract_info end id={download_id} elapsed={time.monotonic() - t_media:.3f}s")
        except MediaCancelledOrPaused:
            if state.cancel_event.is_set():
                self.db.update_download(download_id, status="cancelled")
            else:
                self.db.update_download(
                    download_id,
                    status="paused",
                    downloaded_bytes=state.downloaded_bytes,
                )
            return
        except Exception as exc:
            raise DownloadError(str(exc)) from exc

        actual_size = final_file.stat().st_size if final_file.exists() else state.downloaded_bytes
        category = categorize_filename(final_file.name)
        self._finalize_completed(download_id, final_file, actual_size, category)

    # ── Segmented HTTP Execution ─────────────────────────────────────────────

    def _execute_http_download(
        self,
        row: dict[str, Any],
        state: RuntimeTransferState,
        proxy_url: str,
    ) -> None:
        download_id = row["id"]
        segments = self.db.get_segments(download_id)

        if not segments or row["total_size"] <= 0:
            self._set_stage(state, "Connecting...")
            t_probe = time.monotonic()
            dlog(f"probe_url start id={download_id}")
            probe = probe_url(
                url=row["url"],
                headers=row.get("headers"),
                cookies=row.get("cookies"),
                user_agent=row.get("user_agent") or "",
                referer=row.get("referer") or "",
                basic_auth_user=row.get("basic_auth_user") or "",
                basic_auth_pass=row.get("basic_auth_pass") or "",
                proxy_url=proxy_url,
            )
            dlog(
                f"probe_url end id={download_id} elapsed={time.monotonic() - t_probe:.3f}s "
                f"size={probe.total_size} ranges={probe.accept_ranges}"
            )
            target_name = row["filename"]
            if target_name in {"download.bin", ""} and probe.filename:
                target_name = probe.filename

            category = categorize_filename(target_name)
            state.total_size = probe.total_size

            self.db.update_download(
                download_id,
                url=probe.final_url,
                filename=target_name,
                category=category,
                total_size=probe.total_size,
                accept_ranges=probe.accept_ranges,
            )
            row = self.db.get_download(download_id) or row
            use_url = probe.final_url
            total_size = probe.total_size
            accept_ranges = probe.accept_ranges
        else:
            self._set_stage(state, "Connecting...")
            use_url = row["url"]
            total_size = int(row["total_size"])
            accept_ranges = bool(row["accept_ranges"])
            state.total_size = total_size

        save_dir = Path(row["save_dir"])
        save_dir.mkdir(parents=True, exist_ok=True)
        part_path = Path(row["part_path"] or (save_dir / f".{download_id}.part"))

        # Verify free disk space before allocating
        if total_size > 0:
            free_bytes = shutil.disk_usage(save_dir).free
            already_allocated = part_path.stat().st_size if part_path.exists() else 0
            needed = max(0, total_size - already_allocated)
            if free_bytes < needed + (1024 * 1024):
                raise DownloadError("Disk is full. Not enough free space for this file.")

        # Some CDNs omit Accept-Ranges on a HEAD response but honour range GETs. Confirm
        # before falling back to a single connection, which is a large throughput loss.
        if not accept_ranges and total_size > 0:
            self._set_stage(state, "Checking range support...")
            if self._probe_range_support(row, use_url, proxy_url):
                accept_ranges = True
                self.db.update_download(download_id, accept_ranges=True)

        if accept_ranges and total_size > 0:
            self._run_segmented_transfer(row, state, use_url, total_size, part_path, proxy_url)
        else:
            self._run_single_transfer(row, state, use_url, total_size, part_path, proxy_url)

        if state.cancel_event.is_set() or self._stop_all.is_set():
            self.db.update_download(download_id, status="cancelled")
            return
        if state.pause_event.is_set():
            self.db.update_download(
                download_id,
                status="paused",
                downloaded_bytes=state.downloaded_bytes,
            )
            return

        # Move completed .part file into final destination (with auto-categorization)
        auto_cat = self.db.get_setting("auto_categorize", "true").lower() == "true"
        category = categorize_filename(row["filename"])
        dest_dir = (save_dir / category) if auto_cat else save_dir
        final_path = resolve_unique_path(dest_dir, row["filename"])
        os.replace(part_path, final_path)
        actual_size = final_path.stat().st_size if final_path.exists() else state.downloaded_bytes
        self._finalize_completed(download_id, final_path, actual_size, category)

    def _probe_range_support(
        self,
        row: dict[str, Any],
        url: str,
        proxy_url: str,
    ) -> bool:
        """Return True when the server honours byte ranges, even if it never advertised them.

        Many CDNs answer a range GET with 206 + Content-Range while omitting
        Accept-Ranges from the HEAD response. Committing to a single connection in
        that case costs most of the available throughput.
        """
        session = _build_session(
            headers=row.get("headers"),
            cookies=row.get("cookies"),
            user_agent=row.get("user_agent") or "",
            referer=row.get("referer") or "",
            basic_auth_user=row.get("basic_auth_user") or "",
            basic_auth_pass=row.get("basic_auth_pass") or "",
            proxy_url=proxy_url,
            pool_size=1,
        )
        resp = None
        try:
            resp = session.get(
                url,
                headers={"Range": "bytes=0-0"},
                stream=True,
                allow_redirects=True,
                timeout=(8, 15),
            )
            if resp.status_code != 206:
                return False
            return bool(resp.headers.get("Content-Range"))
        except Exception:
            return False
        finally:
            if resp is not None:
                try:
                    resp.close()
                except Exception:
                    pass
            session.close()

    def _run_segmented_transfer(
        self,
        row: dict[str, Any],
        state: RuntimeTransferState,
        url: str,
        total_size: int,
        part_path: Path,
        proxy_url: str,
    ) -> None:
        download_id = row["id"]
        segments = self.db.get_segments(download_id)
        desired_n = max(1, min(MAX_SEGMENTS, int(row.get("segments_count") or DEFAULT_SEGMENTS)))

        if not segments:
            # Ensure each initial segment gets at least MIN_SEGMENT_BYTES
            n = max(1, min(desired_n, total_size // MIN_SEGMENT_BYTES or 1))
            chunk_len = total_size // n
            built: list[tuple[int, int, int]] = []
            for idx in range(n):
                start = idx * chunk_len
                end = (total_size - 1) if idx == n - 1 else ((idx + 1) * chunk_len - 1)
                built.append((idx, start, end))
            self.db.replace_segments(download_id, built)
            segments = self.db.get_segments(download_id)

        # Pre-allocate file size
        t_pre = time.monotonic()
        if not part_path.exists() or part_path.stat().st_size != total_size:
            with open(part_path, "wb") as f:
                if sys.platform == "win32":
                    try:
                        import ctypes
                        import msvcrt

                        handle = msvcrt.get_osfhandle(f.fileno())
                        bytes_returned = ctypes.c_ulong(0)
                        ctypes.windll.kernel32.DeviceIoControl(
                            ctypes.c_void_p(handle),
                            0x000900C4,  # FSCTL_SET_SPARSE
                            None,
                            0,
                            None,
                            0,
                            ctypes.byref(bytes_returned),
                            None,
                        )
                    except Exception:
                        pass
                f.truncate(total_size)
        dlog(f"preallocate done id={download_id} elapsed={time.monotonic() - t_pre:.3f}s size={total_size}")

        # In-memory segment table supporting lock-coordinated dynamic splitting (work-stealing)
        coord_lock = threading.Lock()
        seg_table: dict[int, dict[str, Any]] = {}
        for seg in segments:
            idx = int(seg["segment_index"])
            start = int(seg["start_byte"])
            end = int(seg["end_byte"])
            done = int(seg["downloaded_bytes"])
            seg_len = max(0, end - start + 1)
            status = "completed" if done >= seg_len else ("completed" if seg["status"] == "completed" else "pending")
            seg_table[idx] = {
                "idx": idx,
                "start": start,
                "end": end,
                "done": min(done, seg_len),
                "status": status,
                "start_t": time.monotonic(),
            }
        next_seg_idx = (max(seg_table.keys()) + 1) if seg_table else 0
        structure_dirty = [False]

        already_done = sum(s["done"] for s in seg_table.values())
        with state.lock:
            state.downloaded_bytes = already_done
        self.db.update_download(download_id, downloaded_bytes=already_done)

        if all(s["status"] == "completed" for s in seg_table.values()):
            return

        # Background SQLite flusher so network workers never block on disk commits
        flusher_stop = threading.Event()
        last_ui_notify = [time.monotonic()]
        notify_lock = threading.Lock()
        stop_evs = (state.pause_event, state.cancel_event, self._stop_all)

        def _flush_snapshot(force: bool = False) -> None:
            with coord_lock:
                snapshot = [
                    (s["idx"], s["start"], s["end"], s["done"], s["status"])
                    for s in seg_table.values()
                ]
                total_done = sum(s["done"] for s in seg_table.values())
                need_upsert = structure_dirty[0]
                if need_upsert:
                    structure_dirty[0] = False
            if need_upsert:
                try:
                    self.db.sync_segments_snapshot(download_id, snapshot, total_done)
                except Exception:
                    with coord_lock:
                        structure_dirty[0] = True
                    raise
            else:
                batch = [(idx, done, st) for idx, _s, _e, done, st in snapshot]
                self.db.update_segments_batch(download_id, batch, total_done)

        def _flusher_loop() -> None:
            while not flusher_stop.wait(1.5):
                try:
                    _flush_snapshot()
                except Exception:
                    pass

        flusher_thread = threading.Thread(
            target=_flusher_loop,
            name=f"da-flush-{download_id[:6]}",
            daemon=True,
        )
        flusher_thread.start()

        def _claim_or_steal_segment() -> Optional[dict[str, Any]]:
            nonlocal next_seg_idx
            with coord_lock:
                # 1. Claim any pending segment first
                for seg in seg_table.values():
                    if seg["status"] == "pending":
                        seg_len = seg["end"] - seg["start"] + 1
                        if seg["done"] >= seg_len:
                            seg["status"] = "completed"
                            continue
                        seg["status"] = "downloading"
                        seg["start_t"] = time.monotonic()
                        return seg

                # 2. IDM-style dynamic work-stealing: split the largest remaining active segment
                best_seg: Optional[dict[str, Any]] = None
                best_rem = 0
                for seg in seg_table.values():
                    if seg["status"] == "downloading":
                        rem = seg["end"] - (seg["start"] + seg["done"]) + 1
                        if rem > best_rem:
                            best_rem = rem
                            best_seg = seg

                if best_seg is not None and best_rem >= 2 * MIN_STEAL_BYTES:
                    cur_pos = best_seg["start"] + best_seg["done"]
                    mid = cur_pos + (best_rem // 2)
                    old_end = best_seg["end"]
                    best_seg["end"] = mid - 1

                    new_idx = next_seg_idx
                    next_seg_idx += 1
                    new_seg = {
                        "idx": new_idx,
                        "start": mid,
                        "end": old_end,
                        "done": 0,
                        "status": "downloading",
                        "start_t": time.monotonic(),
                    }
                    seg_table[new_idx] = new_seg
                    structure_dirty[0] = True
                    dlog(
                        f"seg[{new_idx}] split from seg[{best_seg['idx']}] "
                        f"id={download_id} range={mid}-{old_end} (stolen={old_end - mid + 1})"
                    )
                    return new_seg
                return None

        def _worker_loop() -> None:
            session = _build_session(
                headers=row.get("headers"),
                cookies=row.get("cookies"),
                user_agent=row.get("user_agent") or "",
                referer=row.get("referer") or "",
                basic_auth_user=row.get("basic_auth_user") or "",
                basic_auth_pass=row.get("basic_auth_pass") or "",
                proxy_url=proxy_url,
                pool_size=4,
            )
            fh = None
            fh_pos = -1
            try:
                fh = open(part_path, "r+b", buffering=WRITE_BUFFER_SIZE)
                while True:
                    if state.pause_event.is_set() or state.cancel_event.is_set() or self._stop_all.is_set():
                        return

                    seg = _claim_or_steal_segment()
                    if seg is None:
                        # Nothing claimable and nothing worth splitting right now. A sibling
                        # may free up a splittable segment in a moment, so wait instead of
                        # retiring: workers retiring early is why throughput fell away
                        # towards the end of a download instead of staying flat.
                        with coord_lock:
                            all_settled = all(
                                s["status"] in {"completed", "failed"}
                                for s in seg_table.values()
                            )
                        if all_settled:
                            return
                        time.sleep(0.1)
                        continue

                    seg_idx = seg["idx"]
                    attempt = 0

                    while True:
                        if state.pause_event.is_set() or state.cancel_event.is_set() or self._stop_all.is_set():
                            with coord_lock:
                                seg["status"] = "pending"
                            return

                        with coord_lock:
                            req_start = seg["start"] + seg["done"]
                            req_end = seg["end"]
                            if req_start > req_end:
                                seg["status"] = "completed"
                                seg_done_final = seg["done"]
                                seg_start_t = seg["start_t"]
                                break_done = True
                            else:
                                break_done = False

                        if break_done:
                            with state.lock:
                                state.segment_timings[seg_idx] = (seg_start_t, time.monotonic(), seg_done_final)
                            break

                        try:
                            t_req = time.monotonic()
                            dlog(f"seg[{seg_idx}] request sent id={download_id} range={req_start}-{req_end}")
                            with session.get(
                                url,
                                headers={"Range": f"bytes={req_start}-{req_end}"},
                                stream=True,
                                allow_redirects=True,
                                timeout=(8, 15),
                            ) as resp:
                                if resp.status_code in {401, 403, 404, 416}:
                                    raise DownloadError(_classify_http_error(resp.status_code))
                                if resp.status_code >= 400:
                                    raise requests.HTTPError(_classify_http_error(resp.status_code), response=resp)
                                if resp.status_code == 200 and req_start > 0:
                                    raise DownloadError("Server stopped supporting byte ranges during resume.")

                                first_byte_logged = False
                                if fh_pos != req_start:
                                    fh.seek(req_start)
                                    fh_pos = req_start

                                for chunk in _iter_fast_chunks(resp, CHUNK_SIZE):
                                    if state.pause_event.is_set() or state.cancel_event.is_set() or self._stop_all.is_set():
                                        with coord_lock:
                                            seg["status"] = "pending"
                                        fh.flush()
                                        return

                                    if not first_byte_logged:
                                        first_byte_logged = True
                                        dlog(
                                            f"seg[{seg_idx}] first byte received id={download_id} "
                                            f"elapsed={time.monotonic() - t_req:.3f}s"
                                        )
                                        self._set_stage(state, "")

                                    # Fast lock-free skip when no speed limits are active
                                    if not self.global_limiter.is_unlimited:
                                        if not self.global_limiter.acquire(len(chunk), stop_evs):
                                            with coord_lock:
                                                seg["status"] = "pending"
                                            fh.flush()
                                            return
                                    if not state.speed_limiter.is_unlimited:
                                        if not state.speed_limiter.acquire(len(chunk), stop_evs):
                                            with coord_lock:
                                                seg["status"] = "pending"
                                            fh.flush()
                                            return

                                    # Atomically reserve byte range against concurrent dynamic splits
                                    with coord_lock:
                                        write_pos = seg["start"] + seg["done"]
                                        remaining = seg["end"] - write_pos + 1
                                        if remaining <= 0:
                                            seg["status"] = "completed"
                                            write_slice = b""
                                            hit_end = True
                                        else:
                                            nbytes = min(len(chunk), remaining)
                                            write_slice = chunk if nbytes == len(chunk) else chunk[:nbytes]
                                            seg["done"] += nbytes
                                            hit_end = nbytes >= remaining
                                            if hit_end:
                                                seg["status"] = "completed"

                                    if write_slice:
                                        if fh_pos != write_pos:
                                            fh.seek(write_pos)
                                            fh_pos = write_pos
                                        fh.write(write_slice)
                                        written = len(write_slice)
                                        fh_pos += written
                                        state.add_bytes(written)
                                        attempt = 0

                                        now = time.monotonic()
                                        with notify_lock:
                                            if now - last_ui_notify[0] >= 0.45:
                                                last_ui_notify[0] = now
                                                self._notify_update(download_id)

                                    if hit_end:
                                        break

                                fh.flush()

                            with coord_lock:
                                done_now = seg["status"] == "completed" or (seg["start"] + seg["done"] > seg["end"])
                                if done_now:
                                    seg["status"] = "completed"
                                    seg_done_final = seg["done"]
                                    seg_start_t = seg["start_t"]

                            if done_now:
                                with state.lock:
                                    state.segment_timings[seg_idx] = (seg_start_t, time.monotonic(), seg_done_final)
                                break
                            raise requests.ConnectionError("Connection closed before segment finished.")
                        except DownloadError as exc:
                            with coord_lock:
                                seg["status"] = "failed"
                            dlog(f"seg[{seg_idx}] fatal error id={download_id} err={exc!r}")
                            raise
                        except Exception as exc:
                            attempt += 1
                            # "retrying" is deliberately not "pending": a pending segment is
                            # claimable by _claim_or_steal_segment, and letting another worker
                            # grab this range during the backoff sleep means two live responses
                            # writing the same byte range from different stream positions.
                            with coord_lock:
                                seg["status"] = "retrying"
                            dlog(f"seg[{seg_idx}] retry {attempt}/{MAX_RETRIES} id={download_id} err={exc!r}")
                            if attempt > MAX_RETRIES:
                                with coord_lock:
                                    seg["status"] = "failed"
                                raise DownloadError(_classify_exception(exc)) from exc
                            backoff = min(8.0, 1.5 * (2 ** (attempt - 1))) + random.uniform(0.0, 0.5)
                            self._set_stage(state, f"Retrying {attempt}/{MAX_RETRIES} in {int(round(backoff))}s")
                            deadline = time.monotonic() + backoff
                            while time.monotonic() < deadline:
                                if state.pause_event.is_set() or state.cancel_event.is_set() or self._stop_all.is_set():
                                    return
                                time.sleep(0.1)
                            with coord_lock:
                                seg["status"] = "downloading"
            finally:
                if fh is not None:
                    try:
                        fh.flush()
                        fh.close()
                    except Exception:
                        pass
                session.close()

        pending_or_active = sum(1 for s in seg_table.values() if s["status"] != "completed")
        # Launch up to desired_n persistent workers (even if fewer initial segments exist, extra workers steal halves immediately)
        max_possible = max(1, min(MAX_SEGMENTS, desired_n, total_size // MIN_SEGMENT_BYTES or 1))
        pool_size = max(max_possible, min(MAX_SEGMENTS, pending_or_active))
        errors: list[Exception] = []
        try:
            with ThreadPoolExecutor(max_workers=pool_size, thread_name_prefix=f"seg-{download_id[:6]}") as seg_pool:
                futures = [seg_pool.submit(_worker_loop) for _ in range(pool_size)]
                for fut in as_completed(futures):
                    try:
                        fut.result()
                    except Exception as exc:
                        errors.append(exc)
                        state.pause_event.set()
        finally:
            flusher_stop.set()
            flusher_thread.join(timeout=2.0)
            _flush_snapshot(force=True)

        if errors and not state.cancel_event.is_set():
            state.pause_event.clear()
            raise errors[0]

    def _run_single_transfer(
        self,
        row: dict[str, Any],
        state: RuntimeTransferState,
        url: str,
        total_size: int,
        part_path: Path,
        proxy_url: str,
    ) -> None:
        """Single-connection fallback when Range requests are unsupported."""
        download_id = row["id"]
        attempt = 0
        stop_evs = (state.pause_event, state.cancel_event, self._stop_all)

        session = _build_session(
            headers=row.get("headers"),
            cookies=row.get("cookies"),
            user_agent=row.get("user_agent") or "",
            referer=row.get("referer") or "",
            basic_auth_user=row.get("basic_auth_user") or "",
            basic_auth_pass=row.get("basic_auth_pass") or "",
            proxy_url=proxy_url,
            pool_size=4,
        )
        try:
            while True:
                if state.pause_event.is_set() or state.cancel_event.is_set() or self._stop_all.is_set():
                    return

                with state.lock:
                    state.downloaded_bytes = 0
                try:
                    t_req = time.monotonic()
                    dlog(f"single request sent id={download_id}")
                    with session.get(url, stream=True, allow_redirects=True, timeout=(8, 15)) as resp:
                        if resp.status_code >= 400:
                            if resp.status_code in {401, 403, 404}:
                                raise DownloadError(_classify_http_error(resp.status_code))
                            raise requests.HTTPError(_classify_http_error(resp.status_code), response=resp)

                        last_flush = time.monotonic()
                        first_byte_logged = False
                        with open(part_path, "wb", buffering=WRITE_BUFFER_SIZE) as fh:
                            for chunk in _iter_fast_chunks(resp, CHUNK_SIZE):
                                if state.pause_event.is_set() or state.cancel_event.is_set() or self._stop_all.is_set():
                                    return
                                if not first_byte_logged:
                                    first_byte_logged = True
                                    dlog(
                                        f"single first byte received id={download_id} "
                                        f"elapsed={time.monotonic() - t_req:.3f}s"
                                    )
                                    self._set_stage(state, "")
                                if not self.global_limiter.is_unlimited:
                                    if not self.global_limiter.acquire(len(chunk), stop_evs):
                                        return
                                if not state.speed_limiter.is_unlimited:
                                    if not state.speed_limiter.acquire(len(chunk), stop_evs):
                                        return
                                fh.write(chunk)
                                state.add_bytes(len(chunk))
                                attempt = 0
                                now = time.monotonic()
                                if now - last_flush >= 1.5:
                                    last_flush = now
                                    self.db.update_download(
                                        download_id,
                                        downloaded_bytes=state.downloaded_bytes,
                                    )
                                    self._notify_update(download_id)
                            fh.flush()
                    self.db.update_download(download_id, downloaded_bytes=state.downloaded_bytes)
                    return
                except DownloadError:
                    raise
                except Exception as exc:
                    attempt += 1
                    if attempt > MAX_RETRIES:
                        raise DownloadError(_classify_exception(exc)) from exc
                    backoff = min(8.0, 1.5 * (2 ** (attempt - 1))) + random.uniform(0.0, 0.5)
                    self._set_stage(state, f"Retrying {attempt}/{MAX_RETRIES} in {int(round(backoff))}s")
                    deadline = time.monotonic() + backoff
                    while time.monotonic() < deadline:
                        if state.pause_event.is_set() or state.cancel_event.is_set() or self._stop_all.is_set():
                            return
                        time.sleep(0.1)
        finally:
            session.close()

    def _finalize_completed(
        self,
        download_id: str,
        final_path: Path,
        actual_size: int,
        category: str,
    ) -> None:
        with self._lock:
            state = self._states.get(download_id)
        if state:
            total_sec = max(0.001, time.monotonic() - state.started_at)
            avg_mb_s = (actual_size / (1024 * 1024)) / total_sec
            dlog(
                f"complete id={download_id} total_bytes={actual_size} "
                f"total_sec={total_sec:.3f}s avg_mb_s={avg_mb_s:.2f}"
            )
            with state.lock:
                timings = sorted(state.segment_timings.items())
            for seg_idx, (seg_s, seg_f, seg_b) in timings:
                dlog(
                    f"complete id={download_id} seg[{seg_idx}] "
                    f"start=+{seg_s - state.started_at:.3f}s "
                    f"finish=+{seg_f - state.started_at:.3f}s bytes={seg_b}"
                )

        self.db.update_download(
            download_id,
            status="completed",
            final_path=str(final_path),
            filename=final_path.name,
            category=category,
            total_size=actual_size,
            downloaded_bytes=actual_size,
            error_message="",
            completed_at=utc_now_iso(),
        )
        updated = self.db.get_download(download_id)
        if updated:
            hook_enabled = self.db.get_setting("completion_hook_enabled", "false").lower() == "true"
            hook_cmd = self.db.get_setting("completion_hook_cmd", "")
            if hook_enabled and hook_cmd:
                run_completion_hook(hook_cmd, final_path)
            if self.on_complete:
                self.on_complete(updated)
        self._notify_update(download_id)

    def _notify_update(self, download_id: str) -> None:
        if self.on_update:
            try:
                self.on_update(download_id)
            except Exception:
                pass

    def shutdown(self) -> None:
        self._stop_all.set()
        with self._lock:
            for state in self._states.values():
                state.pause_event.set()
        self._executor.shutdown(wait=True, cancel_futures=False)
