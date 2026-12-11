"""Localhost HTTP + Server-Sent Events (SSE) server for the Driftweb Optimizer UI."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import queue
import secrets
import threading
from typing import Any
from urllib.parse import parse_qs, urlparse

from .controller import OptimizerController

WEB_DIR = Path(__file__).resolve().parent / "web"
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"


class _OptimizerHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], handler_cls: type[BaseHTTPRequestHandler], owner: "OptimizerServer") -> None:
        self.owner = owner
        super().__init__(server_address, handler_cls)


class _RequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress stderr HTTP request spam in production/tests
        return

    @property
    def server_owner(self) -> "OptimizerServer":
        return self.server.owner  # type: ignore[attr-defined]

    def _parsed(self) -> tuple[str, dict[str, list[str]]]:
        parsed = urlparse(self.path)
        return parsed.path, parse_qs(parsed.query)

    def _is_authorized(self, query: dict[str, list[str]]) -> bool:
        expected = self.server_owner.auth_token
        header_tok = self.headers.get("X-Auth-Token", "")
        query_tok = (query.get("t") or [""])[0]
        return secrets.compare_digest(header_tok, expected) or secrets.compare_digest(query_tok, expected)

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length_hdr = self.headers.get("Content-Length", "0")
        try:
            length = min(int(length_hdr), 1024 * 64)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            parsed = json.loads(raw.decode("utf-8"))
            return parsed if isinstance(parsed, dict) else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def do_GET(self) -> None:
        path, query = self._parsed()

        if path == "/favicon.ico":
            ico_path = ASSETS_DIR / "driftweb-optimizer.ico"
            if ico_path.exists():
                self._send_bytes(HTTPStatus.OK, "image/x-icon", ico_path.read_bytes())
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            return

        if path == "/logo.png":
            png_path = ASSETS_DIR / "driftweb-optimizer.png"
            if png_path.exists():
                self._send_bytes(HTTPStatus.OK, "image/png", png_path.read_bytes())
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            return

        if path == "/styles.css":
            css_path = WEB_DIR / "styles.css"
            self._send_bytes(HTTPStatus.OK, "text/css; charset=utf-8", css_path.read_bytes())
            return

        if path == "/app.js":
            js_path = WEB_DIR / "app.js"
            self._send_bytes(
                HTTPStatus.OK,
                "application/javascript; charset=utf-8",
                js_path.read_bytes(),
            )
            return

        if not self._is_authorized(query):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
            return

        if path == "/":
            html_path = WEB_DIR / "index.html"
            html = html_path.read_text(encoding="utf-8").replace(
                "__OPT_TOKEN__",
                self.server_owner.auth_token,
            )
            self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", html.encode("utf-8"))
            return

        if path == "/api/state":
            self._send_json(HTTPStatus.OK, self.server_owner.controller.get_state())
            return

        if path == "/api/events":
            self._handle_sse()
            return

        if path == "/api/startup":
            self._send_json(HTTPStatus.OK, self.server_owner.controller.get_startup_apps())
            return

        if path == "/api/power":
            self._send_json(HTTPStatus.OK, self.server_owner.controller.get_power_plan())
            return

        if path == "/api/health/disks":
            self._send_json(HTTPStatus.OK, self.server_owner.controller.get_disk_health())
            return

        if path == "/api/health/boot":
            self._send_json(HTTPStatus.OK, self.server_owner.controller.get_boot_report())
            return

        if path == "/api/processes/top":
            self._send_json(HTTPStatus.OK, self.server_owner.controller.get_top_ram_processes(5))
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def do_POST(self) -> None:
        path, query = self._parsed()
        if not self._is_authorized(query):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
            return

        ctrl = self.server_owner.controller

        if path == "/api/scan":
            started = ctrl.start_scan()
            self._send_json(HTTPStatus.OK, {"started": started})
            return

        if path == "/api/toggle":
            body = self._read_json_body()
            task_id = str(body.get("task_id", ""))
            enabled = bool(body.get("enabled", False))
            try:
                res = ctrl.set_toggle(task_id, enabled)
                self._send_json(HTTPStatus.OK, res)
            except KeyError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/preset":
            body = self._read_json_body()
            preset = str(body.get("preset", ""))
            try:
                res = ctrl.apply_preset(preset)
                self._send_json(HTTPStatus.OK, res)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/run":
            body = self._read_json_body()
            skip_admin = bool(body.get("skip_admin", False))
            res = ctrl.start_run(skip_admin=skip_admin)
            self._send_json(HTTPStatus.OK, res)
            return

        if path == "/api/revert":
            body = self._read_json_body()
            try:
                res = ctrl.revert_task(str(body.get("task_id", "")))
                self._send_json(HTTPStatus.OK, res)
            except KeyError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/cancel":
            cancelled = ctrl.cancel()
            self._send_json(HTTPStatus.OK, {"cancelled": cancelled})
            return

        if path == "/api/skip":
            skipped = ctrl.skip_current_task()
            self._send_json(HTTPStatus.OK, {"skipped": skipped})
            return

        if path == "/api/update/check":
            started = ctrl.check_updates_now(manual=True)
            self._send_json(HTTPStatus.OK, {"started": started})
            return

        if path == "/api/update/install":
            res = ctrl.install_pending_update()
            self._send_json(HTTPStatus.OK, res)
            return

        if path == "/api/power":
            body = self._read_json_body()
            mode = str(body.get("mode", ""))
            try:
                res = ctrl.set_power_plan(mode)
                self._send_json(HTTPStatus.OK, res)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/startup/toggle":
            body = self._read_json_body()
            name = str(body.get("name", ""))
            enabled = bool(body.get("enabled", True))
            try:
                res = ctrl.set_startup_enabled(name, enabled)
                self._send_json(HTTPStatus.OK, res)
            except KeyError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/logs/clear":
            ctrl.clear_logs()
            self._send_json(HTTPStatus.OK, {"ok": True})
            return

        if path == "/api/elevate":
            elevated = ctrl.elevate()
            self._send_json(HTTPStatus.OK, {"elevated": elevated})
            if elevated:
                threading.Timer(0.25, self.server_owner.request_shutdown).start()
            return

        if path == "/api/shutdown":
            self._send_json(HTTPStatus.OK, {"ok": True})
            self.server_owner.schedule_grace_shutdown(delay=1.5)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

    def _handle_sse(self) -> None:
        owner = self.server_owner
        ctrl = owner.controller
        sub_queue = ctrl.subscribe()
        owner.on_sse_connect()

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        try:
            while not owner.shutdown_event.is_set():
                try:
                    event_type, payload = sub_queue.get(timeout=2.0)
                    msg = (
                        f"event: {event_type}\n"
                        f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                    ).encode("utf-8")
                    self.wfile.write(msg)
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (OSError, BrokenPipeError, ConnectionResetError):
            pass
        finally:
            ctrl.unsubscribe(sub_queue)
            owner.on_sse_disconnect()


class OptimizerServer:
    """Lifecycle wrapper around the local HTTP+SSE server and auto-shutdown watchdog."""

    def __init__(
        self,
        controller: OptimizerController,
        host: str = "127.0.0.1",
        port: int = 0,
        auto_shutdown: bool = True,
    ) -> None:
        self.controller = controller
        self.auth_token = secrets.token_urlsafe(24)
        self.auto_shutdown = auto_shutdown
        self.shutdown_event = threading.Event()

        self._httpd = _OptimizerHTTPServer((host, port), _RequestHandler, self)
        self._thread: threading.Thread | None = None
        self._client_lock = threading.RLock()
        self._active_sse = 0
        self._had_client = False
        self._shutdown_timer: threading.Timer | None = None

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def app_url(self) -> str:
        return f"{self.base_url}/?t={self.auth_token}"

    def start(self) -> None:
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        if self.auto_shutdown:
            # Safety timeout if the browser window never connects
            self._shutdown_timer = threading.Timer(30.0, self._check_no_client_timeout)
            self._shutdown_timer.daemon = True
            self._shutdown_timer.start()

    def _check_no_client_timeout(self) -> None:
        with self._client_lock:
            if not self._had_client and self._active_sse == 0:
                self.request_shutdown()

    def on_sse_connect(self) -> None:
        with self._client_lock:
            self._active_sse += 1
            self._had_client = True
            if self._shutdown_timer is not None:
                self._shutdown_timer.cancel()
                self._shutdown_timer = None

    def on_sse_disconnect(self) -> None:
        if not self.auto_shutdown:
            return
        with self._client_lock:
            self._active_sse = max(0, self._active_sse - 1)
            if self._had_client and self._active_sse == 0:
                self.schedule_grace_shutdown(delay=2.0)

    def schedule_grace_shutdown(self, delay: float = 2.0) -> None:
        if not self.auto_shutdown:
            return
        with self._client_lock:
            if self._shutdown_timer is not None:
                self._shutdown_timer.cancel()
            timer = threading.Timer(delay, self._grace_check)
            timer.daemon = True
            self._shutdown_timer = timer
            timer.start()

    def _grace_check(self) -> None:
        if self.controller.is_update_busy:
            self.schedule_grace_shutdown(delay=3.0)
            return
        with self._client_lock:
            if self._active_sse == 0:
                self.request_shutdown()

    def request_shutdown(self) -> None:
        self.shutdown_event.set()

    def wait_for_shutdown(self) -> None:
        self.shutdown_event.wait()

    def stop(self) -> None:
        self.shutdown_event.set()
        with self._client_lock:
            if self._shutdown_timer is not None:
                self._shutdown_timer.cancel()
                self._shutdown_timer = None
        try:
            if self._thread is not None and self._thread.is_alive():
                self._httpd.shutdown()
            self._httpd.server_close()
        except OSError:
            pass
