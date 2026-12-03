"""Apply a batch of structured edits to the original byte lines of a working copy."""

import re

from . import compat
from .formats import int_data, number, par_data
from .storage import Problem, expect


def numeric(value, field):
    token = str(value)
    expect(re.fullmatch(compat.NUM, token, re.ASCII) and number(token) is not None, field)
    return token.encode("ascii")


def field_span(line, index):
    head = line.partition(b"/")[0].rstrip(b"\r\n")
    fields = list(re.finditer(rb"[^ \t,]+", head))
    if index < len(fields):
        return fields[index].span()
    raise Problem(422, "draft.text_only")


def replace_field(lines, row, column, new):
    a, b = field_span(lines[row], column)
    lines[row] = lines[row][:a] + new + lines[row][b:]


def structured_edit(kind, raw, encoding, ops):
    expect(isinstance(ops, list) and 0 < len(ops) <= 256, "ops")
    if kind not in ("int", "par"):
        raise Problem(422, "draft.text_only", kind=kind)
    lines = raw.splitlines(keepends=True)
    for op in ops:
        expect(isinstance(op, dict), "ops")
        text = b"".join(lines).decode(encoding)
        if len(text.splitlines()) != len(lines):
            raise Problem(422, "draft.text_only", kind=kind)
        data, editable = int_data(text) if kind == "int" else par_data(text)
        if not editable:
            raise Problem(422, "draft.text_only", kind=kind)
        action = op.get("op")
        if kind == "int":
            expect(action == "set_int_field" and op.keys() == {"op", "field", "value"}, "op")
            columns = {"fqlim": 7, "fend": 4, "temp": 8}
            expect(isinstance(op["field"], str) and op["field"] in columns, "field")
            replace_field(lines, 1, columns[op["field"]], numeric(op["value"], "value"))
            continue
        params = data["parameters"]
        if action in ("set_value", "set_constraint"):
            expect(op.keys() == {"op", "line_no", "value"} and type(op["line_no"]) is int, "line_no")
            row = next((p for p in params if p["line_no"] == op["line_no"]), None)
            expect(row is not None, "line_no")
            idx = row["line_no"] - 1
            val = numeric(op["value"], "value")
            if action == "set_constraint" and not row["constraint_raw"]:
                _, end = field_span(lines[idx], 1)
                lines[idx] = lines[idx][:end] + b" " + val + lines[idx][end:]
            else:
                replace_field(lines, idx, 1 if action == "set_value" else 2, val)
        elif action == "add_parameter":
            expect({"op", "code", "value", "constraint"} <= op.keys() <=
                   {"op", "code", "value", "constraint", "comment"}, "op")
            code = op["code"]
            expect(isinstance(code, str) and re.fullmatch(r"[+-]?[0-9]{1,10}", code), "code")
            comment = op.get("comment", "")
            expect(isinstance(comment, str) and not any(ord(c) < 32 for c in comment), "comment")
            insert = params[-1]["line_no"] if params else 3
            # Additional option cards or a covariance matrix need a human to adjust their layout.
            if len(lines) < insert or any(x.partition(b"/")[0].strip() for x in lines[insert:]):
                raise Problem(422, "draft.text_only", kind=kind)
            row = b" " + b"  ".join((code.encode("ascii"), numeric(op["value"], "value"),
                                      numeric(op["constraint"], "constraint")))
            if comment:
                try:
                    row += b" / " + comment.encode("utf-8" if encoding == "utf-8-sig" else encoding)
                except UnicodeEncodeError:
                    raise Problem(422, "draft.encoding", encoding=encoding) from None
            prev = lines[insert - 1]
            ending = prev[len(prev.rstrip(b"\r\n")):]
            nearby = next((s[len(s.rstrip(b"\r\n")):] for s in reversed(lines[:insert]) if s.endswith((b"\n", b"\r"))), b"\n")
            if not ending:
                lines[insert - 1] = prev + nearby
            lines.insert(insert, row + ending)
            replace_field(lines, 1, 0, str(data["control"]["npar"] + 1).encode("ascii"))
        else:
            raise Problem(422, "request.invalid_field", field="op")
        if not par_data(b"".join(lines).decode(encoding))[1]:
            raise Problem(422, "draft.invalid_operation", kind=kind)
    return b"".join(lines)
