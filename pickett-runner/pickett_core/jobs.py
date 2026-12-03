"""Run fixed Pickett programs in isolated archives and supervise their child processes."""

from collections import OrderedDict
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess
import threading
import time
import uuid

from . import compat
from .history import History, archive_id, error_info
from .publication import cat_rows, control, marker, publish, recover, recover_publication, terminal, writer
from .storage import Problem, atomic_write, exact_path, expect, read_checked, read_json, retry_sharing, write_json


def engine_command(executable):
    return [str(executable), "model"]


def confirm(ws, body, cfg, inputs, preflight, parent):
    allow = body.get("allow_duplicates", False)
    expect(body.keys() <= {"allow_duplicates", "confirmation_id"} and type(allow) is bool, "allow_duplicates")
    ticket = body.get("confirmation_id")
    expect("confirmation_id" not in body or allow and isinstance(ticket, str), "confirmation_id")
    if not preflight["can_run"]:
        ws.confirmation = None
        raise Problem(422, "job.preflight_failed", preflight=preflight)
    if not preflight["requires_duplicate_confirmation"]:
        ws.confirmation = None
        if allow:
            raise Problem(409, "job.confirmation_stale")
        return
    signature = (json.dumps([ws.id, cfg, parent], sort_keys=True),
                 tuple((k, hashlib.sha256(v).digest()) for k, v in sorted(inputs.items())))
    pending = ws.confirmation
    if allow and pending and ticket == pending[0] and signature == pending[1] and time.monotonic() < pending[2]:
        ws.confirmation = None
        return
    new_id = uuid.uuid4().hex
    ws.confirmation = new_id, signature, time.monotonic() + 600
    lin = preflight["lin"]
    raise Problem(409, "job.duplicates_confirmation_required", confirmation_id=new_id,
                  duplicate_count=lin["duplicate_count"], duplicates=lin["duplicates"])


