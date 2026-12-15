"""Job lifecycle, captured inputs, and cancellable local execution."""

import fcntl
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path

from .catalog import JobCatalog, playbook_ref
from .environment import execution_environment
from .schedules import (
    LATE_SECONDS,
    POLL_SECONDS,
    ScheduleStore,
    execution_revision,
    in_maintenance,
    iso,
    next_after,
)
from .storage import JobStore, now, record_event
from .templates import TemplateStore

from .supervisor import (
    OUTPUT_LIMIT,
    WORKER_START_SECONDS,
    await_start,
    collect,
    kill_group,
    start_worker,
)

RUN_TIMEOUT_SECONDS = 90


class TargetApp:
    def __init__(self, database, ansible_bin, catalog=None):
        self.catalog = catalog or JobCatalog(shutil.which("ansible-inventory"))
        self.store = JobStore(database)
        self.schedules = ScheduleStore(self.store, self._resolve_template)
        self.templates = TemplateStore(
            self.store, on_input_change=self.schedules.block_template
        )
        self.execution_catalog = self.catalog
        self.ansible_bin = ansible_bin
        self.approved = {
            template["id"]: (template, self.catalog.execution_files(template["id"]))
            for template in self.catalog.describe()["templates"]
        }
        self.lock = threading.Lock()
        self.processes = {}
        self.threads = set()
        self.closing = False
        self.scheduler_stop = threading.Event()
        self.scheduler_thread = None
        self._scheduler_last_success = None
        self.workspaces = self.store.database.parent / "worker-runs"
        self.workspaces.mkdir(mode=0o700, exist_ok=True)
        if self.workspaces.is_symlink() or not self.workspaces.is_dir():
            raise ValueError("Invalid local worker workspace directory")
        # A previous API may have died before its TemporaryDirectory cleanup.
        # Only prune our staging folders while holding the same worker lease.
        with ExitStack() as resources:
            try:
                self._lease(resources)
            except BlockingIOError:
                pass  # The old worker will stop when its control pipe closes.
            else:
                self._clear_abandoned_workspaces()

    def jobs(self):
        return self.store.jobs()

    def job(self, job_id):
        return self.store.job(job_id)

    def catalog_view(self):
        result = self.execution_catalog.describe()
        result["templates"] = [
            {
                **snapshot,
                "kind": "built-in",
                "available": True,
                "playbook_id": playbook_ref(snapshot["playbook"]),
            }
            for snapshot, _ in self.approved.values()
        ]
        for row in self.templates.current():
            try:
                snapshot, _ = self.execution_catalog.custom_snapshot(row)
            except ValueError:
                inventory = self.execution_catalog.inventory
                result["templates"].append(
                    {
                        **row,
                        "kind": "custom",
                        "available": False,
                        "inventory": {
                            "id": row["inventory_id"],
                            "name": inventory["name"]
                            if row["inventory_id"] == inventory["id"]
                            else "Inventory unavailable",
                        },
                        "target_hosts": [],
                    }
                )
            else:
                result["templates"].append(
                    {
                        **snapshot,
                        "kind": "custom",
                        "available": True,
                        "playbook_id": row["playbook_id"],
                        "version": row["version"],
                        "updated_at": row["updated_at"],
                    }
                )
        return result

    def _resolve_template(self, db, template_id):
        if template_id in self.approved:
            return self.approved[template_id]
        row = self.templates.get(db, template_id)
        return self.execution_catalog.custom_snapshot(row)

    @staticmethod
    def _active_job(db):
        return db.execute(
            "SELECT 1 FROM jobs WHERE status IN ('queued', 'running', 'cancelling') LIMIT 1"
        ).fetchone()

    @staticmethod
    def _enqueue(db, template, files, actor):
        job_id = str(uuid.uuid4())
        db.execute(
            "INSERT INTO jobs (id, status, created_at, template) VALUES (?, 'queued', ?, ?)",
            (job_id, now(), json.dumps(template)),
        )
        db.execute(
            "INSERT INTO job_inputs (job_id, files) VALUES (?, ?)",
            (job_id, json.dumps(files)),
        )
        record_event(db, job_id, "queued", actor)
        return job_id

    def _start_job(self, job_id):
        thread = threading.Thread(target=self._run_job, args=(job_id,), daemon=True)
        self.threads.add(thread)
        thread.start()

    def launch(self, template_id="local-smoke", actor=None):
        with self.lock:
            if self.closing:
                return None
            with self.store.connect() as db:
                # The definition read and snapshot insertion are serialized
                # against edits and scheduled dispatches.
                db.execute("BEGIN IMMEDIATE")
                template, files = self._resolve_template(db, template_id)
                if self._active_job(db):
                    return None
                job_id = self._enqueue(db, template, files, actor)
            self._start_job(job_id)
            return self.job(job_id)

    def save_schedule(self, payload, schedule_id, operation):
        return self.schedules.save(
            payload, schedule_id, operation, time.time(), self._resolve_template
        )

    def start_scheduler(self):
        with self.lock:
            if self.scheduler_thread is not None or self.closing:
                return
            self.scheduler_thread = threading.Thread(
                target=self._schedule_loop,
                args=(time.time(),),
                name="target-scheduler",
                daemon=True,
            )
            self.scheduler_thread.start()

    def scheduler_last_success_age(self):
        # One process-local timestamp, read without waiting on the worker lock.
        last = self._scheduler_last_success
        return int(max(0, time.monotonic() - last)) if last is not None else None

    def _schedule_loop(self, started_at):
        check_all = True
        while not self.scheduler_stop.is_set():
            try:
                self.tick_schedules(time.time(), started_at, check_all=check_all)
            except sqlite3.Error:
                logging.getLogger(__name__).warning(
                    "Could not check the local schedule queue"
                )
            else:
                # A no-op pass (e.g. no due schedules) is a real success;
                # a failed pass or an early return due to shutdown is not.
                if not self.scheduler_stop.is_set():
                    self._scheduler_last_success = time.monotonic()
                check_all = False
            self.scheduler_stop.wait(POLL_SECONDS)

    def tick_schedules(self, instant, started_at, check_all=False):
        with self.lock:
            if self.closing:
                return
            job_id = None
            with self.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                for schedule in self.schedules.due(db, instant, check_all):
                    try:
                        template, files = self._resolve_template(
                            db, schedule["template_id"]
                        )
                    except (KeyError, ValueError):
                        self.schedules.block(
                            db,
                            schedule,
                            "Template unavailable. Choose an approved template.",
                        )
                        continue
                    if execution_revision(template) != schedule["approved_revision"]:
                        self.schedules.block(
                            db,
                            schedule,
                            "Template inputs changed. Review and re-enable this schedule.",
                        )
                        continue
                    due = schedule["next_run_at"]
                    if due is None:
                        self.schedules.block(
                            db,
                            schedule,
                            "Next occurrence unavailable. Review this schedule.",
                        )
                        continue
                    if due > instant:
                        continue
                    try:
                        following = next_after(json.loads(schedule["spec"]), instant)
                    except (ValueError, KeyError, TypeError):
                        self.schedules.block(
                            db,
                            schedule,
                            "Recurrence unavailable. Review the timing and time zone.",
                        )
                        continue
                    if due < started_at:
                        self.schedules.record(
                            db, schedule, following, "before_scheduler_start", instant
                        )
                    elif instant - due > LATE_SECONDS:
                        self.schedules.record(
                            db, schedule, following, "past_dispatch_window", instant
                        )
                    elif in_maintenance(self.schedules.maintenance(schedule), due):
                        self.schedules.record(
                            db, schedule, following, "maintenance_window", instant
                        )
                    elif job_id or self._active_job(db):
                        self.schedules.record(
                            db, schedule, following, "worker_busy", instant
                        )
                    else:
                        job_id = self._enqueue(
                            db,
                            template,
                            files,
                            {
                                "issuer": "target:local-scheduler",
                                "sub": schedule["id"],
                                "name": "Local scheduler",
                                "kind": "system",
                                "schedule_name": schedule["name"],
                                "scheduled_for": iso(due),
                            },
                        )
                        # Cursor advancement and the durable queued job commit
                        # together. A restart never repeats this occurrence.
                        self.schedules.record(
                            db, schedule, following, "enqueued", instant, job_id
                        )
            if job_id:
                self._start_job(job_id)

    def _run_job(self, job_id):
        try:
            self.run(job_id)
        finally:
            with self.lock:
                self.threads.discard(threading.current_thread())

    def close(self):
        with self.lock:
            self.closing = True
            self.scheduler_stop.set()
            for process in self.processes.values():
                kill_group(process)
            threads = self.threads.copy()
        if self.scheduler_thread is not None:
            self.scheduler_thread.join(timeout=POLL_SECONDS + 5)
        for thread in threads:
            thread.join(timeout=WORKER_START_SECONDS + 2)

    def run(self, job_id):
        job = self.job(job_id)
        if job["status"] != "queued":
            return
        with ExitStack() as resources:
            try:
                with self.store.connect() as db:
                    row = db.execute(
                        "SELECT files FROM job_inputs WHERE job_id = ?", (job_id,)
                    ).fetchone()
                if not row:
                    raise ValueError("No captured inputs for this run; start a new run")
                files = json.loads(row["files"])
                if (
                    not isinstance(files, dict)
                    or set(files) != {"inventory.yml", "playbook.yml", "ansible.cfg"}
                    or not all(isinstance(content, str) for content in files.values())
                ):
                    raise ValueError("Invalid execution snapshot")
                template = job["template"].copy()
                revision = template.pop("revision")
                if sha256(
                    json.dumps(template, sort_keys=True).encode("utf-8")
                ).hexdigest() != revision or any(
                    sha256(content.encode("utf-8")).hexdigest()
                    != template["source_hashes"][name]
                    for name, content in files.items()
                ):
                    raise ValueError("Execution snapshot failed integrity verification")
                approved = self.approved.get(template["id"])
                if (
                    approved != (job["template"], files)
                    if approved
                    else not self.execution_catalog.approves_snapshot(template, files)
                ):
                    raise ValueError(
                        "Execution snapshot does not match the approved local catalog"
                    )
                lease_fd = self._lease(resources, timeout=2)
                self._clear_abandoned_workspaces()
                directory = Path(
                    resources.enter_context(
                        tempfile.TemporaryDirectory(
                            dir=self.workspaces,
                            prefix="target-run-",
                            ignore_cleanup_errors=True,
                        )
                    )
                )
                for name, content in files.items():
                    path = directory / name
                    path.write_bytes(content.encode("utf-8"))
                    path.chmod(0o600)
                environment = execution_environment(directory)
            except (OSError, ValueError, KeyError, TypeError) as error:
                resources.close()
                with self.lock, self.store.connect() as db:
                    changed = db.execute(
                        "UPDATE jobs SET status = 'failed', finished_at = ?, output = ? WHERE id = ? AND status = 'queued'",
                        (
                            now(),
                            f"Could not prepare execution snapshot: {error}",
                            job_id,
                        ),
                    )
                    if changed.rowcount:
                        record_event(db, job_id, "failed")
                return
            self._execute(job_id, directory, environment, lease_fd, resources)

    def _execute(self, job_id, directory, environment, lease_fd, resources):
        with self.lock:
            job = self.job(job_id)
            if job["status"] != "queued":
                return
            if self.closing:
                resources.close()
                self._finish(
                    job_id,
                    "failed",
                    None,
                    "Target stopped before the run started.",
                    event="interrupted",
                )
                return
            try:
                process, result_fd = start_worker(
                    self.ansible_bin,
                    job["template"],
                    directory,
                    environment,
                    lease_fd,
                    resources,
                )
                started = await_start(process, result_fd)
                if started:
                    with self.store.connect() as db:
                        db.execute(
                            "UPDATE jobs SET status = 'running', started_at = ? WHERE id = ?",
                            (now(), job_id),
                        )
                        record_event(db, job_id, "started")
            except (OSError, sqlite3.Error, subprocess.SubprocessError):
                resources.close()
                self._finish(
                    job_id, "failed", None, "Could not start the local worker."
                )
                return
            self.processes[job_id] = process

        result = ("failed", None, "Could not collect the local worker result.")
        try:

            def persist_output(output):
                with self.store.connect() as db:
                    db.execute(
                        "UPDATE jobs SET output = ? WHERE id = ?", (output, job_id)
                    )

            result = collect(
                process, result_fd, started, RUN_TIMEOUT_SECONDS, persist_output
            )
        except (OSError, sqlite3.Error):
            pass
        finally:
            self._finalize(job_id, resources, result)

    def _finalize(self, job_id, resources, result):
        status, return_code, output = result
        with self.lock:
            self.processes.pop(job_id, None)
            resources.close()
            state = self.job(job_id)["status"]
            if state == "cancelled":
                return
            if state == "cancelling":
                status = "cancelled"
                output += "\nTarget cancelled this run."
            elif self.closing:
                self._finish(
                    job_id,
                    "failed",
                    None,
                    output + "\nTarget stopped before the run finished.",
                    event="interrupted",
                )
                return
            self._finish(job_id, status, return_code, output)

    def _lease(self, resources, timeout=0):
        # The worker holds this lease as well. If the API is killed, a new
        # worker cannot overlap the old one before its pipe watchdog stops it.
        lease_fd = os.open(
            self.store.database.parent / ".runner.lock",
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
            0o600,
        )
        resources.callback(os.close, lease_fd)
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(lease_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return lease_fd
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.025)

    def _clear_abandoned_workspaces(self):
        for path in self.workspaces.glob("target-run-*"):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path, ignore_errors=True)

    def _finish(self, job_id, status, return_code, output, event=None):
        with self.store.connect() as db:
            db.execute(
                """UPDATE jobs SET status = ?, finished_at = ?, return_code = ?, output = ?
                WHERE id = ?""",
                (status, now(), return_code, output[-OUTPUT_LIMIT:], job_id),
            )
            record_event(db, job_id, event or status)

    def cancel(self, job_id, actor=None):
        with self.lock:
            job = self.job(job_id)
            if not job:
                return 404, None
            if job["status"] == "queued":
                with self.store.connect() as db:
                    db.execute(
                        "UPDATE jobs SET status = 'cancelled', finished_at = ?, output = ? WHERE id = ?",
                        (now(), "Target cancelled this run before it started.", job_id),
                    )
                    record_event(db, job_id, "cancelled", actor)
            elif job["status"] == "running":
                process = self.processes.get(job_id)
                if process is None:
                    return 409, job
                with self.store.connect() as db:
                    db.execute(
                        "UPDATE jobs SET status = 'cancelling' WHERE id = ?", (job_id,)
                    )
                    record_event(db, job_id, "cancellation_requested", actor)
                kill_group(process)
            elif job["status"] != "cancelling":
                return 409, job
            return 202, self.job(job_id)
