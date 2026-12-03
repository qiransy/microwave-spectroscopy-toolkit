"""Optional real SPFIT/SPCAT integration against a local copy of the HCO reference inputs."""

import os
from pathlib import Path
import time
import unittest

from test_phase1 import FIX, HTTPFixture


@unittest.skipUnless(os.getenv("PICKETT_TEST_ENGINE_DIR") and os.getenv("PICKETT_TEST_HCO_DIR"),
                     "Set PICKETT_TEST_ENGINE_DIR and PICKETT_TEST_HCO_DIR for native HCO acceptance")
class NativeEngineTests(HTTPFixture):
    def test_hco_three_modes_and_rollback(self):
        self.app.bindir = Path(os.environ["PICKETT_TEST_ENGINE_DIR"]).resolve(strict=True)
        hco = Path(os.environ["PICKETT_TEST_HCO_DIR"])
        sources = {kind: (hco / ("hco." + kind)).read_bytes() for kind in ("par", "int", "lin")}
        for kind, raw in sources.items():
            Path(self.paths[kind]).write_bytes(raw)
        cfg = dict(FIX["requests"]["project_config"], paths=self.paths, check_qn=False, note="HCO")
        def api(method, route, body=None, status=200):
            code, reply, _ = self.call(method, "/api/" + route, body)
            self.assertEqual(code, status, reply)
            return reply["data"]

        def run(mode, publish=True):
            cfg.update(mode_id=mode, publish=publish)
            api("PUT", "project/config", cfg)
            pre = api("POST", "project/preflight", {})
            self.assertTrue(pre["can_run"], pre["diagnostics"])
            args = {}
            if pre["requires_duplicate_confirmation"]:
                code, reply, _ = self.call("POST", "/api/jobs/run", {})
                self.assertEqual(code, 409)
                args = dict(allow_duplicates=True, confirmation_id=reply["error"]["params"]["confirmation_id"])
            job = api("POST", "jobs/run", args, 202)
            for _ in range(400):
                status = api("GET", "jobs/" + job["job_id"])
                if status["state"] not in ("queued", "running"):
                    break
                time.sleep(.05)
            self.assertEqual(status["state"], "done", status)
            return job["run_id"], api("GET", "runs/" + job["run_id"])

        first, detail = run("fit_predict")
        self.assertEqual(detail["summary"]["lines"], 76)
        self.assertAlmostEqual(detail["summary"]["rms_mhz"], .070155, places=6)
        self.assertEqual(detail["summary"]["cat_lines"], 745)
        self.assertTrue(detail["residuals"] and detail["summary"]["is_current_published"])
        cat = self.project / "current.cat"
        original, identity = cat.read_bytes(), cat.stat().st_ino
        fit, detail = run("fit_only")
        self.assertTrue(detail["summary"]["fit_ok"])
        self.assertFalse(detail["artifacts"]["cat"])
        view = api("POST", "runs/" + fit + "/reuse", {"kind": "fitted_par"})
        cfg["paths"] = view["config"]["paths"]
        prediction, detail = run("predict_only", publish=False)
        self.assertEqual(detail["summary"]["parent_run_id"], fit)
        self.assertEqual(detail["summary"]["cat_lines"], 745)
        self.assertEqual((cat.stat().st_ino, cat.read_bytes()), (identity, original))
        for rid in (prediction, first):
            response = api("POST", "runs/" + rid + "/publish", {})
            self.assertEqual(response["current_published_run_id"], rid)
        self.assertEqual(cat.read_bytes(), original)
        self.assertEqual({k: Path(self.paths[k]).read_bytes() for k in sources}, sources)
