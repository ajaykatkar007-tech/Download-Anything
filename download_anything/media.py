"""yt-dlp media probing, HLS/DASH stream handling, ffmpeg merging, and DRM detection."""

from __future__ import annotations

import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import yt_dlp

from utils import format_bytes, sanitize_filename

DRM_KEYWORDS = (
    "drm",
    "widevine",
    "playready",
    "fairplay",
    "protected",
    "encrypted",
    "cenc",
)


class MediaCancelledOrPaused(Exception):
    """Raised cleanly inside yt-dlp progress hook when user pauses or cancels."""


class DRMProtectedError(Exception):
    """Raised when media requires DRM decryption (never bypassed)."""


@dataclass
class MediaFormatOption:
    format_id: str
    ext: str
    resolution: str
    fps: Optional[float]
    vcodec: str
    acodec: str
    filesize: Optional[int]
    tbr: Optional[float]
    protocol: str
    note: str
    has_video: bool
    has_audio: bool

    @property
    def stream_kind(self) -> str:
        proto = self.protocol.lower()
        if "m3u8" in proto:
            return "HLS"
        if "dash" in proto or "mpd" in proto:
            return "DASH"
        if self.has_video and self.has_audio:
            return "Video+Audio"
        if self.has_video:
            return "Video Only"
        return "Audio Only"

    @property
    def size_label(self) -> str:
        return format_bytes(self.filesize) if self.filesize else "~"

    @property
    def display_label(self) -> str:
        fps_txt = f" {int(self.fps)}fps" if self.fps else ""
        rate_txt = f" · {int(self.tbr)} kbps" if self.tbr else ""
        note_txt = f" ({self.note})" if self.note else ""
        return (
            f"[{self.stream_kind}] {self.resolution}{fps_txt} · "
            f"{self.ext.upper()} · {self.size_label}{rate_txt}{note_txt}"
        )


@dataclass
class MediaProbeResult:
    url: str
    title: str
    uploader: str = ""
    duration_seconds: Optional[int] = None
    ffmpeg_available: bool = False
    is_drm: bool = False
    error_message: str = ""
    formats: list[MediaFormatOption] = field(default_factory=list)


