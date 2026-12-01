"""Windows desktop front end for Pickett SPFIT / SPCAT (standard library only)."""
import ctypes
import difflib
import hashlib
import json
import locale
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, simpledialog, ttk


VERSION = "v1.2.0"
REPO_OWNER = "qiransy"
REPO_NAME = "microwave-spectroscopy-toolkit"
REPO_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}"
DOCS_URL_ZH = f"{REPO_URL}/blob/main/pickett-runner/README.md"
DOCS_URL_EN = f"{REPO_URL}/blob/main/pickett-runner/README.en.md"
DOCS_URL = DOCS_URL_ZH
ISSUES_URL = f"{REPO_URL}/issues"
API_REPO_URL = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}"
API_RELEASE_URL = f"{API_REPO_URL}/releases/latest"
API_COMMITS_URL = f"{API_REPO_URL}/commits?per_page=1"

APP_DIR = Path(__file__).resolve().parent
LOCALES_DIR = APP_DIR / "locales"
if not LOCALES_DIR.is_dir() and getattr(sys, "_MEIPASS", None):
    LOCALES_DIR = Path(sys._MEIPASS) / "locales"
try:
    BUILD_INFO = json.loads((APP_DIR / "build-info.json").read_text(encoding="utf-8-sig"))
    if not all(isinstance(BUILD_INFO[k], str) for k in ("source_sha256", "git_base")):
        BUILD_INFO = {}
except (OSError, ValueError, TypeError, KeyError):
    BUILD_INFO = {}
PREFS = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PickettRunner" / (
    "review-projects.json" if BUILD_INFO.get("review") else "projects.json"
)
SUPPORTED_LANGS = ("zh", "en")
MODE_IDS = ("fit_predict", "fit_only", "predict_only")
FILE_KEYS = ("lin", "par", "int", "var")
MODES = ("拟合并更新预测谱", "只拟合", "只预测")
RUN_LABELS = ("▶ 拟合并更新预测谱", "▶ 开始拟合", "▶ 生成预测谱")
LABELS = {"lin": "实验归属 LIN", "par": "拟合模型 PAR", "int": "预测设置 INT", "var": "预测参数 VAR"}
LEGACY_MODE_MAP = {
    "fit_predict": "fit_predict",
    "fit_only": "fit_only",
    "predict_only": "predict_only",
    "拟合并更新预测谱": "fit_predict",
    "只拟合": "fit_only",
    "只预测": "predict_only",
    "Fit & Update Prediction": "fit_predict",
    "Fit Only": "fit_only",
    "Predict Only": "predict_only",
}
LEGACY_STATUS_MAP = {
    "running": "running",
    "done": "done",
    "failed": "failed",
    "运行中": "running",
    "完成": "done",
    "失败": "failed",
    "Running": "running",
    "Done": "done",
    "Failed": "failed",
}
LEGACY_ZH_STATUS = {"running": "运行中", "done": "完成", "failed": "失败"}
LAYOUTS = {
    "zh": {
        "root": "运行记录",
        "meta": "记录.json",
        "input": "输入",
        "fit": "拟合",
        "predict": "预测",
        "log": "运行.log",
        "default_slug": "运行",
    },
    "en": {
        "root": "runs",
        "meta": "run.json",
        "input": "input",
        "fit": "fit",
        "predict": "predict",
        "log": "run.log",
        "default_slug": "run",
    },
}
REQUIRED = (("lin", "par", "int"), ("lin", "par"), ("var", "int"))
PROGRAMS = (("spfit.exe", "spcat.exe"), ("spfit.exe",), ("spcat.exe",))
NUM = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[EeDd][-+]?\d+)?"
_LOCALE_CACHE = {}

THEME = {
    "bg": "#F3F5F8",
    "surface": "#FFFFFF",
    "surface_alt": "#F8FAFC",
    "border": "#DCE3EC",
    "border_strong": "#C3CEDD",
    "text": "#1E293B",
    "muted": "#64748B",
    "accent": "#2563EB",
    "accent_hover": "#1D4ED8",
    "accent_soft": "#EFF6FF",
    "accent_border": "#BFDBFE",
    "success": "#15803D",
    "success_bg": "#ECFDF5",
    "warn": "#B45309",
    "warn_bg": "#FFFBEB",
    "danger": "#B91C1C",
    "danger_bg": "#FEF2F2",
    "zebra": "#F8FAFC",
}


