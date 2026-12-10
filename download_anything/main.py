"""Application entrypoint wiring Database, DownloadEngine, Scheduler, HTTP Bridge, and GUI."""

from __future__ import annotations

import argparse
from typing import Any

from db import Database
from engine import DownloadEngine
from media import probe_media
from scheduler import DownloadScheduler
from server import LocalBridgeServer
from ui import DownloadAnythingApp
from utils import sanitize_filename


def main() -> None:
    parser = argparse.ArgumentParser(description="Download Anything desktop download manager")
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="Start minimized to the Windows system tray",
    )
    args = parser.parse_args()

    db = Database()
    app_holder: list[DownloadAnythingApp] = []

    def _on_update(_download_id: str) -> None:
        if app_holder:
            app_holder[0].run_on_ui(app_holder[0].refresh_table)

    def _on_complete(record: dict[str, Any]) -> None:
        if app_holder:
            app_holder[0].run_on_ui(lambda r=record: app_holder[0].notify_completed(r))

    scheduler_holder: list[DownloadScheduler] = []

    def _on_queue_idle() -> None:
        if scheduler_holder:
            scheduler_holder[0].handle_queue_idle()

    engine = DownloadEngine(
        db=db,
        on_update=_on_update,
        on_complete=_on_complete,
        on_queue_idle=_on_queue_idle,
    )

    def _on_shutdown_pending(msg: str) -> None:
        if app_holder:
            app_holder[0].run_on_ui(lambda m=msg: app_holder[0].show_shutdown_notice(m))

    scheduler = DownloadScheduler(
        db=db,
        engine=engine,
        on_shutdown_pending=_on_shutdown_pending,
    )
    scheduler_holder.append(scheduler)

    def _handle_external_download(payload: dict[str, Any]) -> dict[str, Any]:
        url = str(payload.get("url") or "").strip()
        filename = payload.get("filename")
        if filename:
            filename = sanitize_filename(str(filename))
        cookies = payload.get("cookies") if isinstance(payload.get("cookies"), dict) else {}
        headers = payload.get("headers") if isinstance(payload.get("headers"), dict) else {}
        is_media = bool(payload.get("is_media_hint", False))
        scheduler.reset_shutdown_arm()

        return engine.add_download(
            url=url,
            filename=filename,
            headers=headers,
            cookies=cookies,
            user_agent=str(payload.get("user_agent") or ""),
            referer=str(payload.get("referer") or ""),
            is_media=is_media,
            media_format_id="bestvideo+bestaudio/best" if is_media else "",
            start_immediately=True,
        )

    def _handle_probe_media(payload: dict[str, Any]) -> dict[str, Any]:
        res = probe_media(
            url=str(payload.get("url") or "").strip(),
            headers=payload.get("headers") if isinstance(payload.get("headers"), dict) else None,
            cookies=payload.get("cookies") if isinstance(payload.get("cookies"), dict) else None,
            user_agent=str(payload.get("user_agent") or ""),
            referer=str(payload.get("referer") or ""),
            proxy_url=db.get_setting("proxy_url", ""),
        )
        return {
            "url": res.url,
            "title": res.title,
            "is_drm": res.is_drm,
            "error_message": res.error_message,
            "ffmpeg_available": res.ffmpeg_available,
            "formats": [
                {
                    "format_id": f.format_id,
                    "ext": f.ext,
                    "resolution": f.resolution,
                    "filesize": f.filesize,
                    "stream_kind": f.stream_kind,
                }
                for f in res.formats
            ],
        }

    bridge = LocalBridgeServer(
        db=db,
        on_new_download=_handle_external_download,
        on_probe_media=_handle_probe_media,
    )
    port = bridge.start()
    scheduler.start()

    def _cleanup() -> None:
        bridge.stop()
        scheduler.stop()
        engine.shutdown()
        db.close()

    app = DownloadAnythingApp(
        db=db,
        engine=engine,
        scheduler=scheduler,
        bridge_port=port,
        start_minimized=args.minimized,
        on_quit_callback=_cleanup,
    )
    app_holder.append(app)
    engine.process_queue()
    app.mainloop()


if __name__ == "__main__":
    main()
