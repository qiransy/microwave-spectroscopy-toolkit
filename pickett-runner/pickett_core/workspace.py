import hashlib
import os
from collections import Counter, OrderedDict
from pathlib import Path
import threading
import uuid

from . import compat
from .edits import structured_edit
from .events import Events
from .formats import draft_view, encode_edit, int_data, lin_data, par_counts, par_data
from .history import History
from .jobs import Jobs
from .publication import marker, recover_on_open
from .storage import Preferences, Problem, atomic_write, expect, identifier, read_checked, stamp, within
from .updates import Updates

KINDS = ("par", "int", "lin")
CAPABILITIES = ("app.prefs", "app.updates", "project.open", "project.config", "draft.read",
                "draft.write_text", "draft.discard", "project.preflight", "runs.list", "runs.detail",
                "runs.export_text", "events.stream", "draft.write_ops", "runs.compare", "runs.reuse",
                "runs.publish", "runs.meta", "jobs.run", "jobs.cancel")
NATIVE = ("native.choose_project", "native.choose_input", "native.save_text", "native.open_artifact")


def config_view(conf):
    paths = conf.get("paths") or {}
    nq = conf.get("qn_choice") or conf.get("nq") or 3
    return dict(paths={k: paths.get(k) or None for k in compat.FILE_KEYS},
                mode_id=compat.normalize_mode(conf.get("mode")) or "fit_predict",
                check_qn=bool(conf.get("nq")), nq=nq if type(nq) is int and 1 <= nq <= 6 else 3,
                publish=bool(conf.get("publish", True)), note=(conf.get("draft") or {}).get("note", ""))


def edited(conf, kind):
    edit = (conf.get("draft") or {}).get("edits", {}).get(kind)
    if isinstance(edit, dict) and edit.get("path") == conf.get("paths", {}).get(kind):
        try:
            return bytes.fromhex(edit["hex"])
        except (TypeError, KeyError, ValueError):
            raise Problem(409, "draft.invalid", kind=kind) from None
    return None


def draft_status(conf):
    edits = (conf.get("draft") or {}).get("edits", {})
    revisions = conf.get("v2_draft_revisions", {})
    return {k: {"is_edited": isinstance(edits.get(k), dict) and
                edits[k].get("path") == conf.get("paths", {}).get(k), "revision": revisions.get(k)} for k in KINDS}


def edit_encoding(conf, kind, raw, source, is_edited):
    if is_edited:
        saved = conf["draft"]["edits"][kind].get("encoding")
        if saved in ("utf-8-sig", "gb18030", "cp1252", "latin1"):
            return saved
        if raw.isascii() and source is not None:
            return compat.decode(source)[1]
    return compat.decode(raw)[1]


