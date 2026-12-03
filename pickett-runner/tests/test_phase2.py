import codecs
import json
import os
from pathlib import Path
import sys
import threading
import time
from unittest.mock import patch

from test_phase1 import FIX, HTTPFixture, INT, LIN, PAR, ROOT
from pickett_core import publication
from pickett_core.edits import structured_edit
from pickett_core.storage import Problem, write_json
from pickett_core.workspace import Application, config_view


EXAMPLES = json.loads((ROOT / "docs/v2-phase2.examples.json").read_text("utf-8"))


# A real child writes the same artifact names as the native programs. Gates make cancel races repeatable.
ENGINE = r"""
from pathlib import Path
import hashlib, os, sys, time
name, bindir = sys.argv[1], Path(sys.argv[2])
(bindir / (name + '.pid')).write_text(str(os.getpid()))
if (bindir / (name + '.slow')).exists():
    time.sleep(20)
if (bindir / (name + '.fail')).exists():
    sys.exit(9)
if name == 'spfit':
    Path('model.var').write_bytes(Path('model.par').read_bytes())
    Path('model.fit').write_text('EXP.FREQ.\n1: 1 0 100.001 100.000 0.001 0.01\n'
                                'MICROWAVE RMS = 0.001\nOLD, NEW RMS ERROR= 1.0 0.1\nFIT COMPLETE')
else:
    digest = hashlib.sha256(Path('model.var').read_bytes()).hexdigest()
    Path('model.cat').write_bytes(f'{100.0:13.4f}{digest}\n'.encode())
"""