class Job:
    def __init__(self, ws, folder, layout, meta, events):
        self.root, self.project_id = ws.root, ws.project_id
        self.folder, self.layout, self.events = folder, layout, events
        self.meta_path = folder / layout["meta"]
        self.id = meta["job_id"]
        self.run_id = archive_id(ws.root, folder)
        self.parent = meta.get("parent_run_id")
        self.lock = threading.RLock()
        self.state, self.stage, self.error = "queued", None, None
        self.sealed = False
        self.child = self.thread = None

    def view(self):
        with self.lock:
            return dict(job_id=self.id, project_id=self.project_id, run_id=self.run_id, parent_run_id=self.parent,
                        state=self.state, stage=self.stage, error_info=self.error)

    def check(self):
        if self.state == "cancelling":
            raise Problem(409, "job.cancelled")

    def enter(self, stage, meta):
        with self.lock:
            self.check()
            self.state, self.stage = "running", stage
            meta["stage"] = stage
            write_json(self.root, self.meta_path, meta)
            self.events.send("job.stage", self.project_id, self.view())

    def cancel(self):
        with self.lock:
            if self.state == "cancelled":
                return self.view()
            if self.sealed or self.state in ("done", "failed"):
                raise Problem(409, "job.too_late_to_cancel", job_id=self.id)
            self.state = "cancelling"
            if self.child and self.child.poll() is None:
                try:
                    self.child.terminate()
                except OSError:
                    pass  # The worker waits and escalates to kill if the child is still alive.
            return self.view()

    @contextmanager
    def commit_gate(self):
        with self.lock:
            self.check()
            yield
            self.sealed = True

    def invoke(self, stage, exe, cwd, meta):
        self.enter(stage, meta)
        path = exact_path(self.root, cwd / self.layout["log"])
        with path.open("xb") as log:
            with self.lock:
                self.check()
                proc = subprocess.Popen(engine_command(exe), cwd=exact_path(self.root, cwd),
                                        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                self.child = proc
            try:
                while True:
                    try:
                        code = proc.wait(timeout=0.2)
                        break
                    except subprocess.TimeoutExpired:
                        with self.lock:
                            if self.state == "cancelling" and proc.poll() is None:
                                proc.kill()
            finally:
                with self.lock:
                    self.child = None
                    self.check()
        if code:
            raise Problem(422, "err.exe_failed", exe=Path(exe).name, code=code, folder=cwd.name, log=path.name)
        return compat.decode(read_checked(self.folder, path)[0])[0]

    def execute(self, meta, cfg, inputs, programs):
        self.enter("preparing", meta)
        snap = exact_path(self.root, self.folder / self.layout["input"])
        snap.mkdir()
        for kind, raw in inputs.items():
            atomic_write(exact_path(self.root, snap / ("model." + kind)), raw)
        if cfg["mode_id"] != "predict_only":
            rows, repeats, blends = compat.records(inputs["lin"], cfg["nq"] if cfg["check_qn"] else 0)
            meta.update(lines=len(rows), repeats=repeats, same_frequency=blends)
            fit = exact_path(self.root, self.folder / self.layout["fit"])
            fit.mkdir()
            par, capacity = compat._expand_line_capacity(inputs["par"], len(rows))
            if capacity:
                meta["capacity_info"] = capacity
            atomic_write(exact_path(self.root, fit / "model.par"), par)
            atomic_write(exact_path(self.root, fit / "model.lin"), inputs["lin"])
            log = self.invoke("spfit", programs["spfit"]["path"], fit, meta)
            try:
                report = compat.decode(read_checked(self.folder, fit / "model.fit")[0])[0]
                var = read_checked(self.folder, fit / "model.var")[0]
            except FileNotFoundError:
                raise Problem(422, "err.spfit_incomplete") from None
            if not var or "FIT COMPLETE" not in (report + log).upper():
                raise Problem(422, "err.spfit_incomplete")
            meta.update(compat.fit_summary(report), fit_ok=True)
        else:
            var = inputs["var"]
        if cfg["mode_id"] != "fit_only":
            pred = exact_path(self.root, self.folder / self.layout["predict"])
            pred.mkdir()
            atomic_write(exact_path(self.root, pred / "model.int"), inputs["int"])
            atomic_write(exact_path(self.root, pred / "model.var"), var)
            log = self.invoke("spcat", programs["spcat"]["path"], pred, meta)
            if re.search(r"(?im)^\s*(?:fatal|error\b)", log):
                raise Problem(422, "err.spcat_invalid")
            try:
                raw, _ = read_checked(self.folder, pred / "model.cat")
            except FileNotFoundError:
                raise Problem(422, "err.spcat_invalid") from None
            meta["cat_lines"] = cat_rows(raw)
            if cfg["publish"]:
                self.enter("publishing", meta)
                publish(History(self.root), self.run_id, job_id=self.id, catalog=raw, commit_gate=self.commit_gate)

    def work(self, meta, cfg, inputs, programs, lease):
        error = None
        try:
            self.execute(meta, cfg, inputs, programs)
        except Problem as err:
            error = err.detail
        except compat.LocalizedValueError as err:
            error = {"code": err.key, "params": err.params}
        except OSError:
            error = {"code": "file.unavailable", "params": {"stage": self.stage}}
        except Exception:
            error = {"code": "job.internal_error", "params": {"stage": self.stage}}
        with self.lock:
            durable = False
            try:
                state = "cancelled" if self.state == "cancelling" else "failed" if error else "done"
                if state == "cancelled":
                    error = {"code": "job.cancelled", "params": {}}
                if self.sealed:
                    # The catalog replacement won the race. Repair an interrupted metadata write first.
                    recover_publication(History(self.root))
                    meta = read_json(self.root, self.meta_path)
                    if meta.get("published") and error and error["code"] == "file.unavailable":
                        state, error = "done", None
                terminal(meta, state, error)
                write_json(self.root, self.meta_path, meta)
            except (OSError, ValueError, Problem):
                self.state, self.error = "failed", {"code": "job.persistence_failed", "params": {}}
                # Leave the marker for recovery on the next open. Never signal a durable finish here.
            else:
                self.state, self.error = state, error
                durable = True
                try:
                    retry_sharing(control(self.root, "active-job.json").unlink)
                except (OSError, Problem):
                    pass  # Recovery recognizes a terminal archive if the marker is still in use.
            finally:
                lease.__exit__(None, None, None)
            if durable:
                self.events.send("job.finished", self.project_id, dict(self.view(), outcome=self.state))


class Jobs:
    def __init__(self, events):
        self.events = events
        self.lock = threading.RLock()
        self.items = OrderedDict()
        self.closed = False

    def start(self, ws, body, conf, cfg, programs, lang):
        with self.lock:
            if self.closed:
                raise Problem(409, "job.service_closing")
            lease = writer(ws.root)
            try:
                lease.__enter__()
            except Problem as err:
                if err.detail["code"] == "job.busy":
                    active = marker(ws.root, "active-job.json") or {}
                    raise Problem(409, "job.busy", job_id=active.get("job_id")) from None
                raise
            try:
                recover(ws.history)
                inputs, checks = ws.prepare(conf, programs)
                parent = conf.get("parent_run_id")
                confirm(ws, body, cfg, inputs, checks, parent)
                language = compat.project_layout_key(ws.root, lang)
                layout = compat.LAYOUTS[language]
                archive = exact_path(ws.root, ws.root / layout["root"])
                folder = compat.reserve(archive, cfg["note"], layout["default_slug"])
                mode = cfg["mode_id"]
                meta = dict(job_id=uuid.uuid4().hex, mode_id=mode, note=cfg["note"], parent_run_id=parent,
                            mode=compat.MODES[compat.MODE_IDS.index(mode)] if language == "zh" else mode,
                            status="运行中" if language == "zh" else "running", status_id="running",
                            time=datetime.now().isoformat(timespec="seconds"),
                            sources={k: cfg["paths"][k] for k in inputs},
                            fit_ok=False, published=False)
                job = Job(ws, folder, layout, meta, self.events)
                write_json(ws.root, control(ws.root, "active-job.json"), {"run_id": job.run_id, "job_id": job.id})
                write_json(ws.root, job.meta_path, meta)
                for key in list(self.items):
                    if len(self.items) < 64:
                        break
                    if not self.items[key].thread.is_alive():
                        del self.items[key]
                job.thread = threading.Thread(target=job.work, args=(meta, cfg, inputs, programs, lease),
                                              name="pickett-" + job.id[:8], daemon=True)
                accepted = job.view()
                job.thread.start()
                self.items[job.id] = job
                return accepted
            except BaseException:
                lease.__exit__(None, None, None)
                raise

    def get(self, ws, job_id, *, cancel=False):
        with self.lock:
            job = self.items.get(job_id)
        if job and job.root == ws.root:
            return job.cancel() if cancel else job.view()
        run = next((r for r in ws.history.scan() if r.meta.get("job_id") == job_id), None)
        if run is None:
            raise Problem(404, "job.not_found")
        meta = read_json(ws.root, run.metadata)
        state = meta.get("outcome") or meta.get("status_id")
        if cancel and state != "cancelled":
            code = "job.other_session" if state == "running" else "job.too_late_to_cancel"
            raise Problem(409, code, job_id=job_id)
        return dict(job_id=job_id, run_id=run.id, project_id=ws.project_id, parent_run_id=meta.get("parent_run_id"),
                    state=state, stage=meta.get("stage"), error_info=error_info(meta))

    def close(self):
        with self.lock:
            self.closed = True
            jobs = [job for job in self.items.values() if job.thread.is_alive()]
        for job in jobs:
            try:
                job.cancel()
            except Problem:
                pass
        for job in jobs:
            job.thread.join()
