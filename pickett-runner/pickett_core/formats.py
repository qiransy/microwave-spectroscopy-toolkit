"""Read Pickett text without discarding its original notation or line positions."""

import codecs
from collections import Counter, defaultdict
from difflib import SequenceMatcher
import math
import re

from . import compat
from .storage import Problem


def number(raw):
    try:
        value = compat.pickett_float(str(raw))
        return value if math.isfinite(value) else None
    except (ValueError, TypeError, OverflowError):
        return None


def encode_edit(text, original, encoding=None):
    old, encoding = (original.decode(encoding), encoding) if encoding else compat.decode(original)
    if text == old:
        return original
    # HTML textareas normalize CRLF. Carry the actual endings of retained lines forward.
    if "\r" in old and "\r" not in text:
        old_lines = old.splitlines(keepends=True)
        new_lines = text.splitlines(keepends=True)
        endings = [line[len(line.rstrip("\r\n")):] for line in old_lines]
        default = next((end for end in endings if end), "\r\n")
        new_ends = [default if line.endswith("\n") else "" for line in new_lines]
        if len(set(endings) - {""}) > 1:
            matcher = SequenceMatcher(None, [s.rstrip("\r\n") for s in old_lines],
                                      [s.rstrip("\n") for s in new_lines])
            for _, a, b, c, d in matcher.get_opcodes():
                for i in range(min(b - a, d - c)):
                    if new_ends[c + i] and endings[a + i]:
                        new_ends[c + i] = endings[a + i]
        text = "".join(line.rstrip("\n") + end for line, end in zip(new_lines, new_ends))
    if encoding == "utf-8-sig" and not original.startswith(codecs.BOM_UTF8):
        encoding = "utf-8"
    try:
        return text.encode(encoding)
    except UnicodeEncodeError:
        raise Problem(422, "draft.encoding", encoding=encoding) from None


def free_fields(head):
    return [token for group in head.split(",") for token in (group.split() or [""])]


def par_counts(text):
    lines = text.splitlines()
    fields = free_fields(lines[1].partition("/")[0]) if len(lines) > 1 else []
    counts = [int(v) if re.fullmatch(r"[+-]?\d{1,12}", v) else None for v in fields[:2]]
    return (counts + [None, None])[:2]


def par_data(text):
    lines = text.splitlines()
    npar, nline = par_counts(text)
    control = dict(line_no=2, npar=npar, nline=nline) if None not in (npar, nline) else None
    parameters = []
    editable = control is not None and control["npar"] >= 0
    for index, line in enumerate(lines[3:], 4):
        if npar is None or len(parameters) >= abs(npar):
            break
        head, _, comment = line.partition("/")
        fields = free_fields(head)
        if not fields or not re.fullmatch(r"[+-]?\d+", fields[0]):
            continue
        if len(fields) > 3 or len(fields) < 2:
            editable = False
            continue
        code, raw, *rest = fields
        err = rest[0] if rest else ""
        val, constraint = number(raw) if raw else 0.0, number(err)
        state = "unknown"
        if val is not None:
            if code.startswith("-"):
                state = "linked"
            # Pickett files commonly encode a fixed uncertainty as 1E-37.
            elif constraint is not None and abs(constraint) < 1e-30:
                state = "fixed"
            elif not err or constraint is not None and constraint > 0:
                state = "free"
        parameters.append(dict(line_no=index, code=code, value=val, value_raw=raw,
                               constraint=constraint, constraint_raw=err, state=state, comment=comment.strip()))
        editable = editable and state != "unknown" and "," not in head
    return {"control": control, "parameters": parameters}, bool(
        editable and len(parameters) == control["npar"])


def int_data(text):
    lines = text.splitlines()
    body = lines[1].partition("/")[0] if len(lines) > 1 else ""
    fields = body.split()
    keys = {"fqlim": 7, "fend": 4, "temp": 8}
    if "," in body or len(fields) != 9:
        return dict.fromkeys(keys), False
    result = {k: number(fields[idx]) for k, idx in keys.items()}
    return result, all(number(field) is not None for field in fields)


def lin_data(text, nq=0):
    preview, counts, locations, frequencies = [], Counter(), defaultdict(list), defaultdict(set)
    diagnostics = []
    count = 0
    for index, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        count += 1
        q = line[:36]
        fields = [q[i:i + 3].strip() or None for i in range(0, 36, 3)]
        tail = line[36:].split()
        if nq and sum(bool(v) for v in fields) != 2 * nq:
            diagnostics.append({"severity": "error", "code": "err.lin_qn_mismatch",
                                "params": {"line": index, "nq": nq}})
        key = " ".join(line.split())
        counts[key] += 1
        locations[key].append(index)
        if tail:
            frequencies[tail[0]].add(q)
        if len(preview) < 50:
            preview.append(dict(line_no=index, raw=line, qn=fields,
                                frequency=number(tail[0]) if tail else None,
                                uncertainty=number(tail[1]) if len(tail) > 1 else None))
    if not count:
        diagnostics.append({"severity": "error", "code": "err.lin_empty", "params": {}})
    duplicates = [dict(key=k, count=v, line_nos=locations[k]) for k, v in counts.items() if v > 1]
    return ({"line_count": count, "preview": preview}, counts, duplicates,
            sum(len(v) > 1 for v in frequencies.values()), diagnostics)


def draft_view(kind, data, edited, encoding=None):
    text, encoding = (data.decode(encoding), encoding) if encoding else compat.decode(data)
    if kind == "par":
        parsed, editable = par_data(text)
    elif kind == "int":
        parsed, editable = int_data(text)
    else:
        parsed, editable = lin_data(text)[0], False
    return dict(kind=kind, text=text, encoding=encoding, is_edited=edited,
                structured_editable=editable, parsed=parsed)
