"""Windows Edge WebView2 entry point for Pickett Runner V2."""

from contextlib import contextmanager
from functools import wraps
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
import webbrowser

from pickett_core import compat
from pickett_core.storage import Problem, atomic_write, expect, within
from pickett_core.workspace import Application
from server import Service, dev_origin, envelope


@contextmanager
def vite(service):
    origin = service.development
    if origin is None:
        if not (service.dist / "index.html").is_file():
            raise RuntimeError("Missing web/dist/index.html. Build the frontend in web/ first.")
        yield None
        return
    web_dir = compat.APP_DIR / "web"
    entry = web_dir / "node_modules" / "vite" / "bin" / "vite.js"
    node = shutil.which("node")
    if not node or not entry.is_file():
        raise RuntimeError("Vite requires Node.js and the installed dependencies in web/.")
    env = {**os.environ, "PICKETT_DEV_ORIGIN": origin, "PICKETT_API_ORIGIN": service.origin, "NO_COLOR": "1"}
    env.pop("FORCE_COLOR", None)
    p = subprocess.Popen([node, str(entry), "--clearScreen", "false"], cwd=web_dir, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                         errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    ready = threading.Event()

    def listen():
        for line in p.stdout:
            clean = re.sub(r"\x1b\[[0-9;]*m", "", line)
            if re.search(r"Local:\s*" + re.escape(origin) + r"/?\s*$", clean):
                ready.set()
    reader = threading.Thread(target=listen, daemon=True, name="vite-output")
    reader.start()
    try:
        deadline = time.monotonic() + 25
        while not ready.wait(0.1):
            if p.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("Vite did not start on the configured port. Check the port and web/ dependencies.")
        if p.poll() is not None:
            raise RuntimeError("Vite exited during startup.")
        yield p
    finally:
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=4)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        reader.join(timeout=2)
        p.stdout.close()


def same_origin(url, origin):
    try:
        parts = urlsplit(str(url))
        return not parts.username and not parts.password and f"{parts.scheme}://{parts.netloc}" == origin
    except ValueError:
        return False


def native_call(fn):
    @wraps(fn)
    def wrapped(self, *args, **kwargs):
        try:
            if not self.guarded.is_set() or not same_origin(self.window.get_current_url(), self.origin):
                raise Problem(403, "bridge.untrusted")
            if self.child and self.child.poll() is not None:
                raise Problem(409, "bridge.dev_closed")
            if args and not isinstance(args[0], dict):
                raise Problem(422, "request.invalid_field", field="args")
            return envelope(fn(self, *args, **kwargs))
        except Problem as error:
            return {"schema_version": 1, "error": error.detail}
        except (OSError, ValueError, TypeError, KeyError):
            return {"schema_version": 1, "error": {"code": "native.unavailable", "params": {}}}
    return wrapped