class Workspace:
    def __init__(self, root, key, prefs, history):
        self.root = root
        self.key = key
        self.prefs = prefs
        self.id = uuid.uuid4().hex
        self.project_id = identifier(os.path.normcase(str(root)))
        self.history = history
        self.mirrors = {}
        self.watched = {}
        self.watch_conf = {}
        self.confirmation = None

    def conf(self, prefs=None):
        prefs = self.prefs.read() if prefs is None else prefs
        return prefs["projects"][self.key]

    def view(self, conf):
        return dict(project_id=self.project_id, workspace_id=self.id, path=str(self.root),
                    config=config_view(conf), drafts=draft_status(conf),
                    parent_run_id=conf.get("parent_run_id"),
                    active_job_id=(marker(self.root, "active-job.json") or {}).get("job_id"))

    def location(self, conf, kind):
        value = conf.get("paths", {}).get(kind)
        if not value:
            raise FileNotFoundError(kind)
        path = self.root / value
        if path.is_relative_to(self.root):
            return within(self.root, path), False
        grants = conf.get("v2_input_grants", {}).get(kind, [])
        if not any(Path(g) == path for g in grants) or path.resolve() != path:
            raise Problem(403, "input.needs_authorization", kind=kind)
        return path, True

    def choose_input(self, kind, raw):
        expect(kind in compat.FILE_KEYS, "kind")
        chosen = Path(raw).resolve(strict=True)
        expect(chosen.is_file(), "path")
        if not chosen.is_relative_to(self.root):
            with self.prefs.edit() as prefs:
                paths = self.conf(prefs).setdefault("v2_input_grants", {}).setdefault(kind, [])
                if str(chosen) not in paths:
                    paths.append(str(chosen))
        return str(chosen)

    def effective(self, conf, kind):
        path, external = self.location(conf, kind)
        if not external:
            return path
        dest = self.root / ".pickett-v2" / "inputs" / identifier(str(path)) / ("model." + kind)
        if within(self.root, dest) != dest:
            raise Problem(403, "path.outside_project")
        src_stamp = stamp(path.stat())
        dest_stamp = stamp(dest.stat()) if dest.is_file() else None
        if self.mirrors.get(kind) != (path, src_stamp, dest_stamp):
            raw, src_stamp = read_checked(path.parent, path, exact=path)
            atomic_write(dest, raw)
            self.mirrors[kind] = (path, src_stamp, stamp(dest.stat()))
        return dest

    def put_config(self, cfg):
        keys = {"paths", "mode_id", "check_qn", "nq", "publish", "note"}
        expect(cfg.keys() == keys, "config")
        expect(isinstance(cfg["paths"], dict) and cfg["paths"].keys() == set(compat.FILE_KEYS), "paths")
        expect(cfg["mode_id"] in compat.MODE_IDS, "mode_id")
        expect(type(cfg["check_qn"]) is bool and type(cfg["publish"]) is bool, "flags")
        expect(type(cfg["nq"]) is int and 1 <= cfg["nq"] <= 6, "nq")
        expect(isinstance(cfg["note"], str), "note")
        with self.prefs.edit() as prefs:
            conf = self.conf(prefs)
            old = config_view(conf)
            paths = {}
            for k, val in cfg["paths"].items():
                expect(val is None or isinstance(val, str) and val and "\x00" not in val, "paths." + k)
                paths[k] = val or ""
                if val != old["paths"][k]:
                    if val:
                        self.location(dict(conf, paths={k: val}), k)
                    conf.get("draft", {}).get("edits", {}).pop(k, None)
                    conf.get("v2_draft_revisions", {}).pop(k, None)
            if conf.get("parent_run_id"):
                model = "var" if cfg["mode_id"] == "predict_only" else "par"
                origins = conf.get("v2_parent_paths", old["paths"])
                if not paths[model] or paths[model] != origins.get(model):
                    conf.pop("parent_run_id", None)
                    conf.pop("v2_parent_paths", None)
            conf.update(paths=paths, mode=compat.MODES[compat.MODE_IDS.index(cfg["mode_id"])],
                        nq=cfg["nq"] if cfg["check_qn"] else 0, qn_choice=cfg["nq"], publish=cfg["publish"])
            conf.setdefault("draft", {})["note"] = cfg["note"]
            return self.view(conf)

    def payload(self, conf, kind):
        saved = edited(conf, kind)
        try:
            source, source_stat = read_checked(self.root, self.effective(conf, kind))
        except (OSError, Problem) as err:
            if saved is None:
                if isinstance(err, Problem):
                    raise
                raise Problem(404, "draft.source_missing", kind=kind) from None
            source, source_stat = None, None
        effective = saved if saved is not None else source
        revision = conf.get("v2_draft_revisions", {}).get(kind, "")
        h = hashlib.sha256(repr((self.id, kind, conf.get("paths", {}).get(kind), source_stat, revision,
                                 saved is not None)).encode("utf-8"))
        if source is not None:
            h.update(hashlib.sha256(source).digest())
        if saved is not None:
            h.update(hashlib.sha256(saved).digest())
        return effective, saved is not None, '"' + h.hexdigest() + '"', source

    def matched_payload(self, conf, kind, match):
        try:
            current = self.payload(conf, kind)
        except Problem as err:
            if err.status == 404 or err.detail["code"] == "file.changed":
                raise Problem(412, "draft.changed", kind=kind) from None
            raise
        if current[2] != match:
            raise Problem(412, "draft.changed", kind=kind)
        return current

    def draft(self, kind, method, body, match):
        if kind not in KINDS:
            raise Problem(404, "draft.unknown_kind")
        if method == "GET":
            conf = self.conf()
            raw, is_edited, tag, source = self.payload(conf, kind)
            return draft_view(kind, raw, is_edited, edit_encoding(conf, kind, raw, source, is_edited)), tag
        if match is None:
            raise Problem(428, "draft.precondition_required", kind=kind)
        with self.prefs.edit() as prefs:
            conf = self.conf(prefs)
            raw, is_edited, _, source = self.matched_payload(conf, kind, match)
            edits = conf.setdefault("draft", {}).setdefault("edits", {})
            if method == "DELETE":
                if source is None:
                    raise Problem(409, "draft.source_missing", kind=kind)
                edits.pop(kind, None)
            else:
                encoding = edit_encoding(conf, kind, raw, source, is_edited)
                if body.keys() == {"ops"}:
                    raw = structured_edit(kind, raw, encoding, body["ops"])
                else:
                    expect(body.keys() == {"text"} and isinstance(body["text"], str), "text")
                    raw = encode_edit(body["text"], raw, encoding)
                self.matched_payload(conf, kind, match)
                edits[kind] = {"path": conf["paths"][kind], "hex": raw.hex(), "encoding": encoding}
            conf.setdefault("v2_draft_revisions", {})[kind] = uuid.uuid4().hex
            raw, is_edited, tag, latest_source = self.payload(conf, kind)
            if latest_source != source:
                raise Problem(412, "draft.changed", kind=kind)
            return draft_view(kind, raw, is_edited, edit_encoding(conf, kind, raw, latest_source, is_edited)), tag

    def reuse(self, run_id, body):
        kind = body.get("kind")
        expect(kind in ("fitted_par", "inputs") and body.keys() <= {"kind", "include_lin"}, "kind")
        if "include_lin" in body:
            expect(kind == "inputs" and type(body["include_lin"]) is bool, "include_lin")
        run = self.history.lookup(run_id)
        with self.prefs.edit() as prefs:
            conf = self.conf(prefs)
            if kind == "inputs":
                mode = compat.normalize_mode(run.meta.get("mode_id") or run.meta.get("mode"))
                if mode is None:
                    raise Problem(409, "reuse.unknown_mode")
                keys = list(compat.REQUIRED[compat.MODE_IDS.index(mode)])
                if "lin" in keys:
                    include = body.get("include_lin")
                    if include is None:
                        try:
                            self.payload(conf, "lin")
                            include = False
                        except Problem as err:
                            if err.detail["code"] != "draft.source_missing":
                                raise
                            include = True
                    if not include:
                        keys.remove("lin")
                conf["mode"] = compat.MODES[compat.MODE_IDS.index(mode)]
                group = "input"
            else:
                if not run.meta.get("fit_ok"):
                    raise Problem(409, "reuse.no_fitted_par")
                keys, group = ["par", "var"], "fit"
            paths = conf.setdefault("paths", {})
            for key in keys:
                path = run.artifact(group, "model." + key)
                if not path.is_file():
                    if kind != "fitted_par" or key != "var":
                        raise Problem(409, "reuse.missing_snapshot", kind=key)
                    paths[key] = ""
                else:
                    paths[key] = str(path)
                conf.get("draft", {}).get("edits", {}).pop(key, None)
                conf.setdefault("v2_draft_revisions", {})[key] = uuid.uuid4().hex
            conf["parent_run_id"] = run_id
            conf["v2_parent_paths"] = {k: paths[k] for k in keys if k in ("par", "var") and paths[k]}
            return self.view(conf)

    def preflight(self, executables):
        return self.prepare(self.conf(), executables)[1]

    def prepare(self, conf, executables):
        cfg = config_view(conf)
        mode = compat.MODE_IDS.index(cfg["mode_id"])
        missing, diagnostics, inputs = [], [], {}
        programs = [n[:-4] for n in compat.PROGRAMS[mode] if not executables[n[:-4]]["available"]]
        for key in compat.REQUIRED[mode]:
            try:
                inputs[key] = self.payload(conf, key)[0]
            except Problem as err:
                missing.append(key)
                diagnostics.append(dict(severity="error", **err.detail))
        for key in programs:
            diagnostics.append(dict(severity="error", code="program.missing", params={"program": key}))
        lin = par = inten = None
        if "lin" in inputs:
            preview, counts, dups, blends, problems = lin_data(compat.decode(inputs["lin"])[0],
                                                             cfg["nq"] if cfg["check_qn"] else 0)
            diagnostics.extend(problems)
            extra = sum(v["count"] - 1 for v in dups)
            lin = dict(line_count=preview["line_count"], baseline_run_id=None, previous_line_count=None,
                       duplicate_count=extra, duplicates=dups, blend_group_count=blends, added=None, removed=None)
            baseline = next((r for r in self.history.scan() if r.meta.get("fit_ok")), None)
            if baseline:
                try:
                    data, _ = read_checked(baseline.folder, baseline.artifact("input", "model.lin"))
                    prev = Counter(" ".join(s.split()) for s in compat.decode(data)[0].splitlines() if s.strip())
                    lin.update(baseline_run_id=baseline.id, previous_line_count=sum(prev.values()),
                               added=[{"key": k, "count": n} for k, n in (counts - prev).items()],
                               removed=[{"key": k, "count": n} for k, n in (prev - counts).items()])
                except (OSError, Problem):
                    diagnostics.append(dict(severity="warning", code="lin.baseline_unavailable", params={}))
            if extra:
                diagnostics.append(dict(severity="warning", code="lin.duplicate_records", params={"extra_count": extra}))
        if "par" in inputs:
            par_text = compat.decode(inputs["par"])[0]
            parsed, _ = par_data(par_text)
            npar = parsed["control"]["npar"] if parsed["control"] else par_counts(par_text)[0]
            capacity = None
            if npar is None:
                diagnostics.append(dict(severity="error", code="par.invalid_control", params={}))
            elif not parsed["control"]:
                diagnostics.append(dict(severity="warning", code="par.text_only", params={}))
            elif lin:
                _, capacity = compat._expand_line_capacity(inputs["par"], lin["line_count"])
                if capacity:
                    diagnostics.append(dict(severity="warning", code="par.nline_will_expand", params=capacity))
            par = dict(npar=npar, parameter_count=len(parsed["parameters"]),
                       capacity_info=capacity)
        if "int" in inputs:
            inten, editable_format = int_data(compat.decode(inputs["int"])[0])
            if not editable_format:
                diagnostics.append(dict(severity="warning", code="int.text_only", params={}))
        return inputs, dict(can_run=not any(d["severity"] == "error" for d in diagnostics),
                    requires_duplicate_confirmation=bool(lin and lin["duplicate_count"]),
                    missing_inputs=missing, missing_programs=programs, lin=lin, par=par, int=inten,
                    drafts=draft_status(conf), diagnostics=diagnostics)

    def watch(self, events, conf=None, initial=False):
        if conf is not None:
            self.watch_conf = {k: conf.get(k, {}) for k in ("paths", "v2_input_grants")}
        conf = self.watch_conf
        for kind in ("lin", "current_cat"):
            configured = conf.get("paths", {}).get("lin") if kind == "lin" else "current.cat"
            key = str(self.root / configured) if configured else None
            try:
                path = self.location(conf, "lin")[0] if kind == "lin" else within(self.root, self.root / "current.cat")
                current = stamp(path.stat())
            except (OSError, Problem):
                current = None
            prev_key, old = self.watched.get(kind, (key, current))
            self.watched[kind] = (key, current)
            if initial or prev_key != key or current == old:
                continue
            change = ("created" if old is None else "deleted" if current is None else
                      "replaced" if current[:2] != old[:2] else "modified")
            if kind == "lin" and current:
                try:
                    self.effective(conf, kind)
                except (Problem, OSError):
                    pass
            events.send("file.changed", self.project_id, dict(workspace_id=self.id, kind=kind, change=change))


