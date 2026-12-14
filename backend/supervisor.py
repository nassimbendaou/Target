"""Start and observe one worker using private POSIX pipes and process groups."""

import codecs
import json
import os
import selectors
import signal
import subprocess
import sys
import time
from pathlib import Path

from .catalog import playbook_ref

WORKER = Path(__file__).with_name("worker.py").resolve()
WORKER_START_SECONDS = 5
OUTPUT_LIMIT = 100_000


def start_worker(ansible_bin, template, directory, environment, lease_fd, resources):
    result_fd, child_fd = os.pipe()
    resources.callback(os.close, result_fd)
    try:
        process = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-S",
                "-B",
                str(WORKER),
                ansible_bin,
                str(child_fd),
                str(lease_fd),
            ],
            cwd=directory,
            env=environment,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            pass_fds=(child_fd, lease_fd),
        )
    finally:
        os.close(child_fd)
    resources.callback(dispose, process)
    request = {
        "playbook_id": playbook_ref(template["playbook"]),
        "inventory_id": template["inventory"]["id"],
        "target_group": template["target_group"],
        "hashes": template["source_hashes"],
    }
    process.stdin.write(json.dumps(request).encode() + b"\n")
    process.stdin.flush()
    return process, result_fd


def kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def dispose(process):
    # Do not reap the leader before signalling its group. Its PID stays
    # reserved while any watcher or cancellation path can still refer to it.
    kill_group(process)
    process.stdin.close()
    process.stdout.close()
    process.wait()


def await_start(process, result_fd):
    with selectors.DefaultSelector() as selector:
        selector.register(result_fd, selectors.EVENT_READ)
        if selector.select(WORKER_START_SECONDS):
            return os.read(result_fd, 1) == b"1"
    kill_group(process)
    return False


def collect(process, result_fd, started, timeout, persist_output):
    output = ""
    persisted_output = ""
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    deadline = time.monotonic() + timeout
    next_flush = 0
    timed_out = False
    worker_done = False
    result = b""
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ, "output")
        selector.register(result_fd, selectors.EVENT_READ, "result")
        while selector.get_map():
            current = time.monotonic()
            if current >= deadline:
                if worker_done or timed_out:
                    break
                kill_group(process)
                timed_out = True
                deadline = current + 1
            for key, _ in selector.select(timeout=0.25):
                if key.data == "result":
                    chunk = os.read(key.fd, 16)
                    result += chunk
                    if not chunk or len(result) > 16:
                        # The control FD is never inherited by Ansible.
                        # Even a failed worker can leave child processes;
                        # kill this group before its leader can be reaped.
                        kill_group(process)
                        worker_done = True
                        deadline = min(deadline, time.monotonic() + 1)
                        selector.unregister(key.fileobj)
                else:
                    chunk = os.read(key.fd, 8192)
                    if chunk:
                        output = (output + decoder.decode(chunk))[-OUTPUT_LIMIT:]
                    else:
                        selector.unregister(key.fileobj)
            if output != persisted_output and time.monotonic() >= next_flush:
                persist_output(output)
                persisted_output = output
                next_flush = time.monotonic() + 0.25
    output = (output + decoder.decode(b"", final=True))[-OUTPUT_LIMIT:]
    if timed_out:
        output += f"\nTarget stopped this run after {timeout} seconds."
        return "timed_out", None, output
    if started and result.endswith(b"\n"):
        try:
            return_code = int(result)
        except ValueError:
            return_code = None
        if return_code is not None and -255 <= return_code <= 255:
            return (
                ("succeeded" if return_code == 0 else "failed"),
                return_code,
                output,
            )
    return "failed", None, output + "\nLocal worker exited without a result."