def is_ffmpeg_available() -> Optional[str]:
    """Return path to ffmpeg executable if present on PATH or next to executable."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    local_bin = Path(__file__).resolve().parent / "ffmpeg.exe"
    if local_bin.exists():
        return str(local_bin)
    return None


def _looks_like_drm_error(message: str) -> bool:
    lower = message.lower()
    return any(kw in lower for kw in DRM_KEYWORDS)


def _build_ydl_headers(
    headers: Optional[dict[str, str]] = None,
    cookies: Optional[dict[str, str]] = None,
    user_agent: str = "",
    referer: str = "",
) -> dict[str, str]:
    merged: dict[str, str] = {}
    if headers:
        merged.update({str(k): str(v) for k, v in headers.items() if k and v is not None})
    if user_agent.strip():
        merged["User-Agent"] = user_agent.strip()
    if referer.strip():
        merged["Referer"] = referer.strip()
    if cookies:
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookies.items() if k)
        if cookie_str:
            merged["Cookie"] = cookie_str
    return merged


def probe_media(
    url: str,
    headers: Optional[dict[str, str]] = None,
    cookies: Optional[dict[str, str]] = None,
    user_agent: str = "",
    referer: str = "",
    proxy_url: str = "",
) -> MediaProbeResult:
    """Extract media metadata and downloadable formats via yt-dlp without downloading."""
    ffmpeg_path = is_ffmpeg_available()
    http_headers = _build_ydl_headers(headers, cookies, user_agent, referer)

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "socket_timeout": 15,
        "http_headers": http_headers,
    }
    if proxy_url.strip():
        ydl_opts["proxy"] = proxy_url.strip()

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as exc:
        msg = str(exc)
        if _looks_like_drm_error(msg):
            return MediaProbeResult(
                url=url,
                title="DRM-Protected Media",
                ffmpeg_available=bool(ffmpeg_path),
                is_drm=True,
                error_message=(
                    "This media stream is DRM-protected (Widevine/PlayReady/FairPlay) "
                    "and cannot be downloaded by Download Anything."
                ),
            )
        return MediaProbeResult(
            url=url,
            title="Unavailable Media",
            ffmpeg_available=bool(ffmpeg_path),
            is_drm=False,
            error_message=f"Could not extract media info: {msg}",
        )
    except Exception as exc:
        return MediaProbeResult(
            url=url,
            title="Unavailable Media",
            ffmpeg_available=bool(ffmpeg_path),
            error_message=f"Media probe error: {exc}",
        )

    if not info:
        return MediaProbeResult(
            url=url,
            title="Unavailable Media",
            ffmpeg_available=bool(ffmpeg_path),
            error_message="No media metadata returned for this URL.",
        )

    # Check explicit DRM markers in metadata
    if info.get("has_drm") or info.get("is_drm"):
        return MediaProbeResult(
            url=url,
            title=info.get("title") or "DRM-Protected Media",
            ffmpeg_available=bool(ffmpeg_path),
            is_drm=True,
            error_message=(
                "This media is protected by DRM and cannot be downloaded."
            ),
        )

    raw_formats = info.get("formats") or []
    options: list[MediaFormatOption] = []
    all_drm = bool(raw_formats)

    for fmt in raw_formats:
        if fmt.get("has_drm"):
            continue
        all_drm = False
        fmt_id = str(fmt.get("format_id") or "")
        ext = str(fmt.get("ext") or "mp4")
        vcodec = str(fmt.get("vcodec") or "none")
        acodec = str(fmt.get("acodec") or "none")
        has_video = vcodec != "none"
        has_audio = acodec != "none"
        if not has_video and not has_audio:
            continue

        width = fmt.get("width")
        height = fmt.get("height")
        if width and height:
            resolution = f"{width}x{height}"
        elif height:
            resolution = f"{height}p"
        elif has_audio and not has_video:
            abr = fmt.get("abr") or fmt.get("tbr")
            resolution = f"Audio ({int(abr)} kbps)" if abr else "Audio Only"
        else:
            resolution = str(fmt.get("resolution") or "Stream")

        filesize = fmt.get("filesize") or fmt.get("filesize_approx")
        options.append(
            MediaFormatOption(
                format_id=fmt_id,
                ext=ext,
                resolution=resolution,
                fps=fmt.get("fps"),
                vcodec=vcodec,
                acodec=acodec,
                filesize=int(filesize) if filesize else None,
                tbr=fmt.get("tbr"),
                protocol=str(fmt.get("protocol") or ""),
                note=str(fmt.get("format_note") or ""),
                has_video=has_video,
                has_audio=has_audio,
            )
        )

    if all_drm:
        return MediaProbeResult(
            url=url,
            title=info.get("title") or "DRM-Protected Media",
            ffmpeg_available=bool(ffmpeg_path),
            is_drm=True,
            error_message="All available streams for this media are DRM-protected.",
        )

    # Add recommended merged Best Quality preset at the top when ffmpeg is present
    if ffmpeg_path:
        options.insert(
            0,
            MediaFormatOption(
                format_id="bestvideo+bestaudio/best",
                ext="mp4",
                resolution="Best Quality (Auto-Merge)",
                fps=None,
                vcodec="auto",
                acodec="auto",
                filesize=None,
                tbr=None,
                protocol="auto",
                note="Merges best video + audio via ffmpeg",
                has_video=True,
                has_audio=True,
            ),
        )
    else:
        options.insert(
            0,
            MediaFormatOption(
                format_id="best",
                ext="mp4",
                resolution="Best Combined Stream",
                fps=None,
                vcodec="auto",
                acodec="auto",
                filesize=None,
                tbr=None,
                protocol="auto",
                note="Single combined stream (install ffmpeg for adaptive HD merge)",
                has_video=True,
                has_audio=True,
            ),
        )

    return MediaProbeResult(
        url=url,
        title=sanitize_filename(str(info.get("title") or "media"), fallback="media"),
        uploader=str(info.get("uploader") or ""),
        duration_seconds=info.get("duration"),
        ffmpeg_available=bool(ffmpeg_path),
        is_drm=False,
        formats=options,
    )


def download_media(
    url: str,
    format_id: str,
    output_dir: Path,
    progress_callback: Callable[[dict[str, Any]], None],
    pause_event: threading.Event,
    cancel_event: threading.Event,
    headers: Optional[dict[str, str]] = None,
    cookies: Optional[dict[str, str]] = None,
    user_agent: str = "",
    referer: str = "",
    proxy_url: str = "",
) -> Path:
    """Download video/audio/HLS/DASH streams via yt-dlp, merging via ffmpeg when available."""
    output_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg_path = is_ffmpeg_available()
    http_headers = _build_ydl_headers(headers, cookies, user_agent, referer)

    # If user picked a video-only adaptive format and ffmpeg exists, merge with bestaudio
    effective_format = format_id or ("bestvideo+bestaudio/best" if ffmpeg_path else "best")
    if (
        ffmpeg_path
        and "+" not in effective_format
        and effective_format not in {"best", "bestaudio", "bestvideo"}
    ):
        # Allow yt-dlp to try format+bestaudio fallback to format itself
        effective_format = f"{effective_format}+bestaudio/{effective_format}"

    final_paths: list[Path] = []

    def _hook(d: dict[str, Any]) -> None:
        if pause_event.is_set() or cancel_event.is_set():
            raise MediaCancelledOrPaused("Paused or cancelled by user.")
        status = d.get("status")
        if status == "downloading":
            progress_callback(
                {
                    "downloaded_bytes": d.get("downloaded_bytes") or 0,
                    "total_bytes": d.get("total_bytes") or d.get("total_bytes_estimate") or 0,
                    "speed": d.get("speed") or 0.0,
                    "eta": d.get("eta"),
                    "filename": d.get("filename") or "",
                }
            )
        elif status == "finished":
            fn = d.get("filename")
            if fn:
                final_paths.append(Path(fn))

    def _post_hook(d: dict[str, Any]) -> None:
        if d.get("status") == "finished":
            fp = d.get("info_dict", {}).get("filepath")
            if fp:
                final_paths.append(Path(fp))

    ydl_opts: dict[str, Any] = {
        "format": effective_format,
        "outtmpl": str(output_dir / "%(title).180B.%(ext)s"),
        "noplaylist": True,
        "continuedl": True,
        "retries": 5,
        "fragment_retries": 8,
        "file_access_retries": 3,
        "concurrent_fragment_downloads": 16,
        "http_chunk_size": 10 * 1024 * 1024,
        "buffersize": 1024 * 1024,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 15,
        "http_headers": http_headers,
        "progress_hooks": [_hook],
        "postprocessor_hooks": [_post_hook],
    }
    if ffmpeg_path:
        ydl_opts["ffmpeg_location"] = str(Path(ffmpeg_path).parent)
        ydl_opts["merge_output_format"] = "mp4"
    if proxy_url.strip():
        ydl_opts["proxy"] = proxy_url.strip()

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if info:
                if info.get("has_drm") or info.get("is_drm"):
                    raise DRMProtectedError(
                        "This media stream is DRM-protected and cannot be downloaded."
                    )
                prepared = ydl.prepare_filename(info)
                if prepared:
                    candidate = Path(prepared)
                    mp4_candidate = candidate.with_suffix(".mp4")
                    if mp4_candidate.exists():
                        final_paths.append(mp4_candidate)
                    elif candidate.exists():
                        final_paths.append(candidate)
    except MediaCancelledOrPaused:
        raise
    except yt_dlp.utils.DownloadError as exc:
        msg = str(exc)
        if _looks_like_drm_error(msg):
            raise DRMProtectedError(
                "This media stream is DRM-protected and cannot be downloaded."
            ) from exc
        raise RuntimeError(f"Media download failed: {msg}") from exc

    for candidate in reversed(final_paths):
        if candidate.exists():
            return candidate
    raise RuntimeError("Media download finished but output file could not be located.")
