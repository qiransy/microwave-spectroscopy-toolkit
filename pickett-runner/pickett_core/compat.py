"""Pure v1 file conventions and report formatting, kept compatible with the Tk release."""

import ctypes
from collections import Counter
from datetime import datetime, timedelta
import json
import locale
import os
from pathlib import Path
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

VERSION = "2.0.0"
APP_DIR = Path(__file__).resolve().parent.parent
LOCALES_DIR = APP_DIR / "locales"

REPO_OWNER = "qiransy"
REPO_NAME = "microwave-spectroscopy-toolkit"
REPO_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}"
API_REPO_URL = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}"
API_RELEASE_URL = f"{API_REPO_URL}/releases/latest"
API_COMMITS_URL = f"{API_REPO_URL}/commits?per_page=1"
SUPPORTED_LANGS = ("zh", "en")
MODE_IDS = ("fit_predict", "fit_only", "predict_only")
FILE_KEYS = ("lin", "par", "int", "var")
MODES = ("拟合并更新预测谱", "只拟合", "只预测")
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
_EPOCH_NAIVE = datetime(1970, 1, 1)


def decode(data):
    for encoding in ("utf-8-sig", "gb18030", "cp1252"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            pass
    return data.decode("latin1"), "latin1"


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
    info = {"repo_url": REPO_URL}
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
        latest_version, local_version = version_tuple(tag), version_tuple(VERSION.split("-", 1)[0])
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
