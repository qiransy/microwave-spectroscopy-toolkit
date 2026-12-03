"""Loopback HTTP transport for the Pickett Runner desktop application."""

from functools import partial
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import secrets
import threading
from urllib.parse import parse_qs, unquote, urlsplit

from pickett_core import compat
from pickett_core.comparison import compare
from pickett_core.publication import publish, recover, writer
from pickett_core.storage import Problem, expect, read_checked, within
from pickett_core.workspace import Application, config_view


def dev_origin(value):
    if value is None:
        return None
    match = re.fullmatch(r"http://127\.0\.0\.1:([1-9]\d{0,4})", value)
    if not match or not 0 < int(match[1]) <= 65535:
        raise ValueError("PICKETT_DEV_ORIGIN must be http://127.0.0.1:<port>")
    return value


def envelope(data):
    return {"schema_version": 1, "data": data}


def encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


class LocalHTTP(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


class Service:
    def __init__(self, app=None, dist=None, development=None):
        self.development = dev_origin(development)
        self.dist = Path(dist or compat.APP_DIR / "web" / "dist").resolve()
        self.token = secrets.token_urlsafe(32)
        self.revoked = threading.Event()
        self.http = LocalHTTP(("127.0.0.1", 0), partial(Handler, self))
        self.host = "127.0.0.1:" + str(self.http.server_port)
        self.origin = "http://" + self.host
        self.app = app or Application()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.http.serve_forever, kwargs={"poll_interval": 0.1},
                                       name="pickett-http", daemon=True)
        self.thread.start()
        return self

    def close(self):
        self.revoked.set()
        self.app.close()
        if self.thread is not None:
            self.http.shutdown()
            self.thread.join()
        self.http.server_close()


