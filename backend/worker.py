"""Private per-run Ansible process. There is deliberately no listener or CLI."""

import hashlib
import json
import os
import resource
import signal
import subprocess
import sys
import threading
from pathlib import Path

# Launched with Python -I -S from the reviewed checkout. Do not import from
# the per-run working directory or allow user site initialization.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.catalog import INVENTORY_ID, PLAYBOOKS, TARGET_GROUPS  # noqa: E402

FILES = frozenset({"inventory.yml", "playbook.yml", "ansible.cfg"})
REQUEST_LIMIT = 1024


def _template(request):
    if not isinstance(request, dict) or set(request) != {
        "playbook_id",
        "inventory_id",
        "target_group",
        "hashes",
    }:
        raise ValueError("Invalid worker request")
    hashes = request["hashes"]
    if not isinstance(hashes, dict) or set(hashes) != FILES:
        raise ValueError("Invalid worker file manifest")
    for name in FILES:
        path = Path(name)
        if path.is_symlink() or not path.is_file():
            raise ValueError("Invalid worker input file")
        if hashlib.sha256(path.read_bytes()).hexdigest() != hashes[name]:
            raise ValueError("Worker input integrity check failed")
    if (
        request["inventory_id"] != INVENTORY_ID
        or request["playbook_id"] not in PLAYBOOKS
        or request["target_group"] not in TARGET_GROUPS
    ):
        raise ValueError("Worker requires approved local execution references")
    return request["target_group"]


def _watch_parent():
    # The writer exists only in the API process. Ansible must not inherit it.
    # An EOF or any later bytes invalidate the private, one-job channel.
    try:
        os.read(0, 1)
    finally:
        os.killpg(os.getpgrp(), signal.SIGKILL)


def _run(ansible_bin, status_fd, lease_fd):
    if os.getpgrp() != os.getpid():
        raise ValueError("Worker requires its own process group")
    for fd in (status_fd, lease_fd):
        os.set_inheritable(fd, False)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    request = sys.stdin.buffer.readline(REQUEST_LIMIT + 1)
    if len(request) > REQUEST_LIMIT or not request.endswith(b"\n"):
        raise ValueError("Invalid worker request frame")
    threading.Thread(target=_watch_parent, daemon=True).start()
    if not os.path.isabs(ansible_bin):
        raise ValueError("Worker requires the trusted local executable path")
    group = _template(json.loads(request))
    # The command, target limit and connection are never user inputs.
    with subprocess.Popen(
        [
            ansible_bin,
            "-i",
            str(Path("inventory.yml").resolve()),
            "-c",
            "local",
            "--limit",
            group,
            str(Path("playbook.yml").resolve()),
        ],
        stdin=subprocess.DEVNULL,
        close_fds=True,
    ) as ansible:
        os.write(status_fd, b"1")
        os.write(status_fd, f"{ansible.wait()}\n".encode("ascii"))


def main():
    try:
        ansible_bin, status, lease = sys.argv[1:]
        _run(ansible_bin, int(status), int(lease))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        print("Local worker could not start or complete the approved run.", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
