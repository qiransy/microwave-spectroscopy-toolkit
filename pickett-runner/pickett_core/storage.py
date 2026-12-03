"""Local preferences, filesystem authority and encoding-preserving writes."""

from contextlib import contextmanager, nullcontext
from copy import deepcopy
import ctypes
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
import time

from . import compat


class Problem(Exception):
    def __init__(self, status, error_code, **params):
        super().__init__(error_code)
        self.status = status
        self.detail = {"code": error_code, "params": params}


def expect(condition, field):
    if not condition:
        raise Problem(422, "request.invalid_field", field=field)


def within(root, path):
    """root is the canonical directory originally granted, never a newly resolved alias."""
    path = Path(path)
    if os.name == "nt":
        reserved = getattr(os.path, "isreserved", lambda part: Path(part).is_reserved())
        if any(":" in part or reserved(part) for part in path.parts[1:]):
            raise Problem(403, "path.outside_project")
    try:
        final = path.resolve()
    except (OSError, RuntimeError, ValueError):
        raise Problem(403, "path.outside_project") from None
    if not final.is_relative_to(root):
        raise Problem(403, "path.outside_project")
    return final


def handle_path(stream):
    if os.name == "nt":
        import msvcrt
        from ctypes import wintypes

        fn = ctypes.windll.kernel32.GetFinalPathNameByHandleW
        fn.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
        fn.restype = wintypes.DWORD
        handle = msvcrt.get_osfhandle(stream.fileno())
        size = fn(handle, None, 0, 0)
        buf = ctypes.create_unicode_buffer(size + 1)
        if not size or not 0 < fn(handle, buf, len(buf), 0) < len(buf):
            raise OSError("Cannot verify open file")
        name = buf.value
        if name.startswith("\\\\?\\UNC\\"):
            name = "\\\\" + name[8:]
        return Path(name.removeprefix("\\\\?\\"))
    fd = Path("/proc/self/fd") / str(stream.fileno())
    return fd.resolve() if fd.exists() else None


@contextmanager
def open_checked(root, path, *, exact=None):
    target = within(root, path)
    if exact is not None and target != exact:
        raise Problem(403, "path.outside_project")
    if not target.is_file():
        raise FileNotFoundError(target)
    with target.open("rb") as stream:
        opened = handle_path(stream)
        if opened is not None and (not opened.is_relative_to(root) or (exact and opened != exact)):
            raise Problem(403, "path.outside_project")
        info = os.fstat(stream.fileno())
        named = target.stat()
        if not stat.S_ISREG(info.st_mode) or not os.path.samestat(info, named):
            raise Problem(409, "file.changed")
        # Windows stat and fstat can report different ctime semantics. Compare like with like.
        yield stream, stamp(named)
        if stamp(info) != stamp(os.fstat(stream.fileno())) or stamp(named) != stamp(target.stat()):
            raise Problem(409, "file.changed")


def read_checked(root, path, *, exact=None):
    with open_checked(root, path, exact=exact) as (stream, original):
        return stream.read(), original


def stamp(st):
    return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size, st.st_ctime_ns)


def retry_sharing(operation):
    # A Windows reader can briefly deny delete-sharing on an archive or on current.cat.
    deadline = time.monotonic() + 0.75
    while True:
        try:
            return operation()
        except PermissionError as err:
            if getattr(err, "winerror", None) not in (5, 32, 33) or time.monotonic() >= deadline:
                raise
            time.sleep(0.025)


def replace_file(source, dest, gate=nullcontext):
    def replace():
        with gate():
            os.replace(source, dest)
    retry_sharing(replace)


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        replace_file(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def identifier(value):
    return hashlib.sha256(os.fsencode(value)).hexdigest()


def exact_path(root, path):
    if within(root, path) != path:
        raise Problem(403, "path.outside_project")
    return path


def write_json(root, path, data):
    atomic_write(exact_path(root, path), json.dumps(data, ensure_ascii=False, allow_nan=False,
                                                   indent=2).encode("utf-8"))


def read_json(root, path):
    raw, _ = read_checked(root, path, exact=path)
    return json.loads(raw.decode("utf-8-sig"))


@contextmanager
def pref_lock(path, *, blocking=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                # Byte-range locks can extend past EOF.
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except OSError as err:
            if not blocking and err.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise Problem(409, "job.busy") from None
            raise
        try:
            yield
        finally:
            if os.name == "nt":
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


class Preferences:
    def __init__(self, app_dir=None, prefs_dir=None):
        self.app_dir = Path(app_dir or compat.APP_DIR)
        self.build = {}
        try:
            info = json.loads((self.app_dir / "build-info.json").read_text("utf-8-sig"))
            if all(isinstance(info[k], str) for k in ("source_sha256", "git_base")):
                self.build = {k: info[k] for k in ("source_sha256", "git_base")}
                self.build["review"] = bool(info.get("review"))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        base = Path(prefs_dir) if prefs_dir else Path(os.getenv("LOCALAPPDATA") or Path.home()) / "PickettRunner"
        self.path = base / ("review-projects.json" if self.build.get("review") else "projects.json")
        self.lock = threading.RLock()

    def read(self):
        try:
            data = json.loads(self.path.read_text("utf-8-sig"))
            if not isinstance(data, dict) or not isinstance(data.get("projects", {}), dict):
                raise ValueError()
            return data
        except FileNotFoundError:
            return {}
        except (ValueError, UnicodeError):
            raise Problem(409, "prefs.invalid") from None

    @contextmanager
    def edit(self):
        with self.lock, pref_lock(self.path.with_suffix(".lock")):
            data = self.read()
            prev = deepcopy(data)
            yield data
            if prev != data:
                atomic_write(self.path, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))

    @staticmethod
    def view(data):
        projects = data.get("projects", {})
        recent = data.get("recent_projects", list(reversed(projects)))
        lang = data.get("lang")
        return {"lang": lang if lang in ("zh", "en") else compat.detect_system_lang(),
                "theme": data.get("theme") if data.get("theme") in ("light", "dark") else "system",
                "geometry": data.get("geometry") or None,
                "recent_projects": list(dict.fromkeys(x for x in recent if isinstance(x, str) and x))
                if isinstance(recent, list) else []}

    def patch(self, updates):
        expect(updates.keys() <= {"lang", "theme", "geometry", "recent_projects"}, "prefs")
        for k, v in updates.items():
            if k == "lang":
                expect(v in ("en", "zh"), k)
            elif k == "theme":
                expect(v in ("system", "light", "dark"), k)
            elif k == "geometry":
                expect(v is None or isinstance(v, str) and re.fullmatch(r"\d+x\d+(?:[+-]\d+[+-]\d+)?", v), k)
            else:
                expect(isinstance(v, list) and all(isinstance(s, str) and s for s in v), k)
        with self.edit() as data:
            data.update(updates)
            return self.view(data)
