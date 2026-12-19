"""Utility helpers, rate limiting, categorization, and OS integration for Download Anything."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import unquote, urlparse

from PIL import Image, ImageDraw

APP_NAME = "Download Anything"
APP_VERSION = "1.0.0"

CATEGORY_EXTENSIONS: dict[str, set[str]] = {
    "Video": {
        ".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
        ".ts", ".3gp", ".mpg", ".mpeg", ".vob", ".ogv",
    },
    "Music": {
        ".mp3", ".flac", ".wav", ".aac", ".ogg", ".m4a", ".opus", ".wma",
        ".alac", ".aiff", ".mid", ".midi",
    },
    "Documents": {
        ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt",
        ".md", ".csv", ".epub", ".rtf", ".odt", ".ods", ".odp", ".json", ".xml",
    },
    "Programs": {
        ".exe", ".msi", ".msix", ".appx", ".dmg", ".pkg", ".deb", ".rpm",
        ".appimage", ".bat", ".cmd", ".ps1", ".sh", ".apk",
    },
    "Compressed": {
        ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso",
        ".zst", ".tgz", ".tbz2", ".cab",
    },
}

DOWNLOADABLE_EXTENSIONS: set[str] = {
    ext for exts in CATEGORY_EXTENSIONS.values() for ext in exts
} | {".bin", ".img", ".torrent", ".whl", ".jar", ".war"}


def get_app_data_dir() -> Path:
    """Return a writable per-user directory for database, config, and logs."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        path = Path(base) / "DownloadAnything"
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "DownloadAnything"
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        path = Path(base) / "DownloadAnything"
    path.mkdir(parents=True, exist_ok=True)
    return path


_dlog_lock = threading.Lock()


def dlog(message: str) -> None:
    """Append a timestamped debug timing line to debug_timing.log safely."""
    try:
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        thread_name = threading.current_thread().name
        log_path = get_app_data_dir() / "debug_timing.log"
        line = f"{ts} [{thread_name}] {message}\n"
        with _dlog_lock:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:
        pass


def get_default_download_dir() -> Path:
    """Return the default folder for completed downloads."""
    path = Path.home() / "Downloads" / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def categorize_filename(filename: str) -> str:
    """Map a filename extension to one of the 6 Download Anything categories."""
    ext = Path(filename).suffix.lower()
    for category, extensions in CATEGORY_EXTENSIONS.items():
        if ext in extensions:
            return category
    return "Others"


def sanitize_filename(name: str, fallback: str = "download.bin") -> str:
    """Strip unsafe path separators and illegal Windows filename characters."""
    cleaned = unquote(name).strip().strip('"').strip("'")
    cleaned = os.path.basename(cleaned.replace("\\", "/"))
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", cleaned)
    cleaned = cleaned.rstrip(". ")
    if not cleaned:
        return fallback
    # Guard Windows reserved device names
    stem = Path(cleaned).stem.upper()
    if stem in {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }:
        cleaned = f"_{cleaned}"
    return cleaned[:240]


def extract_filename_from_cd(content_disposition: Optional[str]) -> Optional[str]:
    """Parse RFC 6266 / RFC 5987 Content-Disposition header for filename."""
    if not content_disposition:
        return None
    # Prefer filename*=UTF-8''...
    match_ext = re.search(
        r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;\r\n]+)",
        content_disposition,
    )
    if match_ext:
        return sanitize_filename(unquote(match_ext.group(1)))

    match_quoted = re.search(r'filename\s*=\s*"([^"]+)"', content_disposition)
    if match_quoted:
        return sanitize_filename(match_quoted.group(1))

    match_plain = re.search(r"filename\s*=\s*([^;\r\n]+)", content_disposition)
    if match_plain:
        return sanitize_filename(match_plain.group(1))
    return None


def extract_filename_from_url(url: str) -> str:
    """Derive a clean filename from a URL path."""
    parsed = urlparse(url)
    path_part = unquote(parsed.path).rstrip("/")
    candidate = os.path.basename(path_part) if path_part else ""
    if not candidate:
        return "download.bin"
    return sanitize_filename(candidate)