class Phase2Tests(HTTPFixture):
    def setUp(self):
        super().setUp()
        self.ok("PATCH", "/api/app/prefs", {"lang": "en"})
        self.one_lin = LIN.splitlines(keepends=True)[0].encode()
        Path(self.paths["lin"]).write_bytes(self.one_lin)
        self.engine = self.bin / "engine.py"
        self.engine.write_text(ENGINE, "utf-8")
        injection = patch("pickett_core.jobs.engine_command", side_effect=lambda exe: [
            sys.executable, "-B", str(self.engine), Path(exe).stem, str(self.bin)])
        injection.start()
        self.addCleanup(injection.stop)

    def ok(self, method, path, body=None, expected=200, headers=None):
        code, reply, _ = self.call(method, path, body, headers)
        self.assertEqual(code, expected, reply)
        return reply["data"]

    def error(self, method, path, body, status, key):
        got, result, _ = self.call(method, path, body)
        self.assertEqual((got, result.get("error", {}).get("code")), (status, key), result)
        return result["error"]["params"]

    def config(self, **changes):
        cfg = config_view(self.app.active.conf())
        cfg.update(changes)
        return self.ok("PUT", "/api/project/config", cfg)

    def accept(self, **body):
        return self.ok("POST", "/api/jobs/run", body, 202)

    def finish(self, job, state="done"):
        for _ in range(300):
            detail = self.ok("GET", "/api/jobs/" + job["job_id"])
            if detail["state"] in ("done", "failed", "cancelled"):
                self.assertEqual(detail["state"], state, detail)
                return detail
            time.sleep(0.02)
        self.fail("Job failed to reach its terminal state")

    def run_info(self, job):
        return self.ok("GET", "/api/runs/" + job["run_id"])

    def test_capabilities_and_lossless_structured_batches(self):
        keys = set(self.ok("GET", "/api/app/bootstrap")["capabilities"])
        phase1 = {k for k in FIX["responses"]["bootstrap"]["data"]["capabilities"] if not k.startswith("native.")}
        self.assertEqual(keys - phase1, set(EXAMPLES["added_capabilities"]))
        project_par = Path(self.paths["par"])
        original = codecs.BOM_UTF8 + b"Title\r\n  1   -1 / control\nopt\r\n  100\t5.0D+2   / " + "转动".encode()
        project_par.write_bytes(original)
        url = "/api/project/draft/par"
        etag = self.call("GET", url)[2]["ETag"]
        ops = EXAMPLES["requests"]["par_ops"]["ops"]
        final = self.ok("PUT", url, {"ops": ops}, headers={"If-Match": etag})
        self.assertEqual([p["state"] for p in final["parsed"]["parameters"]], ["fixed", "linked"])
        new = self.app.active.payload(self.app.active.conf(), "par")[0]
        self.assertEqual(new, original.replace(b"  1   -1", b"  2   -1").replace(b"5.0D+2", b"5.0D+2 1D-37")
                         + "\r\n -100  2.3  1D+5 / 关联".encode())
        self.assertEqual(project_par.read_bytes(), original)
        self.assertEqual(self.call("PUT", url, {"ops": ops}, {"If-Match": etag})[0], 412)
        tag = self.call("GET", url)[2]["ETag"]
        invalid = [dict(op="set_value", line_no=4, value="25"), dict(op="set_constraint", line_no=99, value=1)]
        self.assertEqual(self.call("PUT", url, {"ops": invalid}, {"If-Match": tag})[0], 422)
        self.assertEqual(self.call("GET", url)[2]["ETag"], tag)
        path = Path(self.paths["int"])
        base = INT.replace("Demo intensity", "强度").encode("gb18030")
        path.write_bytes(base)
        url = "/api/project/draft/int"
        tag = self.call("GET", url)[2]["ETag"]
        op = EXAMPLES["requests"]["int_ops"]
        draft = self.ok("PUT", url, op, headers={"If-Match": tag})
        self.assertEqual(draft["parsed"]["temp"], 280)
        self.assertEqual(self.app.active.payload(self.app.active.conf(), "int")[0], base.replace(b"300 300", b"300 28D1"))
        self.assertEqual(path.read_bytes(), base)
        tag = self.call("GET", url)[2]["ETag"]
        self.ok("DELETE", url, headers={"If-Match": tag})
        path.write_bytes(base.replace(b"0 1 1.0", b"0,1,1.0"))
        tag = self.call("GET", url)[2]["ETag"]
        self.assertEqual(self.call("PUT", url, op, {"If-Match": tag})[1]["error"]["code"], "draft.text_only")

    def test_structured_save_detects_source_changed_during_batch(self):
        url = "/api/project/draft/par"
        etag = self.call("GET", url)[2]["ETag"]
        path = Path(self.paths["par"])
        def external_save(*args):
            updated = structured_edit(*args)
            path.write_bytes(path.read_bytes() + b"/ external edit")
            return updated
        with patch("pickett_core.workspace.structured_edit", side_effect=external_save):
            status, result, _ = self.call("PUT", url, EXAMPLES["requests"]["par_ops"], {"If-Match": etag})
        self.assertEqual((status, result.get("error", {}).get("code")), (412, "draft.changed"))
        self.assertFalse(self.ok("GET", url)["is_edited"])

    def test_confirmation_snapshots_and_replay(self):
        Path(self.paths["lin"]).write_bytes(self.one_lin * 2)
        url = "/api/jobs/run"
        challenge = self.error("POST", url, {}, 409, "job.duplicates_confirmation_required")
        self.assertEqual(challenge.keys(), EXAMPLES["errors"]["duplicates"]["error"]["params"].keys())
        self.assertEqual(challenge["duplicates"][0]["line_nos"], [1, 2])
        self.assertEqual(self.ok("GET", "/api/runs")["items"], [])
        source = Path(self.paths["par"])
        source.write_bytes(source.read_bytes() + b"/ revised")
        retry = dict(allow_duplicates=True, confirmation_id=challenge["confirmation_id"])
        fresh = self.error("POST", url, retry, 409, "job.duplicates_confirmation_required")
        self.assertNotEqual(challenge["confirmation_id"], fresh["confirmation_id"])
        accepted = self.accept(allow_duplicates=True, confirmation_id=fresh["confirmation_id"])
        self.assertEqual(accepted.keys(), EXAMPLES["responses"]["job"]["data"].keys())
        self.finish(accepted)
        self.assertEqual(self.run_info(accepted)["capacity_info"], {"new": 2, "old": 1, "required": 2})
        run = self.app.active.history.lookup(accepted["run_id"])
        self.assertEqual(run.artifact("input", "model.par").read_bytes(), source.read_bytes())
        self.assertIn(b"1 2 5", run.artifact("fit", "model.par").read_bytes())
        self.error("POST", url, dict(allow_duplicates=True, confirmation_id=fresh["confirmation_id"]), 409,
                   "job.duplicates_confirmation_required")
        self.assertEqual(len(self.ok("GET", "/api/runs")["items"]), 1)
        Path(self.paths["lin"]).write_bytes(self.one_lin)
        self.error("POST", url, retry, 409, "job.confirmation_stale")
        Path(self.paths["int"]).unlink()
        self.error("POST", url, {}, 422, "job.preflight_failed")

    def test_fit_predict_reuse_annotations_compare_and_rollback(self):
        a = self.accept()
        self.finish(a)
        info = self.run_info(a)
        self.assertTrue(info["summary"]["is_current_published"])
        self.assertEqual(len(info["residuals"]), 1)
        self.assertTrue(info["artifacts"]["fit"] and info["artifacts"]["cat"])
        run = self.app.active.history.lookup(a["run_id"])
        original = run.metadata.read_bytes()
        url = "/api/runs/" + run.id
        marks = self.ok("PATCH", url + "/meta", dict(note="reviewed", pinned=True, tags=["ok", "ok"]))
        self.assertEqual((marks["tags"], marks["note"], marks["pinned"]), (["ok"], "reviewed", True))
        self.assertEqual(original, run.metadata.read_bytes())
        self.error("PATCH", url + "/meta", {"rms": 1}, 422, "request.invalid_field")
        self.assertEqual(self.run_info(a)["summary"]["tags"], ["ok"])
        self.assertEqual(self.ok("GET", "/api/runs")["items"][0]["note"], "reviewed")
        cat = self.project / "current.cat"
        original_cat = cat.read_bytes()
        lin = Path(self.paths["lin"])
        lin.write_bytes(self.one_lin + self.one_lin.replace(b"10000", b"20000"))
        self.ok("POST", url + "/reuse", {"kind": "fitted_par"})
        self.assertEqual(self.app.active.conf()["parent_run_id"], run.id)
        # A working LIN and its draft survive reuse. Fitted PAR may be edited without touching its archive.
        lin_url = "/api/project/draft/lin"
        etag = self.call("GET", lin_url)[2]["ETag"]
        self.ok("PUT", lin_url, {"text": lin.read_text() + "\n"}, headers={"If-Match": etag})
        selection = self.ok("POST", url + "/reuse", {"kind": "inputs"})
        self.assertEqual(selection["config"]["paths"]["lin"], str(lin))
        self.assertTrue(selection["drafts"]["lin"]["is_edited"])
        par_url = "/api/project/draft/par"
        etag = self.call("GET", par_url)[2]["ETag"]
        self.ok("PUT", par_url, {"ops": [dict(op="set_value", line_no=4, value="4999")]}, headers={"If-Match": etag})
        b = self.accept()
        self.finish(b)
        self.assertEqual(self.run_info(b)["summary"]["parent_run_id"], a["run_id"])
        self.assertNotEqual(cat.read_bytes(), original_cat)
        comp = self.ok("POST", "/api/runs/compare", dict(run_a=a["run_id"], run_b=b["run_id"], lang="en"))
        self.assertEqual(comp.keys(), EXAMPLES["responses"]["compare"]["data"].keys())
        self.assertEqual(comp["delta"], {"rms_mhz": 0, "rms_khz": 0, "lines": 1})
        self.assertEqual(comp["inputs"]["int"]["status"], "same")
        self.assertIn("-100 5000.", comp["inputs"]["par"]["unified_diff"])
        self.assertEqual(comp["parameters"][0]["delta_value"], -1)
        self.assertIn("Metric differences", comp["export_text"])
        rolled = self.ok("POST", url + "/publish")
        self.assertEqual(rolled.keys(), EXAMPLES["responses"]["publish"]["data"].keys())
        self.assertEqual(rolled["current_published_run_id"], run.id)
        self.assertEqual(cat.read_bytes(), original_cat)
        listing = self.ok("GET", "/api/runs")
        self.assertEqual(sum(item["is_current_published"] for item in listing["items"]), 1)
        self.assertTrue(all(item["published"] for item in listing["items"]))
        chosen = self.ok("POST", url + "/reuse", {"kind": "inputs", "include_lin": True})
        self.assertFalse(chosen["drafts"]["lin"]["is_edited"])
        self.assertEqual(chosen["config"]["paths"]["lin"], str(run.artifact("input", "model.lin")))
        changed = dict(chosen["config"]["paths"], par=self.paths["par"])
        self.assertIsNone(self.config(paths=changed)["parent_run_id"])
        # Same content via a different file identity must invalidate the current pointer.
        copy = self.project / "external.cat"
        copy.write_bytes(original_cat)
        os.replace(copy, cat)
        self.assertEqual(self.ok("GET", "/api/runs")["publish_state"], "unmatched")

    def test_cancel_real_child_in_both_stages_and_close(self):
        cat = self.project / "current.cat"
        cat.write_bytes(b"previous catalog")
        st = cat.stat()
        for engine in ("spfit", "spcat"):
            flag = self.bin / (engine + ".slow")
            flag.touch()
            live = self.accept()
            pid = self.bin / (engine + ".pid")
            for _ in range(150):
                if pid.is_file():
                    break
                time.sleep(.02)
            self.assertTrue(pid.is_file())
            self.assertEqual(self.error("POST", "/api/jobs/run", {}, 409, "job.busy")["job_id"], live["job_id"])
            self.open()
            self.assertEqual(self.app.active.view(self.app.active.conf())["active_job_id"], live["job_id"])
            self.ok("POST", "/api/jobs/" + live["job_id"] + "/cancel", expected=202)
            self.finish(live, "cancelled")
            self.assertEqual(self.run_info(live)["summary"]["status_id"], "cancelled")
            run = self.app.active.history.lookup(live["run_id"])
            legacy = json.loads(run.metadata.read_bytes())
            self.assertEqual(legacy["status_id"], "failed")
            self.assertEqual(bool(legacy.get("fit_ok")), engine == "spcat")
            self.assertTrue(os.path.samestat(st, cat.stat()))
            self.assertEqual(cat.read_bytes(), b"previous catalog")
            frames = [f for f in self.app.events.after(0, 0) if f["data"].get("job_id") == live["job_id"]]
            self.assertEqual([f["type"] for f in frames].count("job.finished"), 1)
            self.assertEqual(frames[-1]["data"]["state"], "cancelled")
            self.assertEqual(frames[-1]["data"].keys(), EXAMPLES["events"]["finished"]["data"].keys())
            self.assertEqual(frames[-1]["data"]["outcome"], "cancelled")
            self.assertTrue(all(f["project_id"] == live["project_id"] for f in frames))
            flag.unlink()
        (self.bin / "spfit.slow").touch()
        next_job = self.accept()
        self.app.jobs.close()
        self.finish(next_job, "cancelled")
        self.assertEqual(cat.read_bytes(), b"previous catalog")

    def test_job_events_over_live_http_and_replay(self):
        conn = self.conn()
        self.addCleanup(conn.close)
        conn.request("GET", "/api/events", headers={"X-Pickett-Token": self.server.token})
        stream = conn.getresponse()
        self.addCleanup(stream.close)
        self.assertEqual(stream.status, 200)
        self.assertEqual(stream.readline().strip(), b": connected")
        job = self.accept()
        stages = []
        cursor = 0
        while True:
            line = stream.readline()
            self.assertTrue(line)
            if not line.startswith(b"data: "):
                continue
            frame = json.loads(line[6:])
            self.assertGreater(frame["seq"], cursor)
            cursor = frame["seq"]
            if frame["data"].get("job_id") != job["job_id"]:
                continue
            self.assertEqual(frame["project_id"], job["project_id"])
            if frame["type"] == "job.finished":
                self.assertEqual(frame["data"]["outcome"], "done")
                break
            stages.append(frame["data"]["stage"])
        self.assertEqual(stages, ["preparing", "spfit", "spcat", "publishing"])
        self.assertEqual(self.ok("GET", "/api/runs")["current_published_run_id"], job["run_id"])
        stream.close()
        conn.close()
        replay = self.conn()
        self.addCleanup(replay.close)
        replay.request("GET", "/api/events", headers={"X-Pickett-Token": self.server.token,
                                                     "Last-Event-ID": str(cursor - 1)})
        response = replay.getresponse()
        self.addCleanup(response.close)
        while True:
            line = response.readline()
            self.assertTrue(line)
            if line.startswith(b"data: "):
                self.assertEqual(json.loads(line[6:]), frame)
                break

    def test_invalid_archive_preserves_published_file(self):
        job = self.accept()
        self.finish(job)
        cat = self.project / "current.cat"
        content, identity = cat.read_bytes(), cat.stat().st_ino
        run = self.app.active.history.lookup(job["run_id"])
        candidate = run.artifact("predict", "model.cat")
        url = "/api/runs/" + run.id + "/publish"
        candidate.write_bytes(b"damaged")
        self.error("POST", url, {}, 422, "err.cat_invalid")
        candidate.write_bytes(content.replace(b"100.", b"200.", 1))
        self.error("POST", url, {}, 409, "publish.archive_changed")
        self.assertEqual((cat.stat().st_ino, cat.read_bytes()), (identity, content))

    def test_project_scoping_and_cross_instance_exclusion(self):
        (self.bin / "spfit.slow").touch()
        active = self.accept()
        other = Application(self.prefs, bindir=self.bin)
        self.addCleanup(other.close)
        opened = other.open(str(self.project))
        self.assertEqual(opened["active_job_id"], active["job_id"])
        ws = other.active
        with self.assertRaises(Problem) as busy:
            conf = ws.conf()
            other.jobs.start(ws, {}, conf, config_view(conf), other.executables(), "en")
        self.assertEqual(busy.exception.detail, {"code": "job.busy", "params": {"job_id": active["job_id"]}})
        another = self.base / "different"
        another.mkdir()
        old = self.wid
        diff = self.ok("POST", "/api/project/open", {"path": self.app.grant_project(another)})
        self.wid = diff["workspace_id"]
        url = "/api/jobs/" + active["job_id"]
        self.error("GET", url, None, 404, "job.not_found")
        self.assertEqual(self.call("POST", url + "/cancel", {}, {"X-Pickett-Workspace": old})[0], 409)
        self.open()
        self.ok("POST", url + "/cancel", {}, 202)
        self.finish(active, "cancelled")

    def test_publish_commit_cancel_order_and_recovery(self):
        latest = self.project / "current.cat"
        latest.write_bytes(b"keep")
        old_id = latest.stat().st_ino
        real_write = publication.write_json
        reached, release = threading.Event(), threading.Event()

        def pause(root, path, value):
            real_write(root, path, value)
            if path.name == "publication.json":
                reached.set()
                if not release.wait(5):
                    raise TimeoutError()

        with patch.object(publication, "write_json", side_effect=pause):
            job = self.accept()
            self.assertTrue(reached.wait(5))
            try:
                self.ok("POST", "/api/jobs/" + job["job_id"] + "/cancel", {}, 202)
            finally:
                release.set()
            self.finish(job, "cancelled")
        self.assertEqual((latest.stat().st_ino, latest.read_bytes()), (old_id, b"keep"))
        reached.clear()
        release.clear()
        finish = publication.finish_publication

        def after_replace(history, pending):
            reached.set()
            if not release.wait(5):
                raise TimeoutError()
            finish(history, pending)

        with patch.object(publication, "finish_publication", side_effect=after_replace):
            job = self.accept()
            self.assertTrue(reached.wait(5))
            try:
                self.error("POST", "/api/jobs/" + job["job_id"] + "/cancel", {}, 409, "job.too_late_to_cancel")
            finally:
                release.set()
            self.finish(job)
        url = "/api/runs/" + job["run_id"] + "/publish"
        with patch.object(publication, "finish_publication", side_effect=OSError("interrupted write")):
            self.assertEqual(self.call("POST", url)[0], 409)
        self.assertTrue(publication.control(self.project, "publication.json").exists())
        self.open()
        self.assertFalse(publication.control(self.project, "publication.json").exists())
        self.assertEqual(self.ok("GET", "/api/runs")["current_published_run_id"], job["run_id"])
        with patch.object(publication, "finish_publication", side_effect=OSError("interrupted write")):
            self.assertEqual(self.call("POST", url)[0], 409)
        latest.write_bytes(b"external update during shutdown")
        self.open()
        self.assertEqual(self.ok("GET", "/api/runs")["publish_state"], "unmatched")
        self.assertEqual(latest.read_bytes(), b"external update during shutdown")

    def test_abandoned_job_and_spcat_failure(self):
        (self.bin / "spcat.fail").touch()
        job = self.accept()
        self.assertEqual(self.finish(job, "failed")["error_info"]["code"], "err.exe_failed")
        self.assertTrue(self.run_info(job)["summary"]["fit_ok"])
        url = "/api/runs/" + job["run_id"]
        self.ok("POST", url + "/reuse", {"kind": "fitted_par"})
        self.error("POST", url + "/publish", {}, 409, "publish.unavailable")
        run = self.app.active.history.lookup(job["run_id"])
        meta = json.loads(run.metadata.read_bytes())
        meta.update(status="running", status_id="running", outcome=None)
        write_json(self.project, run.metadata, meta)
        write_json(self.project, publication.control(self.project, "active-job.json"),
                   dict(run_id=run.id, job_id=job["job_id"]))
        self.open()
        self.assertEqual(self.ok("GET", url)["summary"]["error_info"]["code"], "job.interrupted")

    def test_rollback_while_windows_reader_releases_catalog(self):
        if os.name != "nt":
            self.skipTest("Windows catalog sharing")
        job = self.accept()
        self.finish(job)
        cat = self.project / "current.cat"
        expected = cat.read_bytes()
        with cat.open("rb") as reader:
            release = threading.Timer(.15, reader.close)
            release.start()
            try:
                rolled = self.ok("POST", "/api/runs/" + job["run_id"] + "/publish", {})
            finally:
                release.join()
        self.assertEqual(rolled["current_published_run_id"], job["run_id"])
        self.assertEqual(cat.read_bytes(), expected)

    def test_compare_mixed_layout_and_changed_bytes_only(self):
        left, _ = self.run_folder("运行记录/001_甲", "记录.json")
        right, _ = self.run_folder("runs/001_b")
        for folder, dirname, ending in ((left, "输入", b"\r\n"), (right, "input", b"\n")):
            inp = folder / dirname
            inp.mkdir()
            (inp / "model.par").write_bytes(PAR.encode().replace(b"\r\n", ending))
        (left / "输入/model.int").write_bytes(INT.encode())
        (right / "input/model.var").write_bytes(b"var")
        by_name = {row["folder_name"]: row["run_id"] for row in self.ok("GET", "/api/runs")["items"]}
        result = self.ok("POST", "/api/runs/compare", dict(run_a=by_name[left.name], run_b=by_name[right.name]))
        self.assertTrue(result["inputs"]["par"]["byte_only"])
        states = {k: v["status"] for k, v in result["inputs"].items()}
        self.assertEqual(states, dict(par="changed", int="removed", var="added", lin="absent"))
        self.assertEqual(result["parameter_source"], "input")