class Bridge:
    def __init__(self, service, window, child, dialogs):
        self.service = service
        self.window = window
        self.child = child
        self.origin = service.development or service.origin
        self.dialogs = dialogs
        self.guarded = threading.Event()

    @native_call
    def get_session(self):
        return {"api_base": "/api", "token": self.service.token}

    @native_call
    def choose_project(self):
        chosen = self.window.create_file_dialog(self.dialogs.FOLDER)
        if chosen:
            return {"path": self.service.app.grant_project(chosen[0])}

    @native_call
    def choose_input(self, args):
        app = self.service.app
        kind = args.get("kind")
        expect(kind in compat.FILE_KEYS, "kind")
        with app.lock:
            start = str(app.workspace(args.get("workspace_id")).root)
        chosen = self.window.create_file_dialog(self.dialogs.OPEN, directory=start,
                                                file_types=(f"{kind.upper()} (*.{kind})", "All files (*.*)"))
        if chosen:
            with app.lock:
                ws = app.workspace(args.get("workspace_id"))
                return {"path": ws.choose_input(kind, chosen[0])}

    @native_call
    def save_text(self, args):
        name, text = args.get("suggested_name"), args.get("text")
        expect(isinstance(name, str) and Path(name).name == name and Path(name).suffix.lower() == ".txt",
               "suggested_name")
        expect(isinstance(text, str), "text")
        chosen = self.window.create_file_dialog(self.dialogs.SAVE, save_filename=name, file_types=("Text (*.txt)",))
        if chosen:
            path = Path(chosen if isinstance(chosen, str) else chosen[0])
            expect(path.suffix.lower() == ".txt", "path")
            atomic_write(path, text.encode("utf-8"))
            return {"saved": True}

    @native_call
    def open_artifact(self, args):
        app = self.service.app
        action, rid = args.get("action"), args.get("run_id")
        with app.lock:
            ws = app.workspace(args.get("workspace_id"))
            if action in ("open_project_dir", "reveal_current_cat"):
                expect(rid is None, "run_id")
                target = within(ws.root, ws.root if action == "open_project_dir" else ws.root / "current.cat")
            elif action in ("open_fit", "reveal_run_cat", "open_run_dir"):
                expect(isinstance(rid, str), "run_id")
                run = ws.history.lookup(rid)
                if action == "open_run_dir":
                    target = within(ws.root, run.folder)
                elif action == "open_fit":
                    target = run.artifact("fit", "model.fit")
                else:
                    target = run.artifact("predict", "model.cat")
            else:
                raise Problem(422, "request.invalid_field", field="action")
            directory = action in ("open_project_dir", "open_run_dir")
            if not (target.is_dir() if directory else target.is_file()):
                raise Problem(404, "artifact.not_found")
            system = Path(os.environ["SystemRoot"])
            if action == "open_fit":
                command = [system / "System32" / "notepad.exe", target]
            elif directory:
                command = [system / "explorer.exe", target]
            else:
                command = [system / "explorer.exe", "/select,", target]
            subprocess.Popen(command)
            return {"opened": True}

    def install_guard(self):
        control = self.window.native.webview

        def navigating(sender, args):
            if not same_origin(args.Uri, self.origin):
                args.Cancel = True

        def frame_navigation(sender, args):
            args.Cancel = True

        def popup(sender, args):
            args.Handled = True
            url = compat.validate_release_url(str(args.Uri))
            if url and args.IsUserInitiated and not same_origin(url, self.origin):
                webbrowser.open(url)

        def initialized(sender, args):
            if args is not None and not args.IsSuccess:
                return
            core = control.CoreWebView2
            core.FrameNavigationStarting += frame_navigation
            core.NewWindowRequested -= self.window.native.browser.on_new_window_request
            core.NewWindowRequested += popup
            self.guarded.set()

        control.NavigationStarting += navigating
        if control.CoreWebView2 is None:
            control.CoreWebView2InitializationCompleted += initialized
        else:
            initialized(control, None)


def run():
    if sys.platform != "win32":
        raise RuntimeError("The desktop shell requires Windows Edge WebView2.")
    import webview

    origin = None if getattr(sys, "frozen", False) else dev_origin(os.environ.get("PICKETT_DEV_ORIGIN"))
    service = Service(Application(native=True), development=origin)
    try:
        service.start()
        with vite(service) as child:
            geometry = service.app.prefs.view(service.app.prefs.read())["geometry"] or ""
            bounds = {"width": 1180, "height": 800}
            saved = re.fullmatch(r"(\d{1,5})x(\d{1,5})(?:([+-]\d{1,6})([+-]\d{1,6}))?", geometry)
            if saved:
                bounds.update(width=max(760, int(saved[1])), height=max(520, int(saved[2])))
                if saved[3]:
                    bounds.update(x=int(saved[3]), y=int(saved[4]))
            window = webview.create_window("Pickett Runner", origin or service.origin, **bounds, min_size=(760, 520))
            bridge = Bridge(service, window, child, webview.FileDialog)
            window.expose(bridge.get_session, bridge.choose_project, bridge.choose_input,
                          bridge.save_text, bridge.open_artifact)
            window.events.before_show += bridge.install_guard
            webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
            closing = threading.Event()
            if child is not None:
                def dev_stopped():
                    child.wait()
                    if not closing.is_set():
                        service.revoked.set()
                        service.app.events.close()
                        window.destroy()
                threading.Thread(target=dev_stopped, daemon=True, name="vite-lifetime").start()
            try:
                webview.start(gui="edgechromium", http_server=False)
            finally:
                closing.set()
    finally:
        service.close()


if __name__ == "__main__":
    try:
        run()
    except ImportError:
        sys.exit("Install the desktop dependency with: python -m pip install -r requirements-desktop.txt")
    except (RuntimeError, ValueError) as error:
        sys.exit(str(error))
