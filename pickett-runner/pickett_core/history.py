"""Read both archive layouts. The index contains only small metadata fields."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re

from . import compat
from .formats import number, par_data
from .storage import (Problem, exact_path, expect, identifier, open_checked, pref_lock, read_checked,
                      read_json, stamp, within, write_json)


def archive_id(root, folder):
    return identifier(os.path.normcase(str(folder.relative_to(root))))


@dataclass
class Run:
    id: str
    folder: Path
    metadata: Path
    stamp: tuple
    meta: dict

    def artifact(self, kind, name):
        return within(self.folder, self.folder / compat.run_layout(self.folder)[kind] / name)


SUMMARY_FIELDS = ("mode", "mode_id", "status", "status_id", "time", "note", "lines", "rms", "norm",
                  "cat_lines", "published", "fit_ok", "parent_run_id", "pinned", "error_info", "error",
                  "cat_sha256", "cat_file_id", "published_at_ns", "published_at", "outcome", "job_id")


def error_info(meta):
    err = meta.get("error_info")
    if isinstance(err, dict) and (err.get("code") or err.get("key")):
        return {"code": err.get("code") or err["key"], "params": err.get("params") or {}}
    if meta.get("error"):
        return {"code": "legacy.error", "params": {"raw": str(meta["error"])}}
    return None


def summarize(run, current, marks=None):
    m = run.meta
    marks = marks or {}
    rms = number(m.get("rms"))
    return dict(run_id=run.id, seq=int(run.folder.name.partition("_")[0]), folder_name=run.folder.name,
                note=marks.get("note", str(m.get("note") or "")), tags=marks.get("tags", []),
                mode_id=compat.normalize_mode(m.get("mode_id") or m.get("mode")) or "unknown",
                status_id="cancelled" if m.get("outcome") == "cancelled" else
                          compat.normalize_status(m.get("status_id") or m.get("status")) or "unknown",
                time=str(m.get("time") or ""), lines=number(m.get("lines")), rms_mhz=rms,
                rms_khz=number(1000 * rms) if rms is not None else None, norm_rms=number(m.get("norm")),
                cat_lines=number(m.get("cat_lines")), published=bool(m.get("published")),
                is_current_published=current == run.id, fit_ok=bool(m.get("fit_ok")),
                parent_run_id=m.get("parent_run_id"), pinned=marks.get("pinned", bool(m.get("pinned"))),
                error_info=error_info(m))


def snapshot(root, path):
    for _ in range(2):
        try:
            with open_checked(root, path) as (stream, st):
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            if st == stamp(within(root, path).stat()):
                return checksum, list(st[:2]) if st[1] else None
        except (OSError, Problem):
            pass
    return None


class History:
    def __init__(self, root):
        self.root = root
        self.cache = {}
        self.by_id = {}

    def annotations(self):
        try:
            result = read_json(self.root, self.root / ".pickett-v2" / "annotations.json")
            if not isinstance(result, dict) or not all(isinstance(v, dict) for v in result.values()):
                raise ValueError()
            return result
        except FileNotFoundError:
            return {}
        except (UnicodeError, ValueError):
            raise Problem(409, "run.invalid_annotations") from None

    def annotate(self, run_id, body):
        run = self.lookup(run_id)
        expect(body and body.keys() <= {"note", "pinned", "tags"}, "meta")
        if "note" in body:
            expect(isinstance(body["note"], str), "note")
        if "pinned" in body:
            expect(type(body["pinned"]) is bool, "pinned")
        if "tags" in body:
            tags = body["tags"]
            expect(isinstance(tags, list) and all(isinstance(t, str) and t.strip() for t in tags), "tags")
            body = dict(body, tags=list(dict.fromkeys(tags)))
        control = self.root / ".pickett-v2"
        with pref_lock(exact_path(self.root, control / "annotations.lock")):
            all_marks = self.annotations()
            marks = all_marks.setdefault(run_id, {})
            marks.update(body)
            write_json(self.root, control / "annotations.json", all_marks)
        current = self.publication(self.scan())[1]
        return summarize(self.lookup(run.id), current, marks)

    def _entries(self):
        for layout in compat.LAYOUTS.values():
            try:
                archive = within(self.root, self.root / layout["root"])
                with os.scandir(archive) as scan:
                    names = [entry.name for entry in scan if re.match(r"^\d+_", entry.name)]
            except (OSError, Problem):
                continue
            for name in names:
                try:
                    folder = within(archive, archive / name)
                    if folder.is_dir() and re.match(r"^\d+_", folder.name):
                        yield folder, dict.fromkeys([layout["meta"], "记录.json", "run.json"])
                except (OSError, Problem):
                    continue

    def scan(self):
        fresh = {}
        seen = set()
        for folder, names in self._entries():
            if folder in seen:
                continue
            for name in names:
                try:
                    path = within(folder, folder / name)
                    st = stamp(path.stat())
                    run = self.cache.get(path)
                    if run is None or st != run.stamp:
                        raw, st = read_checked(folder, path)
                        meta = json.loads(raw.decode("utf-8-sig"))
                        if not isinstance(meta, dict) or not {"mode", "status", "time", "sources"} <= meta.keys():
                            continue
                        small = {k: meta[k] for k in SUMMARY_FIELDS if k in meta}
                        run = Run(archive_id(self.root, folder), folder, path, st, small)
                    fresh[path] = run
                    seen.add(folder)
                    break
                except (OSError, ValueError, Problem):
                    continue
        self.cache = fresh
        self.by_id = {run.id: run for run in fresh.values()}
        return sorted(fresh.values(), key=lambda run: compat.run_sort_key((run.folder, run.meta)), reverse=True)

    def publication(self, runs):
        try:
            cat = within(self.root, self.root / "current.cat")
            exists = cat.is_file()
        except (Problem, OSError):
            exists = False
        published = [r for r in runs if r.meta.get("published")]
        if not published:
            return "none", None, exists
        current = snapshot(self.root, cat) if exists else None
        if current:
            digest, file_id = current
            candidates = []
            for run in published:
                if "cat_sha256" in run.meta:
                    matches = run.meta["cat_sha256"] == digest
                else:
                    try:
                        archived = snapshot(run.folder, run.artifact("predict", "model.cat"))
                    except Problem:
                        archived = None
                    matches = archived and archived[0] == digest
                if matches:
                    candidates.append(run)
            if file_id and any(r.meta.get("cat_file_id") is not None for r in candidates):
                candidates = [r for r in candidates if r.meta.get("cat_file_id") == file_id]
            if candidates:
                run = max(candidates, key=lambda r: compat.publish_sort_key((r.folder, r.meta)))
                return "matched", run.id, exists
        return "unmatched", None, exists

    def listing(self):
        runs = self.scan()
        state, current, exists = self.publication(runs)
        marks = self.annotations()
        return dict(items=[summarize(r, current, marks.get(r.id)) for r in runs], publish_state=state,
                    current_published_run_id=current, current_cat_exists=exists)

    def lookup(self, run_id):
        run = self.by_id.get(run_id)
        if run:
            try:
                folder = within(self.root, run.folder)
                path = within(folder, run.metadata)
                primary = "记录.json" if folder.relative_to(self.root).parts[0] == "运行记录" else "run.json"
                if (folder == run.folder and path == run.metadata and path.name == primary
                        and stamp(path.stat()) == run.stamp):
                    return run
            except (OSError, Problem):
                pass
        self.scan()
        run = self.by_id.get(run_id)
        if run is None:
            raise Problem(404, "run.not_found")
        return run

    def detail(self, run_id, lang=None):
        run = self.lookup(run_id)
        current = None
        if not lang and run.meta.get("published"):
            runs = self.scan()
            run = self.by_id.get(run_id)
            if run is None:
                raise Problem(404, "run.not_found")
            current = self.publication(runs)[1]
        raw, version = read_checked(run.folder, run.metadata)
        if version != run.stamp:
            raise Problem(409, "file.changed")
        meta = json.loads(raw.decode("utf-8-sig"))
        rows = []
        for record in meta.get("residuals") or []:
            if not isinstance(record, (tuple, list)) or len(record) != 6:
                continue
            i, q, o, c, d, e = map(str, record)
            values = list(map(number, (o, c, d, e)))
            if not i.isdecimal() or None in values:
                continue
            rows.append(dict(record_no=int(i), qn=q, observed=values[0], calculated=values[1],
                             difference=values[2], uncertainty=values[3], unit="MHz" if values[3] > 0 else None,
                             raw=[i, q, o, c, d, e]))
        if lang:
            safe = dict(meta, residuals=[r["raw"] for r in rows])
            for k, default in (("lines", ""), ("rms", ""), ("norm", ""), ("parameters", "")):
                safe.setdefault(k, default)
            return compat.describe(run.folder, safe, lang)
        try:
            raw_par, _ = read_checked(run.folder, run.artifact("fit", "model.par"))
            parameters = par_data(compat.decode(raw_par)[0])[0]["parameters"]
        except (OSError, Problem):
            parameters = []
        def exists(kind, name):
            try:
                return run.artifact(kind, name).is_file()
            except (OSError, Problem):
                return False
        src = meta.get("sources") or {}
        return dict(summary=summarize(run, current, self.annotations().get(run.id)), residuals=rows,
                    parameters_raw=meta.get("parameters") or "", parameters=parameters,
                    alerts=[{"severity": "warning", "code": "fit.raw_alert", "params": {"raw": str(s)}}
                            for s in meta.get("alerts") or []],
                    sources={k: src.get(k) or None for k in compat.FILE_KEYS},
                    capacity_info=meta.get("capacity_info"), artifacts={
                        "fit": exists("fit", "model.fit"), "cat": exists("predict", "model.cat")})
