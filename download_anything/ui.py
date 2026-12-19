"""CustomTkinter desktop UI, dialogs, clipboard monitor, and pystray tray integration."""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from datetime import datetime, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable, Optional

import customtkinter as ctk
import pystray
from PIL import ImageTk

from db import Database
from engine import DownloadEngine, probe_url
from media import MediaProbeResult, probe_media
from scheduler import DownloadScheduler
from utils import (
    APP_NAME,
    cancel_windows_shutdown,
    create_brand_icon,
    format_bytes,
    format_eta,
    format_speed,
    is_download_like_url,
    is_valid_http_url,
    open_path_in_os,
    set_windows_startup,
)

TABS = ("All", "Downloading", "Completed", "Queued", "Failed")


class AddDownloadDialog(ctk.CTkToplevel):
    """Modal dialog for adding an HTTP/HTTPS download with headers, auth, and schedule."""

    def __init__(
        self,
        parent: "DownloadAnythingApp",
        initial_url: str = "",
        prefill: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(parent)
        self.app = parent
        self.title("Add Download — Download Anything")
        self.geometry("620x660")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        settings = parent.db.get_all_settings()
        prefill = prefill or {}

        container = ctk.CTkScrollableFrame(self, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=18, pady=16)

        ctk.CTkLabel(
            container,
            text="New File Download",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(anchor="w", pady=(0, 10))

        # URL + Probe
        ctk.CTkLabel(container, text="Download URL").pack(anchor="w")
        url_row = ctk.CTkFrame(container, fg_color="transparent")
        url_row.pack(fill="x", pady=(2, 10))
        self.url_var = tk.StringVar(value=initial_url or prefill.get("url", ""))
        self.url_entry = ctk.CTkEntry(url_row, textvariable=self.url_var, placeholder_text="https://example.com/file.zip")
        self.url_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.probe_btn = ctk.CTkButton(url_row, text="Inspect URL", width=110, command=self._probe_clicked)
        self.probe_btn.pack(side="right")

        self.probe_info_label = ctk.CTkLabel(container, text="", text_color=("gray35", "gray70"))
        self.probe_info_label.pack(anchor="w", pady=(0, 8))

        # Filename & Folder
        ctk.CTkLabel(container, text="Filename (optional — auto-detected if blank)").pack(anchor="w")
        self.filename_var = tk.StringVar(value=prefill.get("filename", ""))
        ctk.CTkEntry(container, textvariable=self.filename_var).pack(fill="x", pady=(2, 10))

        ctk.CTkLabel(container, text="Save Folder").pack(anchor="w")
        folder_row = ctk.CTkFrame(container, fg_color="transparent")
        folder_row.pack(fill="x", pady=(2, 10))
        self.folder_var = tk.StringVar(value=settings["save_folder"])
        ctk.CTkEntry(folder_row, textvariable=self.folder_var).pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(folder_row, text="Browse", width=90, command=self._browse_folder).pack(side="right")

        # Segments, Speed Limit, Schedule
        grid_row = ctk.CTkFrame(container, fg_color="transparent")
        grid_row.pack(fill="x", pady=(2, 10))
        grid_row.grid_columnconfigure((0, 1, 2), weight=1)

        ctk.CTkLabel(grid_row, text="Segments (1-32)").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ctk.CTkLabel(grid_row, text="Speed Limit (KB/s, 0=Unlim)").grid(row=0, column=1, sticky="w", padx=4)
        ctk.CTkLabel(grid_row, text="Schedule (HH:MM or blank)").grid(row=0, column=2, sticky="w", padx=(8, 0))

        self.segments_var = tk.StringVar(value=settings.get("segments_count", "16"))
        ctk.CTkEntry(grid_row, textvariable=self.segments_var).grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(2, 0))

        self.speed_var = tk.StringVar(value="0")
        ctk.CTkEntry(grid_row, textvariable=self.speed_var).grid(row=1, column=1, sticky="ew", padx=4, pady=(2, 0))

        self.schedule_var = tk.StringVar(value="")
        ctk.CTkEntry(grid_row, textvariable=self.schedule_var, placeholder_text="e.g. 23:30").grid(
            row=1, column=2, sticky="ew", padx=(8, 0), pady=(2, 0)
        )

        # Advanced HTTP Request Options
        ctk.CTkLabel(
            container,
            text="Request Headers, Cookies & Basic Auth (Optional)",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", pady=(10, 6))

        ctk.CTkLabel(container, text="User-Agent").pack(anchor="w")
        self.ua_var = tk.StringVar(value=prefill.get("user_agent", ""))
        ctk.CTkEntry(container, textvariable=self.ua_var).pack(fill="x", pady=(2, 8))

        ctk.CTkLabel(container, text="Referer").pack(anchor="w")
        self.referer_var = tk.StringVar(value=prefill.get("referer", ""))
        ctk.CTkEntry(container, textvariable=self.referer_var).pack(fill="x", pady=(2, 8))

        auth_row = ctk.CTkFrame(container, fg_color="transparent")
        auth_row.pack(fill="x", pady=(0, 8))
        auth_row.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkLabel(auth_row, text="Basic Auth Username").grid(row=0, column=0, sticky="w", padx=(0, 6))
        ctk.CTkLabel(auth_row, text="Basic Auth Password").grid(row=0, column=1, sticky="w", padx=(6, 0))
        self.auth_user_var = tk.StringVar()
        self.auth_pass_var = tk.StringVar()
        ctk.CTkEntry(auth_row, textvariable=self.auth_user_var).grid(row=1, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkEntry(auth_row, textvariable=self.auth_pass_var, show="*").grid(row=1, column=1, sticky="ew", padx=(6, 0))

        ctk.CTkLabel(container, text="Cookies (key=value; key2=value2)").pack(anchor="w")
        cookie_prefill = ""
        if isinstance(prefill.get("cookies"), dict):
            cookie_prefill = "; ".join(f"{k}={v}" for k, v in prefill["cookies"].items())
        elif isinstance(prefill.get("cookies"), str):
            cookie_prefill = prefill["cookies"]
        self.cookies_var = tk.StringVar(value=cookie_prefill)
        ctk.CTkEntry(container, textvariable=self.cookies_var).pack(fill="x", pady=(2, 8))

        ctk.CTkLabel(container, text="Custom Headers (one per line: Header-Name: value)").pack(anchor="w")
        self.headers_text = ctk.CTkTextbox(container, height=70)
        self.headers_text.pack(fill="x", pady=(2, 12))
        if isinstance(prefill.get("headers"), dict) and prefill["headers"]:
            lines = "\n".join(f"{k}: {v}" for k, v in prefill["headers"].items())
            self.headers_text.insert("1.0", lines)

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=18, pady=(0, 16))
        ctk.CTkButton(
            btn_row,
            text="Cancel",
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            hover_color=("gray80", "gray25"),
            border_color=("gray50", "gray40"),
            command=self.destroy,
        ).pack(
            side="right", padx=(8, 0)
        )
        ctk.CTkButton(
            btn_row,
            text="Add to Queue (Paused)",
            fg_color=("gray82", "gray30"),
            hover_color=("gray72", "gray40"),
            text_color=("gray10", "gray95"),
            command=lambda: self._submit(False),
        ).pack(
            side="right", padx=(8, 0)
        )
        ctk.CTkButton(btn_row, text="Start Download", command=lambda: self._submit(True)).pack(side="right")

    def _browse_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.folder_var.get() or str(Path.home()))
        if chosen:
            self.folder_var.set(chosen)

    def _parse_cookies(self) -> dict[str, str]:
        raw = self.cookies_var.get().strip()
        result: dict[str, str] = {}
        for part in raw.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip():
                    result[k.strip()] = v.strip()
        return result

    def _parse_headers(self) -> dict[str, str]:
        raw = self.headers_text.get("1.0", "end").strip()
        result: dict[str, str] = {}
        for line in raw.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                if k.strip():
                    result[k.strip()] = v.strip()
        return result

    def _probe_clicked(self) -> None:
        url = self.url_var.get().strip()
        if not is_valid_http_url(url):
            messagebox.showerror("Invalid URL", "Please enter a valid http:// or https:// URL.", parent=self)
            return
        self.probe_btn.configure(state="disabled", text="Inspecting...")
        self.probe_info_label.configure(text="Contacting server...")
        headers = self._parse_headers()
        cookies = self._parse_cookies()
        ua = self.ua_var.get().strip()
        ref = self.referer_var.get().strip()
        u = self.auth_user_var.get().strip()
        p = self.auth_pass_var.get()
        proxy = self.app.db.get_setting("proxy_url", "")

        def _worker() -> None:
            try:
                res = probe_url(url, headers, cookies, ua, ref, u, p, proxy)
                self.app.run_on_ui(lambda: self._apply_probe(res, None))
            except Exception as exc:
                self.app.run_on_ui(lambda err=str(exc): self._apply_probe(None, err))

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_probe(self, res: Any, err: Optional[str]) -> None:
        if not self.winfo_exists():
            return
        self.probe_btn.configure(state="normal", text="Inspect URL")
        if err or not res:
            self.probe_info_label.configure(text=err or "Probe failed.", text_color=("#dc2626", "#f87171"))
            return
        if not self.filename_var.get().strip():
            self.filename_var.set(res.filename)
        range_txt = "Multi-segment supported" if res.accept_ranges else "Single-connection only"
        self.probe_info_label.configure(
            text=f"Detected: {res.filename} · {format_bytes(res.total_size)} · {range_txt}",
            text_color=("#0f766e", "#2dd4bf"),
        )

    def _submit(self, start_now: bool) -> None:
        url = self.url_var.get().strip()
        if not is_valid_http_url(url):
            messagebox.showerror("Invalid URL", "Enter a valid http:// or https:// URL.", parent=self)
            return

        try:
            segs = max(1, min(32, int(self.segments_var.get() or 16)))
        except ValueError:
            segs = 16
        try:
            speed_kbps = max(0, int(self.speed_var.get() or 0))
        except ValueError:
            speed_kbps = 0

        sched_iso = ""
        sched_raw = self.schedule_var.get().strip()
        if sched_raw:
            try:
                hh, mm = map(int, sched_raw.split(":"))
                now = datetime.now()
                target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if target <= now:
                    target += timedelta(days=1)
                sched_iso = target.isoformat()
            except Exception:
                messagebox.showerror(
                    "Invalid Schedule",
                    "Schedule time must be in 24-hour HH:MM format (e.g. 23:30).",
                    parent=self,
                )
                return

        self.app.scheduler.reset_shutdown_arm()
        self.app.engine.add_download(
            url=url,
            filename=self.filename_var.get().strip() or None,
            save_dir=self.folder_var.get().strip() or None,
            segments_count=segs,
            speed_limit_kbps=speed_kbps,
            headers=self._parse_headers(),
            cookies=self._parse_cookies(),
            user_agent=self.ua_var.get().strip(),
            referer=self.referer_var.get().strip(),
            basic_auth_user=self.auth_user_var.get().strip(),
            basic_auth_pass=self.auth_pass_var.get(),
            scheduled_at=sched_iso,
            start_immediately=start_now and not sched_iso,
        )
        self.destroy()


class MediaDownloadDialog(ctk.CTkToplevel):
    """yt-dlp media format chooser with HLS/DASH support and DRM warning."""

    def __init__(self, parent: "DownloadAnythingApp", initial_url: str = "") -> None:
        super().__init__(parent)
        self.app = parent
        self.title("Media Download (yt-dlp) — Download Anything")
        self.geometry("680x560")
        self.transient(parent)
        self.grab_set()

        self._probe_result: Optional[MediaProbeResult] = None
        self._selected_format_id = tk.StringVar(value="")

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(16, 10))
        ctk.CTkLabel(
            top,
            text="Video, Audio & Stream Downloader (yt-dlp)",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(anchor="w", pady=(0, 8))

        url_row = ctk.CTkFrame(top, fg_color="transparent")
        url_row.pack(fill="x")
        self.url_var = tk.StringVar(value=initial_url)
        ctk.CTkEntry(
            url_row,
            textvariable=self.url_var,
            placeholder_text="Paste video page, HLS (.m3u8), or DASH (.mpd) URL...",
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.fetch_btn = ctk.CTkButton(url_row, text="Fetch Formats", width=130, command=self._fetch_formats)
        self.fetch_btn.pack(side="right")

        self.meta_label = ctk.CTkLabel(
            self,
            text="Enter a URL and click Fetch Formats to inspect available qualities.",
            wraplength=630,
            justify="left",
        )
        self.meta_label.pack(anchor="w", padx=18, pady=(0, 8))

        self.formats_frame = ctk.CTkScrollableFrame(self)
        self.formats_frame.pack(fill="both", expand=True, padx=18, pady=(0, 12))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=18, pady=(0, 16))
        ctk.CTkButton(
            footer,
            text="Close",
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            hover_color=("gray80", "gray25"),
            border_color=("gray50", "gray40"),
            command=self.destroy,
        ).pack(
            side="right", padx=(8, 0)
        )
        self.download_btn = ctk.CTkButton(footer, text="Download Selected", state="disabled", command=self._start_media)
        self.download_btn.pack(side="right")

        if initial_url:
            self.after(120, self._fetch_formats)

    def _fetch_formats(self) -> None:
        url = self.url_var.get().strip()
        if not is_valid_http_url(url):
            messagebox.showerror("Invalid URL", "Please enter a valid http:// or https:// URL.", parent=self)
            return
        self.fetch_btn.configure(state="disabled", text="Fetching...")
        self.download_btn.configure(state="disabled")
        for child in self.formats_frame.winfo_children():
            child.destroy()
        self.meta_label.configure(text="Extracting stream metadata via yt-dlp...", text_color=("gray30", "gray75"))

        proxy = self.app.db.get_setting("proxy_url", "")

        def _worker() -> None:
            res = probe_media(url, proxy_url=proxy)
            self.app.run_on_ui(lambda: self._render_formats(res))

        threading.Thread(target=_worker, daemon=True).start()

    def _render_formats(self, res: MediaProbeResult) -> None:
        if not self.winfo_exists():
            return
        self.fetch_btn.configure(state="normal", text="Fetch Formats")
        self._probe_result = res

        if res.is_drm:
            self.meta_label.configure(text=f"DRM Blocked: {res.error_message}", text_color=("#dc2626", "#f87171"))
            return
        if res.error_message:
            self.meta_label.configure(text=res.error_message, text_color=("#dc2626", "#f87171"))
            return

        ff_note = "ffmpeg detected (HD merge enabled)" if res.ffmpeg_available else "ffmpeg not found (combined streams only)"
        self.meta_label.configure(
            text=f"{res.title} · {len(res.formats)} formats · {ff_note}",
            text_color=("#0f766e", "#2dd4bf"),
        )
        if not res.formats:
            return

        self._selected_format_id.set(res.formats[0].format_id)
        for fmt in res.formats:
            rb = ctk.CTkRadioButton(
                self.formats_frame,
                text=fmt.display_label,
                variable=self._selected_format_id,
                value=fmt.format_id,
            )
            rb.pack(anchor="w", pady=4, padx=6)
        self.download_btn.configure(state="normal")

    def _start_media(self) -> None:
        if not self._probe_result:
            return
        fmt_id = self._selected_format_id.get()
        self.app.scheduler.reset_shutdown_arm()
        self.app.engine.add_download(
            url=self._probe_result.url,
            filename=f"{self._probe_result.title}.mp4",
            is_media=True,
            media_format_id=fmt_id,
            start_immediately=True,
        )
        self.destroy()


class SettingsDialog(ctk.CTkToplevel):
    """Application settings modal (paths, segments, limits, theme, startup, hooks)."""

    def __init__(self, parent: "DownloadAnythingApp") -> None:
        super().__init__(parent)
        self.app = parent
        self.title("Settings — Download Anything")
        self.geometry("600x650")
        self.transient(parent)
        self.grab_set()

        s = parent.db.get_all_settings()
        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=18, pady=16)

        ctk.CTkLabel(body, text="Application Settings", font=ctk.CTkFont(size=18, weight="bold")).pack(
            anchor="w", pady=(0, 12)
        )

        # Save folder
        ctk.CTkLabel(body, text="Default Save Folder").pack(anchor="w")
        f_row = ctk.CTkFrame(body, fg_color="transparent")
        f_row.pack(fill="x", pady=(2, 10))
        self.save_folder_var = tk.StringVar(value=s["save_folder"])
        ctk.CTkEntry(f_row, textvariable=self.save_folder_var).pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(f_row, text="Browse", width=90, command=self._browse).pack(side="right")

        # Numeric grid
        num_grid = ctk.CTkFrame(body, fg_color="transparent")
        num_grid.pack(fill="x", pady=(2, 10))
        num_grid.grid_columnconfigure((0, 1, 2), weight=1)
        ctk.CTkLabel(num_grid, text="Segments (1-32)").grid(row=0, column=0, sticky="w", padx=(0, 6))
        ctk.CTkLabel(num_grid, text="Global Limit (KB/s)").grid(row=0, column=1, sticky="w", padx=6)
        ctk.CTkLabel(num_grid, text="Max Parallel").grid(row=0, column=2, sticky="w", padx=(6, 0))

        self.segments_var = tk.StringVar(value=s["segments_count"])
        self.speed_var = tk.StringVar(value=s["global_speed_limit_kbps"])
        self.parallel_var = tk.StringVar(value=s["max_parallel_downloads"])
        ctk.CTkEntry(num_grid, textvariable=self.segments_var).grid(row=1, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkEntry(num_grid, textvariable=self.speed_var).grid(row=1, column=1, sticky="ew", padx=6)
        ctk.CTkEntry(num_grid, textvariable=self.parallel_var).grid(row=1, column=2, sticky="ew", padx=(6, 0))

        # Proxy & Theme
        pt_row = ctk.CTkFrame(body, fg_color="transparent")
        pt_row.pack(fill="x", pady=(4, 10))
        pt_row.grid_columnconfigure(0, weight=2)
        pt_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(pt_row, text="HTTP/SOCKS Proxy URL (optional)").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ctk.CTkLabel(pt_row, text="Appearance Theme").grid(row=0, column=1, sticky="w")
        self.proxy_var = tk.StringVar(value=s["proxy_url"])
        self.theme_var = tk.StringVar(value=s.get("theme", "dark").capitalize())
        ctk.CTkEntry(pt_row, textvariable=self.proxy_var, placeholder_text="http://127.0.0.1:8888").grid(
            row=1, column=0, sticky="ew", padx=(0, 8)
        )
        ctk.CTkOptionMenu(pt_row, variable=self.theme_var, values=["Dark", "Light"]).grid(
            row=1, column=1, sticky="ew"
        )

        # Toggles
        self.auto_cat_var = tk.BooleanVar(value=s.get("auto_categorize", "true").lower() == "true")
        self.clipboard_var = tk.BooleanVar(value=s.get("clipboard_monitor", "true").lower() == "true")
        self.startup_var = tk.BooleanVar(value=s.get("start_with_windows", "false").lower() == "true")
        self.shutdown_var = tk.BooleanVar(value=s.get("shutdown_on_complete", "false").lower() == "true")

        ctk.CTkCheckBox(
            body,
            text="Auto-categorize completed files (Video, Music, Documents, Programs, Compressed, Others)",
            variable=self.auto_cat_var,
        ).pack(anchor="w", pady=5)
        ctk.CTkCheckBox(body, text="Monitor clipboard for downloadable URLs", variable=self.clipboard_var).pack(
            anchor="w", pady=5
        )
        ctk.CTkCheckBox(body, text="Start Download Anything with Windows", variable=self.startup_var).pack(
            anchor="w", pady=5
        )
        ctk.CTkCheckBox(
            body,
            text="Shut down Windows automatically when all queued downloads finish",
            variable=self.shutdown_var,
        ).pack(anchor="w", pady=5)

        # Post-completion hook
        ctk.CTkLabel(
            body,
            text="Post-Completion Command Hook (e.g. Antivirus Scan)",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", pady=(14, 4))
        self.hook_enabled_var = tk.BooleanVar(value=s.get("completion_hook_enabled", "false").lower() == "true")
        ctk.CTkCheckBox(body, text="Run command after every completed file", variable=self.hook_enabled_var).pack(
            anchor="w", pady=(0, 6)
        )
        self.hook_cmd_var = tk.StringVar(value=s.get("completion_hook_cmd", ""))
        ctk.CTkEntry(
            body,
            textvariable=self.hook_cmd_var,
            placeholder_text='"C:\\Program Files\\Windows Defender\\MpCmdRun.exe" -Scan -ScanType 3 -File "{file}"',
        ).pack(fill="x", pady=(0, 4))
        ctk.CTkLabel(
            body,
            text="Placeholders: {file} (full path), {dir} (folder), {filename}",
            text_color=("gray40", "gray65"),
            font=ctk.CTkFont(size=12),
        ).pack(anchor="w")

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=18, pady=(0, 16))
        ctk.CTkButton(
            footer,
            text="Cancel",
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            hover_color=("gray80", "gray25"),
            border_color=("gray50", "gray40"),
            command=self.destroy,
        ).pack(
            side="right", padx=(8, 0)
        )
        ctk.CTkButton(footer, text="Save Settings", command=self._save).pack(side="right")

    def _browse(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.save_folder_var.get() or str(Path.home()))
        if chosen:
            self.save_folder_var.set(chosen)

    def _save(self) -> None:
        try:
            segs = max(1, min(32, int(self.segments_var.get() or 16)))
        except ValueError:
            segs = 16
        try:
            speed = max(0, int(self.speed_var.get() or 0))
        except ValueError:
            speed = 0
        try:
            parallel = max(1, min(10, int(self.parallel_var.get() or 3)))
        except ValueError:
            parallel = 3

        theme = self.theme_var.get().lower()
        db = self.app.db
        db.set_setting("save_folder", self.save_folder_var.get().strip())
        db.set_setting("segments_count", str(segs))
        db.set_setting("max_parallel_downloads", str(parallel))
        db.set_setting("proxy_url", self.proxy_var.get().strip())
        db.set_setting("theme", theme)
        db.set_setting("auto_categorize", "true" if self.auto_cat_var.get() else "false")
        db.set_setting("clipboard_monitor", "true" if self.clipboard_var.get() else "false")
        db.set_setting("start_with_windows", "true" if self.startup_var.get() else "false")
        db.set_setting("shutdown_on_complete", "true" if self.shutdown_var.get() else "false")
        db.set_setting("completion_hook_enabled", "true" if self.hook_enabled_var.get() else "false")
        db.set_setting("completion_hook_cmd", self.hook_cmd_var.get().strip())

        self.app.engine.set_global_speed_limit_kbps(speed)
        ctk.set_appearance_mode(theme)
        if self.startup_var.get() or sys.platform == "win32":
            set_windows_startup(self.startup_var.get())
        self.app.engine.process_queue()
        self.app.refresh_table(force=True)
        self.destroy()


class ExtensionBridgeDialog(ctk.CTkToplevel):
    """Displays local HTTP port and API token for pairing the Chrome/Edge extension."""

    def __init__(self, parent: "DownloadAnythingApp") -> None:
        super().__init__(parent)
        self.app = parent
        self.title("Browser Extension Pairing — Download Anything")
        self.geometry("520x320")
        self.transient(parent)
        self.grab_set()

        frame = ctk.CTkFrame(self, fg_color="transparent")
        frame.pack(fill="both", expand=True, padx=20, pady=18)

        ctk.CTkLabel(
            frame,
            text="Chrome / Edge Extension Connection",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(
            frame,
            text="Enter these credentials inside the Download Anything browser extension popup:",
            wraplength=470,
            justify="left",
        ).pack(anchor="w", pady=(0, 12))

        ctk.CTkLabel(frame, text="Local Bridge Port (127.0.0.1)").pack(anchor="w")
        port_entry = ctk.CTkEntry(frame)
        port_entry.insert(0, str(parent.bridge_port))
        port_entry.configure(state="readonly")
        port_entry.pack(fill="x", pady=(2, 10))

        ctk.CTkLabel(frame, text="API Auth Token").pack(anchor="w")
        tok_row = ctk.CTkFrame(frame, fg_color="transparent")
        tok_row.pack(fill="x", pady=(2, 12))
        self.token_var = tk.StringVar(value=parent.db.get_setting("server_token", ""))
        self.tok_entry = ctk.CTkEntry(tok_row, textvariable=self.token_var)
        self.tok_entry.configure(state="readonly")
        self.tok_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(tok_row, text="Copy", width=75, command=self._copy_token).pack(side="left", padx=(0, 6))
        ctk.CTkButton(
            tok_row,
            text="Rotate",
            width=75,
            fg_color=("gray82", "gray30"),
            hover_color=("gray72", "gray40"),
            text_color=("gray10", "gray95"),
            command=self._rotate,
        ).pack(side="left")

        ctk.CTkButton(frame, text="Done", command=self.destroy).pack(anchor="e", pady=(10, 0))

    def _copy_token(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.token_var.get())

    def _rotate(self) -> None:
        new_tok = self.app.db.regenerate_server_token()
        self.token_var.set(new_tok)


class DownloadAnythingApp(ctk.CTk):
    """Main CustomTkinter window with table, tabs, context menu, clipboard watcher, and tray."""

    def __init__(
        self,
        db: Database,
        engine: DownloadEngine,
        scheduler: DownloadScheduler,
        bridge_port: int,
        start_minimized: bool = False,
        on_quit_callback: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__()
        self.db = db
        self.engine = engine
        self.scheduler = scheduler
        self.bridge_port = bridge_port
        self.on_quit_callback = on_quit_callback

        theme = self.db.get_setting("theme", "dark").lower()
        ctk.set_appearance_mode(theme if theme in {"dark", "light"} else "dark")
        ctk.set_default_color_theme("dark-blue")

        self.title(APP_NAME)
        self.geometry("1120x680")
        self.minsize(920, 520)

        self._brand_img = create_brand_icon(128)
        self._tk_icon = ImageTk.PhotoImage(self._brand_img)
        self.iconphoto(True, self._tk_icon)

        self._ui_queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._current_tab = "All"
        self._search_var = tk.StringVar(value="")
        self._selected_id: Optional[str] = None
        self._row_widgets: dict[str, dict[str, Any]] = {}
        self._row_cache: dict[str, dict[str, Any]] = {}
        self._last_footer_text = ""
        self._last_refresh_time = 0.0
        self._refresh_pending = False
        self._last_clipboard_seen = ""
        self._clipboard_prompt_open = False
        self._tray_icon: Optional[pystray.Icon] = None

        self._build_layout()
        self._build_context_menu()
        self._start_tray_icon()

        self.protocol("WM_DELETE_WINDOW", self.minimize_to_tray)

        if start_minimized:
            self.withdraw()

        self.refresh_table(force=True)
        self.after(150, self._process_ui_queue)
        self.after(500, self._periodic_refresh)
        self.after(1200, self._poll_clipboard)

    def run_on_ui(self, fn: Callable[[], None]) -> None:
        """Thread-safe marshal onto Tkinter mainloop."""
        self._ui_queue.put(fn)

    def _build_layout(self) -> None:
        # Top Toolbar
        toolbar = ctk.CTkFrame(self, corner_radius=0, height=58)
        toolbar.pack(fill="x", side="top")

        brand_lbl = ctk.CTkLabel(
            toolbar,
            text="Download Anything",
            font=ctk.CTkFont(size=18, weight="bold"),
        )
        brand_lbl.pack(side="left", padx=(16, 18), pady=12)

        ctk.CTkButton(toolbar, text="+ Add URL", width=105, command=lambda: AddDownloadDialog(self)).pack(
            side="left", padx=4, pady=12
        )
        ctk.CTkButton(
            toolbar,
            text="Media (yt-dlp)",
            width=125,
            fg_color="#0f766e",
            hover_color="#0d9488",
            text_color=("white", "white"),
            command=lambda: MediaDownloadDialog(self),
        ).pack(side="left", padx=4, pady=12)
        ctk.CTkButton(
            toolbar,
            text="Pause All",
            width=90,
            fg_color=("gray82", "gray30"),
            hover_color=("gray72", "gray40"),
            text_color=("gray10", "gray95"),
            command=self.engine.pause_all,
        ).pack(
            side="left", padx=4, pady=12
        )
        ctk.CTkButton(
            toolbar,
            text="Resume All",
            width=95,
            fg_color=("gray82", "gray30"),
            hover_color=("gray72", "gray40"),
            text_color=("gray10", "gray95"),
            command=self.engine.resume_all,
        ).pack(
            side="left", padx=4, pady=12
        )

        ctk.CTkButton(
            toolbar,
            text="Settings",
            width=90,
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            hover_color=("gray80", "gray25"),
            border_color=("gray50", "gray40"),
            command=lambda: SettingsDialog(self),
        ).pack(side="right", padx=(4, 16), pady=12)
        ctk.CTkButton(
            toolbar,
            text="Browser Ext",
            width=105,
            fg_color="transparent",
            border_width=1,
            text_color=("gray10", "gray90"),
            hover_color=("gray80", "gray25"),
            border_color=("gray50", "gray40"),
            command=lambda: ExtensionBridgeDialog(self),
        ).pack(side="right", padx=4, pady=12)

        # Filter Tabs + Search Bar
        filter_bar = ctk.CTkFrame(self, fg_color="transparent")
        filter_bar.pack(fill="x", padx=16, pady=(12, 8))

        self.tab_buttons: dict[str, ctk.CTkButton] = {}
        tabs_wrap = ctk.CTkFrame(filter_bar, fg_color="transparent")
        tabs_wrap.pack(side="left")
        for tab in TABS:
            btn = ctk.CTkButton(
                tabs_wrap,
                text=tab,
                width=96,
                height=32,
                command=lambda t=tab: self._select_tab(t),
            )
            btn.pack(side="left", padx=(0, 6))
            self.tab_buttons[tab] = btn
        self._update_tab_styles()

        search_entry = ctk.CTkEntry(
            filter_bar,
            textvariable=self._search_var,
            placeholder_text="Filter by filename or URL...",
            width=260,
        )
        search_entry.pack(side="right")
        self._search_var.trace_add("write", lambda *_: self.refresh_table(force=True))

        # Table Header
        header = ctk.CTkFrame(self, height=34, corner_radius=6)
        header.pack(fill="x", padx=16, pady=(0, 4))
        header.grid_columnconfigure(0, weight=4, minsize=240)
        header.grid_columnconfigure(1, weight=1, minsize=90)
        header.grid_columnconfigure(2, weight=3, minsize=180)
        header.grid_columnconfigure(3, weight=1, minsize=95)
        header.grid_columnconfigure(4, weight=1, minsize=85)
        header.grid_columnconfigure(5, weight=2, minsize=140)

        cols = ("Filename", "Size", "Progress", "Speed", "ETA", "Status")
        for idx, col in enumerate(cols):
            ctk.CTkLabel(
                header,
                text=col,
                font=ctk.CTkFont(size=12, weight="bold"),
                anchor="w",
            ).grid(row=0, column=idx, sticky="ew", padx=10, pady=6)

        # Scrollable Table Rows
        self.table_body = ctk.CTkScrollableFrame(self)
        self.table_body.pack(fill="both", expand=True, padx=16, pady=(0, 10))

        self.empty_label = ctk.CTkLabel(
            self.table_body,
            text="No downloads in this view yet. Click '+ Add URL' or 'Media (yt-dlp)' to start.",
            text_color=("gray40", "gray65"),
        )

        # Footer summary bar
        footer = ctk.CTkFrame(self, height=34, corner_radius=0)
        footer.pack(fill="x", side="bottom")
        self.footer_label = ctk.CTkLabel(
            footer,
            text=f"Local bridge: 127.0.0.1:{self.bridge_port} · Ready",
            font=ctk.CTkFont(size=12),
        )
        self.footer_label.pack(side="left", padx=16, pady=6)

        self.shutdown_banner_btn = ctk.CTkButton(
            footer,
            text="Cancel Pending Shutdown",
            height=24,
            fg_color="#b91c1c",
            text_color=("white", "white"),
            command=self._cancel_shutdown,
        )

    def _build_context_menu(self) -> None:
        self.ctx_menu = tk.Menu(self, tearoff=0)
        self.ctx_menu.add_command(label="Pause", command=self._ctx_pause)
        self.ctx_menu.add_command(label="Resume", command=self._ctx_resume)
        self.ctx_menu.add_separator()
        self.ctx_menu.add_command(label="Open File", command=self._ctx_open_file)
        self.ctx_menu.add_command(label="Open Folder", command=self._ctx_open_folder)
        self.ctx_menu.add_command(label="Copy URL", command=self._ctx_copy_url)
        self.ctx_menu.add_separator()
        self.ctx_menu.add_command(label="Delete Entry", command=lambda: self._ctx_delete(False))
        self.ctx_menu.add_command(label="Delete Entry + File", command=lambda: self._ctx_delete(True))

    def _select_tab(self, tab: str) -> None:
        self._current_tab = tab
        self._update_tab_styles()
        self.refresh_table(force=True)

    def _update_tab_styles(self) -> None:
        for tab, btn in self.tab_buttons.items():
            if tab == self._current_tab:
                btn.configure(fg_color="#0f766e", text_color=("white", "white"))
            else:
                btn.configure(fg_color=("gray82", "gray25"), text_color=("gray15", "gray90"))

    def refresh_table(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and (now - self._last_refresh_time < 0.5):
            self._refresh_pending = True
            return
        self._last_refresh_time = now
        self._refresh_pending = False

        tab_map = {
            "All": None,
            "Downloading": "downloading",
            "Completed": "completed",
            "Queued": "queued",
            "Failed": "failed",
        }
        items = self.db.list_downloads(tab_map[self._current_tab])
        query = self._search_var.get().strip().lower()
        if query:
            items = [
                d for d in items
                if query in d["filename"].lower() or query in d["url"].lower()
            ]

        desired_ids = [d["id"] for d in items]
        desired_set = set(desired_ids)

        # Remove only rows that no longer belong in the current view
        for did in list(self._row_widgets.keys()):
            if did not in desired_set:
                self._row_widgets[did]["frame"].destroy()
                del self._row_widgets[did]
                self._row_cache.pop(did, None)

        if not items:
            if not self.empty_label.winfo_manager():
                self.empty_label.pack(pady=48)
        else:
            if self.empty_label.winfo_manager():
                self.empty_label.pack_forget()
            for item in items:
                if item["id"] not in self._row_widgets:
                    self._create_row_widget(item)

            if list(self._row_widgets.keys()) != desired_ids:
                for did in desired_ids:
                    self._row_widgets[did]["frame"].pack_forget()
                for did in desired_ids:
                    self._row_widgets[did]["frame"].pack(fill="x", pady=3, padx=2)
                self._row_widgets = {did: self._row_widgets[did] for did in desired_ids}

        total_speed = 0.0
        active_count = 0
        for item in items:
            speed_bps, eta_s, live_bytes = self.engine.get_runtime_metrics(item["id"])
            if item["status"] == "downloading":
                active_count += 1
                total_speed += speed_bps
            self._update_row_widget(item, speed_bps, eta_s, live_bytes)

        footer_text = (
            f"Bridge 127.0.0.1:{self.bridge_port} · Active: {active_count} · Speed: {format_speed(total_speed)}"
        )
        if footer_text != self._last_footer_text:
            self._last_footer_text = footer_text
            self.footer_label.configure(text=footer_text)

    def _create_row_widget(self, item: dict[str, Any]) -> None:
        did = item["id"]
        row = ctk.CTkFrame(self.table_body, height=44, corner_radius=6)
        row.pack(fill="x", pady=3, padx=2)
        row.grid_columnconfigure(0, weight=4, minsize=240)
        row.grid_columnconfigure(1, weight=1, minsize=90)
        row.grid_columnconfigure(2, weight=3, minsize=180)
        row.grid_columnconfigure(3, weight=1, minsize=95)
        row.grid_columnconfigure(4, weight=1, minsize=85)
        row.grid_columnconfigure(5, weight=2, minsize=140)

        name_lbl = ctk.CTkLabel(row, text=item["filename"], anchor="w")
        size_lbl = ctk.CTkLabel(row, text="--", anchor="w")

        prog_wrap = ctk.CTkFrame(row, fg_color="transparent")
        prog_bar = ctk.CTkProgressBar(prog_wrap, height=10)
        prog_bar.pack(side="left", fill="x", expand=True, padx=(0, 8))
        pct_lbl = ctk.CTkLabel(prog_wrap, text="0%", width=46, anchor="e")
        pct_lbl.pack(side="right")

        speed_lbl = ctk.CTkLabel(row, text="--", anchor="w")
        eta_lbl = ctk.CTkLabel(row, text="--", anchor="w")
        status_lbl = ctk.CTkLabel(row, text=item["status"].capitalize(), anchor="w")

        name_lbl.grid(row=0, column=0, sticky="ew", padx=10, pady=8)
        size_lbl.grid(row=0, column=1, sticky="ew", padx=8, pady=8)
        prog_wrap.grid(row=0, column=2, sticky="ew", padx=8, pady=8)
        speed_lbl.grid(row=0, column=3, sticky="ew", padx=8, pady=8)
        eta_lbl.grid(row=0, column=4, sticky="ew", padx=8, pady=8)
        status_lbl.grid(row=0, column=5, sticky="ew", padx=10, pady=8)

        for widget in (row, name_lbl, size_lbl, prog_wrap, prog_bar, pct_lbl, speed_lbl, eta_lbl, status_lbl):
            widget.bind("<Button-1>", lambda _e, d=did: self._select_row(d))
            widget.bind("<Button-3>", lambda e, d=did: self._show_context_menu(e, d))
            widget.bind("<Double-Button-1>", lambda _e, d=did: self._on_double_click(d))

        self._row_widgets[did] = {
            "frame": row,
            "name": name_lbl,
            "size": size_lbl,
            "bar": prog_bar,
            "pct": pct_lbl,
            "speed": speed_lbl,
            "eta": eta_lbl,
            "status": status_lbl,
        }

    def _update_row_widget(
        self,
        item: dict[str, Any],
        speed_bps: float,
        eta_s: Optional[float],
        live_bytes: int,
    ) -> None:
        did = item["id"]
        widgets = self._row_widgets.get(did)
        if not widgets:
            return
        cache = self._row_cache.setdefault(did, {})
        total = int(item.get("total_size") or 0)
        done = max(int(item.get("downloaded_bytes") or 0), live_bytes)
        status = item["status"]

        name_val = item["filename"]
        if cache.get("name") != name_val:
            cache["name"] = name_val
            widgets["name"].configure(text=name_val)

        size_val = format_bytes(total) if total > 0 else format_bytes(done)
        if cache.get("size") != size_val:
            cache["size"] = size_val
            widgets["size"].configure(text=size_val)

        if status == "completed":
            ratio = 1.0
        elif total > 0:
            ratio = min(1.0, max(0.0, done / total))
        else:
            ratio = 0.0

        if cache.get("ratio") != ratio:
            cache["ratio"] = ratio
            widgets["bar"].set(ratio)

        pct_val = f"{int(ratio * 100)}%"
        if cache.get("pct") != pct_val:
            cache["pct"] = pct_val
            widgets["pct"].configure(text=pct_val)

        speed_val = format_speed(speed_bps) if status == "downloading" else "--"
        if cache.get("speed") != speed_val:
            cache["speed"] = speed_val
            widgets["speed"].configure(text=speed_val)

        eta_val = format_eta(eta_s) if status == "downloading" else "--"
        if cache.get("eta") != eta_val:
            cache["eta"] = eta_val
            widgets["eta"].configure(text=eta_val)

        status_text = status.capitalize()
        color: Any = ("gray20", "gray85")
        if status == "completed":
            color = ("#047857", "#10b981")
        elif status == "downloading":
            color = ("#0f766e", "#2dd4bf")
            if done == 0:
                stage = self.engine.get_stage(did)
                if stage:
                    status_text = stage
        elif status == "failed":
            color = ("#dc2626", "#f87171")
            err = (item.get("error_message") or "").strip()
            if err:
                status_text = f"Failed: {err[:32]}"
        elif status == "scheduled":
            color = ("#b45309", "#f59e0b")
            status_text = f"Scheduled ({item.get('scheduled_at', '')[11:16]})"

        if cache.get("status_text") != status_text or cache.get("color") != color:
            cache["status_text"] = status_text
            cache["color"] = color
            widgets["status"].configure(text=status_text, text_color=color)

        selected = did == self._selected_id
        if cache.get("selected") != selected:
            cache["selected"] = selected
            widgets["frame"].configure(
                border_width=1 if selected else 0,
                border_color=("#0f766e", "#14b8a6") if selected else ("gray75", "gray30"),
            )

    def _select_row(self, download_id: str) -> None:
        self._selected_id = download_id
        self.refresh_table(force=True)

    def _on_double_click(self, download_id: str) -> None:
        row = self.db.get_download(download_id)
        if row and row["status"] == "completed" and row.get("final_path"):
            p = Path(row["final_path"])
            if p.exists():
                open_path_in_os(p)

    def _show_context_menu(self, event: tk.Event[Any], download_id: str) -> None:
        self._selected_id = download_id
        self.refresh_table(force=True)
        try:
            self.ctx_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.ctx_menu.grab_release()

    def _ctx_pause(self) -> None:
        if self._selected_id:
            self.engine.pause(self._selected_id)

    def _ctx_resume(self) -> None:
        if self._selected_id:
            self.engine.start_or_resume(self._selected_id)

    def _ctx_open_file(self) -> None:
        if not self._selected_id:
            return
        row = self.db.get_download(self._selected_id)
        if row and row.get("final_path") and Path(row["final_path"]).exists():
            open_path_in_os(Path(row["final_path"]))
        else:
            messagebox.showinfo("File Unavailable", "This download has not finished yet.", parent=self)

    def _ctx_open_folder(self) -> None:
        if not self._selected_id:
            return
        row = self.db.get_download(self._selected_id)
        if not row:
            return
        final_p = Path(row["final_path"]) if row.get("final_path") else None
        if final_p and final_p.exists():
            open_path_in_os(final_p, select_in_explorer=True)
        else:
            open_path_in_os(Path(row["save_dir"]))

    def _ctx_copy_url(self) -> None:
        if not self._selected_id:
            return
        row = self.db.get_download(self._selected_id)
        if row:
            self.clipboard_clear()
            self.clipboard_append(row["url"])

    def _ctx_delete(self, remove_file: bool) -> None:
        if not self._selected_id:
            return
        self.engine.cancel(self._selected_id, delete_files=True if remove_file else False)
        if not remove_file:
            self.db.delete_download(self._selected_id)
        self._selected_id = None
        self.refresh_table(force=True)

    # ── Clipboard Monitoring ─────────────────────────────────────────────────

    def _poll_clipboard(self) -> None:
        try:
            enabled = self.db.get_setting("clipboard_monitor", "true").lower() == "true"
            if enabled and not self._clipboard_prompt_open:
                try:
                    clip = self.clipboard_get().strip()
                except tk.TclError:
                    clip = ""
                if clip and clip != self._last_clipboard_seen:
                    self._last_clipboard_seen = clip
                    if is_download_like_url(clip):
                        self._clipboard_prompt_open = True
                        if messagebox.askyesno(
                            "Download Anything — Clipboard URL Detected",
                            f"Download this copied URL?\n\n{clip[:140]}",
                            parent=self,
                        ):
                            AddDownloadDialog(self, initial_url=clip)
                        self._clipboard_prompt_open = False
        finally:
            self.after(1200, self._poll_clipboard)

    # ── System Tray & Notifications ──────────────────────────────────────────

    def _start_tray_icon(self) -> None:
        menu = pystray.Menu(
            pystray.MenuItem("Open Download Anything", lambda: self.run_on_ui(self.restore_from_tray), default=True),
            pystray.MenuItem("Pause All", lambda: self.engine.pause_all()),
            pystray.MenuItem("Resume All", lambda: self.engine.resume_all()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda: self.run_on_ui(self.quit_application)),
        )
        self._tray_icon = pystray.Icon(
            "DownloadAnything",
            self._brand_img,
            APP_NAME,
            menu,
        )
        threading.Thread(target=self._tray_icon.run, name="da-tray", daemon=True).start()

    def notify_completed(self, record: dict[str, Any]) -> None:
        if self._tray_icon:
            try:
                self._tray_icon.notify(
                    f"{record['filename']} ({format_bytes(record['total_size'])})",
                    "Download Complete — Download Anything",
                )
            except Exception:
                pass

    def show_shutdown_notice(self, message: str) -> None:
        self.shutdown_banner_btn.pack(side="right", padx=16, pady=4)
        self.footer_label.configure(text=message)

    def _cancel_shutdown(self) -> None:
        cancel_windows_shutdown()
        self.shutdown_banner_btn.pack_forget()
        self.scheduler.reset_shutdown_arm()
        self.refresh_table(force=True)

    def minimize_to_tray(self) -> None:
        self.withdraw()

    def restore_from_tray(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()

    def quit_application(self) -> None:
        if self._tray_icon:
            try:
                self._tray_icon.stop()
            except Exception:
                pass
        if self.on_quit_callback:
            self.on_quit_callback()
        self.destroy()

    def _process_ui_queue(self) -> None:
        needs_refresh = False
        try:
            while True:
                fn = self._ui_queue.get_nowait()
                if fn == self.refresh_table:
                    needs_refresh = True
                else:
                    fn()
        except queue.Empty:
            pass
        if needs_refresh:
            self.refresh_table()
        self.after(150, self._process_ui_queue)

    def _periodic_refresh(self) -> None:
        if self._refresh_pending or (time.monotonic() - self._last_refresh_time >= 0.5):
            self.refresh_table()
        self.after(500, self._periodic_refresh)
