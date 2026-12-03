"""Atomic catalog publication and restart recovery under the per-project writer lock."""

from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import math
import os
import re
import time
import uuid

from . import compat
from .history import History, snapshot
from .storage import Problem, exact_path, pref_lock, read_checked, read_json, replace_file, retry_sharing, write_json


def control(root, name):
    return exact_path(root, root / ".pickett-v2" / name)


def writer(root):
    return pref_lock(control(root, "writer.lock"), blocking=False)


def marker(root, name):
    path = control(root, name)
    try:
        data = read_json(root, path)
        if not isinstance(data, dict):
            raise ValueError()
        return data
    except FileNotFoundError:
        return None
    except ValueError:
        raise Problem(409, "project.invalid_journal") from None


def cat_rows(raw):
    count = 0
    for line in raw.splitlines():
        if not line.strip():
            continue
        try:
            valid = len(line) >= 55 and math.isfinite(float(line[:13]))
        except ValueError:
            valid = False
        if not valid:
            raise Problem(422, "err.cat_invalid")
        count += 1
    if not count:
        raise Problem(422, "err.spcat_invalid")
    return count


def hex_id(value, length):
    return isinstance(value, str) and len(value) == length and re.fullmatch("[0-9a-f]+", value) is not None


def terminal(meta, outcome, error=None):
    legacy = "done" if outcome == "done" else "failed"
    translated = meta.get("status") in compat.LEGACY_ZH_STATUS.values()
    meta.update(status_id=legacy, status=compat.LEGACY_ZH_STATUS[legacy] if translated else legacy, outcome=outcome)
    if error:
        meta.update(error_info={"key": error["code"], "params": error["params"]}, error=error["code"])


def writable_meta(root, run):
    parts = run.metadata.relative_to(root).parts
    if (len(parts) != 3 or parts[0] not in {v["root"] for v in compat.LAYOUTS.values()}
            or parts[-1] not in {"run.json", "记录.json"}):
        raise Problem(403, "path.outside_project")
    return exact_path(root, run.metadata)


def finish_publication(history, pending):
    root = history.root
    run = history.lookup(pending["run_id"])
    path = writable_meta(root, run)
    meta = read_json(root, path)
    meta.update(published=True, cat_sha256=pending["sha256"], cat_file_id=pending["file_id"],
                published_at=pending["at"], published_at_ns=pending["at_ns"])
    if pending["job_id"] is not None:
        if pending["job_id"] != meta.get("job_id"):
            raise Problem(409, "project.invalid_journal")
        terminal(meta, "done")
    write_json(root, path, meta)


def recover_publication(history):
    root = history.root
    pending = marker(root, "publication.json")
    if pending is None:
        return
    file_id = pending.get("file_id")
    valid_file_id = file_id is None or (isinstance(file_id, list) and len(file_id) == 2
                                        and all(type(n) is int for n in file_id))
    if (not {"file_id", "job_id"} <= pending.keys() or not valid_file_id
            or not hex_id(pending.get("stage_id"), 32) or not hex_id(pending.get("run_id"), 64)
            or not hex_id(pending.get("sha256"), 64) or not isinstance(pending.get("at"), str)
            or type(pending.get("at_ns")) is not int
            or (pending["job_id"] is not None and not hex_id(pending["job_id"], 32))):
        raise Problem(409, "project.invalid_journal")
    stage = exact_path(root, root / (".pickett-" + pending["stage_id"] + ".tmp"))
    current = exact_path(root, root / "current.cat")
    # An extant staged file means replace never committed, including on a volume without file IDs.
    if not stage.exists() and current.is_file():
        observed = snapshot(root, current)
        if observed is None:
            raise Problem(409, "file.unavailable")
        if observed == (pending["sha256"], pending["file_id"]):
            finish_publication(history, pending)
    retry_sharing(control(root, "publication.json").unlink)
    stage.unlink(missing_ok=True)


