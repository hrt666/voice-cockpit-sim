"""Verify the exported regression evidence without importing a database or running vendor code."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from threading import Thread

from cabin.experiments.archive import verify_archive
from cabin.experiments.store import RunStore
from cabin.experiments.suites import create_suite, download_suite, read_suite, run_unit
from cabin.preview import PanelServer
from cabin.tasks.service import fingerprint
from tests.test_regression_suite import request


def changed(archive, name, edit):
    data = BytesIO()
    with zipfile.ZipFile(BytesIO(archive)) as source, zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as target:
        for path in source.namelist():
            item = source.read(path)
            if name == path:
                obj = json.loads(item)
                edit(obj)
                item = json.dumps(obj, ensure_ascii=False)
            target.writestr(path, item)
    return data.getvalue()


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.store = RunStore(self.path / "source")

    def saved(self, **kwargs):
        summary = create_suite(request(**kwargs), self.store)
        for unit in summary["rows"]:
            run_unit(summary["id"], unit["index"], self.store)
        summary = read_suite(summary["id"], self.store)
        return summary, download_suite(summary, self.store)

    def test_cli_exit_codes_without_database(self):
        def cli(data):
            file = self.path / "input.zip"
            file.write_bytes(data)
            return subprocess.run([sys.executable, "-m", "cabin", "verify-archive", str(file)],
                                  env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
                                  cwd=self.path, text=True, capture_output=True, timeout=20)
        _, complete = self.saved(cases=["task-04-withdraw", "task-07", "task-08"])
        result = cli(complete)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["counts"], {"expected_failure": 3})
        _, blocked = self.saved(cases=["task-08"], gate="all_pass", assistants=["no-help"])
        failed = cli(blocked)
        self.assertEqual(failed.returncode, 1, failed.stderr)
        self.assertEqual(json.loads(failed.stdout)["arm_counts"], {"not_triggered": 1})
        self.assertEqual(cli(b"not a ZIP").returncode, 2)
        self.assertFalse((self.path / "runs").exists())

    def test_fractional_progress_and_offline_recalculation(self):
        summary = create_suite(request(cases=["task-04", "task-08"], gate="all_pass"), self.store)
        run_unit(summary["id"], 0, self.store)
        partial = download_suite(read_suite(summary["id"], self.store), self.store)
        result = verify_archive(partial)
        self.assertEqual((result["done"], result["total"], result["gate"]), (1, 2, "pending"))

    def test_altered_plan_journal_pair_or_score_rejected(self):
        summary, data = self.saved(cases=["task-08"], gate="all_pass")
        run = "runs/" + summary["rows"][0]["runs"][0]["run_id"] + ".json"
        changes = [
            ("summary.json", lambda s: s.update(gate="passed")),
            ("summary.json", lambda s: s["rows"][0]["runs"].reverse()),
            ("plan.json", lambda p: p["runtime"].update(source_sha256="0" * 64)),
            ("plan.json", lambda p: p["scripts"]["task-08"]["interaction"].update(acceptance=[])),
            (run, lambda r: r["config"]["assistant"].update(id="external")),
            (run, lambda r: r["timeline"][5]["data"].update(virtual_ms=888)),
            (run, lambda r: r["task"]["score"]["checks"][0].update(reason="fiction")),
        ]
        for i, (name, edit) in enumerate(changes):
            with self.subTest(i=i), self.assertRaises(ValueError):
                verify_archive(changed(data, name, edit))

    def test_members_restricted_and_no_extraction(self):
        for name, value in (("../out", b"x"), ("plan.json", b"0" * (2 * 1024 * 1024 + 1))):
            body = BytesIO()
            with zipfile.ZipFile(body, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(name, value)
            with self.assertRaisesRegex(ValueError, "包内文件"):
                verify_archive(body.getvalue())
        with self.assertRaisesRegex(ValueError, "16 MiB"):
            verify_archive(bytes(16 * 1024 * 1024 + 1))

    def test_metadata_is_bound_to_the_export_without_becoming_a_real_audio_claim(self):
        summary, data = self.saved(cases=["task-08"], gate="all_pass", assistants=["outdoors"])
        run = "runs/" + summary["rows"][0]["runs"][0]["run_id"] + ".json"
        self.assertEqual(verify_archive(data)["gate"], "passed")
        for i, edit in enumerate((
            lambda r: r["comparison"].update(strict_audio=True),
            lambda r: r["recording"].update(input={"sha256_pcm": "a" * 64}),
            lambda r: r.update(missing_data=[]),
            lambda r: r.update(created_at="2020-01-01T00:00:00+00:00"),
            lambda r: r["timeline"][1].update(elapsed_ms=9876),
        )):
            with self.subTest(i=i), self.assertRaises(ValueError):
                verify_archive(changed(data, run, edit))

        # A matching digest must not bypass independent execution or input type checks.
        for edit in (lambda r: r["comparison"].update(strict_audio=True),
                     lambda r: r["timeline"][5]["data"].update(virtual_ms=888)):
            patched = changed(data, run, edit)
            with zipfile.ZipFile(BytesIO(patched)) as contents:
                checksum = fingerprint(json.loads(contents.read(run)))
            patched = changed(patched, "summary.json",
                              lambda s: s["rows"][0]["runs"][0].update(report_sha256=checksum))
            with self.assertRaisesRegex(ValueError, "重放不一致"):
                verify_archive(patched)

    def test_http_uses_only_same_origin_local_archive(self):
        _, data = self.saved(cases=["task-04"], gate="all_pass")
        server = PanelServer(0, runs_dir=self.path / "independent")
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)

        def send(body, mime="application/zip", **headers):
            client = HTTPConnection(*server.server_address, timeout=10)
            try:
                client.request("POST", "/api/experiments/suites/verify", body=body,
                               headers={"Content-Type": mime, **headers})
                response = client.getresponse()
                return response.status, json.loads(response.read())
            finally:
                client.close()
        self.assertEqual(send(data, Origin="https://other.invalid")[0], 403)
        self.assertEqual(send(data, mime="application/json")[0], 415)
        self.assertEqual(send(b"bad archive")[0], 400)
        status, result = send(data)
        self.assertEqual((status, result["gate"]), (200, "passed"))
        self.assertFalse((self.path / "independent").exists())
        self.assertEqual(server.snapshot()["seq"], 0)