class Handler(BaseHTTPRequestHandler):
    server_version = "Pickett"
    sys_version = ""
    timeout = 20

    def __init__(self, service, *args):
        self.service = service
        super().__init__(*args)

    def log_message(self, *args):
        pass

    def reply(self, status, data, content_type="application/json; charset=utf-8", headers=None):
        body = encoded(data) if isinstance(data, dict) else data
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        # pywebview constructs its exposed methods with Function() in the renderer.
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; connect-src 'self'; frame-src 'none'; frame-ancestors 'none'; "
                         "object-src 'none'; base-uri 'none'; form-action 'none'")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def body(self):
        if self.headers.get_content_type() != "application/json":
            raise Problem(415, "request.content_type")
        lens = self.headers.get_all("Content-Length", [])
        if self.headers.get("Transfer-Encoding") or len(lens) != 1 or not re.fullmatch(r"\d{1,10}", lens[0]):
            raise Problem(400, "request.invalid_length")
        size = int(lens[0])
        if size > 64 * 1024 * 1024:
            raise Problem(413, "request.too_large")
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError()
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except (ValueError, RecursionError):
            raise Problem(400, "request.invalid_json") from None

    def parse_request(self):
        if not super().parse_request():
            return False
        try:
            if self.headers.get_all("Host", []) != [self.service.host]:
                raise Problem(403, "auth.invalid_host")
            origins = self.headers.get_all("Origin", [])
            if origins and (len(origins) != 1 or origins[0] not in (self.service.origin, self.service.development)):
                raise Problem(403, "auth.invalid_origin")
            target = urlsplit(self.path)
            route = unquote(target.path)
            if target.netloc or target.scheme or not route.startswith("/"):
                raise Problem(400, "request.invalid_path")
            api = route == "/api" or route.startswith("/api/")
            if api:
                tokens = self.headers.get_all("X-Pickett-Token", [])
                if (self.service.revoked.is_set() or len(tokens) != 1
                        or not hmac.compare_digest(tokens[0].encode(), self.service.token.encode())):
                    raise Problem(401, "auth.invalid_token")
            if any(part == ".." for part in route.split("/")) or any(c in route for c in ("\\", "\x00", ":")):
                raise Problem(403, "path.outside_project")
            self.route, self.query, self.is_api = route, target.query, api
            return True
        except ValueError:
            self.reply(400, {"schema_version": 1, "error": {"code": "request.invalid_path", "params": {}}})
        except Problem as err:
            self.reply(err.status, {"schema_version": 1, "error": err.detail})
        return False

    def send_error(self, code, message=None, explain=None):
        if code == 501 and getattr(self, "is_api", False):
            self.reply(405, {"schema_version": 1, "error": {"code": "request.method", "params": {}}})
            return
        super().send_error(code, message, explain)

    def handle_request(self):
        try:
            if self.is_api:
                self.api(self.route, self.query)
            else:
                self.static(self.route)
        except Problem as err:
            self.reply(err.status, {"schema_version": 1, "error": err.detail})
        except (ConnectionError, TimeoutError):
            return
        except OSError:
            self.reply(409, {"schema_version": 1, "error": {"code": "file.unavailable", "params": {}}})
        except Exception:
            self.reply(500, {"schema_version": 1, "error": {"code": "internal.error", "params": {}}})

    do_GET = do_HEAD = do_POST = do_PATCH = do_PUT = do_DELETE = do_OPTIONS = handle_request

    def static(self, route):
        if self.command not in ("GET", "HEAD"):
            raise Problem(405, "request.method")
        root = self.service.dist
        target = within(root, root / (route.lstrip("/") or "index.html"))
        if not target.is_file() and not target.suffix and "text/html" in self.headers.get("Accept", ""):
            target = within(root, root / "index.html")
        if not target.is_file():
            raise Problem(404, "asset.not_found")
        data, _ = read_checked(root, target)
        kind = {".js": "text/javascript", ".css": "text/css", ".html": "text/html; charset=utf-8"}.get(
            target.suffix, mimetypes.guess_type(target.name)[0] or "application/octet-stream")
        self.reply(200, data, kind)

    def api(self, route, query):
        app = self.service.app
        method = self.command
        if (method, route) == ("GET", "/api/events"):
            return self.stream()
        headers = {}
        status = 200
        if (method, route) == ("GET", "/api/app/bootstrap"):
            result = app.bootstrap()
        elif (method, route) == ("PATCH", "/api/app/prefs"):
            result = app.prefs.patch(self.body())
        elif (method, route) == ("GET", "/api/app/updates"):
            status, result = app.updates.get()
            if status == 202:
                headers["Retry-After"] = "1"
        elif (method, route) == ("POST", "/api/project/open"):
            result = app.open(self.body().get("path"))
        elif route.startswith(("/api/runs/", "/api/jobs/", "/api/project/draft/")) or route in (
                "/api/runs", "/api/project/config", "/api/project/preflight"):
            empty_action = method == "POST" and route.endswith(("/publish", "/cancel"))
            no_body = self.headers.get_all("Content-Length", []) in ([], ["0"]) and not self.headers.get("Transfer-Encoding")
            body = self.body() if method in ("PUT", "POST", "PATCH") and not (empty_action and no_body) else {}
            with app.lock:
                ws = app.workspace(self.headers.get("X-Pickett-Workspace"))
                if (method, route) == ("PUT", "/api/project/config"):
                    result = ws.put_config(body)
                    ws.watch(app.events, ws.conf())
                elif (method, route) == ("POST", "/api/project/preflight"):
                    result = ws.preflight(app.executables())
                elif (method, route) == ("GET", "/api/runs"):
                    result = ws.history.listing()
                elif (method, route) == ("POST", "/api/jobs/run"):
                    prefs = app.prefs.read()
                    conf = ws.conf(prefs)
                    result = app.jobs.start(ws, body, conf, config_view(conf), app.executables(), app.prefs.view(prefs)["lang"])
                    status = 202
                elif (match := re.fullmatch(r"/api/jobs/([^/]+)(/cancel)?", route)) and (
                        (method == "GET" and not match[2]) or (method == "POST" and match[2])):
                    expect(not body, "body")
                    result = app.jobs.get(ws, match[1], cancel=bool(match[2]))
                    if match[2] and result["state"] == "cancelling":
                        status = 202
                elif (method, route) == ("POST", "/api/runs/compare"):
                    result = compare(ws.history, body, app.prefs.view(app.prefs.read())["lang"])
                elif match := re.fullmatch(r"/api/runs/([^/]+)/(reuse|publish|meta)", route):
                    if method == "POST" and match[2] == "reuse":
                        result = ws.reuse(match[1], body)
                        ws.watch(app.events, ws.conf())
                    elif method == "POST" and match[2] == "publish":
                        expect(not body, "body")
                        with writer(ws.root):
                            recover(ws.history)
                            result = publish(ws.history, match[1])
                    elif method == "PATCH" and match[2] == "meta":
                        result = ws.history.annotate(match[1], body)
                    else:
                        raise Problem(405, "request.method")
                elif route.startswith("/api/project/draft/") and method in ("GET", "PUT", "DELETE"):
                    result, headers["ETag"] = ws.draft(route.removeprefix("/api/project/draft/"), method, body,
                                                       self.headers.get("If-Match"))
                elif method == "GET" and (match := re.fullmatch(r"/api/runs/([^/]+)(/export-text)?", route)):
                    if match[2]:
                        lang = parse_qs(query, keep_blank_values=True).get("lang", [app.prefs.view(app.prefs.read())["lang"]])
                        if len(lang) != 1 or lang[0] not in compat.SUPPORTED_LANGS:
                            raise Problem(422, "request.invalid_field", field="lang")
                        report = ws.history.detail(match[1], lang[0])
                        return self.reply(200, report.encode("utf-8"), "text/plain; charset=utf-8")
                    result = ws.history.detail(match[1])
                else:
                    raise Problem(404, "route.not_found")
        else:
            raise Problem(404, "route.not_found")
        self.reply(status, envelope(result), headers=headers)

    def stream(self):
        events = self.service.app.events
        cursor = events.cursor(self.headers.get("Last-Event-ID"))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while not events.closed:
                frames = events.after(cursor)
                if not frames:
                    self.wfile.write(b": heartbeat\n\n")
                for frame in frames:
                    prefix = f"id: {frame['seq']}\nevent: {frame['type']}\ndata: ".encode("ascii")
                    self.wfile.write(prefix + encoded(frame) + b"\n\n")
                    cursor = frame["seq"]
                self.wfile.flush()
        except (OSError, Problem):
            pass