def resolve_unique_path(target_dir: Path, filename: str) -> Path:
    """Avoid overwriting existing completed files by appending (1), (2), etc."""
    target_dir.mkdir(parents=True, exist_ok=True)
    candidate = target_dir / filename
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        alt = target_dir / f"{stem} ({counter}){suffix}"
        if not alt.exists():
            return alt
        counter += 1


def format_bytes(num_bytes: Optional[float]) -> str:
    """Format byte counts into human-readable units."""
    if num_bytes is None or num_bytes < 0:
        return "Unknown"
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(num_bytes)
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{value:.2f} TB"


def format_speed(bytes_per_sec: float) -> str:
    """Format transfer rate cleanly."""
    if bytes_per_sec <= 0:
        return "0 B/s"
    return f"{format_bytes(bytes_per_sec)}/s"


def format_eta(seconds: Optional[float]) -> str:
    """Format ETA seconds into HH:MM:SS or MM:SS."""
    if seconds is None or seconds < 0 or seconds == float("inf"):
        return "--"
    total = int(seconds)
    if total >= 86400 * 7:
        return "> 7d"
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:d}h {minutes:02d}m {secs:02d}s"
    if minutes > 0:
        return f"{minutes:d}m {secs:02d}s"
    return f"{secs:d}s"


def is_valid_http_url(url: str) -> bool:
    """Validate HTTP/HTTPS URL structure."""
    try:
        parsed = urlparse(url.strip())
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
    except Exception:
        return False


def is_download_like_url(text: str) -> bool:
    """Detect whether a copied clipboard string looks like a downloadable file or media link."""
    candidate = text.strip()
    if not is_valid_http_url(candidate) or len(candidate) > 2048:
        return False
    parsed = urlparse(candidate)
    if parsed.hostname in {"127.0.0.1", "localhost"}:
        return False
    ext = Path(unquote(parsed.path)).suffix.lower()
    if ext in DOWNLOADABLE_EXTENSIONS or ext in {".m3u8", ".mpd"}:
        return True
    host = (parsed.hostname or "").lower()
    media_hosts = (
        "youtube.com", "youtu.be", "vimeo.com", "dailymotion.com",
        "twitch.tv", "soundcloud.com", "tiktok.com",
    )
    return any(host == mh or host.endswith("." + mh) for mh in media_hosts)


class TokenBucketRateLimiter:
    """Thread-safe token bucket limiter supporting live rate updates (0 = unlimited)."""

    def __init__(self, rate_bytes_per_sec: int = 0) -> None:
        self._lock = threading.Lock()
        self._rate = max(0, int(rate_bytes_per_sec))
        self._rate_fast = self._rate
        self._capacity = float(max(65536, self._rate))
        self._tokens = self._capacity
        self._last_time = time.monotonic()

    @property
    def rate(self) -> int:
        return self._rate_fast

    @property
    def is_unlimited(self) -> bool:
        return self._rate_fast <= 0

    def set_rate(self, rate_bytes_per_sec: int) -> None:
        with self._lock:
            self._rate = max(0, int(rate_bytes_per_sec))
            self._rate_fast = self._rate
            self._capacity = float(max(65536, self._rate))
            self._tokens = min(self._tokens, self._capacity)
            self._last_time = time.monotonic()

    def acquire(
        self,
        num_bytes: int,
        stop_events: Optional[tuple[threading.Event, ...] | list[threading.Event]] = None,
    ) -> bool:
        """Wait until `num_bytes` tokens are available. Returns False if interrupted."""
        if num_bytes <= 0 or self._rate_fast <= 0:
            return True
        while True:
            if stop_events and any(ev.is_set() for ev in stop_events):
                return False
            with self._lock:
                if self._rate <= 0:
                    return True
                now = time.monotonic()
                elapsed = max(0.0, now - self._last_time)
                self._last_time = now
                self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)

                needed = min(float(num_bytes), self._capacity)
                if self._tokens >= needed:
                    self._tokens -= needed
                    return True
                deficit = needed - self._tokens
                wait_sec = min(0.25, deficit / max(1, self._rate))
            time.sleep(max(0.005, wait_sec))


