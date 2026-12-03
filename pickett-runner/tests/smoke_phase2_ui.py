"""Exercise phase-two controls in the installed WebView2 renderer, with isolated project files."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from test_phase1 import INT, LIN, PAR, ROOT
from test_phase2 import ENGINE
import desktop
from pickett_core.history import History
from pickett_core.publication import publish, writer
from pickett_core.workspace import Application, config_view
from server import Handler
import webview


def until(check, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(.04)
    return False


@contextmanager
def delayed_reply(method, path_pattern, status):
    """Delay the delivery of one completed HTTP operation. Leave its payload and SSE stream intact."""
    entered, resume, sent = (threading.Event() for _ in range(3))
    claim = threading.Lock()
    actual = Handler.reply

    def reply(handler, code, *args, **kwargs):
        if code != status or handler.command != method or not re.fullmatch(path_pattern, handler.route):
            return actual(handler, code, *args, **kwargs)
        with claim:
            first = not entered.is_set()
            if first:
                entered.set()
        if not first:
            return actual(handler, code, *args, **kwargs)
        resume.wait(12)
        try:
            return actual(handler, code, *args, **kwargs)
        finally:
            sent.set()

    with patch.object(Handler, "reply", reply):
        try:
            yield entered, resume, sent
        finally:
            resume.set()


def make_project(root, duplicates=False):
    root.mkdir(parents=True)
    first = LIN.splitlines(keepends=True)[0]
    par = PAR.replace("1 1 5", "2 1 5") + "200 3000.0000 1.0E+30 / C\r\n"
    data = {"lin": first * (2 if duplicates else 1), "par": par, "int": INT}
    paths = {"var": ""}
    for kind, text in data.items():
        path = root / ("model." + kind)
        path.write_bytes(text.encode())
        paths[kind] = str(path)
    for seq in (1, 2):
        folder = root / "runs" / f"{seq:03d}_model"
        for name, content in {"fit/model.par": par, "fit/model.var": par, "fit/model.fit": "FIT COMPLETE",
                              "predict/model.cat": f"{seq:13.4f}" + "0" * 55}.items():
            p = folder / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content.encode())
        (folder / "input").mkdir()
        for kind, text in data.items():
            (folder / "input" / ("model." + kind)).write_bytes(text.encode())
        meta = dict(mode="fit_predict", status="done", time=f"2020-01-0{seq}", sources=paths,
                    fit_ok=True, note=f"{root.name}-{seq}", lines=seq, rms=seq / 1000, cat_lines=1)
        (folder / "run.json").write_text(json.dumps(meta), "utf-8")
    history = History(root)
    with writer(root):
        publish(history, history.scan()[0].id)
    return dict(mode="fit_predict", paths=paths, publish=True, draft={"note": root.name + "-new"})


class DesktopCases(unittest.TestCase):
    CURRENT_ROUND = (
        "document.querySelector('.run-card-top .badge-accent')?.closest('.run-card')"
        "?.querySelector('.run-seq')?.textContent"
    )

    def js(self, code):
        return self.window.evaluate_js(code)

    def wait(self, predicate, label, timeout=6):
        check = (lambda: self.js(predicate)) if isinstance(predicate, str) else predicate
        self.assertTrue(until(check, timeout), label)

    def click(self, expression):
        self.wait("(()=>{const el=(" + expression + "); if(!el || el.disabled || !el.getClientRects().length)"
                  " return false; el.click(); return true})()", "Could not click " + expression)

    def button(self, label, scope="body"):
        return ("Array.from(document.querySelectorAll(" + json.dumps(scope + " button") +
                ")).find(b => b.textContent.trim() === " + json.dumps(label) + ")")

    def press(self, label, scope="body"):
        self.click(self.button(label, scope))

    def navigate(self, root):
        self.click("document.querySelector('.project-pill')")
        self.click("Array.from(document.querySelectorAll('.popover-item')).find(b => "
                   "b.querySelector('.popover-item-path')?.textContent === " + json.dumps(str(root)) + ")")
        self.ready(root)

    def ready(self, root):
        self.wait("document.querySelector('.project-pill')?.title === " + json.dumps(str(root)), "Project open")
        self.wait("Array.from(document.querySelectorAll('.run-card .run-note')).some(n=>n.textContent === "
                  + json.dumps(root.name + "-2") + ")", "History rendered")

    def run_button(self):
        return "document.querySelector('.top-right > button.btn-primary')"

    def select_round(self, seq, *, wait_for_detail=True):
        self.click("Array.from(document.querySelectorAll('.run-card')).find(b => "
                   "b.querySelector('.run-seq')?.textContent === " + json.dumps(f"#{seq:03d}") + ")")
        self.wait("document.querySelector('.run-card.selected .run-seq')?.textContent === "
                  + json.dumps(f"#{seq:03d}"), "Round selected")
        if wait_for_detail:
            self.wait("document.querySelector('.canvas-scroll .badge-accent.mono')?.textContent === "
                      + json.dumps(f"#{seq:03d}"), "Detail matches selected round")

    def setUp(self):
        folder = self.base / self._testMethodName
        self.a, self.b = folder / "A", folder / "B"
        self.exports = folder / "exports"
        self.exports.mkdir(parents=True)
        projects = {}
        for root in (self.a, self.b):
            conf = make_project(root, duplicates=root == self.a)
            projects[self.app.grant_project(root)] = conf
        with self.app.prefs.edit() as prefs:
            prefs.setdefault("projects", {}).update(projects)
            prefs.update(last=str(self.a), recent_projects=[str(self.a), str(self.b)], lang="en")
        self.window.run_js("location.reload()")
        self.ready(self.a)
        self.wait("document.querySelector('.project-pill .pulse-dot')?.className.trim() === 'pulse-dot'",
                  "Live SSE connected")

    def test_controls(self):
        self.click(self.run_button())
        self.wait("document.querySelector('.modal-card tbody td:last-child')?.textContent === '1, 2'",
                  "Duplicate LIN line numbers")
        self.assertEqual(len(History(self.a).scan()), 2)
        self.press("Confirm Duplicates & Run", ".modal-card")
        self.wait(self.CURRENT_ROUND + " === '#003'", "Newly published run")
        self.wait("document.querySelector('.canvas-scroll .badge-accent.mono')?.textContent === '#003'",
                  "Newly completed detail rendered")
        new_cat = (self.a / "current.cat").read_bytes()
        self.select_round(1)
        self.press("Set as current.cat")
        self.wait(self.CURRENT_ROUND + " === '#001'", "Historical publication")
        history = History(self.a)
        run = next(r for r in history.scan() if r.folder.name.startswith("001_"))
        self.assertEqual(history.listing()["current_published_run_id"], run.id)
        self.assertNotEqual(new_cat, (self.a / "current.cat").read_bytes())

        self.press("Pin")
        self.wait(lambda: bool(history.annotations().get(run.id, {}).get("pinned")), "Stored pin")
        self.press("Note & Tags")
        self.input(".meta-editor-card input", "checked-note")
        self.input(".meta-editor-card input[placeholder*='tag']", "HCO")
        self.press("Save Meta", ".meta-editor-card")
        self.wait(lambda: history.annotations()[run.id].get("tags") == ["HCO"], "Stored annotation")
        self.assertEqual(history.annotations()[run.id]["note"], "checked-note")
        self.press("Compare", ".canvas-toolbar")
        self.press("Export .txt", ".compare-selector-bar")
        self.wait(lambda: any(self.exports.glob("*.txt")), "Exported comparison")
        output, = self.exports.glob("*.txt")
        self.assertIn("Metric differences", output.read_text("utf-8"))
        self.press("Diagnostics", ".canvas-toolbar")
        self.press("Reuse Fitted PAR")
        self.wait(lambda: self.app.active.conf().get("parent_run_id") == run.id, "Restored lineage")
        self.wait("!!document.querySelector('.code-textarea')", "PAR editor opened")
        self.press("Set Fixed")
        self.wait(lambda: self.parameters()["100"] == "fixed", "PAR working-copy constraint")
        self.press("INT", ".panel-head")
        self.wait("!!document.querySelector('.preflight-tile input')", "INT editor")
        self.input(".preflight-tile:last-child input", "280")
        self.press("Apply INT Fields")
        self.wait(lambda: self.app.active.draft("int", "GET", {}, None)[0]["parsed"]["temp"] == 280,
                  "INT working-copy temperature")
        self.press("Diagnostics", ".canvas-toolbar")
        self.press("Start from Inputs")
        self.click("document.querySelector('.modal-card .choice-card')")
        self.wait(lambda: self.app.active.conf()["paths"]["par"] == str(run.artifact("input", "model.par")),
                  "Reused archived inputs")

    def input(self, selector, value):
        self.wait("!!document.querySelector(" + json.dumps(selector) + ")", "Missing input " + selector)
        self.js("(()=>{const el=document.querySelector(" + json.dumps(selector) +
                ");Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el," +
                json.dumps(value) + ");el.dispatchEvent(new Event('input',{bubbles:true}));return true})()")

    def parameters(self):
        draft = self.app.active.draft("par", "GET", {}, None)[0]
        return {row["code"]: row["state"] for row in draft["parsed"]["parameters"]}

    def test_reordered_parameter_on_conflict(self):
        self.press("Workspace & Drafts", ".canvas-toolbar")
        self.wait("!!document.querySelector('.code-textarea') && document.querySelector('.code-textarea').value.includes('200 ')",
                  "Original PAR loaded")
        path = self.a / "model.par"
        lines = path.read_bytes().splitlines(keepends=True)
        lines[3], lines[4] = lines[4], lines[3]
        path.write_bytes(b"".join(lines))
        self.press("Set Fixed")
        self.wait("!!document.querySelector('.conflict-banner')", "Received 412 on original row")
        self.wait("document.querySelector('.conflict-banner select')?.value === '5'", "Code 100 moved to line 5")
        self.press("Confirm Target Row & Apply", ".conflict-banner")
        self.wait(lambda: self.parameters()["100"] == "fixed", "Confirmed code 100 saved at its new position")
        self.assertEqual(self.parameters()["200"], "free")
        self.assertEqual(path.read_bytes(), b"".join(lines))

    def test_draft_save_switch_project(self):
        par = self.b / "model.par"
        par.write_bytes(par.read_bytes().replace(b"Demo model", b"Project B model"))
        self.press("Workspace & Drafts", ".canvas-toolbar")
        with delayed_reply("PUT", "/api/project/draft/par", 200) as (entered, release, sent):
            self.press("Set Fixed")
            self.assertTrue(entered.wait(5), "A PAR save committed")
            self.navigate(self.b)
            self.wait("document.querySelector('.code-textarea')?.value.includes('Project B model')", "B PAR loaded")
            release.set()
            self.assertTrue(sent.wait(5))
        self.assertEqual(self.parameters()["100"], "free", "A's save must not apply to B")
        button = self.button("Set Fixed")
        self.wait(f"!!({button}) && !({button}).disabled", "B PAR must be editable after A's save response")
        self.click(button)
        self.wait(lambda: self.parameters()["100"] == "fixed", "A separate save in B succeeded")

    def test_draft_save_switch_kind(self):
        self.press("Workspace & Drafts", ".canvas-toolbar")
        int_text = "document.querySelector('.code-textarea')?.value.startsWith(" + json.dumps(INT.splitlines()[0]) + ")"
        with delayed_reply("PUT", "/api/project/draft/par", 200) as (entered, release, sent):
            self.press("Set Fixed")
            self.assertTrue(entered.wait(5), "PAR save committed")
            self.press("INT", ".panel-head")
            self.wait(int_text, "INT loaded while the PAR response was pending")
            release.set()
            self.assertTrue(sent.wait(5))
            overwritten = until(lambda: not self.js(int_text), 1)
        self.assertFalse(overwritten, "Late PAR save response replaced the selected INT editor")

    def test_draft_controls_wait_for_selected_kind(self):
        self.press("Workspace & Drafts", ".canvas-toolbar")
        toggle = self.button("Set Fixed")
        self.wait(f"!!({toggle}) && !({toggle}).disabled", "Original PAR ready for editing")
        with delayed_reply("GET", "/api/project/draft/int", 200) as (entered, release, sent):
            self.press("INT", ".panel-head")
            self.assertTrue(entered.wait(5), "INT is selected and its draft response is pending")
            if self.js(f"!!({toggle}) && !({toggle}).disabled"):
                self.click(toggle)
                wrote_par = until(lambda: self.parameters()["100"] == "fixed", 1.5)
                self.assertFalse(wrote_par, "Clicking the old controls modified PAR while INT was selected")
            release.set()
            self.assertTrue(sent.wait(5))
        self.wait("!!document.querySelector('.preflight-tile:last-child input')", "INT controls loaded")
        self.assertEqual(self.parameters()["100"], "free", "PAR stayed unchanged during the switch")

    def test_wait_for_project_preflight(self):
        self.wait("!!(" + self.run_button() + ") && !(" + self.run_button() + ").disabled", "A can run")
        (self.b / "model.par").unlink()
        with delayed_reply("POST", "/api/project/preflight", 200) as (entered, release, sent):
            self.navigate(self.b)
            self.assertTrue(entered.wait(5), "B's preflight response is pending")
            preflight = self.app.active.preflight(self.app.executables())
            self.assertFalse(preflight["can_run"])
            self.assertIn("par", preflight["missing_inputs"])
            self.assertFalse(self.js("!!(" + self.run_button() + ") && !(" + self.run_button() + ").disabled"),
                             "B's Run button used A's preflight")
            release.set()
            self.assertTrue(sent.wait(5))

    def test_old_duplicate_prompt_after_project_switch(self):
        before = (self.b / "current.cat").read_bytes(), (self.b / "current.cat").stat().st_ino
        with delayed_reply("POST", "/api/jobs/run", 409) as (entered, release, sent):
            self.click(self.run_button())
            self.assertTrue(entered.wait(5), "A duplicate challenge")
            if self.js("document.querySelector('.project-pill').disabled"):
                return
            self.navigate(self.b)
            release.set()
            self.assertTrue(sent.wait(5))
            prompt = self.button("Confirm Duplicates & Run", ".modal-card")
            if until(lambda: self.js("!!(" + prompt + ")"), 1):
                self.click(prompt)
                until(lambda: History(self.b).listing()["items"][0]["seq"] > 2
                      and History(self.b).listing()["items"][0]["status_id"] == "done", 3)
                count = len(History(self.b).scan())
                after = (self.b / "current.cat").read_bytes(), (self.b / "current.cat").stat().st_ino
                self.fail(f"A's late confirmation appeared in B. B archive count={count}, CAT replaced={after != before}")

    def test_cancel_reply_after_finished(self):
        self.navigate(self.b)
        slow = self.bindir / "spfit.slow"
        slow.touch()
        self.addCleanup(slow.unlink, missing_ok=True)
        self.click(self.run_button())
        self.wait("document.querySelector('.job-stage-pill')?.textContent.includes('SPFIT')", "Active fit")
        with delayed_reply("POST", r"/api/jobs/[^/]+/cancel", 202) as (entered, release, sent):
            self.press("Stop", ".job-live-group")
            self.assertTrue(entered.wait(5))
            self.wait("!!document.querySelector('.run-card.cancelled')", "Terminal SSE displayed in history")
            release.set()
            self.assertTrue(sent.wait(5))
            stuck = until(lambda: self.js("!!document.querySelector('.job-stage-pill.cancelling')"), 1)
        self.assertFalse(stuck, "A late cancel 202 restored Cancelling after the terminal SSE")

    def test_old_reuse_response_after_project_switch(self):
        with delayed_reply("POST", r"/api/runs/[^/]+/reuse", 200) as (entered, release, sent):
            self.press("Reuse Fitted PAR")
            self.assertTrue(entered.wait(5))
            if self.js("document.querySelector('.project-pill').disabled"):
                return
            self.navigate(self.b)
            release.set()
            self.assertTrue(sent.wait(5))
            switched_back = until(lambda: self.js("document.querySelector('.project-pill').title") == str(self.a), 1)
        self.assertFalse(switched_back, "The renderer restored A's workspace while the service had B open")
        self.assertEqual(self.app.active.root, self.b)

    def test_history_reply_from_previous_project(self):
        with delayed_reply("GET", "/api/runs", 200) as (entered, release, sent):
            history = History(self.a)
            round1 = next(r for r in history.scan() if r.folder.name.startswith("001_"))
            with writer(self.a):
                publish(history, round1.id)
            self.assertTrue(entered.wait(5), "A's catalog update triggered a history request")
            self.navigate(self.b)
            release.set()
            self.assertTrue(sent.wait(5))
            old_history = until(lambda: self.js(
                "Array.from(document.querySelectorAll('.run-card .run-note')).some(n=>n.textContent === 'A-1')"), 1)
        self.assertFalse(old_history, "History from A appeared while B was open")

    def test_same_instance_recovery_and_normal_cancel(self):
        self.navigate(self.b)
        cat = self.b / "current.cat"
        original = cat.read_bytes(), cat.stat().st_ino
        slow = self.bindir / "spfit.slow"
        slow.touch()
        self.addCleanup(slow.unlink, missing_ok=True)
        with delayed_reply("GET", r"/api/jobs/[^/]+", 200) as (entered, release, sent):
            self.click(self.run_button())
            self.assertTrue(entered.wait(5), "Job GET after 202")
            release.set()
            self.assertTrue(sent.wait(5))
        self.navigate(self.a)
        self.navigate(self.b)
        self.press("Stop", ".job-live-group")
        self.wait("!!document.querySelector('.run-card.cancelled') && !document.querySelector('.job-stage-pill')",
                  "Stopped job rendered after project recovery")
        self.assertEqual((cat.read_bytes(), cat.stat().st_ino), original)

    def test_job_finishes_before_submission_reply(self):
        self.navigate(self.b)
        with delayed_reply("POST", "/api/jobs/run", 202) as (entered, release, sent):
            self.click(self.run_button())
            self.assertTrue(entered.wait(5))
            self.wait(self.CURRENT_ROUND + " === '#003'", "Early terminal history")
            release.set()
            self.assertTrue(sent.wait(5))
        self.wait("!!(" + self.run_button() + ") && !(" + self.run_button() + ").disabled", "Ready after fast finish")

    def test_export_during_compare_swap(self):
        self.press("Compare", ".canvas-toolbar")
        export = self.button("Export .txt", ".compare-selector-bar")
        can_export = f"!!({export}) && !({export}).disabled"
        self.wait(can_export, "Original comparison")
        with delayed_reply("POST", "/api/runs/compare", 200) as (entered, release, sent):
            self.click("document.querySelector('button[title=\"Swap A / B\"]')")
            self.assertTrue(entered.wait(5))
            self.assertFalse(self.js(can_export), "Export stayed enabled while the comparison was being swapped")
            release.set()
            self.assertTrue(sent.wait(5))
        self.click(export)
        output = self.exports / "compare_002_vs_001.txt"
        self.wait(output.is_file, "Swapped comparison exported under the expected filename")
        self.assertEqual(output.read_text("utf-8").splitlines()[0], "runs/002_model → runs/001_model")

    def test_publication_during_selection_change(self):
        self.select_round(1)
        current = next(r for r in History(self.a).scan() if r.folder.name.startswith("002_"))
        with delayed_reply("GET", "/api/runs/" + current.id, 200) as (entered, release, sent):
            self.select_round(2, wait_for_detail=False)
            self.assertTrue(entered.wait(5))
            publish_button = self.button("Set as current.cat")
            if self.js("!!(" + publish_button + ") && !(" + publish_button + ").disabled"):
                self.click(publish_button)
                changed = until(lambda: History(self.a).listing()["current_published_run_id"] != current.id, 2)
                self.assertFalse(changed, "Selected #002, but the enabled publish action replaced current.cat with #001")

    def test_meta_save_keeps_edits_on_write_error(self):
        self.select_round(2)
        self.press("Note & Tags")
        self.input(".meta-editor-card input", "unsaved observer note")
        annotations = self.a / ".pickett-v2/annotations.json"
        annotations.write_text("{}", "utf-8")
        with annotations.open("rb"):
            self.press("Save Meta", ".meta-editor-card")
            self.wait("!!document.querySelector('.toast.danger')", "Save returned a Windows sharing error")
        self.assertEqual(json.loads(annotations.read_text("utf-8")), {})
        self.assertEqual(self.js("document.querySelector('.meta-editor-card input')?.value || null"),
                         "unsaved observer note", "Failed PATCH dismissed the editor and lost the note")

    def test_text_only_par_quick_constraint_if_available(self):
        path = self.a / "model.par"
        path.write_bytes(path.read_bytes().replace(b"200 3000.0000 1.0E+30", b"200,3000.0000,1.0E+30"))
        self.assertFalse(self.app.active.draft("par", "GET", {}, None)[0]["structured_editable"])
        self.press("Workspace & Drafts", ".canvas-toolbar")
        self.wait("document.querySelector('.code-textarea')?.value.includes('200,3000')", "Text-only PAR loaded")
        toggle = self.button("Set Fixed")
        if self.js("!!(" + toggle + ") && !(" + toggle + ").disabled"):
            self.click(toggle)
            self.press("Save Draft (Ctrl+S)")
            self.wait(lambda: self.app.active.draft("par", "GET", {}, None)[0]["is_edited"], "Fallback saved")
            self.assertEqual(self.parameters()["100"], "fixed", "Set Fixed saved a PAR where code 100 stayed free")

    def test_observe_another_instance_until_terminal(self):
        self.navigate(self.b)
        slow = self.bindir / "spfit.slow"
        slow.touch()
        self.addCleanup(slow.unlink, missing_ok=True)
        owner = Application(self.prefsdir, bindir=self.bindir)
        self.addCleanup(owner.close)
        owner.open(str(self.b))
        ws = owner.active
        conf = ws.conf()
        job = owner.jobs.start(ws, {}, conf, config_view(conf), owner.executables(), "en")
        self.navigate(self.a)
        self.navigate(self.b)
        self.wait("!!document.querySelector('.job-stage-pill')", "Recovered other instance's job")
        owner.jobs.get(ws, job["job_id"], cancel=True)
        self.wait(lambda: owner.jobs.get(ws, job["job_id"])["state"] == "cancelled", "Owner archived cancellation")
        self.wait("!!document.querySelector('.run-card.cancelled') && !document.querySelector('.job-stage-pill')",
                  "Observer still shows running after the owner archived the terminal state", timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tests", metavar="TEST", nargs="*", help="Specific DesktopCases method names")
    names = parser.parse_args().tests
    if any(not name.startswith("test_") or not callable(getattr(DesktopCases, name, None)) for name in names):
        parser.error("Supply DesktopCases test method names")
    suite = (unittest.TestSuite(DesktopCases(name) for name in names) if names else
             unittest.defaultTestLoader.loadTestsFromTestCase(DesktopCases))
    outcome = []
    original_create = webview.create_window
    with TemporaryDirectory(dir=ROOT / "tests") as tmp:
        base = Path(tmp)
        bindir, prefs = (base / name for name in ("bin", "prefs"))
        bindir.mkdir()
        for program in ("spfit.exe", "spcat.exe"):
            (bindir / program).touch()
        engine = bindir / "engine.py"
        engine.write_text(ENGINE, "utf-8")
        app = Application(prefs, bindir=bindir, native=True)
        app.prefs.patch({"lang": "en"})

        def create(*args, **kwargs):
            window = original_create(*args, **kwargs, hidden=True)

            def run_tests():
                try:
                    if not window.events.loaded.wait(20):
                        raise RuntimeError("Renderer did not load")
                    DesktopCases.base, DesktopCases.app, DesktopCases.window = base, app, window
                    DesktopCases.bindir, DesktopCases.prefsdir = bindir, prefs
                    outcome.append(unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
                finally:
                    window.destroy()
            threading.Thread(target=run_tests, daemon=True).start()
            return window

        def choose_test_file(_window, dialog_type, *, save_filename, **kwargs):
            root = app.active.root
            if (dialog_type != webview.FileDialog.SAVE or Path(save_filename).name != save_filename
                    or not root.is_relative_to(base)):
                raise AssertionError("Unexpected native dialog")
            return (str(root.parent / "exports" / save_filename),)

        with (patch.object(desktop, "Application", return_value=app), patch.object(webview, "create_window", create),
              patch.object(webview.Window, "create_file_dialog", choose_test_file),
              patch("pickett_core.jobs.engine_command", side_effect=lambda exe:
                    [sys.executable, "-B", str(engine), Path(exe).stem, str(bindir)])):
            desktop.run()
    if outcome != [True]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
