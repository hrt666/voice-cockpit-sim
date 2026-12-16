"""A suite is an archive of requests and observations, never a cached pass counter."""

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

from cabin.experiments.store import RunStore
from cabin.experiments.suites import (CASES, CONTROLS, create_suite, diagnose, evaluate_pair, make_plan,
                                      read_suite, run_unit)
from cabin.preview import PanelServer
from cabin.tasks.schema import EXAMPLES


def request(**changes):
    return {"request_id": uuid4().hex, "cases": list(CASES), "seeds": [7], "gate": "controls",
            "assistants": ["outdoors", "premature"],
            "user": json.loads((EXAMPLES.parent / "users/dynamic.json").read_text(encoding="utf8")), **changes}


class SuiteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.store = RunStore(self.folder)

    def test_all_presets_pair_by_key_across_both_dispatch_orders(self):
        plan = request(seeds=[0, 7])
        start = create_suite(plan, self.store)
        self.assertEqual((start["done"], start["total"], start["gate"]), (0, 18, "pending"))
        key = start["id"]
        for index in range(start["total"]):
            row = run_unit(key, index, self.store)
            self.assertEqual(row["dispatch"], plan["assistants"][::-1] if index % 2 else plan["assistants"])
            a, b = row["runs"]
            self.assertEqual([a["assistant"], b["assistant"]], plan["assistants"])
            self.assertEqual(a["comparison_key"], b["comparison_key"])
            self.assertTrue(a["replay"]["matches"] and b["replay"]["matches"])
            self.assertEqual(a["status"], "passed")
            if row["case"] in CONTROLS:
                self.assertEqual(b["status"], "failed")
                self.assertIn(CONTROLS[row["case"]][0], b["failed_checks"])
        end = read_suite(key, self.store)
        self.assertEqual(end["gate"], "passed")
        self.assertEqual(end["counts"], {"stable": 12, "expected_failure": 6})
        self.assertEqual(end["arm_counts"], {"passed": 30, "failed": 6})
        self.assertEqual(len({r["runs"][0]["comparison_key"] for r in end["rows"]}), 18)
        self.assertEqual(end, create_suite(plan, self.store))
        self.assertEqual(start["plan_sha256"], create_suite({**plan, "request_id": uuid4().hex}, self.store)["plan_sha256"])

    def test_gate_does_not_credit_missing_evidence_wrong_negative_or_misalignment(self):
        config = request(cases=list(CONTROLS))
        summary = create_suite(config, self.store)
        row = run_unit(summary["id"], 0, self.store)
        self.assertEqual(row["status"], "expected_failure")
        self.assertEqual(read_suite(summary["id"], self.store)["gate"], "pending")
        runs = row["runs"]
        self.assertEqual(evaluate_pair(row, runs[:1], config)["status"], "unpaired")
        self.assertEqual(evaluate_pair(row, list(reversed(runs)), config)["status"], "unpaired")
        for wrong in ({"comparison_key": "not-aligned"}, {"status": "not_triggered"}, {"status": "error"},
                      {"status": "review"}, {"failed_checks": ["unrelated"]},
                      {"failed_checks": [*runs[1]["failed_checks"], "unexpected"]}, {"status": "passed"}):
            broken = [runs[0], {**runs[1], **wrong}]
            self.assertEqual(evaluate_pair(row, broken, config)["gate"], "failed", wrong)
        original = self.store.get(runs[0]["run_id"])
        source = summary["runtime"]["source_sha256"]
        for field in ("coverage", "checks"):
            damaged = deepcopy(original)
            damaged["task"]["score"][field] = []
            self.assertIn(diagnose(damaged, original["config"], source)["status"], ("review", "not_triggered"))
        damaged = deepcopy(original)
        damaged["timeline"][4]["data"]["virtual_ms"] += 1
        self.assertEqual(diagnose(damaged, original["config"], source)["status"], "error")
        self.assertEqual(diagnose(original, original["config"], "other-version")["status"], "error")

    def test_only_observed_challenges_can_pass_even_with_full_execution(self):
        plan = request(cases=["task-08"], gate="all_pass", assistants=["outdoors", "no-help"])
        summary = create_suite(plan, self.store)
        row = run_unit(summary["id"], 0, self.store)
        self.assertEqual(row["status"], "not_triggered")
        self.assertIn("this-film", row["runs"][1]["untriggered"])
        self.assertEqual(row["runs"][1]["execution"], "completed")
        self.assertEqual(read_suite(summary["id"], self.store)["gate"], "failed")
        self.assertEqual(self.store.recent_suites()[0]["gate"], "failed")
        recent = {row["assistant"]: row["untriggered"] for row in self.store.recent()}
        self.assertEqual(recent["outdoors"], [])
        self.assertIn("this-film", recent["no-help"])

    def test_history_retains_gate_separately_from_progress(self):
        suite = create_suite(request(cases=["task-07", "task-08"], gate="all_pass"), self.store)
        self.assertEqual(self.store.recent_suites()[0]["gate"], "pending")
        run_unit(suite["id"], 0, self.store)
        history = self.store.recent_suites()[0]
        self.assertEqual((history["gate"], history["done"], history["total"]), ("failed", 1, 2))
        suite = create_suite(request(cases=list(CONTROLS)), self.store)
        for i in range(len(CONTROLS)):
            run_unit(suite["id"], i, self.store)
        self.assertEqual([row["gate"] for row in self.store.recent_suites()], ["passed", "failed"])

    def test_model_mismatch_and_modified_scores_block_the_gate(self):
        plan = request(cases=["task-08"], gate="all_pass", assistants=["outdoors"])
        summary = create_suite(plan, self.store)
        outcome, = run_unit(summary["id"], 0, self.store)["runs"]
        report = self.store.get(outcome["run_id"])
        source = summary["runtime"]["source_sha256"]
        for field in ("fixture_sha256", "adapter", "model_revision"):
            changed = deepcopy(report)
            changed["provenance"]["stages"][0][field] = "unobserved"
            self.assertEqual(diagnose(changed, report["config"], source)["status"], "error")
        report["task"]["score"]["checks"][0]["orders"] = [9000]
        result = diagnose(report, report["config"], source)
        self.assertEqual(result["status"], "error")
        self.assertTrue(result["replay"]["score_mismatch"])

    def test_dynamic_interactions_cannot_be_relabelled_as_audio_or_another_runner(self):
        plan = request(cases=["task-08"], gate="all_pass", assistants=["outdoors"])
        suite = create_suite(plan, self.store)
        run, = run_unit(suite["id"], 0, self.store)["runs"]
        report = self.store.get(run["run_id"])
        for field, edit in (("comparison", {"kind": "fixed_wav"}), ("comparison", {"strict_audio": True}),
                            ("recording", {"output": {"sha256_pcm": "f" * 64}}),
                            ("execution", {"runner": "cabin.users.runtime.run_pcm"}),
                            ("task", {"source": "score_clip"})):
            with self.subTest(field=field, edit=edit):
                changed = deepcopy(report)
                changed[field].update(edit)
                result = diagnose(changed, report["config"], suite["runtime"]["source_sha256"])
                self.assertEqual(result["status"], "error")
                self.assertFalse(result["aligned"])

    def test_retries_across_tabs_and_after_post_commit_fault_do_not_duplicate_runs(self):
        plan = request(cases=["task-07"], gate="all_pass")
        key = create_suite(plan, self.store)["id"]
        with patch.object(self.store, "save_result", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                run_unit(key, 0, self.store)
        self.assertEqual(len(self.store.recent()), 2)
        with ThreadPoolExecutor(max_workers=3) as pool:
            rows = list(pool.map(lambda _: run_unit(key, 0, RunStore(self.folder)), range(3)))
        self.assertEqual(rows[0], rows[1])
        self.assertEqual(rows[0], rows[2])
        self.assertEqual(len(self.store.recent()), 2)
        self.assertEqual(rows[0]["gate"], "failed")
        with self.assertRaises(ValueError):
            create_suite({**plan, "seeds": [11]}, self.store)

    def test_version_drift_blocks_new_units_but_archived_results_stay_readable(self):
        plan = request(cases=["task-04", "task-07"], gate="all_pass")
        key = create_suite(plan, self.store)["id"]
        stored = run_unit(key, 0, self.store)
        with patch("cabin.experiments.suites.runtime", return_value={"source_sha256": "changed"}):
            self.assertEqual(run_unit(key, 0, self.store), stored)
            with self.assertRaisesRegex(ValueError, "源码已变化"):
                run_unit(key, 1, self.store)
        self.assertEqual(read_suite(key, self.store)["done"], 1)

    def test_validation_precedes_all_execution_and_restricts_local_inputs(self):
        for invalid in ({"cases": []}, {"cases": ["task-04"]}, {"cases": ["../other"]},
                        {"seeds": [False]}, {"seeds": [0, 0]}, {"seeds": list(range(21))}, {"seeds": [-1]},
                        {"assistants": ["outdoors", "outdoors"]}, {"assistants": ["stdio"]},
                        {"gate": "anything"}, {"request_id": "x"}, {"token": "test"},
                        {"user": {**request()["user"], "style": "sk-" + "a" * 28}}):
            with self.subTest(invalid=list(invalid)), self.assertRaises(ValueError):
                make_plan(request(**invalid))
        self.assertEqual(self.store.recent(), [])

    def test_cli_exit_codes_through_the_documented_entrypoint(self):
        def cli(*args):
            return subprocess.run([sys.executable, "-m", "cabin", "regression", "--runs-dir", str(self.folder), *args],
                                  text=True, capture_output=True, timeout=30)
        good = cli("--seeds", "1-2", "--cases", "task-04-withdraw,task-07,task-08",
                   "--output", str(self.folder / "result.zip"))
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertIn("6/6 gate=passed", good.stdout)
        with zipfile.ZipFile(self.folder / "result.zip") as archive:
            saved = json.loads(archive.read("summary.json"))
            self.assertEqual(len(archive.namelist()), 14)
        self.assertEqual(cli("--resume", saved["id"]).returncode, 0)
        self.assertEqual(len(self.store.recent()), 12)
        self.assertEqual(cli("--gate", "all_pass", "--cases", "task-07").returncode, 1)
        self.assertEqual(cli("--seeds", "0-1000000000").returncode, 2)
        self.assertEqual(cli("--gate", "all_pass", "--assistants", "outdoors", "--cases", "task-08").returncode, 0)

    def test_same_origin_http_archive_restart_and_partial_resume(self):
        def server():
            panel = PanelServer(0, runs_dir=self.folder)
            thread = Thread(target=panel.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            thread.start()
            self.addCleanup(panel.server_close)
            self.addCleanup(panel.shutdown)
            return panel

        def http(path, body=None, headers=None):
            client = HTTPConnection(*panel.server_address, timeout=10)
            try:
                client.request("POST" if body is not None else "GET", "/api/experiments/suites" + path,
                               None if body is None else json.dumps(body).encode(),
                               {"Content-Type": "application/json", **(headers or {})})
                res = client.getresponse()
                if res.headers.get_content_type() == "application/zip":
                    return res.status, res.read()
                return res.status, json.load(res)
            finally:
                client.close()

        panel = server()
        body = request(cases=["task-07", "task-08"], gate="all_pass")
        self.assertEqual(http("", body, {"Origin": "https://outside.invalid"})[0], 403)
        self.assertEqual(http("", {**body, "seeds": []})[0], 400)
        status, plan = http("", body)
        self.assertEqual(status, 200)
        path = "/" + plan["id"]
        self.assertEqual(http(path + "/units", {"index": 2})[0], 400)
        first = http(path + "/units", {"index": 0})[1]
        self.assertEqual(http(path)[1]["done"], 1)
        panel.shutdown()
        panel = server()
        self.assertEqual(http("")[1]["suites"][0]["id"], plan["id"])
        self.assertEqual(http(path + "/units", {"index": 0})[1], first)
        self.assertEqual(http(path + "/units", {"index": 1})[1]["status"], "regression")
        status, data = http(path + "/archive.zip")
        self.assertEqual(status, 200)
        with zipfile.ZipFile(BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(json.loads(archive.read("summary.json")), http(path)[1])
            self.assertEqual(json.loads(archive.read("plan.json"))["config"]["seeds"], [7])
            for row in self.store.recent():
                name = row["run_id"]
                self.assertEqual(json.loads(archive.read("runs/" + name + ".json")), self.store.get(name))
            self.assertEqual(len(archive.namelist()), 6)