class Application:
    def __init__(self, prefs_dir=None, app_dir=None, bindir=None, native=False, interval=0.5, fetch=None):
        self.prefs = Preferences(app_dir, prefs_dir)
        self.bindir = bindir
        self.native = native
        self.events = Events()
        self.jobs = Jobs(self.events)
        self.updates = Updates(self.events, fetch)
        self.lock = threading.RLock()
        self.grants = set()
        self.histories = OrderedDict()
        self.active = None
        self.stop = threading.Event()
        self.interval = interval
        self.watcher = threading.Thread(target=self._poll, name="project-files", daemon=True)
        self.watcher.start()

    def executables(self):
        result = {}
        for mode, name in ((1, "spfit"), (2, "spcat")):
            try:
                path = str(compat.executable_paths(mode, self.bindir)[name + ".exe"])
            except compat.LocalizedValueError:
                path = None
            result[name] = {"available": path is not None, "path": path}
        return result

    def bootstrap(self):
        prefs = self.prefs.read()
        return dict(version=compat.VERSION, build_info=self.prefs.build, **self.prefs.view(prefs),
                    last_project=prefs.get("last") or None, executables=self.executables(),
                    capabilities=list(CAPABILITIES + (NATIVE if self.native else ())))

    def grant_project(self, path):
        root = Path(path).resolve(strict=True)
        expect(root.is_dir(), "path")
        with self.lock:
            self.grants.add(root)
        return str(root)

    def open(self, value):
        expect(isinstance(value, str) and value and "\x00" not in value and Path(value).is_absolute(), "path")
        requested = Path(value)
        with self.lock:
            return self._open_locked(requested)

    def _open_locked(self, requested):
        with self.prefs.edit() as prefs:
            projects = prefs.setdefault("projects", {})
            key = next((k for k in projects if Path(k) == requested), str(requested))
            if requested not in self.grants and key not in projects:
                raise Problem(403, "project.not_authorized")
            root = requested.resolve()
            pin = projects.get(key, {}).get("v2_root", str(requested))
            if root not in self.grants and root != Path(pin):
                raise Problem(403, "project.not_authorized")
            if not root.is_dir():
                raise Problem(404, "project.not_found")
            conf = projects.setdefault(key, {})
            conf["v2_root"] = str(root)
            prefs["last"] = key
            recent = self.prefs.view(prefs)["recent_projects"]
            prefs["recent_projects"] = [key] + [p for p in recent if p != key]
            history = self.histories.pop(root, None) or History(root)
            self.histories[root] = history
            if len(self.histories) > 4:
                self.histories.popitem(last=False)
            new = Workspace(root, key, self.prefs, history)
            recover_on_open(root)
            response = new.view(conf)
        new.watch(self.events, conf, initial=True)
        self.active = new
        return response

    def workspace(self, wid):
        if self.active is None or self.active.id != wid:
            raise Problem(409, "workspace.stale")
        return self.active

    def _poll(self):
        while not self.stop.wait(self.interval):
            with self.lock:
                if self.active:
                    try:
                        self.active.watch(self.events)
                    except (OSError, Problem, KeyError):
                        continue

    def close(self):
        self.stop.set()
        self.jobs.close()
        self.events.close()
        self.watcher.join()
