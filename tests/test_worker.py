"""Private handoff, integrity, process-group lifetime, and restart regression tests."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from backend.catalog import JobCatalog, ROOT
from backend.jobs import TargetApp
from backend.supervisor import start_worker


class LocalWorkerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = JobCatalog(shutil.which("ansible-inventory"))

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.database = self.directory / "jobs.sqlite3"
        self.app = TargetApp(self.database, shutil.which("true"), self.catalog)
        self.addCleanup(self.app.close)

    def eventually(self, condition, message):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            value = condition()
            if value:
                return value
            time.sleep(0.025)
        self.fail(message)

    def result(self, job_id):
        return self.eventually(
            lambda: (job := self.app.job(job_id))["finished_at"] and job,
            "job did not finish",
        )

    def assert_events(self, job, events):
        self.assertEqual([row["event"] for row in job["events"]], events)

    def program(self, body):
        program = self.directory / "ansible-fixture"
        program.write_text(f"#!{sys.executable}\n{body}\n")
        program.chmod(0o700)
        self.app.ansible_bin = str(program)
        return program

    def heartbeat(self):
        path = self.directory / "heartbeat"
        program = self.program(
            "import os, time\n"
            f"with open({str(path)!r}, 'w', buffering=1) as stream:\n"
            "    stream.write(f'{os.getpgrp()}\\n')\n"
            "    while True:\n"
            "        stream.write('alive\\n')\n"
            "        time.sleep(0.025)"
        )
        return program, path

    def wait_for_heartbeat(self, path):
        return self.eventually(
            lambda: path.exists() and path.stat().st_size > 20,
            "fixture did not start",
        )

    def assert_stopped(self, path):
        # Wait for the worker watcher's signal to propagate, then prove no
        # subsequent heartbeat from the group. No signal to unrelated PIDs.
        time.sleep(0.35)
        size = path.stat().st_size
        time.sleep(0.35)
        self.assertEqual(path.stat().st_size, size, "job survived its supervisor")

    def test_isolated_worker_parent_and_no_control_channel_in_ansible_stdin(self):
        self.program(
            "import json, os, sys\n"
            "print(json.dumps({'pid': os.getpid(), 'parent': os.getppid(), "
            "'group': os.getpgrp(), 'stdin': sys.stdin.read()}))"
        )
        job = self.result(self.app.launch()["id"])
        self.assertEqual(job["status"], "succeeded", job["output"])
        data = json.loads(job["output"])
        self.assertEqual(data["stdin"], "")
        self.assertEqual(data["parent"], data["group"])
        self.assertNotEqual(data["parent"], os.getpid())
        self.assertNotEqual(data["parent"], data["pid"])
        self.assert_events(job, ["queued", "started", "succeeded"])
        self.assertEqual(list(self.app.workspaces.iterdir()), [])

    def test_process_output_cannot_be_mistaken_for_worker_status(self):
        self.program("import sys\nprint('1\\n0')\nsys.exit(7)")
        job = self.result(self.app.launch()["id"])
        self.assertEqual(job["output"], "1\n0\n")
        self.assertEqual(job["status"], "failed")
        self.assertEqual(job["return_code"], 7)
        self.assert_events(job, ["queued", "started", "failed"])

    def test_recomputed_forged_hashes_do_not_authorize_an_unapproved_snapshot(self):
        with patch("backend.jobs.threading.Thread"):
            job = self.app.launch()
        files = self.catalog.execution_files(job["template"]["id"])
        files["playbook.yml"] = "# different, not authorized\n"
        template = dict(job["template"])
        template.pop("revision")
        template["source_hashes"]["playbook.yml"] = sha256(
            files["playbook.yml"].encode()
        ).hexdigest()
        template["revision"] = sha256(
            json.dumps(template, sort_keys=True).encode()
        ).hexdigest()
        with self.app.store.connect() as db:
            db.execute(
                "UPDATE jobs SET template = ? WHERE id = ?",
                (json.dumps(template), job["id"]),
            )
            db.execute(
                "UPDATE job_inputs SET files = ? WHERE job_id = ?",
                (json.dumps(files), job["id"]),
            )
        with patch("backend.supervisor.subprocess.Popen") as popen:
            self.app.run(job["id"])
        popen.assert_not_called()
        finished = self.app.job(job["id"])
        self.assertEqual(finished["status"], "failed")
        self.assertIn("approved local catalog", finished["output"])
        self.assert_events(finished, ["queued", "failed"])

    def test_worker_checks_staged_content_before_starting_ansible(self):
        def tamper(ansible_bin, template, directory, environment, lease_fd, resources):
            (directory / "playbook.yml").write_text("# damaged in staging\n")
            return start_worker(
                ansible_bin, template, directory, environment, lease_fd, resources
            )

        with patch("backend.jobs.start_worker", side_effect=tamper):
            finished = self.result(self.app.launch()["id"])
        self.assertEqual(finished["status"], "failed")
        self.assertIsNone(finished["started_at"])
        self.assertIn("Local worker could not start", finished["output"])
        self.assert_events(finished, ["queued", "failed"])
        self.assertEqual(list(self.app.workspaces.iterdir()), [])

    def test_lost_worker_terminates_lingering_job_and_allows_next_launch(self):
        _, pulse = self.heartbeat()
        job_id = self.app.launch()["id"]
        self.wait_for_heartbeat(pulse)
        with self.app.lock:
            process = self.app.processes[job_id]
            # Lose only the supervisor, not the process group.
            os.kill(process.pid, signal.SIGKILL)
        finished = self.result(job_id)
        self.assertEqual(finished["status"], "failed")
        self.assertIsNone(finished["return_code"])
        self.assertIn("without a result", finished["output"])
        self.assert_events(finished, ["queued", "started", "failed"])
        self.assert_stopped(pulse)
        self.assertEqual(list(self.app.workspaces.iterdir()), [])
        self.app.ansible_bin = shutil.which("true")
        self.assertEqual(self.result(self.app.launch()["id"])["status"], "succeeded")

    def test_controller_death_stops_job_and_restart_reclaims_staging(self):
        program, pulse = self.heartbeat()
        with subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import sys, time\n"
                "from backend.jobs import TargetApp\n"
                "app = TargetApp(sys.argv[1], sys.argv[2])\n"
                "app.launch()\n"
                "while True: time.sleep(0.5)",
                str(self.database),
                str(program),
            ],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as controller:
            try:
                self.wait_for_heartbeat(pulse)
                self.assertEqual(len(list(self.app.workspaces.iterdir())), 1)
            finally:
                controller.kill()
                controller.wait(timeout=5)
        self.assert_stopped(pulse)
        restarted = TargetApp(self.database, shutil.which("true"), self.catalog)
        self.assertEqual(list(restarted.workspaces.iterdir()), [])
        job = restarted.jobs()[0]
        self.assertEqual(job["status"], "failed")
        self.assert_events(job, ["queued", "started", "interrupted"])
        again = TargetApp(self.database, shutil.which("true"), self.catalog)
        self.assertEqual(again.jobs()[0], job)

    def test_shutdown_marks_interruption_and_cleans_workspace(self):
        _, pulse = self.heartbeat()
        job_id = self.app.launch()["id"]
        self.wait_for_heartbeat(pulse)
        self.app.close()
        job = self.app.job(job_id)
        self.assertEqual(job["status"], "failed")
        self.assert_events(job, ["queued", "started", "interrupted"])
        self.assert_stopped(pulse)
        self.assertEqual(list(self.app.workspaces.iterdir()), [])

    def test_second_controller_cannot_prune_an_active_workspace(self):
        with ExitStack() as resources:
            self.app._lease(resources)
            staging = self.app.workspaces / "target-run-held-by-other-worker"
            staging.mkdir()
            TargetApp(self.database, shutil.which("true"), self.catalog)
            self.assertTrue(staging.is_dir())
        TargetApp(self.database, shutil.which("true"), self.catalog)
        self.assertFalse(staging.exists())
