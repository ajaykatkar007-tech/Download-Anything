"""Token-protected local HTTP bridge on 127.0.0.1 (random port) for browser extensions."""

from __future__ import annotations

import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional

from db import Database
from utils import APP_NAME, APP_VERSION, get_app_data_dir, is_valid_http_url


class LocalBridgeServer:
    """Runs an embedded HTTP API strictly on 127.0.0.1 with an OS-assigned port."""

    def __init__(
        self,
        db: Database,
        on_new_download: Callable[[dict[str, Any]], dict[str, Any]],
        on_probe_media: Optional[Callable[[dict[str, Any]], dict[str, Any]]] = None,
    ) -> None:
        self.db = db
        self.on_new_download = on_new_download
        self.on_probe_media = on_probe_media
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.port: int = 0

    def start(self) -> int:
        bridge = self

        class RequestHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                # Suppress noisy console logs in GUI/exe builds
                return

            def _send_cors_headers(self) -> None:
                origin = self.headers.get("Origin", "")
                if origin.startswith("chrome-extension://") or origin.startswith("edge-extension://"):
                    self.send_header("Access-Control-Allow-Origin", origin)
                else:
                    self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header(
                    "Access-Control-Allow-Headers",
                    "Content-Type, Authorization, X-DA-Token",
                )

            def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status_code)
                self._send_cors_headers()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _is_authorized(self) -> bool:
                expected = bridge.db.get_setting("server_token", "")
                if not expected:
                    return False
                provided = self.headers.get("X-DA-Token", "").strip()
                if not provided:
                    auth = self.headers.get("Authorization", "").strip()
                    if auth.lower().startswith("bearer "):
                        provided = auth[7:].strip()
                if not provided:
                    return False
                return hmac.compare_digest(provided, expected)

            def _read_json_body(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > 1024 * 1024:
                    raise ValueError("Invalid request body size.")
                raw = self.rfile.read(length)
                data = json.loads(raw.decode("utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("JSON object expected.")
                return data

            def do_OPTIONS(self) -> None:  # noqa: N802
                self.send_response(204)
                self._send_cors_headers()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/api/health":
                    self._send_json(
                        200,
                        {
                            "app": APP_NAME,
                            "version": APP_VERSION,
                            "status": "ok",
                            "port": bridge.port,
                        },
                    )
                    return

                if not self._is_authorized():
                    self._send_json(401, {"error": "Unauthorized. Invalid or missing token."})
                    return

                if self.path == "/api/downloads":
                    items = bridge.db.list_downloads()
                    self._send_json(200, {"downloads": items[:50]})
                    return

                self._send_json(404, {"error": "Endpoint not found."})

            def do_POST(self) -> None:  # noqa: N802
                if not self._is_authorized():
                    self._send_json(401, {"error": "Unauthorized. Invalid or missing token."})
                    return

                try:
                    payload = self._read_json_body()
                except Exception as exc:
                    self._send_json(400, {"error": f"Malformed JSON payload: {exc}"})
                    return

                if self.path == "/api/download":
                    url = str(payload.get("url") or "").strip()
                    if not is_valid_http_url(url):
                        self._send_json(400, {"error": "A valid http:// or https:// URL is required."})
                        return
                    try:
                        record = bridge.on_new_download(payload)
                        self._send_json(201, {"status": "accepted", "download": record})
                    except Exception as exc:
                        self._send_json(500, {"error": str(exc)})
                    return

                if self.path == "/api/media/probe":
                    url = str(payload.get("url") or "").strip()
                    if not is_valid_http_url(url):
                        self._send_json(400, {"error": "Valid URL required."})
                        return
                    if not bridge.on_probe_media:
                        self._send_json(501, {"error": "Media probe unavailable."})
                        return
                    try:
                        result = bridge.on_probe_media(payload)
                        self._send_json(200, result)
                    except Exception as exc:
                        self._send_json(500, {"error": str(exc)})
                    return

                self._send_json(404, {"error": "Endpoint not found."})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), RequestHandler)
        self._server.daemon_threads = True
        self.port = int(self._server.server_address[1])
        self._write_server_info()

        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="da-http-bridge",
            daemon=True,
        )
        self._thread.start()
        return self.port

    def _write_server_info(self) -> None:
        info_path: Path = get_app_data_dir() / "server_info.json"
        try:
            info_path.write_text(
                json.dumps(
                    {
                        "host": "127.0.0.1",
                        "port": self.port,
                        "url": f"http://127.0.0.1:{self.port}",
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

    def stop(self) -> None:
        if self._server:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