def enable_dpi_awareness():
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def decode(data):
    for encoding in ("utf-8-sig", "gb18030", "cp1252"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            pass
    return data.decode("latin1"), "latin1"


def read(path):
    return decode(Path(path).read_bytes())[0]


_ATOMIC_STATE = threading.local()


def _file_identity(path):
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return [st.st_dev, st.st_ino] if st.st_ino else None


def atomic(path, data):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(data)
        file_id = _file_identity(tmp)
        os.replace(tmp, target)
        if not hasattr(_ATOMIC_STATE, "last_file_ids"):
            _ATOMIC_STATE.last_file_ids = {}
        _ATOMIC_STATE.last_file_ids[target.resolve()] = file_id
    finally:
        tmp.unlink(missing_ok=True)


def dump(path, obj):
    atomic(path, json.dumps(obj, ensure_ascii=False, indent=2).encode("utf8"))


def display_width(text):
    if text.isascii():
        return len(text)
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def pad_left(text, width):
    return " " * max(0, width - display_width(text)) + text


def pad_right(text, width):
    return text + " " * max(0, width - display_width(text))


def detect_system_lang(win_lang_id=None):
    if win_lang_id is not None:
        return "zh" if (int(win_lang_id) & 0x3FF) == 0x04 else "en"
    if sys.platform == "win32":
        try:
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            return "zh" if (lang_id & 0x3FF) == 0x04 else "en"
        except Exception:
            pass
    for candidate in (locale.getlocale()[0], os.environ.get("LC_ALL"), os.environ.get("LANG")):
        text = (candidate or "").strip().lower()
        if text.startswith("zh") or "chinese" in text:
            return "zh"
    return "en"


def load_locale(lang):
    code = lang if lang in SUPPORTED_LANGS else "zh"
    if code not in _LOCALE_CACHE:
        path = LOCALES_DIR / f"{code}.json"
        _LOCALE_CACHE[code] = json.loads(path.read_text(encoding="utf-8"))
    return _LOCALE_CACHE[code]


def tr(key, lang="zh", **kwargs):
    data = load_locale(lang)
    text = data.get(key)
    if text is None and lang != "zh":
        text = load_locale("zh").get(key)
    if text is None:
        text = key
    return text.format(**kwargs) if kwargs else text


def format_error_info(err_info, lang="zh"):
    if not isinstance(err_info, dict) or not err_info.get("key"):
        return ""
    key = err_info["key"]
    params = dict(err_info.get("params") or {})
    if key == "err.missing_exe" and "missing_items" in params and "location_items" in params:
        sep = tr("fmt.list_sep", lang)
        params["missing"] = sep.join(params.pop("missing_items"))
        params["locations"] = sep.join(params.pop("location_items"))
    return tr(key, lang, **params)


class _LocalizedError:
    def __init__(self, key, lang="zh", **params):
        self.key = key
        self.params = params
        super().__init__(format_error_info({"key": key, "params": params}, lang=lang))


class LocalizedValueError(_LocalizedError, ValueError):
    pass


class LocalizedRuntimeError(_LocalizedError, RuntimeError):
    pass


def normalize_mode(value):
    if isinstance(value, int) and 0 <= value < len(MODE_IDS):
        return MODE_IDS[value]
    return LEGACY_MODE_MAP.get(value)


def normalize_status(value):
    return LEGACY_STATUS_MAP.get(value)


def project_layout_key(project, lang="zh"):
    p = Path(project)
    if (p / LAYOUTS["zh"]["root"]).is_dir():
        return "zh"
    if (p / LAYOUTS["en"]["root"]).is_dir():
        return "en"
    return "zh" if lang == "zh" else "en"


def project_layout(project, lang="zh"):
    return LAYOUTS[project_layout_key(project, lang)]


def run_layout(folder):
    p = Path(folder)
    zh = LAYOUTS["zh"]
    en = LAYOUTS["en"]
    if (p / zh["meta"]).is_file() or any((p / zh[k]).is_dir() for k in ("input", "fit", "predict")):
        return zh
    if (p / en["meta"]).is_file() or any((p / en[k]).is_dir() for k in ("input", "fit", "predict")):
        return en
    if p.parent.name == en["root"]:
        return en
    return zh


def run_subpath(folder, kind, filename=""):
    p = Path(folder) / run_layout(folder)[kind]
    return p / filename if filename else p


_EPOCH_NAIVE = datetime(1970, 1, 1)


def _file_sha256(path):
    h = hashlib.sha256()
    try:
        with Path(path).open("rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def _timedelta_to_ns(delta):
    return ((delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds) * 1000


def _parse_iso_timestamp_ns(t_raw):
    text = str(t_raw or "").strip()
    if not text:
        return (0, 0)
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return (0, 0)
    if dt.tzinfo is not None:
        offset = dt.utcoffset() or timedelta(0)
        delta = (dt.replace(tzinfo=None) - _EPOCH_NAIVE) - offset
        return (1, _timedelta_to_ns(delta))
    try:
        local_dt = dt.astimezone()
        offset = local_dt.utcoffset() or timedelta(0)
        delta = (dt - _EPOCH_NAIVE) - offset
        return (1, _timedelta_to_ns(delta))
    except (OSError, OverflowError, ValueError):
        return (1, _timedelta_to_ns(dt - _EPOCH_NAIVE))


def run_sort_key(item):
    folder, meta = item
    t_key = _parse_iso_timestamp_ns(meta.get("time"))
    m = re.match(r"^(\d+)_", folder.name)
    num = int(m[1]) if m else 0
    return (t_key, num, folder.name, str(meta.get("time") or ""))


def publish_sort_key(item):
    folder, meta = item
    if isinstance(meta.get("published_at_ns"), int):
        pub_key = (1, meta["published_at_ns"])
    elif meta.get("published_at"):
        pub_key = _parse_iso_timestamp_ns(meta["published_at"])
    else:
        pub_key = _parse_iso_timestamp_ns(meta.get("time"))
    return (pub_key, run_sort_key((folder, meta)))


def _snapshot_current_cat(path):
    target = Path(path)
    for _ in range(2):
        try:
            with target.open("rb") as f:
                st = os.fstat(f.fileno())
                file_id = [st.st_dev, st.st_ino] if st.st_ino else None
                size = st.st_size
                h = hashlib.sha256()
                while chunk := f.read(65536):
                    h.update(chunk)
                sha = h.hexdigest()
        except OSError:
            return None
        if file_id is None:
            return size, sha, None
        if _file_identity(target) == file_id:
            return size, sha, file_id
    return None


def current_published_run(project, items):
    published = [(p, m) for p, m in items if m.get("published")]
    if not published:
        return None
    snap = _snapshot_current_cat(Path(project) / "current.cat")
    if snap is None:
        return None
    current_size, current_sha, current_file_id = snap
    matching = []
    for p, m in published:
        if "cat_sha256" in m:
            if m["cat_sha256"] == current_sha:
                matching.append((p, m))
        else:
            cat_path = run_subpath(p, "predict", "model.cat")
            try:
                same_size = current_size is None or cat_path.stat().st_size == current_size
            except OSError:
                same_size = False
            if same_size and _file_sha256(cat_path) == current_sha:
                matching.append((p, m))
    if not matching:
        return None
    if current_file_id is not None:
        id_matches = [(p, m) for p, m in matching if m.get("cat_file_id") == current_file_id]
        if id_matches:
            return max(id_matches, key=publish_sort_key)
        if any(m.get("cat_file_id") is not None for _, m in matching):
            return None
    return max(matching, key=publish_sort_key)


def executable_paths(mode, bindir=None, lang="zh"):
    if not isinstance(mode, int):
        norm = normalize_mode(mode)
        if norm is None:
            raise ValueError(f"Unsupported mode: {mode}")
        mode = MODE_IDS.index(norm)
    if bindir is not None:
        directories = (Path(bindir).resolve(),)
    elif getattr(sys, "frozen", False):
        directories = (APP_DIR / "pickett-bin",)
    else:
        directories = (APP_DIR, APP_DIR.parent, APP_DIR.parent.parent)

    found = {}
    missing = []
    for name in PROGRAMS[mode]:
        candidate = next((d / name for d in directories if (d / name).is_file()), None)
        if candidate is None:
            missing.append(name)
        else:
            found[name] = candidate
    if missing:
        raise LocalizedValueError(
            "err.missing_exe",
            lang,
            missing_items=missing,
            location_items=list(map(str, directories)),
        )
    return found


def pickett_float(value):
    return float(value.replace("D", "E").replace("d", "e"))


def build_source(lang="zh"):
    if not BUILD_INFO:
        return tr("build.local_source", lang)
    kind = tr("build.local_review" if BUILD_INFO.get("review") else "build.local_build", lang)
    return tr(
        "build.detail",
        lang,
        kind=kind,
        sha=BUILD_INFO["source_sha256"][:12],
        base=BUILD_INFO["git_base"][:12],
    )


def version_tuple(tag):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:\+[0-9A-Za-z.-]+)?", str(tag or ""), re.I)
    return tuple(map(int, m.groups())) if m else None


def validate_release_url(url):
    if not isinstance(url, str):
        return ""
    text = url.strip()
    if not text or any(ch.isspace() or ord(ch) < 32 for ch in text):
        return ""
    try:
        parts = urllib.parse.urlsplit(text)
        _ = parts.port
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc or not parts.hostname:
        return ""
    return text


def _github_api_urls():
    base = os.environ.get("PICKETT_GITHUB_API_BASE", "").strip().rstrip("/")
    if base and re.fullmatch(r"https?://(?:127\.0\.0\.1|localhost)(?::\d+)?(?:/.*)?", base, re.I):
        return base, f"{base}/releases/latest", f"{base}/commits?per_page=1"
    return API_REPO_URL, API_RELEASE_URL, API_COMMITS_URL


def fetch_github_info(timeout=6, lang="zh"):
    headers = {
        "User-Agent": f"PickettRunner/{VERSION}",
        "Accept": "application/vnd.github+json",
    }

    def get_json(url):
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    repo_url, release_url, commits_url = _github_api_urls()
    info = {"repo_url": REPO_URL, "build_source": build_source(lang)}
    repo = get_json(repo_url)
    info["description"] = repo.get("description") or ""
    info["stars"] = repo.get("stargazers_count", 0)
    info["updated_at"] = (repo.get("pushed_at") or repo.get("updated_at") or "")[:10]

    try:
        rel = get_json(release_url)
        tag = rel.get("tag_name") or ""
        info["release_tag"] = tag
        info["release_name"] = rel.get("name") or tag
        info["release_url"] = validate_release_url(rel.get("html_url"))
        info["release_date"] = (rel.get("published_at") or "")[:10]
        info["release_notes"] = (rel.get("body") or "").strip()
        latest_version, local_version = version_tuple(tag), version_tuple(VERSION)
        info["has_update"] = bool(
            latest_version and local_version and not rel.get("draft") and not rel.get("prerelease")
            and latest_version > local_version
        )
        info["release_status"] = tr(
            "about.release_new" if info["has_update"] else
            "about.release_uncomparable" if not latest_version or not local_version else
            "about.release_same" if latest_version == local_version else
            "about.release_none_newer",
            lang,
        )
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        commits = get_json(commits_url)
        latest = commits[0] if commits else {}
        commit_obj = latest.get("commit") or {}
        info["release_tag"] = ""
        info["commit_sha"] = (latest.get("sha") or "")[:7]
        info["commit_msg"] = (commit_obj.get("message") or "").splitlines()[0] if commit_obj.get("message") else ""
        info["commit_date"] = ((commit_obj.get("committer") or {}).get("date") or "")[:10]
        info["release_url"] = validate_release_url(latest.get("html_url"))
        info["has_update"] = False
    return info


def records(data, nq=0, lang="zh"):
    rows = [s for s in decode(data)[0].splitlines() if s.strip()]
    if not rows:
        raise LocalizedValueError("err.lin_empty", lang)
    keys, freq = [], {}
    for n, line in enumerate(rows, 1):
        q = line[:36]
        fields = [q[i:i + 3].strip() for i in range(0, 36, 3)]
        if nq and sum(bool(x) for x in fields) != 2 * nq:
            raise LocalizedValueError("err.lin_qn_mismatch", lang, line=n, nq=nq)
        keys.append(" ".join(line.split()))
        tail = line[36:].split()
        if tail:
            freq.setdefault(tail[0], set()).add(q)
    repeats = {key: count for key, count in Counter(keys).items() if count > 1}
    blends = [f for f, qs in freq.items() if len(qs) > 1]
    return rows, repeats, blends


def reserve(root, note, default_slug="运行"):
    root.mkdir(parents=True, exist_ok=True)
    nums = [int(m[1]) for p in root.iterdir() if (m := re.match(r"^(\d+)_", p.name))]
    n = max(nums, default=0) + 1
    slug = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", note).strip(" .")[:50] or default_slug
    while True:
        path = root / f"{n:03d}_{slug}"
        try:
            path.mkdir()
            return path
        except FileExistsError:
            n += 1


def invoke(exe, cwd, log_name="运行.log", lang="zh"):
    with (cwd / log_name).open("wb") as log:
        p = subprocess.run(
            [str(exe), "model"],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    if p.returncode:
        raise LocalizedRuntimeError(
            "err.exe_failed",
            lang,
            exe=exe.name,
            code=p.returncode,
            folder=cwd.name,
            log=log_name,
        )
    return read(cwd / log_name)


def fit_summary(report):
    rms = re.findall(r"MICROWAVE RMS\s*=\s*(" + NUM + r")", report)
    norm = re.findall(r"OLD, NEW RMS ERROR=\s*" + NUM + r"\s+(" + NUM + r")", report)
    block = report.rsplit("EXP.FREQ.", 1)[-1].split("NORMALIZED DIAGONAL")[0]
    residuals = []
    for line in block.splitlines():
        if not re.match(r"\s*\d+:", line):
            continue
        # The quantum-number fields are followed by decimal-valued frequencies.
        m = re.match(r"\s*(\d+):\s*(.*?)\s+([-+]?\d+\.\d+)\s+(" + NUM + r")\s+(" + NUM + r")\s+(" + NUM + r")", line)
        if m:
            i, q, obs, calc, diff, err = m.groups()
            residuals.append((i, q.strip(), obs, calc, diff, err))
    params = (
        report.rsplit("CHANGE THIS ITERATION", 1)[-1].split("MICROWAVE AVG")[0].strip()
        if "CHANGE THIS ITERATION" in report
        else ""
    )
    alerts = [s.strip() for s in report.splitlines() if re.search(r"warn|reject|singular|diverg|overflow", s, re.I)]
    return dict(
        rms=rms[-1] if rms else "",
        norm=norm[-1] if norm else "",
        residuals=residuals,
        parameters=params,
        alerts=list(dict.fromkeys(alerts))[-25:],
    )


def _expand_line_capacity(data, required, lang="zh"):
    # SPFIT writes NLINE back as the actual count. A continued fit can have more lines.
    raw = data.splitlines(keepends=True)
    if len(raw) < 2:
        raise LocalizedValueError("err.par_missing_line2", lang)
    m = re.match(rb"^\s*[+-]?\d+[ \t,]+([+-]?\d+)(?=[ \t,\r\n/]|$)", raw[1])
    if m:
        old = int(m[1])
        if 0 < abs(old) < required:
            new = required if old > 0 else -required
            raw[1] = raw[1][: m.start(1)] + str(new).encode("ascii") + raw[1][m.end(1) :]
            return b"".join(raw), {"required": required, "old": old, "new": new}
    return data, None


def ensure_line_capacity(data, required, lang="zh"):
    updated, info = _expand_line_capacity(data, required, lang=lang)
    if info:
        return updated, tr("notice.nline_expanded", lang, **info)
    return updated, ""


def execute(project, mode, note, paths, inputs, publish, nq=0, bindir=None, lang="zh"):
    project = Path(project)
    if isinstance(mode, int):
        mode_idx = mode
        mode_id = MODE_IDS[mode_idx]
    else:
        mode_id = normalize_mode(mode)
        if mode_id is None:
            raise ValueError(f"Unsupported mode: {mode}")
        mode_idx = MODE_IDS.index(mode_id)

    programs = executable_paths(mode_idx, bindir, lang=lang)
    layout = project_layout(project, lang)
    is_zh_layout = layout is LAYOUTS["zh"]
    folder = reserve(project / layout["root"], note, default_slug=layout["default_slug"])
    meta = dict(
        mode=MODES[mode_idx] if is_zh_layout else mode_id,
        mode_id=mode_id,
        note=note,
        sources=paths,
        time=datetime.now().isoformat(timespec="seconds"),
        status=LEGACY_ZH_STATUS["running"] if is_zh_layout else "running",
        status_id="running",
        published=False,
    )
    state = folder / layout["meta"]
    dump(state, meta)
    snap = folder / layout["input"]
    try:
        snap.mkdir()
        for k, data in inputs.items():
            (snap / ("model." + k)).write_bytes(data)
        if mode_idx != 2:
            rows, repeats, blends = records(inputs["lin"], nq, lang=lang)
            meta.update(lines=len(rows), repeats=repeats, same_frequency=blends)
            fit = folder / layout["fit"]
            fit.mkdir()
            for k in ("par", "lin"):
                shutil.copyfile(snap / ("model." + k), fit / ("model." + k))
            par_data, cap_info = _expand_line_capacity(inputs["par"], len(rows), lang=lang)
            if cap_info:
                (fit / "model.par").write_bytes(par_data)
                meta["capacity"] = tr("notice.nline_expanded", lang, **cap_info)
                meta["capacity_info"] = cap_info
            log = invoke(programs["spfit.exe"], fit, log_name=layout["log"], lang=lang)
            report = read(fit / "model.fit")
            if "FIT COMPLETE" not in (report + log).upper() or not (fit / "model.var").stat().st_size:
                raise LocalizedRuntimeError("err.spfit_incomplete", lang)
            meta.update(fit_summary(report))
            meta["fit_ok"] = True
        if mode_idx != 1:
            pred = folder / layout["predict"]
            pred.mkdir()
            shutil.copyfile(snap / "model.int", pred / "model.int")
            shutil.copyfile((snap if mode_idx == 2 else fit) / "model.var", pred / "model.var")
            log = invoke(programs["spcat.exe"], pred, log_name=layout["log"], lang=lang)
            cat = pred / "model.cat"
            with cat.open("rb") as f:
                count = 0
                for row in f:
                    if not row.strip():
                        continue
                    if len(row.rstrip(b"\r\n")) < 55:
                        raise LocalizedRuntimeError("err.cat_invalid", lang)
                    try:
                        freq = float(row[:13])
                    except ValueError:
                        raise LocalizedRuntimeError("err.cat_invalid", lang) from None
                    if not math.isfinite(freq):
                        raise LocalizedRuntimeError("err.cat_invalid", lang)
                    count += 1
            if not count or re.search(r"(?im)^\s*(?:fatal|error\b)", log):
                raise LocalizedRuntimeError("err.spcat_invalid", lang)
            meta["cat_lines"] = count
            if publish:
                cat_bytes = cat.read_bytes()
                current_cat = project / "current.cat"
                atomic(current_cat, cat_bytes)
                file_id = getattr(_ATOMIC_STATE, "last_file_ids", {}).pop(current_cat.resolve(), None)
                meta["published"] = True
                meta["published_at"] = datetime.now(timezone.utc).isoformat(timespec="microseconds")
                meta["published_at_ns"] = time.time_ns()
                meta["cat_sha256"] = hashlib.sha256(cat_bytes).hexdigest()
                if file_id is not None:
                    meta["cat_file_id"] = file_id
        meta["status"] = LEGACY_ZH_STATUS["done"] if is_zh_layout else "done"
        meta["status_id"] = "done"
    except Exception as e:
        err_update = {
            "status": LEGACY_ZH_STATUS["failed"] if is_zh_layout else "failed",
            "status_id": "failed",
            "error": str(e),
        }
        if isinstance(e, _LocalizedError):
            err_update["error_info"] = {"key": e.key, "params": e.params}
        meta.update(err_update)
    dump(state, meta)
    return folder, meta


@lru_cache(maxsize=512)
def _read_run_meta(path, _file_stamp):
    meta = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(meta, dict) or not {"mode", "status", "time", "sources"} <= meta.keys():
        return None
    rows = meta.get("residuals")
    flat_rows = isinstance(rows, list) and all(
        isinstance(row, list) and all(isinstance(field, str) for field in row)
        for row in rows
    )
    return meta, flat_rows


def _copy_run_meta(meta, flat_rows):
    if not flat_rows:
        return deepcopy(meta)
    # SPFIT residual rows contain only strings. Copy their lists in bulk.
    return {
        key: [row.copy() for row in value] if key == "residuals" else deepcopy(value)
        for key, value in meta.items()
    }


def runs(project):
    p = Path(project)
    seen = set()
    result = []
    for layout in (LAYOUTS["zh"], LAYOUTS["en"]):
        root = p / layout["root"]
        try:
            with os.scandir(root) as entries:
                candidates = [entry for entry in entries if re.match(r"^\d+_", entry.name)]
            resolved_root = root.resolve()
        except OSError:
            continue
        meta_names = tuple(dict.fromkeys((layout["meta"], LAYOUTS["zh"]["meta"], LAYOUTS["en"]["meta"])))
        for entry in candidates:
            resolved = resolved_root / entry.name
            try:
                if not entry.is_dir():
                    continue
                if entry.is_symlink() or (os.name == "nt" and entry.stat(follow_symlinks=False).st_reparse_tag):
                    resolved = resolved.resolve()
            except OSError:
                continue
            if resolved in seen:
                continue
            for meta_name in meta_names:
                f = resolved / meta_name
                try:
                    st = f.stat()
                    stamp = st.st_mtime_ns, st.st_size, st.st_ctime_ns, st.st_dev, st.st_ino
                    cached = _read_run_meta(f, stamp)
                except (OSError, ValueError):
                    continue
                if cached is not None:
                    seen.add(resolved)
                    result.append((root / entry.name, _copy_run_meta(*cached)))
                    break
    return sorted(result, key=run_sort_key, reverse=True)


def format_rms_khz(rms_str, lang="zh"):
    try:
        val = pickett_float(str(rms_str))
    except (TypeError, ValueError):
        return ""
    return tr("fmt.khz", lang, val=val * 1000)


def describe(folder, meta, lang="zh"):
    mode_id = normalize_mode(meta.get("mode_id") or meta.get("mode"))
    mode_disp = tr(f"mode.{mode_id}", lang) if mode_id else str(meta.get("mode", ""))
    status_id = normalize_status(meta.get("status_id") or meta.get("status"))
    status_disp = tr(f"status.{status_id}", lang) if status_id else str(meta.get("status", ""))
    out = [
        f"■ {folder.name}",
        tr("report.meta_line", lang, mode=mode_disp, status=status_disp, time=meta["time"]),
    ]
    err_text = format_error_info(meta.get("error_info"), lang) or meta.get("error")
    if err_text:
        out.append(f"{tr('report.err_prefix', lang)} {err_text}")
    if meta.get("fit_ok"):
        cap_info = meta.get("capacity_info")
        if isinstance(cap_info, dict) and {"required", "old", "new"} <= cap_info.keys():
            out.append(f"{tr('report.note_prefix', lang)} {tr('notice.nline_expanded', lang, **cap_info)}")
        elif meta.get("capacity"):
            out.append(f"{tr('report.note_prefix', lang)} {meta['capacity']}")
        rms_khz = format_rms_khz(meta.get("rms", ""), lang=lang)
        rms_disp = (
            tr("report.rms_with_khz", lang, rms=meta["rms"], khz=rms_khz)
            if rms_khz
            else tr("report.rms_mhz", lang, rms=meta["rms"])
        )
        out += [
            tr("report.fit_overview", lang, lines=meta["lines"], rms=rms_disp, norm=meta["norm"]),
            "",
            tr("report.residuals_title", lang),
        ]
        q_width = max([22] + [display_width(v[1]) for v in meta["residuals"] if pickett_float(v[5]) > 0])
        header = (
            f"{pad_left(tr('report.col_no', lang), 4)}  {pad_right(tr('report.col_qn', lang), q_width)}  "
            f"{pad_left(tr('report.col_obs', lang), 13)}  {pad_left(tr('report.col_calc', lang), 13)}  "
            f"{pad_left(tr('report.col_res', lang), 11)}  {pad_left(tr('report.col_unc', lang), 10)}  "
            f"{pad_left(tr('report.col_ratio', lang), 10)}"
        )
        out.append(header)
        out.append("-" * display_width(header))
        ordered = sorted(
            meta["residuals"],
            key=lambda v: abs(pickett_float(v[4]) / pickett_float(v[5])) if pickett_float(v[5]) else 0,
            reverse=True,
        )
        for i, q, o, c, d, e in ordered:
            ef = pickett_float(e)
            if ef > 0:
                df = pickett_float(d)
                out.append(
                    f"{i:>4}  {pad_right(q, q_width)}  "
                    f"{o:>13}  {c:>13}  "
                    f"{1000 * df:>11.2f}  {1000 * ef:>10.2f}  {df / ef:>10.2f}"
                )
        out += ["", tr("report.params_title", lang), meta["parameters"]]
        if meta.get("alerts"):
            out += ["", tr("report.alerts_title", lang)]
            out.extend(meta["alerts"])
    if "cat_lines" in meta:
        cat_status = tr("report.cat_published" if meta.get("published") else "report.cat_archived", lang)
        out += [
            "",
            tr("report.cat_line", lang, count=meta["cat_lines"], status=cat_status),
        ]
    input_dir = run_layout(folder)["input"]
    out += ["", tr("report.sources_title", lang, input_dir=input_dir)] + [
        f"  {k.upper():<4}  {v}" for k, v in meta["sources"].items()
    ]
    return "\n".join(out)


class Window:
    _FONT_FAMILIES = None
    _METRIC_KEYS = ("lines", "rms", "norm", "cat", "state")
    _RESIDUAL_LINE_RE = re.compile(r"^\s*\d+\s+")
    _ALERT_LINE_RE = re.compile(r"warn|reject|singular|diverg|overflow", re.I)
    _REPORT_SECTION_PREFIXES = (
        "逐线结果",
        "参数结果",
        "拟合警告",
        "预测谱 CAT",
        "输入来源",
        "Line-by-line Residuals",
        "Parameter Summary",
        "Fit Warnings",
        "Predicted CAT",
        "Input Sources",
    )

    def __init__(self, root, defer_project_load=False):
        self.root = root
        try:
            self.pref = json.loads(PREFS.read_text(encoding="utf8"))
        except (OSError, ValueError):
            self.pref = {}
        saved_lang = self.pref.get("lang")
        self.lang = saved_lang if saved_lang in SUPPORTED_LANGS else detect_system_lang()

        root.title(self.t("app.window_title"))
        root.geometry("1080x780")
        root.minsize(900, 660)
        root.configure(bg=THEME["bg"])

        if saved_geo := self.pref.get("geometry"):
            try:
                root.geometry(saved_geo)
            except tk.TclError:
                pass

        self._check_indicator_created = False
        self._styles_initialized = False
        self._styled_fonts = None
        self._active_report_kind = "empty"
        self._suppress_tree_select = False
        self._suppress_token = 0
        self.mono_font = self._pick_mono_font()
        self.ui_font = self._pick_ui_font()
        self._configure_styles()

        self.project = tk.StringVar()
        self.mode = tk.StringVar(value=MODE_IDS[0])
        self.paths = {k: tk.StringVar() for k in FILE_KEYS}
        self.filelabels = {k: tk.StringVar() for k in FILE_KEYS}
        self.fullpaths = tk.BooleanVar()
        self.project_name = tk.StringVar(value=self.t("header.no_project"))
        self.result_dir = tk.StringVar()
        self.history_title = tk.StringVar()
        self.check_qn = tk.BooleanVar()
        self.qn_hint = tk.StringVar()
        self.draft_hint = tk.StringVar()
        self.edits = {}
        self._edit_seq = 0
        self._edit_revs = {}
        self.nq = tk.IntVar(value=0)
        self.publish = tk.BooleanVar(value=True)
        self.note = tk.StringVar()
        self.status = tk.StringVar()
        self.pending = queue.Queue()
        self._closed = False
        self._update_queue = queue.Queue()
        self._update_start_id = None
        self._update_poll_id = None
        self._update_checked = False
        self._update_url = ""
        self._update_available = False
        self._tree_idle_id = None
        self._select_render_id = None
        self._poll_id = None
        self._project_queue = queue.Queue()
        self._project_start_id = None
        self._project_poll_id = None
        self._load_gen = 0
        self._loading_project = False
        self._wheel_accum = {}
        self._wheel_ts = {}
        self._preflight_cache = {}
        self._report_cache = {}
        self._compare_cache = {}
        self._folder_index = {}
        self._latest_pub = None
        self._latest_pub_resolved = None
        self._latest_pub_name = None
        self._last_visibility = {}
        self._last_preview_key = None
        self._last_report_key = None
        self._last_go_state = None
        self._last_continue_state = None
        self._last_go_text = None
        self._last_edit_btn_state = {}
        self._last_draft_hint = ""
        self.busy = False
        self.items = []
        self.card_titles = {}
        self.mode_radios = {}
        self.file_title_labels = {}
        self.browse_buttons = {}
        self.edit_buttons = {}
        self.hist_buttons = {}
        self.metric_vars = {k: tk.StringVar(value="—") for k in self._METRIC_KEYS}
        self._metric_raw_vals = {k: "—" for k in self._METRIC_KEYS}
        self._metric_colors = {k: THEME["text"] for k in self._METRIC_KEYS}
        self._metric_items = {}
        self._metrics_last_width = 0
        self.metric_labels = {}
        self.metric_title_labels = {}

        self._build_layout()
        self._bind_smooth_scrolling()
        last_proj = self.pref.get("last", "")
        if defer_project_load and last_proj:
            self._project_start_id = root.after_idle(
                lambda p=last_proj: self.load_project(p, async_load=True) if not self._closed else None
            )
        else:
            self.load_project(last_proj)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._update_start_id = root.after_idle(self._start_update_check)

    def t(self, key, **kwargs):
        return tr(key, self.lang, **kwargs)

    @classmethod
    def _font_families(cls):
        if cls._FONT_FAMILIES is None:
            cls._FONT_FAMILIES = set(tkfont.families())
        return cls._FONT_FAMILIES

    @classmethod
    def _pick_mono_font(cls):
        families = cls._font_families()
        for name in ("Cascadia Mono", "Consolas", "Courier New"):
            if name in families:
                return name
        return "TkFixedFont"

    def _pick_ui_font(self):
        families = self._font_families()
        candidates = (
            ("Microsoft YaHei UI", "Segoe UI", "SimHei")
            if self.lang == "zh"
            else ("Segoe UI", "Microsoft YaHei UI", "Arial")
        )
        for name in candidates:
            if name in families:
                return name
        return "TkDefaultFont"

    @staticmethod
    def _stat_key(path):
        if not path:
            return None
        try:
            p = Path(path)
            if not p.is_file():
                return None
            st = p.stat()
            return (str(p), st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
        except OSError:
            return None

    def _bump_edit_rev(self, k=None):
        self._edit_seq += 1
        if k is None:
            self._edit_revs.clear()
        else:
            self._edit_revs[k] = self._edit_seq

    def _set_edit(self, k, data):
        self.edits[k] = data
        self._bump_edit_rev(k)

    def _pop_edit(self, k):
        if k in self.edits:
            self.edits.pop(k, None)
            self._bump_edit_rev(k)

    def _clear_edits(self):
        if self.edits:
            self.edits.clear()
            self._bump_edit_rev()

    @staticmethod
    def _set_var_if_changed(var, value):
        if var.get() != value:
            var.set(value)

    def _set_grid_visible(self, key, widget, visible):
        if self._last_visibility.get(key) is visible:
            return
        self._last_visibility[key] = visible
        if visible:
            widget.grid()
        else:
            widget.grid_remove()

    def _set_pack_visible(self, key, widget, visible, **pack_kwargs):
        if self._last_visibility.get(key) is visible:
            return
        self._last_visibility[key] = visible
        if visible:
            widget.pack(**pack_kwargs)
        else:
            widget.pack_forget()

    def _set_activity(self, active):
        if not hasattr(self, "progress"):
            return
        if active:
            if not self.progress.winfo_manager():
                self.progress.pack(side="right", padx=(12, 0))
            self.progress.start(16)
        else:
            self.progress.stop()
            if self.progress.winfo_manager():
                self.progress.pack_forget()

    def _apply_style_fonts(self, style):
        ui = (self.ui_font, 9)
        ui_bold = (self.ui_font, 9, "bold")
        ui_title = (self.ui_font, 10, "bold")
        ui_small = (self.ui_font, 8)
        fonts = (self.ui_font, self.mono_font)
        if self._styled_fonts == fonts:
            return
        self._styled_fonts = fonts

        style.configure(".", font=ui)
        style.configure("TLabel", font=ui)
        style.configure("Header.TLabel", font=ui)
        style.configure("AppTitle.TLabel", font=(self.ui_font, 11, "bold"))
        style.configure("CardTitle.TLabel", font=ui_title)
        style.configure("Card.TLabel", font=ui)
        style.configure("Muted.TLabel", font=ui)
        style.configure("MutedBg.TLabel", font=ui)
        style.configure("Draft.TLabel", font=ui_bold)
        style.configure("Status.TLabel", font=ui_small)
        style.configure("TButton", font=ui)
        style.configure("Accent.TButton", font=ui_bold)
        style.configure("Edited.TButton", font=ui_bold)
        style.configure("Ghost.TButton", font=ui)
        style.configure("Update.TButton", font=ui_bold)
        style.configure("Card.TRadiobutton", font=ui)
        style.configure("Card.TCheckbutton", font=ui)
        style.configure("TNotebook.Tab", font=ui_bold)
        style.configure("Treeview", font=ui)
        style.configure("Treeview.Heading", font=ui_bold)

        if hasattr(self, "preview_box"):
            self.preview_box.configure(font=ui)
            self.preview_box.tag_configure("tag_key", foreground=THEME["accent"], font=ui_bold)
            self.preview_box.tag_configure("tag_warn", foreground=THEME["warn"], font=ui_bold)
            self.preview_box.tag_configure("tag_err", foreground=THEME["danger"], font=ui_bold)
        if hasattr(self, "history_title_lbl"):
            self.history_title_lbl.configure(font=ui_title)
        if hasattr(self, "_metric_key_font"):
            self._metric_key_font.configure(family=self.ui_font)
            self._layout_metrics_strip(force=True)

    def _configure_styles(self):
        style = ttk.Style(self.root)
        self.ui_font = self._pick_ui_font()
        if not self._styles_initialized:
            if "clam" in style.theme_names() and style.theme_use() != "clam":
                style.theme_use("clam")

            style.configure(".", background=THEME["bg"], foreground=THEME["text"])
            style.configure("TFrame", background=THEME["bg"])
            style.configure("Header.TFrame", background=THEME["surface"])
            style.configure("Card.TFrame", background=THEME["surface"])
            style.configure("Subtle.TFrame", background=THEME["surface_alt"])
            style.configure("Status.TFrame", background=THEME["surface"])

            style.configure("TLabel", background=THEME["bg"], foreground=THEME["text"])
            style.configure("Header.TLabel", background=THEME["surface"], foreground=THEME["text"])
            style.configure("AppTitle.TLabel", background=THEME["surface"], foreground=THEME["text"])
            style.configure("CardTitle.TLabel", background=THEME["surface"], foreground=THEME["text"])
            style.configure("Card.TLabel", background=THEME["surface"], foreground=THEME["text"])
            style.configure("Muted.TLabel", background=THEME["surface"], foreground=THEME["muted"])
            style.configure("MutedBg.TLabel", background=THEME["bg"], foreground=THEME["muted"])
            style.configure("Draft.TLabel", background=THEME["bg"], foreground=THEME["warn"])
            style.configure("Status.TLabel", background=THEME["surface"], foreground=THEME["muted"])

            style.configure("MetricKey.TLabel", background=THEME["surface_alt"], foreground=THEME["muted"], font=(self.ui_font, 8))
            style.configure("MetricVal.TLabel", background=THEME["surface_alt"], foreground=THEME["text"], font=(self.mono_font, 10, "bold"))

            style.configure("TSeparator", background=THEME["border"])

            style.configure(
                "TButton",
                background=THEME["surface"],
                foreground=THEME["text"],
                bordercolor=THEME["border_strong"],
                lightcolor=THEME["surface"],
                darkcolor=THEME["surface"],
                focuscolor=THEME["accent_soft"],
                borderwidth=1,
                relief="solid",
                padding=(11, 5),
            )
            style.map(
                "TButton",
                background=[("active", THEME["surface_alt"]), ("pressed", "#E8EEF6"), ("disabled", THEME["surface_alt"])],
                bordercolor=[("active", THEME["accent"]), ("disabled", THEME["border"])],
                foreground=[("disabled", THEME["muted"])],
            )

            style.configure(
                "Accent.TButton",
                background=THEME["accent"],
                foreground="#FFFFFF",
                bordercolor=THEME["accent"],
                lightcolor=THEME["accent"],
                darkcolor=THEME["accent"],
                focuscolor=THEME["accent"],
                borderwidth=1,
                relief="solid",
                padding=(18, 7),
            )
            style.map(
                "Accent.TButton",
                background=[("active", THEME["accent_hover"]), ("pressed", "#1E40AF"), ("disabled", "#94A3B8")],
                bordercolor=[("active", THEME["accent_hover"]), ("disabled", "#94A3B8")],
                foreground=[("disabled", "#F8FAFC")],
            )

            style.configure(
                "Edited.TButton",
                background=THEME["warn_bg"],
                foreground=THEME["warn"],
                bordercolor="#F59E0B",
                lightcolor=THEME["warn_bg"],
                darkcolor=THEME["warn_bg"],
                focuscolor=THEME["warn_bg"],
                borderwidth=1,
                relief="solid",
                padding=(11, 5),
            )
            style.map("Edited.TButton", background=[("active", "#FEF3C7")])

            style.configure(
                "Ghost.TButton",
                background=THEME["surface"],
                foreground=THEME["accent"],
                bordercolor=THEME["accent_border"],
                lightcolor=THEME["surface"],
                darkcolor=THEME["surface"],
                focuscolor=THEME["accent_soft"],
                borderwidth=1,
                relief="solid",
                padding=(10, 4),
            )
            style.map("Ghost.TButton", background=[("active", THEME["accent_soft"])])

            style.configure(
                "Update.TButton",
                background=THEME["warn_bg"],
                foreground=THEME["warn"],
                bordercolor="#F59E0B",
                lightcolor=THEME["warn_bg"],
                darkcolor=THEME["warn_bg"],
                focuscolor=THEME["warn_bg"],
                borderwidth=1,
                relief="solid",
                padding=(10, 4),
            )
            style.map("Update.TButton", background=[("active", "#FEF3C7")])

            style.configure(
                "Card.TRadiobutton",
                background=THEME["surface"],
                foreground=THEME["text"],
                indicatorcolor=THEME["surface"],
                focuscolor=THEME["surface"],
            )
            style.map("Card.TRadiobutton", indicatorcolor=[("selected", THEME["accent"])])

            style.configure(
                "Card.TCheckbutton",
                background=THEME["surface"],
                foreground=THEME["text"],
                focuscolor=THEME["surface"],
            )
            if not self._check_indicator_created:
                unchecked = tk.PhotoImage(master=self.root, width=18, height=14)
                unchecked.put(THEME["border_strong"], to=(0, 0, 14, 14))
                unchecked.put(THEME["surface"], to=(1, 1, 13, 13))
                checked = tk.PhotoImage(master=self.root, width=18, height=14)
                checked.put(THEME["accent"], to=(0, 0, 14, 14))
                for x, y in ((3, 7), (4, 8), (5, 9), (6, 8), (7, 7), (8, 6), (9, 5), (10, 4)):
                    checked.put(THEME["surface"], to=(x, y, x + 1, y + 2))
                self.check_indicators = (unchecked, checked)
                style.element_create("Pickett.Checkbutton.indicator", "image", unchecked, ("selected", checked), sticky="")
                self._check_indicator_created = True
            style.layout("Card.TCheckbutton", [
                ("Checkbutton.padding", {"sticky": "nswe", "children": [
                    ("Pickett.Checkbutton.indicator", {"side": "left", "sticky": ""}),
                    ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                        ("Checkbutton.label", {"sticky": "nswe"}),
                    ]}),
                ]}),
            ])

            style.configure(
                "TEntry",
                fieldbackground=THEME["surface"],
                foreground=THEME["text"],
                bordercolor=THEME["border_strong"],
                lightcolor=THEME["surface"],
                darkcolor=THEME["surface"],
                padding=(7, 5),
            )
            style.map(
                "TEntry",
                fieldbackground=[("readonly", THEME["surface_alt"])],
                bordercolor=[("focus", THEME["accent"])],
            )

            style.configure(
                "TSpinbox",
                fieldbackground=THEME["surface"],
                background=THEME["surface_alt"],
                foreground=THEME["text"],
                bordercolor=THEME["border_strong"],
                arrowcolor=THEME["text"],
                padding=(5, 3),
            )

            style.configure("TNotebook", background=THEME["bg"], borderwidth=0, tabmargins=(0, 0, 0, 0))
            style.configure(
                "TNotebook.Tab",
                background="#E5EAF1",
                foreground=THEME["muted"],
                bordercolor=THEME["border"],
                lightcolor="#E5EAF1",
                darkcolor="#E5EAF1",
                padding=(16, 7),
            )
            style.map(
                "TNotebook.Tab",
                background=[("selected", THEME["surface"]), ("active", "#EEF2F7")],
                foreground=[("selected", THEME["accent"]), ("active", THEME["text"])],
                lightcolor=[("selected", THEME["surface"])],
                darkcolor=[("selected", THEME["surface"])],
                expand=[("selected", (0, 2, 0, 0))],
            )

            style.configure(
                "Treeview",
                background=THEME["surface"],
                fieldbackground=THEME["surface"],
                foreground=THEME["text"],
                bordercolor=THEME["border"],
                lightcolor=THEME["border"],
                darkcolor=THEME["border"],
                rowheight=27,
            )
            style.configure(
                "Treeview.Heading",
                background=THEME["surface_alt"],
                foreground=THEME["muted"],
                bordercolor=THEME["border"],
                lightcolor=THEME["surface_alt"],
                darkcolor=THEME["surface_alt"],
                relief="flat",
                padding=(8, 6),
            )
            style.map(
                "Treeview",
                background=[("selected", THEME["accent_soft"])],
                foreground=[("selected", THEME["text"])],
            )
            style.map("Treeview.Heading", background=[("active", "#EDF2F7")])

            style.configure("TPanedwindow", background=THEME["bg"])
            style.configure("Sash", sashthickness=6, gripcount=0, background=THEME["bg"])

            style.configure(
                "Vertical.TScrollbar",
                background="#CBD5E1",
                troughcolor=THEME["surface_alt"],
                bordercolor=THEME["surface_alt"],
                arrowcolor=THEME["muted"],
                lightcolor="#CBD5E1",
                darkcolor="#CBD5E1",
            )
            style.configure(
                "Horizontal.TScrollbar",
                background="#CBD5E1",
                troughcolor=THEME["surface_alt"],
                bordercolor=THEME["surface_alt"],
                arrowcolor=THEME["muted"],
                lightcolor="#CBD5E1",
                darkcolor="#CBD5E1",
            )
            style.configure(
                "Slim.Horizontal.TProgressbar",
                troughcolor=THEME["surface_alt"],
                background=THEME["accent"],
                bordercolor=THEME["border"],
                lightcolor=THEME["accent"],
                darkcolor=THEME["accent"],
                thickness=6,
            )
            self._styles_initialized = True

        self._apply_style_fonts(style)

    def _card(self, parent, title=None, right_widget_fn=None, pad=(14, 10), title_key=None):
        outer = tk.Frame(
            parent,
            bg=THEME["surface"],
            highlightbackground=THEME["border"],
            highlightthickness=1,
            padx=pad[0],
            pady=pad[1],
        )
        if title or right_widget_fn:
            head = tk.Frame(outer, bg=THEME["surface"])
            head.pack(fill="x", pady=(0, 6))
            if title:
                lbl = ttk.Label(head, text=title, style="CardTitle.TLabel")
                lbl.pack(side="left")
                if title_key:
                    self.card_titles[title_key] = lbl
            if right_widget_fn:
                right_widget_fn(head)
            content = tk.Frame(outer, bg=THEME["surface"])
            content.pack(fill="both", expand=True)
            return outer, content
        return outer, outer

    def _bind_smooth_scrolling(self):
        if sys.platform == "win32":
            self.root.bind_all("<MouseWheel>", lambda e: self._on_mousewheel(e, horizontal=False), add="+")
            self.root.bind_all("<Shift-MouseWheel>", lambda e: self._on_mousewheel(e, horizontal=True), add="+")

    @staticmethod
    def _find_scrollable_widget(widget):
        cur = widget
        while cur is not None:
            if isinstance(cur, (tk.Text, ttk.Treeview)):
                return cur
            if isinstance(cur, (tk.Tk, tk.Toplevel)):
                return None
            cur = cur.master
        return None

    def _on_mousewheel(self, event, horizontal=False):
        if self._closed or not getattr(event, "delta", 0):
            return None
        try:
            under = self.root.winfo_containing(event.x_root, event.y_root)
        except (tk.TclError, KeyError):
            return None
        target = self._find_scrollable_widget(under)
        if target is None:
            return None
        if horizontal and not isinstance(target, tk.Text):
            return None
        try:
            lo, hi = target.xview() if horizontal else target.yview()
        except tk.TclError:
            return None
        if lo <= 0.0 and hi >= 1.0:
            return "break"

        key = (str(target), horizontal)
        now = time.monotonic()
        delta_units = -float(event.delta) / 40.0
        prev = self._wheel_accum.get(key, 0.0)
        if now - self._wheel_ts.get(key, 0.0) > 0.25 or (prev * delta_units < 0):
            prev = 0.0
        total = prev + delta_units
        steps = int(total)
        self._wheel_accum[key] = total - steps
        self._wheel_ts[key] = now
        if steps:
            try:
                if horizontal:
                    target.xview_scroll(steps * 2, "units")
                else:
                    target.yview_scroll(steps, "units")
            except tk.TclError:
                pass
        return "break"

    def _populate_lang_menu(self):
        self.lang_menu.delete(0, "end")
        self.lang_menu.configure(
            bg=THEME["surface"],
            fg=THEME["text"],
            activebackground=THEME["accent_soft"],
            activeforeground=THEME["text"],
            font=(self.ui_font, 9),
            bd=1,
        )
        for code in SUPPORTED_LANGS:
            name = self.t(f"lang.{code}")
            label = f"{name}   ✓" if self.lang == code else name
            self.lang_menu.add_command(label=label, command=lambda c=code: self.set_language(c))

    def _show_lang_menu(self):
        self._populate_lang_menu()
        x = self.lang_btn.winfo_rootx()
        y = self.lang_btn.winfo_rooty() + self.lang_btn.winfo_height() + 2
        self.lang_menu.tk_popup(x, y)

    def set_language(self, lang):
        if lang not in SUPPORTED_LANGS or lang == self.lang:
            return
        self.lang = lang
        self.pref["lang"] = lang
        self._configure_styles()
        self._apply_language()
        self.save_pref()

    def _update_project_header(self, archive_dir=None):
        p = self.project.get()
        if p:
            self._set_var_if_changed(self.project_name, self.t("header.project_prefix", name=Path(p).name))
            target = Path(archive_dir) if archive_dir else (Path(p) / project_layout(p, self.lang)["root"])
            self._set_var_if_changed(self.result_dir, str(target))
        else:
            self._set_var_if_changed(self.project_name, self.t("header.no_project"))
            self._set_var_if_changed(self.result_dir, self.t("header.select_project_hint"))

    def _cancel_select_render(self):
        if self._select_render_id is not None:
            try:
                self.root.after_cancel(self._select_render_id)
            except tk.TclError:
                pass
            self._select_render_id = None

    def _flush_pending_selection_render(self):
        if self._select_render_id is not None:
            self._cancel_select_render()
            self.show()

    def _render_selected_report(self):
        self._select_render_id = None
        if self._closed:
            return
        self.show()

    def _on_tree_select(self, _event=None):
        if self._suppress_tree_select or self._closed:
            return
        vals = self.selected()
        if len(vals) == 1:
            self._set_metrics(vals[0][1])
        else:
            self._set_metrics(None)
        self._cancel_select_render()
        self._select_render_id = self.root.after(25, self._render_selected_report)

    def _release_tree_select_suppression(self, token):
        if token == self._suppress_token:
            self._suppress_tree_select = False
            self._tree_idle_id = None

    def _open_update_release(self):
        url = validate_release_url(self._update_url)
        if url:
            webbrowser.open(url)

    def _set_update_available(self, data):
        url = validate_release_url(data.get("release_url")) if isinstance(data, dict) else ""
        if isinstance(data, dict) and data.get("has_update") and url:
            self._update_available = True
            self._update_url = url
            self.update_btn.configure(text=self.t("header.update_available"))
            if not self.update_btn.winfo_manager():
                self.update_btn.pack(side="right", padx=(0, 8), before=self.lang_btn)
        else:
            self._update_available = False
            self._update_url = ""
            self.update_btn.pack_forget()

    def _start_update_check(self):
        self._update_start_id = None
        if self._closed:
            return
        check_lang = self.lang

        def worker():
            try:
                data = fetch_github_info(timeout=5, lang=check_lang)
            except Exception:
                data = None
            self._update_queue.put(data)

        threading.Thread(target=worker, daemon=True).start()
        self._update_poll_id = self.root.after(50, self._poll_update_check)

    def _poll_update_check(self):
        if self._closed:
            return
        try:
            exists = bool(self.root.winfo_exists())
        except tk.TclError:
            return
        if not exists:
            return
        try:
            data = self._update_queue.get_nowait()
        except queue.Empty:
            self._update_poll_id = self.root.after(50, self._poll_update_check)
            return
        self._update_poll_id = None
        self._update_checked = True
        if isinstance(data, dict) and data.get("has_update"):
            self._set_update_available(data)

    def _apply_language(self):
        self.root.title(self.t("app.window_title"))
        self.about_btn.configure(text=self.t("header.about"))
        self.update_btn.configure(text=self.t("header.update_available"))
        self.lang_btn.configure(text=self.t("header.language"))
        self.switch_proj_btn.configure(text=self.t("header.switch_project"))

        self._update_project_header()

        self.tabs.tab(self.main, text=self.t("tab.run"))
        self.tabs.tab(self.hist, text=self.t("tab.history"))

        for key, lbl in self.card_titles.items():
            lbl.configure(text=self.t(key))

        self.fullpaths_cb.configure(text=self.t("run.show_full_paths"))
        self.mode_lbl.configure(text=self.t("run.mode_label"))
        for mode_id, rb in self.mode_radios.items():
            rb.configure(text=self.t(f"mode.{mode_id}"))
        for k, lbl in self.file_title_labels.items():
            lbl.configure(text=self.t(f"file.{k}"))
        for k, btn in self.browse_buttons.items():
            btn.configure(text=self.t("file.browse"))
        self.continue_button.configure(text=self.t("run.use_latest_par"))

        self.note_lbl.configure(text=self.t("run.note_label"))
        self.check_qn_cb.configure(text=self.t("run.check_qn"))
        self.per_level_lbl.configure(text=self.t("run.per_level"))
        self.qn_help_btn.configure(text=self.t("run.qn_help_btn"))
        self.publish_button.configure(text=self.t("run.publish_cat"))
        self.recheck_btn.configure(text=self.t("run.recheck"))

        self.history_tip_lbl.configure(text=self.t("hist.tip"))
        for key, btn in self.hist_buttons.items():
            btn.configure(text=self.t(key))
        for cid, heading_key, _width, anchor, _stretch in self._tree_cols:
            self.tree.heading(cid, text=self.t(heading_key), anchor=anchor)
        self._refresh_metric_titles()

        selected_folders = {folder.resolve() for folder, _ in self.selected()}
        focused_folder = None
        if focus_iid := self.tree.focus():
            try:
                focused_folder = self.items[int(focus_iid)][0].resolve()
            except (ValueError, IndexError):
                focused_folder = None
        was_compare = self._active_report_kind == "compare" and len(selected_folders) == 2

        self._last_edit_btn_state.clear()
        self._last_go_text = None
        self._last_preview_key = None
        self._last_report_key = None
        self._last_draft_hint = None

        self.history(
            preserve_selection=selected_folders,
            preserve_focus=focused_folder,
            reload_disk=False,
            skip_clear_report=bool(selected_folders),
        )
        self.refresh()

        if was_compare and len(self.selected()) == 2:
            self.compare()
        elif len(self.selected()) == 1:
            self.show()

        if self.busy:
            self.status.set(self.t("status.running_mode", mode=self.t(f"mode.{self.mode.get()}")))
        elif self._loading_project:
            self.status.set(self.t("status.loading_project"))

    def _build_layout(self):
        # Top application header (flattened containers for fast Win32 layout)
        header_wrap = tk.Frame(self.root, bg=THEME["surface"])
        header_wrap.pack(fill="x")
        header = tk.Frame(header_wrap, bg=THEME["surface"], padx=16, pady=8)
        header.pack(fill="x")
        ttk.Label(header, text="Pickett Runner", style="AppTitle.TLabel").pack(side="left")
        self.about_btn = ttk.Button(header, text=self.t("header.about"), style="Ghost.TButton", command=self.show_about)
        self.about_btn.pack(side="right")
        self.lang_btn = ttk.Button(header, text=self.t("header.language"), style="Ghost.TButton", command=self._show_lang_menu)
        self.lang_btn.pack(side="right", padx=(0, 8))
        self.update_btn = ttk.Button(
            header,
            text=self.t("header.update_available"),
            style="Update.TButton",
            command=self._open_update_release,
        )
        self.lang_menu = tk.Menu(self.root, tearoff=0)
        tk.Frame(header_wrap, bg=THEME["border"], height=1).pack(fill="x")

        project_bar = tk.Frame(header_wrap, bg=THEME["surface"], padx=16, pady=7)
        project_bar.pack(fill="x")
        self.switch_proj_btn = ttk.Button(project_bar, text=self.t("header.switch_project"), command=self.choose_project)
        self.switch_proj_btn.pack(side="right", padx=(10, 0))
        ttk.Label(project_bar, textvariable=self.project_name, style="CardTitle.TLabel", width=24).pack(side="left", padx=(0, 8))
        proj_entry = ttk.Entry(project_bar, textvariable=self.result_dir, state="readonly")
        proj_entry.pack(side="left", fill="x", expand=True)
        tk.Frame(header_wrap, bg=THEME["border"], height=1).pack(fill="x")

        # Bottom status bar (packed before notebook so it stays pinned at bottom)
        status_wrap = tk.Frame(self.root, bg=THEME["surface"])
        status_wrap.pack(fill="x", side="bottom")
        tk.Frame(status_wrap, bg=THEME["border"], height=1).pack(fill="x")
        status_bar = tk.Frame(status_wrap, bg=THEME["surface"], padx=14, pady=5)
        status_bar.pack(fill="x")
        ttk.Label(status_bar, textvariable=self.status, style="Status.TLabel").pack(side="left")
        self.progress = ttk.Progressbar(
            status_bar,
            mode="indeterminate",
            length=110,
            style="Slim.Horizontal.TProgressbar",
        )

        # Main workspace directly in root (eliminates redundant wrapper depth)
        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=14, pady=(10, 8))

        self.main = tk.Frame(self.tabs, bg=THEME["bg"], padx=12, pady=8)
        self.hist = tk.Frame(self.tabs, bg=THEME["bg"], padx=12, pady=10)
        self.tabs.add(self.main, text=self.t("tab.run"))
        self.tabs.add(self.hist, text=self.t("tab.history"))

        self._build_run_tab()
        self._build_history_tab()

    def _build_run_tab(self):
        actions = tk.Frame(self.main, bg=THEME["bg"])
        actions.pack(fill="x", pady=(0, 6))
        self.go = ttk.Button(actions, text=self.t(f"run_btn.{MODE_IDS[0]}"), style="Accent.TButton", command=self.start)
        self.go.pack(side="right")
        ttk.Label(actions, textvariable=self.draft_hint, style="Draft.TLabel").pack(side="left")

        # Card 1: Mode & Input files
        def mode_right(parent):
            self.fullpaths_cb = ttk.Checkbutton(
                parent,
                text=self.t("run.show_full_paths"),
                variable=self.fullpaths,
                style="Card.TCheckbutton",
                command=self.refresh,
            )
            self.fullpaths_cb.pack(side="right")

        card1, c1 = self._card(self.main, self.t("run.card1_title"), right_widget_fn=mode_right, title_key="run.card1_title")
        card1.pack(fill="x", pady=(0, 8))
        c1.columnconfigure(1, weight=1)

        switches = tk.Frame(c1, bg=THEME["surface"])
        switches.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        self.mode_lbl = ttk.Label(switches, text=self.t("run.mode_label"), style="Muted.TLabel")
        self.mode_lbl.pack(side="left", padx=(0, 6))
        for mode_id in MODE_IDS:
            rb = ttk.Radiobutton(
                switches,
                text=self.t(f"mode.{mode_id}"),
                variable=self.mode,
                value=mode_id,
                style="Card.TRadiobutton",
                command=self.refresh,
            )
            rb.pack(side="left", padx=(0, 16))
            self.mode_radios[mode_id] = rb

        self.controls = {}
        for i, k in enumerate(FILE_KEYS, 1):
            title = ttk.Label(c1, text=self.t(f"file.{k}"), style="Card.TLabel", width=15)
            title.grid(row=i, column=0, sticky="w", pady=3)
            self.file_title_labels[k] = title
            entry = ttk.Entry(c1, textvariable=self.filelabels[k], state="readonly")
            entry.grid(row=i, column=1, sticky="ew", padx=(4, 8), pady=3)
            browse = ttk.Button(c1, text=self.t("file.browse"), command=lambda k=k: self.browse(k))
            browse.grid(row=i, column=2, pady=3)
            self.browse_buttons[k] = browse
            edit = None
            if k in ("par", "int"):
                edit = ttk.Button(c1, text=self.t("file.edit_copy"), command=lambda k=k: self.editor(k))
                edit.grid(row=i, column=3, padx=(6, 0), pady=3)
                self.edit_buttons[k] = edit
            self.controls[k] = [w for w in (title, entry, browse, edit) if w is not None]

        self.continue_button = ttk.Button(c1, text=self.t("run.use_latest_par"), command=self.latest)
        self.continue_button.grid(row=5, column=1, columnspan=3, sticky="w", padx=(4, 0), pady=(4, 0))
        self.continue_row = self.continue_button

        # Card 2: Note & validation options
        card2, c2 = self._card(self.main, self.t("run.card2_title"), title_key="run.card2_title")
        card2.pack(fill="x", pady=(0, 8))
        c2.columnconfigure(1, weight=1)

        self.note_lbl = ttk.Label(c2, text=self.t("run.note_label"), style="Card.TLabel", width=15)
        self.note_lbl.grid(row=0, column=0, sticky="w", pady=(0, 6))
        ttk.Entry(c2, textvariable=self.note).grid(row=0, column=1, sticky="ew", padx=(4, 0), pady=(0, 6))

        self.qn_box = tk.Frame(c2, bg=THEME["surface"])
        self.qn_box.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        self.check_qn_cb = ttk.Checkbutton(
            self.qn_box,
            text=self.t("run.check_qn"),
            variable=self.check_qn,
            style="Card.TCheckbutton",
            command=self.refresh,
        )
        self.check_qn_cb.pack(side="left")
        self.qn_options = tk.Frame(self.qn_box, bg=THEME["surface"])
        self.qn_options.pack(side="left", padx=(12, 0))
        self.per_level_lbl = ttk.Label(self.qn_options, text=self.t("run.per_level"), style="Card.TLabel")
        self.per_level_lbl.pack(side="left")
        ttk.Spinbox(
            self.qn_options,
            from_=1,
            to=6,
            width=3,
            textvariable=self.nq,
            state="readonly",
            command=self.refresh,
        ).pack(side="left", padx=4)
        ttk.Label(self.qn_options, textvariable=self.qn_hint, style="Muted.TLabel").pack(side="left")
        self.qn_help_btn = ttk.Button(
            self.qn_box,
            text=self.t("run.qn_help_btn"),
            style="Ghost.TButton",
            command=lambda: messagebox.showinfo(self.t("run.qn_help_title"), self.t("run.qn_help_body")),
        )
        self.qn_help_btn.pack(side="right")

        self.publish_button = ttk.Checkbutton(
            c2,
            text=self.t("run.publish_cat"),
            variable=self.publish,
            style="Card.TCheckbutton",
        )
        self.publish_button.grid(row=2, column=0, columnspan=2, sticky="w")
        self.publish_row = self.publish_button

        # Card 3: Live preflight summary (fills remaining vertical space cleanly)
        def precheck_right(parent):
            self.recheck_btn = ttk.Button(parent, text=self.t("run.recheck"), command=lambda: self.refresh(force=True))
            self.recheck_btn.pack(side="right")

        card3, c3 = self._card(self.main, self.t("run.card3_title"), right_widget_fn=precheck_right, title_key="run.card3_title")
        card3.pack(fill="both", expand=True, pady=(0, 4))
        self.preview_box = tk.Text(
            c3,
            height=6,
            wrap="word",
            relief="flat",
            bg=THEME["surface_alt"],
            fg=THEME["text"],
            highlightbackground=THEME["border"],
            highlightthickness=1,
            padx=10,
            pady=8,
            font=(self.ui_font, 9),
            state="disabled",
        )
        preview_scroll = ttk.Scrollbar(c3, orient="vertical", command=self.preview_box.yview)
        preview_scroll.pack(side="right", fill="y")
        self.preview_box.configure(yscrollcommand=preview_scroll.set)
        self.preview_box.pack(side="left", fill="both", expand=True)
        self.preview_box.tag_configure("tag_key", foreground=THEME["accent"], font=(self.ui_font, 9, "bold"))
        self.preview_box.tag_configure("tag_warn", foreground=THEME["warn"], font=(self.ui_font, 9, "bold"))
        self.preview_box.tag_configure("tag_err", foreground=THEME["danger"], font=(self.ui_font, 9, "bold"))
        self.preview_box.tag_configure("tag_muted", foreground=THEME["muted"])

        self.note.trace_add("write", lambda *_: self.update_draft_hint())

    def _build_metrics_strip(self, parent):
        self._metric_key_font = tkfont.Font(root=self.root, family=self.ui_font, size=8)
        self._metric_val_font = tkfont.Font(root=self.root, family=self.mono_font, size=10, weight="bold")
        key_h = self._metric_key_font.metrics("linespace")
        val_h = self._metric_val_font.metrics("linespace")
        canvas_h = max(46, key_h + val_h + 15)

        self.metrics_canvas = tk.Canvas(
            parent,
            height=canvas_h,
            bg=THEME["surface"],
            highlightthickness=0,
            bd=0,
        )
        self.metrics_canvas.pack(fill="x", pady=(0, 8))
        for mkey in self._METRIC_KEYS:
            rect = self.metrics_canvas.create_rectangle(
                0, 0, 10, canvas_h - 1,
                fill=THEME["surface_alt"],
                outline=THEME["border"],
                width=1,
            )
            title_id = self.metrics_canvas.create_text(
                10, 6,
                anchor="nw",
                text=self.t(f"metric.{mkey}"),
                fill=THEME["muted"],
                font=self._metric_key_font,
            )
            val_id = self.metrics_canvas.create_text(
                10, 6 + key_h + 2,
                anchor="nw",
                text="—",
                fill=THEME["text"],
                font=self._metric_val_font,
            )
            self._metric_items[mkey] = (rect, title_id, val_id)
        self.metrics_canvas.bind("<Configure>", self._on_metrics_configure)

    def _clip_metric_text(self, text, font_obj, max_px):
        if max_px <= 16 or font_obj.measure(text) <= max_px:
            return text
        ellipsis = "…"
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if font_obj.measure(text[:mid] + ellipsis) <= max_px:
                lo = mid
            else:
                hi = mid - 1
        return (text[:lo] + ellipsis) if lo > 0 else ellipsis

    def _on_metrics_configure(self, event):
        if abs(event.width - self._metrics_last_width) >= 1:
            self._layout_metrics_strip(width=event.width)

    def _layout_metrics_strip(self, width=None, force=False):
        if not hasattr(self, "metrics_canvas"):
            return
        w = width if width is not None else self.metrics_canvas.winfo_width()
        if w < 20:
            return
        key_h = self._metric_key_font.metrics("linespace")
        val_h = self._metric_val_font.metrics("linespace")
        pad_y = 6
        gap_y = 2
        h = max(46, pad_y + key_h + gap_y + val_h + pad_y)
        if force or int(self.metrics_canvas.cget("height")) != h:
            self.metrics_canvas.configure(height=h)
        self._metrics_last_width = w
        gap = 6
        n = len(self._METRIC_KEYS)
        box_w = (w - gap * (n - 1)) / n
        max_text_w = max(20, int(box_w) - 18)
        for idx, mkey in enumerate(self._METRIC_KEYS):
            x0 = round(idx * (box_w + gap))
            x1 = (w - 1) if idx == n - 1 else round(x0 + box_w) - 1
            rect, title_id, val_id = self._metric_items[mkey]
            self.metrics_canvas.coords(rect, x0, 0, x1, h - 1)
            self.metrics_canvas.coords(title_id, x0 + 10, pad_y)
            self.metrics_canvas.coords(val_id, x0 + 10, pad_y + key_h + gap_y)
            self.metrics_canvas.itemconfigure(
                title_id,
                text=self._clip_metric_text(self.t(f"metric.{mkey}"), self._metric_key_font, max_text_w),
            )
            self.metrics_canvas.itemconfigure(
                val_id,
                text=self._clip_metric_text(self._metric_raw_vals[mkey], self._metric_val_font, max_text_w),
                fill=self._metric_colors[mkey],
            )

    def _refresh_metric_titles(self):
        if not hasattr(self, "metrics_canvas"):
            return
        w = self.metrics_canvas.winfo_width()
        n = len(self._METRIC_KEYS)
        max_text_w = max(20, int((w - 6 * (n - 1)) / n) - 18) if w >= 20 else 9999
        for mkey in self._METRIC_KEYS:
            _rect, title_id, _val_id = self._metric_items[mkey]
            self.metrics_canvas.itemconfigure(
                title_id,
                text=self._clip_metric_text(self.t(f"metric.{mkey}"), self._metric_key_font, max_text_w),
            )

    def _build_history_tab(self):
        self.history_title_lbl = ttk.Label(self.hist, textvariable=self.history_title, font=(self.ui_font, 10, "bold"))
        self.history_title_lbl.pack(anchor="w")
        self.history_tip_lbl = ttk.Label(
            self.hist,
            text=self.t("hist.tip"),
            style="MutedBg.TLabel",
        )
        self.history_tip_lbl.pack(anchor="w", pady=(0, 6))

        groups = (
            [("hist.btn_fit", lambda: self.open_item("fit", "model.fit")),
             ("hist.btn_cat", lambda: self.open_item("predict", "model.cat")),
             ("hist.btn_dir", lambda: self.open_item())],
            [("hist.btn_reuse_par", lambda: self.reuse(False)),
             ("hist.btn_reuse_input", lambda: self.reuse(True))],
            [("hist.btn_compare", self.compare),
             ("hist.btn_copy", self.copy_report),
             ("hist.btn_export", self.export)],
        )
        files_and_parameters = tk.Frame(self.hist, bg=THEME["bg"])
        files_and_parameters.pack(fill="x", pady=(0, 5))
        summaries = tk.Frame(self.hist, bg=THEME["bg"])
        summaries.pack(fill="x", pady=(0, 8))
        for i, (row, group) in enumerate(zip((files_and_parameters, files_and_parameters, summaries), groups)):
            if i == 1:
                ttk.Separator(row, orient="vertical").pack(side="left", fill="y", padx=8, pady=2)
            for key, fn in group:
                btn = ttk.Button(row, text=self.t(key), command=fn)
                btn.pack(side="left", padx=(0, 5))
                self.hist_buttons[key] = btn

        pane = ttk.PanedWindow(self.hist, orient="vertical")
        pane.pack(fill="both", expand=True)

        # Upper pane: Runs table (single flat frame instead of 3 nested wrappers)
        upper_card = tk.Frame(
            pane,
            bg=THEME["surface"],
            highlightbackground=THEME["border"],
            highlightthickness=1,
            padx=10,
            pady=8,
        )
        upper_card.rowconfigure(0, weight=1)
        upper_card.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            upper_card,
            columns=("name", "lines", "rms", "state", "pub"),
            show="headings",
            selectmode="extended",
            height=8,
        )
        self._tree_cols = (
            ("name", "hist.col_name", 360, "w", True),
            ("lines", "hist.col_lines", 90, "e", False),
            ("rms", "hist.col_rms", 115, "e", False),
            ("state", "hist.col_state", 85, "center", False),
            ("pub", "hist.col_pub", 115, "center", False),
        )
        for cid, heading_key, width, anchor, stretch in self._tree_cols:
            self.tree.heading(cid, text=self.t(heading_key), anchor=anchor)
            self.tree.column(cid, width=width, anchor=anchor, stretch=stretch)
        self.tree.tag_configure("odd", background=THEME["surface"])
        self.tree.tag_configure("even", background=THEME["zebra"])
        self.tree.tag_configure("fail", foreground=THEME["danger"], background=THEME["danger_bg"])
        self.tree.tag_configure("published", foreground=THEME["accent"])

        tree_scroll = ttk.Scrollbar(upper_card, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        tree_scroll.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.tree.bind("<Double-1>", lambda _: self.open_default_item())

        # Lower pane: 1-HWND Canvas metrics strip + highlighted report text
        lower_card = tk.Frame(
            pane,
            bg=THEME["surface"],
            highlightbackground=THEME["border"],
            highlightthickness=1,
            padx=10,
            pady=10,
        )
        self._build_metrics_strip(lower_card)

        self.report = self.textbox(lower_card, readonly=True)
        self.report.configure(height=10)
        self._configure_report_tags(self.report)

        pane.add(upper_card, weight=2)
        pane.add(lower_card, weight=3)

    def textbox(self, parent, readonly=False, undo=False):
        outer = tk.Frame(parent, bg=THEME["surface"], highlightbackground=THEME["border"], highlightthickness=1)
        outer.pack(fill="both", expand=True)
        t = tk.Text(
            outer,
            wrap="none",
            font=(self.mono_font, 10),
            bg=THEME["surface"],
            fg=THEME["text"],
            insertbackground=THEME["accent"],
            selectbackground=THEME["accent_soft"],
            selectforeground=THEME["text"],
            relief="flat",
            padx=10,
            pady=8,
            undo=undo,
            maxundo=-1 if undo else 0,
            autoseparators=undo,
        )
        y = ttk.Scrollbar(outer, command=t.yview)
        x = ttk.Scrollbar(outer, orient="horizontal", command=t.xview)
        outer.rowconfigure(0, weight=1)
        outer.columnconfigure(0, weight=1)
        t.grid(row=0, column=0, sticky="nsew")
        y.grid(row=0, column=1, sticky="ns")
        x.grid(row=1, column=0, sticky="ew")
        t.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        if readonly:
            t.configure(state="disabled")
        return t

    def _configure_report_tags(self, t):
        t.tag_configure("heading", foreground=THEME["accent"], font=(self.mono_font, 10, "bold"))
        t.tag_configure("section", foreground=THEME["text"], font=(self.mono_font, 10, "bold"))
        t.tag_configure("sep", foreground=THEME["border_strong"])
        t.tag_configure("err", foreground=THEME["danger"], background=THEME["danger_bg"])
        t.tag_configure("warn", foreground=THEME["warn"], background=THEME["warn_bg"])
        t.tag_configure("diff_add", foreground=THEME["success"], background=THEME["success_bg"])
        t.tag_configure("diff_del", foreground=THEME["danger"], background=THEME["danger_bg"])
        t.tag_configure("diff_hunk", foreground=THEME["accent"], background=THEME["accent_soft"])

    def _set_preview(self, entries):
        preview_key = (self.lang, tuple(entries))
        if preview_key == self._last_preview_key:
            return
        self._last_preview_key = preview_key
        self.preview_box.configure(state="normal")
        self.preview_box.delete("1.0", "end")
        if not entries:
            self.preview_box.insert("end", self.t("preflight.empty"), "tag_muted")
        else:
            for idx, (prefix, body, tag) in enumerate(entries):
                if idx:
                    self.preview_box.insert("end", "\n")
                if prefix:
                    self.preview_box.insert("end", prefix, tag or "tag_key")
                self.preview_box.insert("end", body, tag if not prefix and tag else "")
        self.preview_box.configure(state="disabled")

    def _set_metrics(self, meta=None):
        if not meta:
            values = {k: "—" for k in self._METRIC_KEYS}
            state_color = THEME["text"]
        else:
            lines_val = self.t("metric.lines_val", count=meta["lines"]) if "lines" in meta else "—"
            if meta.get("rms"):
                khz = format_rms_khz(meta["rms"], lang=self.lang)
                rms_val = khz if khz else f"{meta['rms']} MHz"
            else:
                rms_val = "—"
            norm_val = meta.get("norm") or "—"
            if "cat_lines" in meta:
                suffix = self.t("metric.published_suffix") if meta.get("published") else ""
                cat_val = self.t("metric.cat_val", count=meta["cat_lines"], suffix=suffix)
            else:
                cat_val = "—"
            status_id = normalize_status(meta.get("status_id") or meta.get("status"))
            state_disp = self.t(f"status.{status_id}") if status_id else meta.get("status", "—")
            state_color = (
                THEME["success"] if status_id == "done" else THEME["danger"] if status_id == "failed" else THEME["text"]
            )
            values = {
                "lines": lines_val,
                "rms": rms_val,
                "norm": norm_val,
                "cat": cat_val,
                "state": state_disp,
            }

        w = self.metrics_canvas.winfo_width() if hasattr(self, "metrics_canvas") else 0
        n = len(self._METRIC_KEYS)
        max_text_w = max(20, int((w - 6 * (n - 1)) / n) - 18) if w >= 20 else 9999
        for k in self._METRIC_KEYS:
            val = values[k]
            color = state_color if k == "state" else THEME["text"]
            if self._metric_raw_vals[k] != val or self._metric_colors[k] != color:
                self._metric_raw_vals[k] = val
                self._metric_colors[k] = color
                self._set_var_if_changed(self.metric_vars[k], val)
                if k in self._metric_items:
                    _rect, _title_id, val_id = self._metric_items[k]
                    self.metrics_canvas.itemconfigure(
                        val_id,
                        text=self._clip_metric_text(val, self._metric_val_font, max_text_w),
                        fill=color,
                    )

    def update_draft_hint(self):
        text = self.t("run.draft_hint") if self.edits or self.note.get().strip() else ""
        if text != self._last_draft_hint:
            self._last_draft_hint = text
            self.draft_hint.set(text)

    def qn_count(self):
        return self.nq.get() if self.check_qn.get() else 0

    def save_pref(self, store_draft=False):
        p = self.project.get()
        self.pref["lang"] = self.lang
        self.pref["geometry"] = self.root.geometry()
        if p:
            mode_id = normalize_mode(self.mode.get()) or MODE_IDS[0]
            conf = self.pref.setdefault("projects", {}).setdefault(p, {})
            conf.update(
                paths={k: v.get() for k, v in self.paths.items()},
                nq=self.qn_count(),
                qn_choice=self.nq.get(),
                mode=MODES[MODE_IDS.index(mode_id)],
                publish=self.publish.get(),
            )
            if store_draft:
                conf["draft"] = {
                    "note": self.note.get(),
                    "edits": {k: {"path": self.paths[k].get(), "hex": v.hex()} for k, v in self.edits.items()},
                }
            self.pref["last"] = p
        dump(PREFS, self.pref)

    def _cancel_project_load(self):
        self._load_gen += 1
        self._loading_project = False
        if not self.busy:
            self._set_activity(False)
        for attr in ("_project_start_id", "_project_poll_id"):
            cb_id = getattr(self, attr, None)
            if cb_id is not None:
                try:
                    self.root.after_cancel(cb_id)
                except tk.TclError:
                    pass
                setattr(self, attr, None)

    def _start_async_project_history(self, project_path):
        self._load_gen += 1
        gen = self._load_gen
        self._loading_project = True
        self._history_loaded_for = None
        self.items = []
        self._folder_index = {}
        self._latest_pub = None
        self._latest_pub_resolved = None
        self._latest_pub_name = None
        self._report_cache.clear()
        self._compare_cache.clear()
        self._last_report_key = None
        self._cancel_select_render()

        self._last_go_state = "disabled"
        self.go.configure(state="disabled")
        self._last_continue_state = "disabled"
        self.continue_button.configure(state="disabled")

        self._suppress_tree_select = True
        try:
            self.tree.delete(*self.tree.get_children())
        finally:
            self._suppress_token += 1
            tok = self._suppress_token
            self._tree_idle_id = self.root.after_idle(lambda t=tok: self._release_tree_select_suppression(t))

        self._set_var_if_changed(self.history_title, self.t("hist.title", name=Path(project_path).name, count=0))
        self._set_metrics(None)
        self._active_report_kind = "empty"
        self.set_report("")
        self.status.set(self.t("status.loading_project"))
        if not self.busy:
            self._set_activity(True)

        proj = Path(project_path)

        def worker():
            try:
                items = runs(proj)
                latest_pub = current_published_run(proj, items)
            except Exception:
                items, latest_pub = [], None
            self._project_queue.put((gen, project_path, items, latest_pub))

        threading.Thread(target=worker, daemon=True).start()
        self._project_poll_id = self.root.after(25, self._poll_project_load)

    def _poll_project_load(self):
        self._project_poll_id = None
        if self._closed:
            return
        current_project = self.project.get()
        matched_msg = None
        while True:
            try:
                msg = self._project_queue.get_nowait()
            except queue.Empty:
                break
            if msg[0] == self._load_gen and msg[1] == current_project:
                matched_msg = msg
        if matched_msg is None:
            if self._loading_project:
                self._project_poll_id = self.root.after(25, self._poll_project_load)
            return
        _gen, _project_path, items, latest_pub = matched_msg
        self._loading_project = False
        if not self.busy:
            self._set_activity(False)
        self.history(preloaded=(items, latest_pub))
        self.refresh()

    def load_project(self, p, async_load=False):
        self._cancel_project_load()
        self._cancel_select_render()
        self.project.set(p)
        self._clear_edits()
        self._preflight_cache.clear()
        self._report_cache.clear()
        self._compare_cache.clear()
        self._last_preview_key = None
        self._last_report_key = None
        self._last_draft_hint = None
        self.note.set("")
        conf = self.pref.get("projects", {}).get(p, {})
        for k, v in self.paths.items():
            v.set(conf.get("paths", {}).get(k, ""))
        self._update_project_header()
        self.check_qn.set(bool(conf.get("nq", 0)))
        self.nq.set(conf.get("qn_choice") or conf.get("nq") or 3)
        self.mode.set(normalize_mode(conf.get("mode")) or MODE_IDS[0])
        self.fullpaths.set(False)
        draft = conf.get("draft", {})
        loaded_edits = {
            k: bytes.fromhex(v["hex"])
            for k, v in draft.get("edits", {}).items()
            if k in self.paths and self.paths[k].get() == v["path"]
        }
        if loaded_edits:
            self.edits = loaded_edits
            self._bump_edit_rev()
            for k in loaded_edits:
                self._bump_edit_rev(k)
        self.note.set(draft.get("note", ""))
        self.publish.set(conf.get("publish", True))
        if async_load and p and Path(p).is_dir():
            self._start_async_project_history(p)
            self.refresh()
        else:
            self.history()
            self.refresh()

    def choose_project(self):
        if self.busy:
            return
        p = filedialog.askdirectory(title=self.t("dialog.choose_project"), initialdir=self.project.get() or None)
        if p and Path(p) != Path(self.project.get()) and self.leave_project():
            self.load_project(str(Path(p)), async_load=True)
            self.save_pref()

    def leave_project(self):
        if self.edits or self.note.get().strip():
            answer = messagebox.askyesnocancel(self.t("dialog.draft_title"), self.t("dialog.draft_body"))
            if answer is None:
                return False
            if not answer:
                self._clear_edits()
                self.note.set("")
        self.save_pref(store_draft=True)
        return True

    def close(self):
        if self.busy:
            messagebox.showinfo(self.t("dialog.busy_title"), self.t("dialog.busy_body"))
            return
        if self.leave_project():
            self._closed = True
            self._load_gen += 1
            self._loading_project = False
            for attr in (
                "_update_start_id",
                "_update_poll_id",
                "_tree_idle_id",
                "_select_render_id",
                "_project_start_id",
                "_project_poll_id",
                "_poll_id",
            ):
                cb_id = getattr(self, attr, None)
                if cb_id is not None:
                    try:
                        self.root.after_cancel(cb_id)
                    except tk.TclError:
                        pass
                    setattr(self, attr, None)
            self.root.destroy()

    def browse(self, k):
        if self.busy:
            return
        label = self.t(f"file.{k}")
        p = filedialog.askopenfilename(
            title=label,
            initialdir=self.project.get() or None,
            filetypes=[(label, "*." + k), (self.t("file.all_files"), "*.*")],
        )
        if p:
            self.paths[k].set(str(Path(p)))
            self._pop_edit(k)
            self.save_pref()
            self.refresh()

    def payload(self, k):
        return self.edits[k] if k in self.edits else Path(self.paths[k].get()).read_bytes()

    def _center_dialog(self, win, width, height):
        screen_w = max(640, win.winfo_screenwidth())
        screen_h = max(480, win.winfo_screenheight())
        try:
            if self.root.winfo_viewable():
                rx = self.root.winfo_rootx()
                ry = self.root.winfo_rooty()
                rw = self.root.winfo_width()
                rh = self.root.winfo_height()
                x = rx + (rw - width) // 2
                y = ry + (rh - height) // 2
            else:
                x = (screen_w - width) // 2
                y = (screen_h - height) // 2
        except tk.TclError:
            x = (screen_w - width) // 2
            y = (screen_h - height) // 2
        x = max(12, min(x, screen_w - width - 12))
        y = max(12, min(y, screen_h - height - 12))
        win.geometry(f"{width}x{height}+{x}+{y}")

    def editor(self, k):
        if self.busy:
            return
        try:
            data = self.payload(k)
            source, enc = decode(data)
        except OSError:
            messagebox.showinfo(self.t("editor.no_file_title"), self.t("editor.no_file_body"))
            return
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title(self.t("editor.title_par" if k == "par" else "editor.title_int"))
        win.configure(bg=THEME["bg"])
        win.transient(self.root)

        wrap = tk.Frame(win, bg=THEME["bg"], padx=12, pady=12)
        wrap.pack(fill="both", expand=True)
        caption = self.t("editor.caption_par" if k == "par" else "editor.caption_int")
        caption_label = ttk.Label(wrap, text=caption, style="MutedBg.TLabel")
        caption_label.pack(fill="x", pady=(0, 8))
        last_wrap = [0]

        def on_caption_resize(event):
            new_w = max(200, event.width)
            if abs(new_w - last_wrap[0]) >= 6:
                last_wrap[0] = new_w
                caption_label.configure(wraplength=new_w)

        caption_label.bind("<Configure>", on_caption_resize)
        buttons = tk.Frame(wrap, bg=THEME["bg"])
        buttons.pack(side="bottom", fill="x", pady=(10, 0))
        tools_row = tk.Frame(buttons, bg=THEME["bg"])
        tools_row.pack(side="top", fill="x", pady=(0, 6))
        commit_row = tk.Frame(buttons, bg=THEME["bg"])
        commit_row.pack(side="top", fill="x")

        t = self.textbox(wrap, undo=True)
        t.configure(height=8)
        t.insert("1.0", source)
        t.edit_reset()

        def edit_field():
            raw = t.get("1.0", "end-1c").splitlines()
            try:
                if k == "par":
                    idx = int(t.index("insert").split(".")[0]) - 1
                    if idx < 3 or idx >= len(raw):
                        raise ValueError(self.t("editor.err_click_param"))
                    head = raw[idx].split("/", 1)[0]
                    spans = list(re.finditer(r"[^\s,]+", head))
                    if len(spans) < 3:
                        raise ValueError(self.t("editor.err_need_param_fields"))
                    int(spans[0][0])
                    field = spans[2]
                    label = self.t("editor.prompt_constraint", code=spans[0][0])
                else:
                    idx = 1
                    spans = list(re.finditer(r"[^\s,]+", raw[idx].split("/", 1)[0]))
                    if len(spans) != 9 or "," in raw[idx]:
                        raise ValueError(self.t("editor.err_int_format"))
                    name = simpledialog.askstring(
                        self.t("editor.prompt_int_field_title"),
                        self.t("editor.prompt_int_field_body"),
                        initialvalue="FQLIM",
                        parent=win,
                    )
                    if not name:
                        return
                    name = name.strip().upper()
                    opts = {
                        "FQLIM": (7, self.t("editor.field_fqlim")),
                        "FEND": (4, self.t("editor.field_fend")),
                        "TEMP": (8, self.t("editor.field_temp")),
                    }
                    if name not in opts:
                        raise ValueError(self.t("editor.err_unknown_field"))
                    j, label = opts[name]
                    field = spans[j]
                value = simpledialog.askstring(self.t("editor.prompt_adjust_title"), label, initialvalue=field[0], parent=win)
                if value is None:
                    return
                value = value.strip()
                if not math.isfinite(pickett_float(value)):
                    raise ValueError(self.t("editor.err_finite"))
                new_line = raw[idx][: field.start()] + value + raw[idx][field.end() :]
                line_no = idx + 1
                t.configure(autoseparators=False)
                try:
                    t.edit_separator()
                    t.delete(f"{line_no}.0", f"{line_no}.end")
                    t.insert(f"{line_no}.0", new_line)
                    t.edit_separator()
                finally:
                    t.configure(autoseparators=True)
                t.mark_set("insert", f"{line_no}.0")
                t.see("insert")
            except (ValueError, IndexError) as e:
                messagebox.showinfo(self.t("editor.msg_title"), str(e), parent=win)

        def add_param():
            raw = t.get("1.0", "end-1c").splitlines()
            try:
                pos = int(
                    simpledialog.askstring(self.t("editor.add_pos_title"), self.t("editor.add_pos_body"), parent=win) or 0
                )
                if not pos:
                    return
                if not 4 <= pos <= len(raw) + 1:
                    raise ValueError(self.t("editor.err_param_pos"))
                entry = simpledialog.askstring(
                    self.t("editor.add_entry_title"), self.t("editor.add_entry_body"), parent=win
                )
                if not entry:
                    return
                vals = re.split(r"[\s,]+", entry.split("/", 1)[0].strip())
                int(vals[0])
                if not all(math.isfinite(pickett_float(value)) for value in vals[1:3]) or len(vals) < 3:
                    raise ValueError(self.t("editor.err_param_values"))
                new_line2, n = re.subn(r"^(\s*)(\+?\d+)", lambda m: m[1] + str(int(m[2]) + 1), raw[1], count=1)
                if not n:
                    raise ValueError(self.t("editor.err_update_npar"))
                t.configure(autoseparators=False)
                try:
                    t.edit_separator()
                    t.delete("2.0", "2.end")
                    t.insert("2.0", new_line2)
                    if pos <= len(raw):
                        t.insert(f"{pos}.0", entry + "\n")
                    else:
                        end_text = t.get("1.0", "end-1c")
                        prefix = "" if (not end_text or end_text.endswith("\n")) else "\n"
                        t.insert("end-1c", prefix + entry + "\n")
                    t.edit_separator()
                finally:
                    t.configure(autoseparators=True)
                t.mark_set("insert", f"{pos}.0")
                t.see("insert")
            except (IndexError, ValueError) as e:
                messagebox.showerror(self.t("editor.err_input_title"), str(e), parent=win)

        def apply():
            txt = t.get("1.0", "end-1c")
            try:
                self._set_edit(k, (txt.rstrip("\r\n") + "\n").encode("utf8" if enc == "utf-8-sig" else enc))
            except UnicodeError as e:
                messagebox.showerror(self.t("editor.err_encoding_title"), str(e), parent=win)
                return
            win.destroy()
            self.refresh()

        ttk.Button(
            tools_row,
            text=self.t("editor.btn_edit_par" if k == "par" else "editor.btn_edit_int"),
            command=edit_field,
        ).pack(side="left")
        if k == "par":
            ttk.Button(tools_row, text=self.t("editor.btn_add_par"), command=add_param).pack(side="left", padx=(6, 0))
        ttk.Button(commit_row, text=self.t("editor.btn_apply"), style="Accent.TButton", command=apply).pack(side="right")
        ttk.Button(commit_row, text=self.t("editor.btn_cancel"), command=win.destroy).pack(side="right", padx=(0, 6))

        win.update_idletasks()
        scale = max(1.0, float(win.tk.call("tk", "scaling")) / (96.0 / 72.0))
        screen_w = max(640, win.winfo_screenwidth())
        screen_h = max(480, win.winfo_screenheight())
        tools_req = sum(w.winfo_reqwidth() for w in tools_row.winfo_children()) + max(0, len(tools_row.winfo_children()) - 1) * 8
        commit_req = sum(w.winfo_reqwidth() for w in commit_row.winfo_children()) + max(0, len(commit_row.winfo_children()) - 1) * 8
        min_w = min(max(int(520 * scale), tools_req + 48, commit_req + 48), screen_w - 60)
        init_w = min(max(int(880 * scale), min_w + 80), screen_w - 80)
        last_wrap[0] = max(240, min_w - 40)
        caption_label.configure(wraplength=last_wrap[0])
        win.update_idletasks()
        min_h = min(
            max(int(340 * scale), caption_label.winfo_reqheight() + buttons.winfo_reqheight() + 180),
            screen_h - 80,
        )
        init_h = min(max(int(560 * scale), min_h + 120), screen_h - 100)
        win.minsize(min_w, min_h)
        self._center_dialog(win, init_w, init_h)
        win.deiconify()
        win.grab_set()
        t.focus_set()

    def show_about(self):
        lang = self.lang
        docs_url = DOCS_URL_EN if lang == "en" else DOCS_URL_ZH
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title(tr("about.title", lang))
        win.configure(bg=THEME["bg"])
        win.transient(self.root)
        about_closed = [False]
        poll_id = [None]

        def cancel_about_poll():
            cb_id = poll_id[0]
            poll_id[0] = None
            if cb_id is not None:
                for target in (win, self.root):
                    try:
                        target.after_cancel(cb_id)
                        break
                    except tk.TclError:
                        pass

        def close_about():
            if about_closed[0]:
                return
            about_closed[0] = True
            cancel_about_poll()
            try:
                if win.winfo_exists():
                    win.destroy()
            except tk.TclError:
                pass

        win.protocol("WM_DELETE_WINDOW", close_about)
        win.bind(
            "<Destroy>",
            lambda e: (about_closed.__setitem__(0, True), cancel_about_poll()) if e.widget is win else None,
            add="+",
        )

        wrap = tk.Frame(win, bg=THEME["bg"], padx=14, pady=14)
        wrap.pack(fill="both", expand=True)

        card, c = self._card(wrap)
        card.pack(fill="x", pady=(0, 10))
        ttk.Label(c, text="Pickett Runner", style="AppTitle.TLabel").pack(anchor="w")
        subtitle_lbl = ttk.Label(
            c,
            text=tr("about.subtitle", lang, owner=REPO_OWNER),
            style="Muted.TLabel",
            justify="left",
        )
        subtitle_lbl.pack(fill="x", anchor="w", pady=(6, 10))
        last_sub_wrap = [0]

        def on_sub_resize(event):
            new_w = max(160, event.width)
            if abs(new_w - last_sub_wrap[0]) >= 6:
                last_sub_wrap[0] = new_w
                subtitle_lbl.configure(wraplength=new_w)

        subtitle_lbl.bind("<Configure>", on_sub_resize)

        links = tk.Frame(c, bg=THEME["surface"])
        links.pack(fill="x")
        ttk.Button(links, text=tr("about.btn_repo", lang), style="Ghost.TButton", command=lambda: webbrowser.open(REPO_URL)).pack(side="left", padx=(0, 6))
        ttk.Button(links, text=tr("about.btn_docs", lang), command=lambda: webbrowser.open(docs_url)).pack(side="left", padx=(0, 6))
        ttk.Button(links, text=tr("about.btn_issues", lang), command=lambda: webbrowser.open(ISSUES_URL)).pack(side="left")

        info_var = tk.StringVar(value=tr("about.initial_hint", lang))
        latest_url = {"href": ""}

        def open_latest_url():
            url = validate_release_url(latest_url["href"])
            if url:
                webbrowser.open(url)

        footer = tk.Frame(wrap, bg=THEME["bg"])
        footer.pack(side="bottom", fill="x")

        card2, c2 = self._card(wrap, tr("about.card_title", lang))
        card2.pack(fill="both", expand=True, pady=(0, 10))
        info_box = tk.Text(
            c2,
            height=5,
            wrap="word",
            relief="flat",
            bg=THEME["surface_alt"],
            fg=THEME["text"],
            highlightbackground=THEME["border"],
            highlightthickness=1,
            padx=10,
            pady=8,
            font=(self.ui_font, 9),
        )
        info_box.insert("1.0", info_var.get())
        info_box.configure(state="disabled")
        info_box.pack(fill="both", expand=True)

        check_btn = ttk.Button(footer, text=tr("about.btn_fetch", lang), style="Accent.TButton")
        check_btn.pack(side="left")
        open_new_btn = ttk.Button(footer, text=tr("about.btn_open_update", lang), command=open_latest_url)
        close_btn = ttk.Button(footer, text=tr("about.btn_close", lang), command=close_about)
        close_btn.pack(side="right")

        win.update_idletasks()
        scale = max(1.0, float(win.tk.call("tk", "scaling")) / (96.0 / 72.0))
        screen_w = max(640, win.winfo_screenwidth())
        screen_h = max(480, win.winfo_screenheight())
        links_req = sum(w.winfo_reqwidth() for w in links.winfo_children()) + 24
        footer_req = check_btn.winfo_reqwidth() + 40 + open_new_btn.winfo_reqwidth() + close_btn.winfo_reqwidth() + 40
        min_w = min(max(int(560 * scale), links_req + 64, footer_req + 48), screen_w - 60)
        init_w = min(max(int(640 * scale), min_w + 48), screen_w - 80)
        last_sub_wrap[0] = max(240, min_w - 72)
        subtitle_lbl.configure(wraplength=last_sub_wrap[0])
        win.update_idletasks()
        min_h = min(max(int(420 * scale), wrap.winfo_reqheight() + 24), screen_h - 80)
        last_sub_wrap[0] = max(240, init_w - 72)
        subtitle_lbl.configure(wraplength=last_sub_wrap[0])
        win.update_idletasks()
        init_h = min(max(int(450 * scale), wrap.winfo_reqheight() + 24, min_h + 20), screen_h - 80)
        win.minsize(min_w, min_h)
        self._center_dialog(win, init_w, init_h)
        win.resizable(True, True)
        win.deiconify()
        win.grab_set()

        def set_info_text(text):
            if not win.winfo_exists():
                return
            info_box.configure(state="normal")
            info_box.delete("1.0", "end")
            info_box.insert("1.0", text)
            info_box.configure(state="disabled")

        def on_check():
            cancel_about_poll()
            check_btn.configure(state="disabled", text=tr("about.btn_fetching", lang))
            open_new_btn.pack_forget()
            set_info_text(tr("about.fetching_hint", lang))
            result_q = queue.Queue()

            def worker():
                fetched_data = None
                jump_url = ""
                try:
                    data = fetch_github_info(lang=lang)
                    fetched_data = data
                    lines = [
                        tr("about.line_version", lang, version=VERSION, build=data["build_source"]),
                        tr(
                            "about.line_repo",
                            lang,
                            owner=REPO_OWNER,
                            repo=REPO_NAME,
                            stars=data["stars"],
                            updated=data["updated_at"],
                        ),
                    ]
                    if data.get("description"):
                        lines.append(tr("about.line_desc", lang, desc=data["description"]))
                    if data.get("release_tag"):
                        lines.append(
                            tr(
                                "about.line_release",
                                lang,
                                name=data["release_name"],
                                date=data["release_date"],
                                status=data["release_status"],
                            )
                        )
                        if data.get("release_notes"):
                            snippet = data["release_notes"][:240] + ("…" if len(data["release_notes"]) > 240 else "")
                            lines.append(tr("about.line_notes", lang, notes=snippet))
                    elif data.get("commit_sha"):
                        lines.append(tr("about.line_commit", lang, sha=data["commit_sha"], date=data["commit_date"]))
                        if data.get("commit_msg"):
                            lines.append(tr("about.line_commit_msg", lang, msg=data["commit_msg"]))
                    jump_url = validate_release_url(data.get("release_url"))
                    msg = "\n".join(lines)
                    show_jump = bool((data.get("has_update") or data.get("release_tag")) and jump_url)
                except Exception as exc:
                    msg = tr("about.err_fetch", lang, version=VERSION, build=build_source(lang), err=exc)
                    show_jump = False
                result_q.put((msg, show_jump, jump_url, fetched_data))

            def poll_result():
                poll_id[0] = None
                try:
                    if about_closed[0] or self._closed or not win.winfo_exists():
                        return
                except tk.TclError:
                    return
                try:
                    msg, show_jump, jump_url, fetched_data = result_q.get_nowait()
                except queue.Empty:
                    if not about_closed[0]:
                        try:
                            poll_id[0] = win.after(50, poll_result)
                        except tk.TclError:
                            pass
                    return
                latest_url["href"] = jump_url
                set_info_text(msg)
                check_btn.configure(state="normal", text=tr("about.btn_refetch", lang))
                if show_jump:
                    open_new_btn.pack(side="left", padx=(8, 0))
                if fetched_data is not None and not self._closed:
                    self._set_update_available(fetched_data)

            threading.Thread(target=worker, daemon=True).start()
            if not about_closed[0]:
                try:
                    poll_id[0] = win.after(50, poll_result)
                except tk.TclError:
                    poll_id[0] = None

        check_btn.configure(command=on_check)

    def _cache_put(self, cache, key, value, max_size=64):
        if len(cache) >= max_size and key not in cache:
            cache.pop(next(iter(cache)))
        cache[key] = value

    def _payload_cache_key(self, k, stat_key):
        if k in self.edits:
            return ("edit", k, self._edit_revs.get(k, 0))
        return ("file", stat_key)

    def _cached_lin_records(self, payload_key, nq):
        ckey = ("lin", payload_key, nq)
        if ckey in self._preflight_cache:
            status, payload = self._preflight_cache[ckey]
            if status == "ok":
                return payload
            raise LocalizedValueError(payload[0], self.lang, **payload[1])
        try:
            res = records(self.payload("lin"), nq, lang=self.lang)
            self._cache_put(self._preflight_cache, ckey, ("ok", res))
            return res
        except LocalizedValueError as e:
            self._cache_put(self._preflight_cache, ckey, ("err", (e.key, e.params)))
            raise

    def _cached_lin_diff(self, lin_payload_key, rows, previous_path):
        prev_stat = self._stat_key(previous_path)
        if prev_stat is None:
            return ()
        ckey = ("lin_diff", lin_payload_key, prev_stat)
        if ckey in self._preflight_cache:
            return self._preflight_cache[ckey]
        prev_ckey = ("prev_counter", prev_stat)
        old = self._preflight_cache.get(prev_ckey)
        if old is None:
            old = Counter(" ".join(s.split()) for s in read(previous_path).splitlines() if s.strip())
            self._cache_put(self._preflight_cache, prev_ckey, old)
        new = Counter(" ".join(s.split()) for s in rows)
        diffs = []
        for action_key, change in (("preflight.added", new - old), ("preflight.removed", old - new)):
            if change:
                diffs.append((action_key, sum(change.values()), next(iter(change))[:75]))
        res = tuple(diffs)
        self._cache_put(self._preflight_cache, ckey, res)
        return res

    def _cached_int_header(self, payload_key):
        ckey = ("int", payload_key)
        if ckey in self._preflight_cache:
            return self._preflight_cache[ckey]
        opt = decode(self.payload("int"))[0].splitlines()[1].split("/")[0].split()
        res = (opt[7], opt[4], opt[8]) if len(opt) >= 9 else None
        self._cache_put(self._preflight_cache, ckey, res)
        return res

    def _cached_par_info(self, payload_key, required_lines):
        ckey = ("par", payload_key, required_lines)
        if ckey in self._preflight_cache:
            status, payload = self._preflight_cache[ckey]
            if status == "ok":
                return payload
            raise LocalizedValueError(payload[0], self.lang, **payload[1])
        try:
            par_bytes = self.payload("par")
            opt = decode(par_bytes)[0].splitlines()[1].split()
            npar = opt[0]
            cap_info = None
            if required_lines is not None:
                _, cap_info = _expand_line_capacity(par_bytes, required_lines, lang=self.lang)
            res = (npar, cap_info)
            self._cache_put(self._preflight_cache, ckey, ("ok", res))
            return res
        except LocalizedValueError as e:
            self._cache_put(self._preflight_cache, ckey, ("err", (e.key, e.params)))
            raise

    def refresh(self, force=False):
        if force:
            self._preflight_cache.clear()
            self._last_preview_key = None

        mode_id = normalize_mode(self.mode.get()) or MODE_IDS[0]
        mode = MODE_IDS.index(mode_id)
        keys = REQUIRED[mode]
        entries = []
        self.update_draft_hint()

        go_text = self.t(f"run_btn.{mode_id}")
        if go_text != self._last_go_text:
            self._last_go_text = go_text
            self.go.configure(text=go_text)

        self._set_var_if_changed(self.qn_hint, self.t("run.qn_hint", total=2 * self.nq.get()))
        self._set_pack_visible("qn_options", self.qn_options, bool(self.check_qn.get()), side="left", padx=(12, 0))

        self._set_grid_visible("continue_row", self.continue_row, "par" in keys)
        self._set_grid_visible("qn_box", self.qn_box, "lin" in keys)
        self._set_grid_visible("publish_row", self.publish_row, "int" in keys)

        proj_dir = Path(self.project.get()) if self.project.get() else None
        show_full = self.fullpaths.get()
        stats = {}
        missing = False

        for k, widgets in self.controls.items():
            visible = k in keys
            if self._last_visibility.get(("ctrl", k)) is not visible:
                self._last_visibility[("ctrl", k)] = visible
                for w in widgets:
                    if visible:
                        w.grid()
                    else:
                        w.grid_remove()

            if k in self.edit_buttons:
                edited = k in self.edits
                if self._last_edit_btn_state.get(k) is not edited:
                    self._last_edit_btn_state[k] = edited
                    btn = self.edit_buttons[k]
                    if edited:
                        btn.configure(text=self.t("file.edited_copy"), style="Edited.TButton")
                    else:
                        btn.configure(text=self.t("file.edit_copy"), style="TButton")

            raw = self.paths[k].get()
            if not raw:
                self._set_var_if_changed(self.filelabels[k], self.t("file.choose_placeholder"))
                stats[k] = None
                continue
            p = Path(raw)
            st = self._stat_key(raw)
            stats[k] = st
            if visible and st is None:
                missing = True

            round_num = self._folder_index.get(p.parent.parent)
            if round_num is not None:
                source = self.t("file.source_round", round_num=round_num, sub=p.parent.name)
            elif k == "int":
                source = self.t("file.source_int")
            elif proj_dir is not None and p.parent == proj_dir:
                source = self.t("file.source_project")
            else:
                source = self.t("file.source_custom")
            if st is None:
                source = self.t("file.missing")
            elif k in self.edits:
                source += self.t("file.edited_suffix")
            self._set_var_if_changed(self.filelabels[k], f"{raw if show_full else p.name}  ·  {source}")

        go_state = "disabled" if self.busy or self._loading_project or missing else "normal"
        if go_state != self._last_go_state:
            self._last_go_state = go_state
            self.go.configure(state=go_state)
        continue_state = "disabled" if self.busy or self._loading_project else "normal"
        if continue_state != self._last_continue_state:
            self._last_continue_state = continue_state
            self.continue_button.configure(state=continue_state)

        try:
            rows = None
            if "lin" in keys and stats.get("lin") is not None:
                lin_key = self._payload_cache_key("lin", stats["lin"])
                rows, dups, blends = self._cached_lin_records(lin_key, self.qn_count())
                last = next((m["lines"] for _, m in self.items if m.get("fit_ok")), None)
                dup_cnt = sum(c - 1 for c in dups.values())
                last_part = self.t("preflight.lin_last", last=last) if last is not None else ""
                lin_text = self.t(
                    "preflight.lin_summary",
                    count=len(rows),
                    last_part=last_part,
                    dups=dup_cnt,
                    blends=len(blends),
                )
                entries.append((self.t("preflight.lin_tag"), lin_text, "tag_warn" if dup_cnt else "tag_key"))
                previous = next((run_subpath(p, "input", "model.lin") for p, m in self.items if m.get("fit_ok")), None)
                if previous:
                    for action_key, diff_count, example in self._cached_lin_diff(lin_key, rows, previous):
                        entries.append((
                            "     ",
                            self.t(
                                "preflight.lin_diff",
                                action=self.t(action_key),
                                count=diff_count,
                                example=example,
                            ),
                            "tag_muted",
                        ))
            if "int" in keys and stats.get("int") is not None:
                int_key = self._payload_cache_key("int", stats["int"])
                int_hdr = self._cached_int_header(int_key)
                if int_hdr is not None:
                    fqlim, fend, temp = int_hdr
                    entries.append(
                        (self.t("preflight.int_tag"), self.t("preflight.int_summary", fqlim=fqlim, fend=fend, temp=temp), "tag_key")
                    )
            if "par" in keys and stats.get("par") is not None:
                par_key = self._payload_cache_key("par", stats["par"])
                required_lines = len(rows) if rows is not None else None
                npar, cap_info = self._cached_par_info(par_key, required_lines)
                entries.append((self.t("preflight.par_tag"), self.t("preflight.par_summary", npar=npar), "tag_key"))
                if cap_info:
                    entries.append((self.t("preflight.expand_tag"), tr("notice.nline_expanded", self.lang, **cap_info), "tag_warn"))
        except (ValueError, OSError, IndexError) as e:
            entries.append((self.t("preflight.check_err"), str(e), "tag_err"))
        if self.edits:
            files = self.t("fmt.list_sep").join(k.upper() for k in self.edits)
            entries.append((self.t("preflight.draft_tag"), self.t("preflight.draft_summary", files=files), "tag_warn"))
        self._set_preview(entries)

    def history(
        self,
        preserve_selection=None,
        preserve_focus=None,
        reload_disk=True,
        preloaded=None,
        skip_clear_report=False,
    ):
        self._cancel_select_render()
        proj_str = self.project.get()
        if preloaded is not None:
            self.items, latest_pub = preloaded
            self._latest_pub = latest_pub
            self._latest_pub_resolved = latest_pub[0].resolve() if latest_pub else None
            self._latest_pub_name = latest_pub[0].name if latest_pub else None
            self._history_loaded_for = proj_str
            self._report_cache.clear()
            self._compare_cache.clear()
        elif reload_disk:
            self.items = runs(Path(proj_str)) if proj_str else []
            latest_pub = current_published_run(Path(proj_str), self.items) if proj_str else None
            self._latest_pub = latest_pub
            self._latest_pub_resolved = latest_pub[0].resolve() if latest_pub else None
            self._latest_pub_name = latest_pub[0].name if latest_pub else None
            self._history_loaded_for = proj_str
            self._report_cache.clear()
            self._compare_cache.clear()

        self._folder_index = {folder: folder.name.split("_")[0] for folder, _ in self.items}
        self._set_var_if_changed(
            self.history_title,
            self.t("hist.title", name=Path(proj_str).name, count=len(self.items))
            if proj_str
            else self.t("hist.no_project"),
        )

        latest_pub_resolved = self._latest_pub_resolved
        latest_pub_name = self._latest_pub_name
        existing_children = self.tree.get_children()
        in_place = (not reload_disk) and (preloaded is None) and len(existing_children) == len(self.items)

        self._suppress_tree_select = True
        try:
            if not in_place:
                if existing_children:
                    self.tree.delete(*existing_children)
            restore_iids = []
            focus_iid_restore = None
            for i, (p, m) in enumerate(self.items):
                resolved = p.resolve()
                is_latest_pub = latest_pub_resolved is not None and resolved == latest_pub_resolved
                pub_mark = (
                    self.t("hist.pub_current")
                    if is_latest_pub
                    else (self.t("hist.pub_yes") if m.get("published") else "")
                )
                status_id = normalize_status(m.get("status_id") or m.get("status"))
                status_disp = self.t(f"status.{status_id}") if status_id else m.get("status", "")
                tags = ["even" if i % 2 else "odd"]
                if status_id == "failed":
                    tags.append("fail")
                elif is_latest_pub:
                    tags.append("published")
                iid = str(i)
                row_values = (p.name, m.get("lines", ""), m.get("rms", ""), status_disp, pub_mark)
                row_tags = tuple(tags)
                if in_place:
                    self.tree.item(iid, values=row_values, tags=row_tags)
                else:
                    self.tree.insert("", "end", iid=iid, values=row_values, tags=row_tags)
                if preserve_selection and resolved in preserve_selection:
                    restore_iids.append(iid)
                if preserve_focus and resolved == preserve_focus:
                    focus_iid_restore = iid
            if not in_place:
                if restore_iids:
                    self.tree.selection_set(restore_iids)
                if focus_iid_restore is not None:
                    self.tree.focus(focus_iid_restore)
                    self.tree.see(focus_iid_restore)
        finally:
            self._suppress_token += 1
            tok = self._suppress_token
            self._tree_idle_id = self.root.after_idle(lambda t=tok: self._release_tree_select_suppression(t))

        if not skip_clear_report:
            self._set_metrics(None)
            self._active_report_kind = "empty"
            self.set_report(self.t("hist.empty") if proj_str and not self.items else "")

        has_published = any(m.get("published") for _, m in self.items)
        if latest_pub_name:
            self.status.set(self.t("status.latest_pub", run_name=latest_pub_name))
        elif has_published:
            self.status.set(self.t("status.pub_unmatched"))
        else:
            self.status.set(self.t("status.no_pub"))

    def selected(self):
        return [self.items[int(i)] for i in self.tree.selection()]

    @classmethod
    def _compute_report_tags(cls, s, is_diff=False):
        by_tag = {}
        active_tag = None
        run_start = 0
        section_prefixes = cls._REPORT_SECTION_PREFIXES
        residual_re = cls._RESIDUAL_LINE_RE
        alert_re = cls._ALERT_LINE_RE

        def flush_run(end_line):
            if active_tag is not None:
                by_tag.setdefault(active_tag, []).extend((f"{run_start}.0", f"{end_line + 1}.0"))

        idx = 0
        for idx, line in enumerate(s.splitlines(), 1):
            tag = None
            if is_diff:
                if line.startswith(("+++", "---", "@@")):
                    tag = "diff_hunk"
                elif line.startswith("+"):
                    tag = "diff_add"
                elif line.startswith("-"):
                    tag = "diff_del"
                elif line.startswith(("LIN ", "PAR ", "INT ", "VAR ")):
                    tag = "section"
                elif idx == 1:
                    tag = "heading"
            else:
                if line.startswith("■ "):
                    tag = "heading"
                elif line.startswith(("[错误]", "[Error]")):
                    tag = "err"
                elif line.startswith(("[提示]", "[Note]")):
                    tag = "warn"
                elif line.startswith(section_prefixes):
                    tag = "section"
                elif line and line[0] == "-" and len(line) >= 20 and line.count("-") == len(line):
                    tag = "sep"
                else:
                    stripped = line.lstrip()
                    if stripped and stripped[0].isdigit() and residual_re.match(line):
                        tail = line.split()
                        if tail:
                            try:
                                ratio = abs(float(tail[-1]))
                                if ratio >= 3.0:
                                    tag = "err"
                                elif ratio >= 2.0:
                                    tag = "warn"
                            except ValueError:
                                pass
                    elif alert_re.search(line):
                        tag = "warn"

            if tag != active_tag:
                flush_run(idx - 1)
                active_tag = tag
                run_start = idx
        if active_tag is not None:
            flush_run(idx)
        return by_tag

    def set_report(self, s, is_diff=False, precomputed_tags=None):
        report_key = (is_diff, s)
        if report_key == self._last_report_key:
            return
        self._last_report_key = report_key
        self.report.configure(state="normal")
        self.report.delete("1.0", "end")
        if s:
            self.report.insert("1.0", s + "\n")
            by_tag = precomputed_tags if precomputed_tags is not None else self._compute_report_tags(s, is_diff=is_diff)
            for tag, ranges in by_tag.items():
                for offset in range(0, len(ranges), 2000):
                    self.report.tag_add(tag, *ranges[offset : offset + 2000])
        self.report.yview_moveto(0.0)
        self.report.xview_moveto(0.0)
        self.report.configure(state="disabled")

    def copy_report(self):
        self._flush_pending_selection_render()
        content = self.report.get("1.0", "end-1c").strip()
        if not content:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        self.status.set(self.t("status.copied"))

    def export(self):
        self._flush_pending_selection_render()
        content = self.report.get("1.0", "end-1c")
        if not content.strip():
            return
        path = filedialog.asksaveasfilename(
            title=self.t("export.title"),
            defaultextension=".txt",
            filetypes=[(self.t("export.filetype_text"), "*.txt")],
        )
        if path:
            try:
                atomic(Path(path), content.encode("utf-8-sig"))
            except OSError as exc:
                messagebox.showerror(self.t("export.err_title"), str(exc))
                return
            self.status.set(self.t("status.exported", filename=Path(path).name))

    def show(self):
        self._cancel_select_render()
        vals = self.selected()
        if len(vals) == 1:
            folder, meta = vals[0]
            self._set_metrics(meta)
            self._active_report_kind = "item"
            cache_key = (folder.resolve(), id(meta), meta.get("time"), meta.get("status_id") or meta.get("status"), self.lang)
            cached = self._report_cache.get(cache_key)
            if cached is None:
                text = describe(folder, meta, lang=self.lang)
                tags = self._compute_report_tags(text, is_diff=False)
                cached = (text, tags)
                self._cache_put(self._report_cache, cache_key, cached, max_size=48)
            self.set_report(cached[0], is_diff=False, precomputed_tags=cached[1])
        else:
            self._set_metrics(None)
            self._active_report_kind = "empty"
            self.set_report("")

    def open_default_item(self):
        vals = self.selected()
        if len(vals) != 1:
            return
        folder, _ = vals[0]
        if run_subpath(folder, "fit", "model.fit").exists():
            self.open_item("fit", "model.fit")
        else:
            self.open_item()

    def open_item(self, kind="", filename=""):
        vals = self.selected()
        if len(vals) != 1:
            return
        folder = vals[0][0]
        p = run_subpath(folder, kind, filename) if kind else folder
        if not p.exists():
            messagebox.showinfo(self.t("open_item.title"), self.t("open_item.missing"))
            return
        if filename.endswith(".fit"):
            subprocess.Popen(["notepad.exe", str(p)])
        elif filename.endswith(".cat"):
            subprocess.Popen(["explorer.exe", "/select,", str(p)])
        else:
            os.startfile(p)

    def reuse(self, initial):
        self._cancel_select_render()
        vals = self.selected()
        if self.busy or self._loading_project or len(vals) != 1:
            return
        folder, meta = vals[0]
        if initial:
            mode_id = normalize_mode(meta.get("mode_id") or meta.get("mode"))
            if mode_id is None:
                messagebox.showinfo(self.t("reuse.msg_title"), self.t("reuse.err_mode"))
                return
            paths = {k: run_subpath(folder, "input", f"model.{k}") for k in REQUIRED[MODE_IDS.index(mode_id)]}
            missing = [k.upper() for k, p in paths.items() if not p.is_file()]
            if missing:
                files = self.t("fmt.list_sep").join(missing)
                messagebox.showinfo(self.t("reuse.msg_title"), self.t("reuse.err_missing_snapshot", files=files))
                return
            if "lin" in paths and Path(self.paths["lin"].get()).is_file() and not messagebox.askyesno(
                self.t("reuse.lin_prompt_title"), self.t("reuse.lin_prompt_body")
            ):
                del paths["lin"]
            self.mode.set(mode_id)
        else:
            par = run_subpath(folder, "fit", "model.par")
            if not meta.get("fit_ok") or not par.is_file():
                messagebox.showinfo(self.t("reuse.msg_title"), self.t("reuse.err_no_par"))
                return
            paths = {"par": par, "var": run_subpath(folder, "fit", "model.var")}
        for k, p in paths.items():
            self.paths[k].set(str(p) if p.is_file() else "")
            self._pop_edit(k)
        self.tabs.select(self.main)
        self.save_pref()
        self.refresh()

    def latest(self):
        if self.busy or self._loading_project:
            return
        for i, (folder, meta) in enumerate(self.items):
            if meta.get("fit_ok") and run_subpath(folder, "fit", "model.par").is_file():
                self.tree.selection_set(str(i))
                self.tree.focus(str(i))
                self.tree.see(str(i))
                self.reuse(False)
                return
        messagebox.showinfo(self.t("reuse.msg_title"), self.t("latest.no_fit"))

    def compare(self):
        self._cancel_select_render()
        vals = self.selected()
        if len(vals) != 2:
            messagebox.showinfo(self.t("compare.title"), self.t("compare.need_two"))
            return
        (a, ma), (b, mb) = sorted(vals, key=run_sort_key)
        snap_stats = tuple(
            (self._stat_key(run_subpath(a, "input", "model." + k)), self._stat_key(run_subpath(b, "input", "model." + k)))
            for k in FILE_KEYS
        )
        cache_key = (a.resolve(), b.resolve(), ma.get("rms"), mb.get("rms"), snap_stats, self.lang)
        cached = self._compare_cache.get(cache_key)
        if cached is None:
            lines = [
                a.name + "  →  " + b.name,
                self.t("compare.rms_line", a_rms=ma.get("rms", "—"), b_rms=mb.get("rms", "—")),
            ]
            for k, (sa, sb) in zip(FILE_KEYS, snap_stats):
                aa = run_subpath(a, "input", "model." + k)
                bb = run_subpath(b, "input", "model." + k)
                if sa is not None and sb is not None:
                    delta = list(
                        difflib.unified_diff(
                            read(aa).splitlines(),
                            read(bb).splitlines(),
                            fromfile=a.name,
                            tofile=b.name,
                            lineterm="",
                            n=0,
                        )
                    )
                    lines.extend([
                        "",
                        self.t("compare.input_changed" if delta else "compare.input_same", kind=k.upper()),
                        *delta,
                    ])
                elif sa is not None or sb is not None:
                    lines.extend([
                        "",
                        self.t(
                            "compare.input_only_one",
                            kind=k.upper(),
                            round_num=(a if sa is not None else b).name.split("_")[0],
                        ),
                    ])
            text = "\n".join(lines)
            tags = self._compute_report_tags(text, is_diff=True)
            cached = (text, tags)
            self._cache_put(self._compare_cache, cache_key, cached, max_size=24)
        self._set_metrics(None)
        self._active_report_kind = "compare"
        self.set_report(cached[0], is_diff=True, precomputed_tags=cached[1])

    def start(self):
        if self.busy or self._loading_project:
            return
        project = self.project.get()
        if not project or not Path(project).is_dir():
            messagebox.showinfo(self.t("run.msg_title"), self.t("run.err_no_project"))
            return
        mode_id = normalize_mode(self.mode.get()) or MODE_IDS[0]
        mode = MODE_IDS.index(mode_id)
        keys = REQUIRED[mode]
        nq = self.qn_count()
        try:
            paths = {k: self.paths[k].get() for k in keys}
            for k, p in paths.items():
                if not Path(p).is_file():
                    raise ValueError(self.t("run.err_select_file", label=self.t(f"file.{k}")))
            executable_paths(mode, lang=self.lang)
            inputs = {k: self.payload(k) for k in keys}
            if "lin" in keys:
                _, dups, _ = records(inputs["lin"], nq, lang=self.lang)
                if dups:
                    items = "\n".join(
                        self.t("run.dup_item", count=v, line=k) for k, v in list(dups.items())[:5]
                    )
                    if not messagebox.askyesno(
                        self.t("run.dup_title"),
                        self.t("run.dup_body", items=items),
                        default="no",
                    ):
                        return
            self.save_pref()
        except (OSError, ValueError) as e:
            messagebox.showerror(self.t("run.err_check_title"), str(e))
            return

        self.submitted_note = self.note.get()
        mode_disp = self.t(f"mode.{mode_id}")
        note = self.submitted_note.strip() or mode_disp
        publish = self.publish.get()
        run_lang = self.lang
        self.busy = True
        self._last_go_state = "disabled"
        self.go.configure(state="disabled")
        self._last_continue_state = "disabled"
        self.continue_button.configure(state="disabled")
        self.status.set(self.t("status.running_mode", mode=mode_disp))
        self._set_activity(True)

        def worker():
            try:
                self.pending.put(execute(Path(project), mode, note, paths, inputs, publish, nq, lang=run_lang))
            except Exception as e:
                self.pending.put(e)

        threading.Thread(target=worker, daemon=True).start()
        self._poll_id = self.root.after(25, self.poll)

    def poll(self):
        self._poll_id = None
        if self._closed:
            return
        try:
            result = self.pending.get_nowait()
        except queue.Empty:
            self._poll_id = self.root.after(25, self.poll)
            return
        self.busy = False
        if not self._loading_project:
            self._set_activity(False)
        if isinstance(result, Exception):
            self.refresh()
            self.status.set(self.t("status.run_failed"))
            err_msg = (
                format_error_info({"key": result.key, "params": result.params}, self.lang)
                if isinstance(result, _LocalizedError)
                else str(result)
            )
            messagebox.showerror(self.t("run.err_failed_title"), err_msg)
            return
        folder, meta = result
        self._update_project_header(archive_dir=folder.parent)
        if meta.get("fit_ok"):
            self.paths["par"].set(str(run_subpath(folder, "fit", "model.par")))
            self._pop_edit("par")
            self.paths["var"].set(str(run_subpath(folder, "fit", "model.var")))
        status_id = normalize_status(meta.get("status_id") or meta.get("status"))
        if status_id == "done":
            if "int" in meta["sources"]:
                self._pop_edit("int")
            if self.note.get() == self.submitted_note:
                self.note.set("")

        proj_str = self.project.get()
        if not self._loading_project and getattr(self, "_history_loaded_for", None) == proj_str:
            folder_res = folder.resolve()
            merged = [(p, m) for p, m in self.items if p.resolve() != folder_res]
            merged.append((folder, meta))
            merged.sort(key=run_sort_key, reverse=True)
            latest_pub = current_published_run(Path(proj_str), merged) if proj_str else None
            self.history(preloaded=(merged, latest_pub), skip_clear_report=True)
        else:
            self.history(skip_clear_report=True)

        self.refresh()
        self.save_pref(store_draft=True)
        for i, (p, _) in enumerate(self.items):
            if p == folder:
                iid = str(i)
                self.tree.selection_set(iid)
                self.tree.focus(iid)
                self.tree.see(iid)
                break
        self.tabs.select(self.hist)
        self.show()
        if status_id == "failed":
            err_msg = format_error_info(meta.get("error_info"), self.lang) or meta.get("error", "")
            messagebox.showwarning(self.t("run.err_failed_title"), err_msg)


if __name__ == "__main__":
    enable_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    icon = Path(__file__).with_name("pickett.ico")
    if icon.is_file():
        root.iconbitmap(default=str(icon))
    Window(root, defer_project_load=True)
    root.update_idletasks()
    root.deiconify()
    root.mainloop()
