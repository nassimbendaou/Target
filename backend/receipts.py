"""Small, read-only projection of an existing scheduled run's execution evidence."""

import hashlib
import json
import re
from uuid import UUID

from .monitoring import STATES

_SHA256 = re.compile(r"[0-9a-f]{64}")
_SNAPSHOT_FILES = {"inventory.yml", "playbook.yml", "ansible.cfg"}


def job_reference(value):
    if not isinstance(value, str) or len(value) != 36:
        return None
    try:
        job_id = UUID(value)
    except ValueError:
        return None
    return value if job_id.version == 4 and str(job_id) == value else None


def _is_digest(value):
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def _recorded_revision(raw):
    if not isinstance(raw, str) or len(raw) > 8192:
        return None
    try:
        manifest = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(manifest, dict):
        return None
    revision = manifest.pop("revision", None)
    if not _is_digest(revision):
        return None
    inventory = manifest.get("inventory")
    hashes = manifest.get("source_hashes")
    if (
        not all(
            isinstance(manifest.get(key), str)
            for key in (
                "id",
                "name",
                "description",
                "group",
                "playbook",
                "target_group",
            )
        )
        or not isinstance(inventory, dict)
        or not all(isinstance(inventory.get(key), str) for key in ("id", "name"))
        or manifest.get("target_hosts") != ["localhost"]
        or not isinstance(hashes, dict)
        or hashes.keys() != _SNAPSHOT_FILES
        or not all(_is_digest(value) for value in hashes.values())
    ):
        return None
    # Match the worker's canonical manifest digest. This does not read or
    # verify the captured executable bytes, nor consult today's catalog.
    try:
        digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return revision if digest.hexdigest() == revision else None


def receipt(job_id, row):
    status = row["job_status"] if job_id is not None else None
    return {
        "job_status": status if status in STATES else None,
        "snapshot_revision": _recorded_revision(row["job_template"])
        if job_id is not None and row["has_snapshot"]
        else None,
    }
