"""Compare immutable archive inputs and aligned parameter rows, in caller-supplied order."""

from collections import Counter
from difflib import unified_diff

from . import compat
from .formats import number, par_data
from .history import summarize
from .storage import expect, read_checked


def archived(run, group, kind):
    try:
        return read_checked(run.folder, run.artifact(group, "model." + kind))[0]
    except FileNotFoundError:
        return None


def delta(a, b):
    return number(b - a) if a is not None and b is not None else None


def indexed_parameters(raw):
    if raw is None:
        return None
    parsed, _ = par_data(compat.decode(raw)[0])
    ctl = parsed["control"]
    if not ctl or len(parsed["parameters"]) != abs(ctl["npar"]):
        return None
    result, counts = {}, Counter()
    for row in parsed["parameters"]:
        code = row["code"]
        counts[code] += 1
        result[code, counts[code]] = row
    return result


def compare(history, body, default_lang):
    expect({"run_a", "run_b"} <= body.keys() <= {"run_a", "run_b", "lang"}, "compare")
    a_id, b_id = body["run_a"], body["run_b"]
    expect(isinstance(a_id, str) and isinstance(b_id, str) and a_id != b_id, "run_ids")
    lang = body.get("lang", default_lang)
    expect(lang in ("zh", "en"), "lang")
    a, b = history.lookup(a_id), history.lookup(b_id)
    sa, sb = summarize(a, None), summarize(b, None)
    metrics = {k: delta(sa[k], sb[k]) for k in ("rms_mhz", "rms_khz", "lines")}
    paths = [r.folder.relative_to(history.root).as_posix() for r in (a, b)]
    heading = "指标差值" if lang == "zh" else "Metric differences"
    text = [paths[0] + " → " + paths[1], heading + " (B − A)", *(
        f"{k}: {v:g}" if v is not None else f"{k}: —" for k, v in metrics.items())]
    inputs, pars = {}, (None, None)
    for kind in compat.FILE_KEYS:
        left, right = archived(a, "input", kind), archived(b, "input", kind)
        if kind == "par":
            pars = left, right
        if left is None:
            state = "absent" if right is None else "added"
        elif right is None:
            state = "removed"
        else:
            state = "same" if left == right else "changed"
        diff = ""
        byte_only = False
        if state in ("changed", "added", "removed"):
            lines = [compat.decode(s or b"")[0].splitlines() for s in (left, right)]
            diff = "\n".join(unified_diff(*lines, fromfile=paths[0] + "/model." + kind,
                                         tofile=paths[1] + "/model." + kind, lineterm=""))
            byte_only = state == "changed" and not diff
        inputs[kind] = dict(status=state, unified_diff=diff, byte_only=byte_only)
        caption = {"same": "相同", "changed": "已更改", "added": "新增", "removed": "移除",
                   "absent": "均缺失"}[state] if lang == "zh" else state
        text += ["", kind.upper() + "  " + caption]
        if diff:
            text.append(diff)
        elif byte_only:
            text.append("字节不同，解码后的逐行文本相同。" if lang == "zh" else "Bytes differ; decoded lines are identical.")
    source = None
    rows = []
    for name in ("fit", "input"):
        files = pars if name == "input" else [archived(r, "fit", "par") if r.meta.get("fit_ok") else None for r in (a, b)]
        left, right = map(indexed_parameters, files)
        if left is None or right is None:
            continue
        source = name
        for key in dict.fromkeys((*left, *right)):
            before, after = left.get(key), right.get(key)
            value = delta(before["value"], after["value"]) if before and after else None
            rows.append(dict(code=key[0], occurrence=key[1], before=before, after=after, delta_value=value))
        break
    if source:
        text += ["", ("参数" if lang == "zh" else "Parameters") + " (" + source + ")"]
        for row in rows:
            old, new = (p["value_raw"] + " [" + p["constraint_raw"] + "]" if p else "—"
                        for p in (row["before"], row["after"]))
            text.append(f"{row['code']} #{row['occurrence']}  {old} → {new}")
    return dict(run_a=a_id, run_b=b_id, delta=metrics, inputs=inputs, parameter_source=source,
                parameters=rows, export_text="\n".join(text))