def create_brand_icon(size: int = 128) -> Image.Image:
    """Generate an original geometric vector-style icon for Download Anything."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = max(2, int(size * 0.06))
    radius = int(size * 0.24)
    # Deep slate squircle background with teal-cyan accent rim
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(15, 23, 42, 255),
        outline=(20, 184, 166, 255),
        width=max(2, int(size * 0.05)),
    )

    cx = size / 2.0
    # Dual-chevron / downward shaft mark
    shaft_w = size * 0.14
    shaft_top = size * 0.22
    shaft_bottom = size * 0.56
    draw.rounded_rectangle(
        [cx - shaft_w / 2, shaft_top, cx + shaft_w / 2, shaft_bottom],
        radius=max(2, int(shaft_w * 0.3)),
        fill=(45, 212, 191, 255),
    )

    # Arrowhead triangle
    head_half_w = size * 0.22
    head_top = size * 0.46
    head_tip = size * 0.70
    draw.polygon(
        [
            (cx - head_half_w, head_top),
            (cx + head_half_w, head_top),
            (cx, head_tip),
        ],
        fill=(45, 212, 191, 255),
    )

    # Bottom tray bar
    tray_y = size * 0.76
    tray_h = max(3, int(size * 0.08))
    tray_half = size * 0.26
    draw.rounded_rectangle(
        [cx - tray_half, tray_y, cx + tray_half, tray_y + tray_h],
        radius=max(1, tray_h // 2),
        fill=(226, 232, 240, 255),
    )
    return img


def set_windows_startup(enabled: bool, command: Optional[str] = None) -> tuple[bool, str]:
    """Register or unregister Download Anything in Windows HKCU Run registry key."""
    if sys.platform != "win32":
        return False, "Startup registration is only available on Windows."
    try:
        import winreg  # type: ignore

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if not command:
                    if getattr(sys, "frozen", False):
                        command = f'"{sys.executable}" --minimized'
                    else:
                        main_py = Path(__file__).resolve().parent / "main.py"
                        command = f'"{sys.executable}" "{main_py}" --minimized'
                winreg.SetValueEx(key, "DownloadAnything", 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, "DownloadAnything")
                except FileNotFoundError:
                    pass
        return True, "Startup preference updated."
    except Exception as exc:
        return False, f"Failed to update Windows startup: {exc}"


def trigger_windows_shutdown(delay_seconds: int = 30) -> tuple[bool, str]:
    """Schedule an OS shutdown on Windows after delay_seconds."""
    if sys.platform != "win32":
        return False, "Auto-shutdown is only supported on Windows."
    try:
        subprocess.Popen(
            ["shutdown", "/s", "/t", str(max(5, int(delay_seconds))),
             "/c", "Download Anything completed all queued downloads."],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True, f"Windows will shut down in {delay_seconds}s."
    except Exception as exc:
        return False, f"Failed to schedule shutdown: {exc}"


def cancel_windows_shutdown() -> None:
    """Abort a pending Windows shutdown."""
    if sys.platform == "win32":
        try:
            subprocess.Popen(
                ["shutdown", "/a"],
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass


def open_path_in_os(path: Path, select_in_explorer: bool = False) -> None:
    """Open a file or reveal it in the native file manager."""
    target = Path(path)
    if sys.platform == "win32":
        if select_in_explorer and target.exists():
            subprocess.Popen(["explorer", "/select,", str(target)])
        else:
            os.startfile(str(target))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        cmd = ["open", "-R", str(target)] if select_in_explorer else ["open", str(target)]
        subprocess.Popen(cmd)
    else:
        folder = target.parent if select_in_explorer else target
        subprocess.Popen(["xdg-open", str(folder)])


def run_completion_hook(command_template: str, file_path: Path) -> None:
    """Execute a user-defined post-download command in a detached background thread."""
    template = command_template.strip()
    if not template:
        return

    def _worker() -> None:
        try:
            resolved = (
                template
                .replace("{file}", str(file_path))
                .replace("{dir}", str(file_path.parent))
                .replace("{filename}", file_path.name)
            )
            args = shlex.split(resolved, posix=(sys.platform != "win32"))
            if not args:
                return
            subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass

    threading.Thread(target=_worker, daemon=True).start()
