import codecs
import hashlib
import http.client
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pickett_core import compat
from pickett_core.events import Events
from pickett_core.formats import encode_edit
from pickett_core.storage import Problem
from pickett_core.workspace import Application
from server import Service

FIX = json.loads((ROOT / "docs/v2-phase1.examples.json").read_text("utf-8"))
PAR = FIX["responses"]["draft_par"]["data"]["text"]
LIN = FIX["responses"]["draft_lin"]["data"]["text"]
INT = FIX["responses"]["draft_int"]["data"]["text"]


class HTTPFixture(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base / "project"
        self.project.mkdir()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        for exe in ("spfit.exe", "spcat.exe"):
            (self.bin / exe).touch()
        self.prefs = self.base / "prefs"
        self.app = Application(self.prefs, bindir=self.bin, interval=0.04)
        self.server = Service(self.app).start()
        self.addCleanup(self.server.close)
        self.wid = ""
        self.project_path = self.app.grant_project(self.project)
        self.open()
        self.paths = {k: str(self.project / ("model." + k)) for k in compat.FILE_KEYS}
        for k, data in (("par", PAR), ("lin", LIN), ("int", INT)):
            Path(self.paths[k]).write_bytes(data.encode("utf-8"))
        cfg = dict(FIX["requests"]["project_config"], paths=self.paths)
        self.assertEqual(self.call("PUT", "/api/project/config", cfg)[0], 200)

    def conn(self):
        return http.client.HTTPConnection("127.0.0.1", self.server.http.server_port, timeout=4)

    def call(self, method, url, body=None, headers=None):
        h = {"X-Pickett-Token": self.server.token, "X-Pickett-Workspace": self.wid}
        raw = None
        if body is not None:
            h["Content-Type"] = "application/json"
            raw = json.dumps(body).encode()
        h.update(headers or {})
        conn = self.conn()
        try:
            conn.request(method, url, raw, h)
            resp = conn.getresponse()
            data = resp.read()
            if "application/json" in resp.getheader("content-type", ""):
                data = json.loads(data)
                self.assertEqual(data["schema_version"], 1)
            return resp.status, data, dict(resp.getheaders())
        finally:
            conn.close()

    def open(self):
        status, body, _ = self.call("POST", "/api/project/open", {"path": self.project_path})
        self.assertEqual(status, 200, body)
        self.wid = body["data"]["workspace_id"]

    def run_folder(self, folder="runs/001_first", filename="run.json", **kwargs):
        path = self.project / folder
        path.mkdir(parents=True)
        data = dict(mode="拟合并更新预测谱", status="完成", time="2026-01-01T09:00:00",
                    sources={"lin": self.paths["lin"]}, fit_ok=True, lines=1, rms="0.001D0", norm="0.1",
                    note="test", residuals=[["1", "1 0", "10000.001", "10000.000", "0.001", "0.010"]],
                    parameters="old fit", alerts=[], **kwargs)
        (path / filename).write_text(json.dumps(data), "utf-8-sig")
        return path, data


class Phase1Tests(HTTPFixture):
    def test_bootstrap_static_and_auth(self):
        status, body, headers = self.call("GET", "/api/app/bootstrap")
        self.assertEqual(status, 200)
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        expected = FIX["responses"]["bootstrap"]["data"]
        self.assertEqual(set(body["data"]), set(expected))
        actual = set(body["data"]["capabilities"])
        self.assertTrue({k for k in expected["capabilities"] if not k.startswith("native.")} <= actual)
        self.assertFalse(any(k.startswith("native.") for k in actual))
        for header, code in (({"Host": "localhost"}, 403), ({"Origin": "https://example.org"}, 403),
                             ({"X-Pickett-Token": ""}, 401)):
            self.assertEqual(self.call("GET", "/api/events", headers=header)[0], code)
        self.assertEqual(self.call("GET", "/", headers={"Host": "localhost"})[0], 403)
        self.assertEqual(self.call("TRACE", "/api/app/bootstrap", headers={"X-Pickett-Token": ""})[0], 401)
        self.assertEqual(self.call("TRACE", "/api/app/bootstrap")[0], 405)
        self.assertEqual(self.call("GET", "/missing.js", headers={"Accept": "text/html"})[0], 404)
        self.assertEqual(self.call("GET", "/api/no-such", headers={"Accept": "text/html"})[0], 404)
        # Static asset behavior uses a temporary build so a fresh backend checkout can run this suite.
        self.server.dist = self.base / "dist"
        self.server.dist.mkdir()
        (self.server.dist / "index.html").write_bytes(b"<html>test</html>")
        self.assertEqual(self.call("GET", "/history", headers={"Accept": "text/html"})[1], b"<html>test</html>")
        self.assertEqual(self.call("GET", "/%2e%2e/model.lin")[0], 403)

    def test_project_authority_and_stale_workspace(self):
        other = self.base / "other"
        other.mkdir()
        self.call("PATCH", "/api/app/prefs", {"recent_projects": [str(other)]})
        self.assertEqual(self.call("POST", "/api/project/open", {"path": str(other)})[0], 403)
        old = self.wid
        self.open()
        self.assertNotEqual(self.wid, old)
        for verb, path in (("GET", "/api/runs"), ("DELETE", "/api/project/draft/par")):
            self.assertEqual(self.call(verb, path, headers={"X-Pickett-Workspace": old})[1]["error"]["code"], "workspace.stale")

    def test_draft_conflicts_reload_and_source_bytes(self):
        path = "/api/project/draft/par"
        source = Path(self.paths["par"])
        source.write_bytes(codecs.BOM_UTF8 + PAR.encode())
        s, draft, h = self.call("GET", path)
        self.assertEqual(draft["data"]["parsed"], FIX["responses"]["draft_par"]["data"]["parsed"])
        self.assertEqual(s, 200)
        self.assertTrue(h["ETag"].startswith('"'))
        self.assertEqual(self.call("PUT", path, {"text": "a"})[0], 428)
        text = PAR.replace("5000.", "4999.").replace("\r\n", "\n")
        s, draft, new = self.call("PUT", path, {"text": text}, {"If-Match": h["ETag"]})
        self.assertEqual(s, 200, draft)
        self.assertTrue(draft["data"]["is_edited"])
        conf = self.app.prefs.read()["projects"][self.project_path]
        self.assertEqual(bytes.fromhex(conf["draft"]["edits"]["par"]["hex"]),
                         codecs.BOM_UTF8 + PAR.replace("5000.", "4999.").encode())
        self.assertEqual(self.call("DELETE", path, headers={"If-Match": h["ETag"]})[0], 412)
        source.write_bytes((PAR + "/ external").encode())
        self.assertEqual(self.call("DELETE", path, headers={"If-Match": new["ETag"]})[0], 412)
        self.open()
        _, loaded, tag = self.call("GET", path)
        self.assertTrue(loaded["data"]["is_edited"])
        s, restored, _ = self.call("DELETE", path, headers={"If-Match": tag["ETag"]})
        self.assertEqual(s, 200)
        self.assertFalse(restored["data"]["is_edited"])
        self.assertEqual(restored["data"]["text"], PAR + "/ external")
        self.assertEqual(source.read_bytes(), (PAR + "/ external").encode())

    def test_concurrent_draft_writers(self):
        url = "/api/project/draft/lin"
        etag = self.call("GET", url)[2]["ETag"]
        responses = []
        def save(text):
            responses.append(self.call("PUT", url, {"text": text}, {"If-Match": etag})[0])
        workers = [threading.Thread(target=save, args=(x,)) for x in ("first", "second")]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        self.assertEqual(sorted(responses), [200, 412])
        self.assertEqual(Path(self.paths["lin"]).read_bytes(), LIN.encode())

    def test_history_preflight_and_export(self):
        folder, meta = self.run_folder(published=True)
        self.run_folder("运行记录/001_first", "run.json")
        (folder / "input").mkdir()
        (folder / "input" / "model.lin").write_bytes(LIN.encode().splitlines(keepends=True)[0])
        (folder / "predict").mkdir()
        (folder / "predict" / "model.cat").write_bytes(b"old cat")
        cat = self.project / "current.cat"
        cat.write_bytes(b"old cat")
        # The most recent successful fit by v1's sort order must actually have a LIN snapshot.
        second = self.project / "运行记录" / "001_first" / "run.json"
        alt = json.loads(second.read_text("utf-8-sig"))
        alt["time"] = "2020-01-01"
        second.write_text(json.dumps(alt), "utf-8")
        _, result, _ = self.call("GET", "/api/runs")
        result = result["data"]
        self.assertEqual(len({r["run_id"] for r in result["items"]}), 2)
        self.assertTrue(all("residuals" not in r for r in result["items"]))
        self.assertEqual(result["publish_state"], "matched")
        rid = result["current_published_run_id"]
        _, detail, _ = self.call("GET", "/api/runs/" + rid)
        self.assertEqual(len(detail["data"]["residuals"]), 1)
        self.assertEqual(detail["data"]["summary"]["rms_khz"], 1.0)
        spec = importlib.util.spec_from_file_location("pickett_v1_report", ROOT / "pickett_runner.py")
        v1 = importlib.util.module_from_spec(spec)
        # The reference formatter is pure; its legacy module also declares the Tk window.
        with patch.dict(sys.modules, tkinter=Mock()):
            spec.loader.exec_module(v1)
        for lang in ("zh", "en"):
            code, data, header = self.call("GET", "/api/runs/" + rid + "/export-text?lang=" + lang)
            self.assertEqual(code, 200)
            self.assertEqual(data.decode(), v1.describe(folder, meta, lang))
        cat.write_bytes(b"external")
        self.assertEqual(self.call("GET", "/api/runs")[1]["data"]["publish_state"], "unmatched")
        status, pre, _ = self.call("POST", "/api/project/preflight", {})
        pre = pre["data"]
        self.assertEqual(status, 200)
        self.assertTrue(pre["can_run"])
        self.assertTrue(pre["requires_duplicate_confirmation"])
        self.assertEqual(pre["lin"]["previous_line_count"], 1)
        self.assertEqual(pre["lin"]["duplicates"][0]["line_nos"], [1, 2])
        self.assertEqual(pre["par"]["capacity_info"], {"old": 1, "new": 2, "required": 2})
        self.assertEqual(pre["int"], {"fend": 20, "fqlim": 300, "temp": 300})

    def test_file_identity_mismatch(self):
        cat = self.project / "current.cat"
        cat.write_bytes(b"same")
        sid = cat.stat()
        self.run_folder(published=True, cat_sha256=hashlib.sha256(b"same").hexdigest(),
                        cat_file_id=[sid.st_dev, sid.st_ino])
        self.assertEqual(self.call("GET", "/api/runs")[1]["data"]["publish_state"], "matched")
        temp = self.project / "replacement"
        temp.write_bytes(b"same")
        os.replace(temp, cat)
        if sid.st_ino and sid.st_ino != cat.stat().st_ino:
            self.assertEqual(self.call("GET", "/api/runs")[1]["data"]["publish_state"], "unmatched")

    def test_archive_junction_cannot_leave_project(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "run.json").write_text(json.dumps({"mode":"fit_only", "status":"done", "time":"2026", "sources":{}}))
        archive = self.project / "runs"
        archive.mkdir()
        link = archive / "002_outside"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
        result = self.call("GET", "/api/runs")
        self.assertEqual(result[1]["data"]["items"], [])
        config = dict(FIX["requests"]["project_config"], paths=dict(self.paths, par=str(link / "run.json")))
        self.assertEqual(self.call("PUT", "/api/project/config", config)[0], 403)
        self.assertEqual(self.call("GET", "/api/runs/unknown-id")[0], 404)

    def test_history_second_scan_keeps_only_summaries(self):
        self.run_folder()
        history = self.app.active.history
        first = history.listing()
        self.open()
        self.assertIs(self.app.active.history, history)
        with patch("pickett_core.history.read_checked", side_effect=AssertionError("metadata reread")):
            self.assertEqual(history.listing(), first)
        self.assertNotIn("residuals", next(iter(history.cache.values())).meta)

    def test_cursor_window_and_offline_updates(self):
        queue = Events(capacity=2)
        for i in range(4):
            queue.send("file.changed", "test", {"n": i})
        with self.assertRaises(Problem) as e:
            queue.cursor("1")
        self.assertEqual(e.exception.detail["params"], {"oldest_seq":3})
        self.assertEqual([f["seq"] for f in queue.after(queue.cursor("2"), 0)], [3,4])
        def offline():
            raise OSError("offline")
        self.app.updates.fetch = offline
        self.assertEqual(self.call("GET", "/api/app/updates")[0], 202)
        for _ in range(50):
            status, data, _ = self.call("GET", "/api/app/updates")
            if status == 200:
                break
            time.sleep(0.01)
        self.assertEqual(data["data"]["state"], "offline")

    def test_external_import_and_path_guard(self):
        outside = self.base / "external.lin"
        outside.write_bytes(LIN.encode())
        cfg = dict(FIX["requests"]["project_config"], paths=dict(self.paths, lin=str(outside)))
        self.assertEqual(self.call("PUT", "/api/project/config", cfg)[0], 403)
        self.app.active.choose_input("lin", outside)
        self.assertEqual(self.call("PUT", "/api/project/config", cfg)[0], 200)
        self.assertEqual(self.call("GET", "/api/project/draft/lin")[1]["data"]["text"], LIN)
        outside.write_bytes((LIN + "\n").encode())
        self.assertEqual(self.call("GET", "/api/project/draft/lin")[1]["data"]["text"], LIN + "\n")
        mirror = next((self.project / ".pickett-v2").rglob("model.lin"))
        self.assertEqual(mirror.read_bytes(), outside.read_bytes())

    def test_legacy_gb_draft_survives_an_ascii_only_save(self):
        source = Path(self.paths["par"])
        source.write_bytes(PAR.replace("Demo model", "原始数据").encode("gb18030"))
        with self.app.prefs.edit() as prefs:
            conf = self.app.active.conf(prefs)
            conf.update(mode="只拟合", nq=0, qn_choice=5)
            conf["draft"] = {"note": "旧备注", "edits": {"par": {
                "path": str(source), "hex": PAR.replace("Demo model", "旧草稿").encode("gb18030").hex()}}}
        self.open()
        cfg = self.app.active.view(self.app.active.conf())["config"]
        self.assertEqual((cfg["mode_id"], cfg["check_qn"], cfg["nq"], cfg["note"]), ("fit_only", False, 5, "旧备注"))
        url = "/api/project/draft/par"
        status, data, h = self.call("GET", url)
        self.assertEqual(status, 200)
        self.assertIn("旧草稿", data["data"]["text"])
        _, data, h = self.call("PUT", url, {"text": PAR}, {"If-Match": h["ETag"]})
        self.assertEqual(data["data"]["encoding"], "gb18030")
        self.open()
        _, _, h = self.call("GET", url)
        changed = PAR.replace("Demo model", "新备注")
        _, data, _ = self.call("PUT", url, {"text": changed}, {"If-Match": h["ETag"]})
        self.assertEqual(data["data"]["text"], changed)
        raw = self.app.active.conf()["draft"]["edits"]["par"]["hex"]
        self.assertEqual(bytes.fromhex(raw), changed.encode("gb18030"))

    def test_native_bridge_selection_save_and_fixed_actions(self):
        from desktop import Bridge
        from types import SimpleNamespace
        window = Mock()
        window.get_current_url.return_value = self.server.origin + "/"
        bridge = Bridge(self.server, window, None, SimpleNamespace(FOLDER=1, OPEN=2, SAVE=3))
        self.assertEqual(bridge.get_session()["error"]["code"], "bridge.untrusted")
        bridge.guarded.set()
        window.create_file_dialog.return_value = None
        self.assertIsNone(bridge.choose_project()["data"])
        window.create_file_dialog.return_value = [str(self.project)]
        self.assertEqual(bridge.choose_project()["data"]["path"], str(self.project))
        window.create_file_dialog.return_value = [self.paths["lin"]]
        self.assertEqual(bridge.choose_input({"kind":"lin","workspace_id":self.wid})["data"]["path"], self.paths["lin"])
        out = self.base / "export.txt"
        window.create_file_dialog.return_value = str(out)
        self.assertEqual(bridge.save_text({"suggested_name":"report.txt","text":"报告"})["data"], {"saved":True})
        self.assertEqual(out.read_text("utf-8"), "报告")
        run, _ = self.run_folder()
        (run / "fit").mkdir()
        fit = run / "fit" / "model.fit"
        fit.write_text("FIT COMPLETE")
        rid = self.app.active.history.listing()["items"][0]["run_id"]
        args = {"action":"open_fit","workspace_id":self.wid,"run_id":rid}
        with patch.dict(os.environ, SystemRoot="C:/Windows"), patch("desktop.subprocess.Popen") as launch:
            self.assertTrue(bridge.open_artifact(args)["data"]["opened"])
            cmd = launch.call_args.args[0]
            self.assertEqual((cmd[0].name, cmd[1]), ("notepad.exe",fit))
            self.assertEqual(bridge.open_artifact(dict(args,run_id="unknown"))["error"]["code"], "run.not_found")
        window.get_current_url.return_value = "https://example.org/"
        self.assertEqual(bridge.choose_project()["error"]["code"], "bridge.untrusted")

    def test_sse_watch_replay_and_shutdown(self):
        conn = self.conn()
        self.addCleanup(conn.close)
        conn.request("GET", "/api/events", headers={"X-Pickett-Token": self.server.token})
        response = conn.getresponse()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.readline(), b": connected\n")
        response.readline()
        (self.project / "current.cat").write_bytes(b"a")
        self.assertEqual(response.readline(), b"id: 1\n")
        self.assertEqual(response.readline(), b"event: file.changed\n")
        obj = json.loads(response.readline()[6:])
        self.assertEqual(obj["data"], {"workspace_id": self.wid, "kind": "current_cat", "change": "created"})
        response.close()
        conn.close()
        replay = self.conn()
        self.addCleanup(replay.close)
        replay.request("GET", "/api/events", headers={"X-Pickett-Token": self.server.token, "Last-Event-ID": "0"})
        r = replay.getresponse()
        for _ in range(2):
            r.readline()
        self.assertEqual(r.readline(), b"id: 1\n")
        r.close()
        self.assertEqual(self.call("GET", "/api/events", headers={"Last-Event-ID": "999"})[0], 409)

    def test_legacy_review_prefs_and_encodings(self):
        info = self.base / "build-info.json"
        info.write_text(json.dumps({"review": True, "source_sha256": "demo", "git_base": "base"}))
        rs = Application(self.prefs, app_dir=self.base)
        self.addCleanup(rs.close)
        self.assertEqual(rs.prefs.path.name, "review-projects.json")
        with self.app.prefs.edit() as prefs:
            prefs["unrelated"] = 123
        self.call("PATCH", "/api/app/prefs", {"theme": "dark"})
        self.assertEqual(self.app.prefs.read()["unrelated"], 123)
        self.assertIsNone(rs.bootstrap()["last_project"])
        for text, encoding in (("备注\r\n", "gb18030"), ("abc\r\n", "utf-8")):
            data = text.encode(encoding)
            self.assertEqual(encode_edit(text.replace("\r\n", "\n"), data), data)
        self.assertEqual(compat.decode(b"\x81")[1], "latin1")

    def test_headless_import(self):
        script = ("import sys;sys.modules.update(tkinter=None,webview=None);"
                  "from pickett_core.workspace import Application; from server import Service")
        subprocess.run([sys.executable, "-B", "-c", script], cwd=ROOT, check=True)

    def test_updates_background_hook(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                response = {"tag_name": "v9.0.0", "html_url": "https://example.org/v9"} if self.path.endswith("/latest") else {}
                data = json.dumps(response).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            def log_message(self, *args):
                pass
        remote = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=remote.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(os.environ, PICKETT_GITHUB_API_BASE=f"http://127.0.0.1:{remote.server_port}"):
                s, _, h = self.call("GET", "/api/app/updates")
                self.assertEqual((s, h["Retry-After"]), (202, "1"))
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    s, data, _ = self.call("GET", "/api/app/updates")
                    if s == 200:
                        break
                    time.sleep(0.03)
                self.assertEqual(data["data"]["state"], "available")
                self.assertEqual(self.app.events.after(0, 1)[0]["type"], "update.available")
        finally:
            remote.shutdown()
            remote.server_close()
            thread.join()