def recover(history):
    """Caller holds writer. Only an abandoned V2 job is eligible for terminal recovery."""
    recover_publication(history)
    root = history.root
    active = marker(root, "active-job.json")
    if active is None:
        return
    if not hex_id(active.get("run_id"), 64) or not hex_id(active.get("job_id"), 32):
        raise Problem(409, "project.invalid_journal")
    try:
        run = history.lookup(active.get("run_id"))
    except Problem as err:
        if err.detail["code"] != "run.not_found":
            raise
    else:
        path = writable_meta(root, run)
        meta = read_json(root, path)
        if meta.get("job_id") == active.get("job_id") and meta.get("status_id") == "running":
            terminal(meta, "failed", {"code": "job.interrupted", "params": {}})
            write_json(root, path, meta)
    retry_sharing(control(root, "active-job.json").unlink)


def recover_on_open(root):
    if not any(control(root, name).exists() for name in ("publication.json", "active-job.json")):
        return
    try:
        with writer(root):
            recover(History(root))
    except Problem as err:
        if err.detail["code"] != "job.busy":
            raise


def publish(history, run_id, *, job_id=None, catalog=None, commit_gate=nullcontext):
    """Caller holds writer. Only the final catalog replacement passes through the job cancel gate."""
    root = history.root
    run = history.lookup(run_id)
    writable_meta(root, run)
    if job_id is None:
        state = compat.normalize_status(run.meta.get("status_id") or run.meta.get("status"))
        if (state == "running" or (state != "done" and not run.meta.get("cat_lines"))
                or compat.normalize_mode(run.meta.get("mode_id") or run.meta.get("mode")) == "fit_only"):
            raise Problem(409, "publish.unavailable")
        try:
            catalog, _ = read_checked(run.folder, run.artifact("predict", "model.cat"))
        except FileNotFoundError:
            raise Problem(409, "publish.unavailable") from None
    elif run.meta.get("job_id") != job_id or not isinstance(catalog, bytes):
        raise Problem(409, "publish.unavailable")
    digest = hashlib.sha256(catalog).hexdigest()
    if job_id is None:
        count = cat_rows(catalog)
        if ((run.meta.get("cat_sha256") and run.meta["cat_sha256"] != digest)
                or (run.meta.get("cat_lines") is not None and str(run.meta["cat_lines"]) != str(count))):
            raise Problem(409, "publish.archive_changed")
        layout = compat.run_layout(run.folder)
        try:
            log, _ = read_checked(run.folder, run.artifact("predict", layout["log"]))
        except FileNotFoundError:
            log = b""
        if re.search(r"(?im)^\s*(?:fatal|error\b)", compat.decode(log)[0]):
            raise Problem(409, "publish.unavailable")
    current = exact_path(root, root / "current.cat")
    stage_id = uuid.uuid4().hex
    stage = exact_path(root, root / (".pickett-" + stage_id + ".tmp"))
    journal = control(root, "publication.json")
    replaced = False
    with stage.open("xb") as handle:
        try:
            handle.write(catalog)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            stage.unlink(missing_ok=True)
            raise
    try:
        st = stage.stat()
        pending = dict(run_id=run_id, job_id=job_id, stage_id=stage_id, sha256=digest,
                       file_id=[st.st_dev, st.st_ino] if st.st_ino else None, at_ns=time.time_ns(),
                       at=datetime.now(timezone.utc).isoformat(timespec="microseconds"))
        write_json(root, journal, pending)
        try:
            replace_file(exact_path(root, stage), exact_path(root, current), commit_gate)
        except PermissionError as err:
            if getattr(err, "winerror", None) in (5, 32, 33):
                raise Problem(409, "publish.in_use") from None
            raise
        replaced = True
        finish_publication(history, pending)
        retry_sharing(journal.unlink)
    finally:
        if not replaced:
            journal.unlink(missing_ok=True)
            stage.unlink(missing_ok=True)
    state, current_id, exists = history.publication(history.scan())
    if current_id != run_id:
        raise Problem(409, "publish.unmatched", run_id=run_id, publish_state=state,
                      current_published_run_id=current_id)
    return dict(run_id=run_id, publish_state=state, current_published_run_id=current_id, current_cat_exists=exists)
