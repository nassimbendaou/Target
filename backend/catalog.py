"""Approved local workflows and the inventory resolved by Ansible."""

import json
import subprocess
import tempfile
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from .environment import execution_environment


ROOT = Path(__file__).resolve().parent.parent
INVENTORY_SOURCE = ROOT / "inventories" / "local.yml"
# Review additions in the repository. Only bundled, self-contained, read-only
# playbooks suitable for every approved local target belong here.
PLAYBOOKS = {
    "smoke": {"name": "Local smoke check", "path": "playbooks/smoke.yml"},
    "connectivity": {
        "name": "Local connectivity check",
        "path": "playbooks/connectivity.yml",
    },
}
TARGET_GROUPS = ("control", "development")
INVENTORY_ID = "local"


def playbook_ref(path):
    return next(
        (ref for ref, definition in PLAYBOOKS.items() if definition["path"] == path),
        None,
    )


TEMPLATES = {
    "local-smoke": {
        "name": "Local smoke check",
        "description": "Gather facts and report this machine's operating system.",
        "group": "Diagnostics",
        "playbook": "playbooks/smoke.yml",
        "target_group": "control",
    },
    "local-connectivity": {
        "name": "Local connectivity check",
        "description": "Verify Ansible can execute a Python module on the local host.",
        "group": "Connectivity",
        "playbook": "playbooks/connectivity.yml",
        "target_group": "development",
    },
}
LEGACY_TEMPLATE = {
    "id": "local-smoke",
    "name": "Local smoke check",
    "description": "Gather facts and report this machine's operating system.",
    "group": "Diagnostics",
    "playbook": "playbooks/smoke.yml",
    "inventory": {"id": "localhost-inline", "name": "Localhost (inline)"},
    "target_group": "all",
    "target_hosts": ["localhost"],
}


class JobCatalog:
    def __init__(self, inventory_bin):
        if not inventory_bin:
            raise ValueError(
                "ansible-inventory is required; start Target with nix develop"
            )
        self._templates = deepcopy(TEMPLATES)
        inventory = INVENTORY_SOURCE.read_bytes().decode("utf-8")
        config = (ROOT / "ansible.cfg").read_bytes().decode("utf-8")
        self._files = {}
        for ref, entry in PLAYBOOKS.items():
            path = (ROOT / entry["path"]).resolve()
            if not path.is_relative_to((ROOT / "playbooks").resolve()):
                raise ValueError("Approved playbooks must be bundled with Target")
            self._files[ref] = {
                "inventory.yml": inventory,
                "ansible.cfg": config,
                "playbook.yml": path.read_bytes().decode("utf-8"),
            }
        with tempfile.TemporaryDirectory(prefix="target-catalog-") as directory:
            directory = Path(directory)
            (directory / "inventory.yml").write_bytes(inventory.encode("utf-8"))
            (directory / "ansible.cfg").write_bytes(config.encode("utf-8"))
            result = subprocess.run(
                [inventory_bin, "-i", str(directory / "inventory.yml"), "--list"],
                cwd=directory,
                env=execution_environment(directory),
                capture_output=True,
                text=True,
                timeout=15,
                check=True,
            )
        data = json.loads(result.stdout)
        hostvars = data.get("_meta", {}).get("hostvars", {})
        if (
            set(hostvars) != {"localhost"}
            or hostvars["localhost"].get("ansible_connection") != "local"
        ):
            raise ValueError(
                "The local inventory must contain only localhost with a local connection"
            )
        self.inventory = {
            "id": INVENTORY_ID,
            "name": "Local development",
            "description": "Repository-managed inventory. One real host on this machine.",
            "groups": {
                name: {
                    "children": group.get("children", []),
                    "hosts": group.get("hosts", []),
                }
                for name, group in data.items()
                if name != "_meta"
            },
            "hosts": [{"name": "localhost", "connection": "local"}],
        }
        for group in list(self.inventory["groups"].values()):
            for child in group["children"]:
                self.inventory["groups"].setdefault(
                    child, {"children": [], "hosts": []}
                )
        if self.group_hosts("all") != ["localhost"]:
            raise ValueError("Only localhost is supported in this inventory")
        for name, group in self.inventory["groups"].items():
            group["host_count"] = len(self.group_hosts(name))
        self.inventory["hosts"][0].update(
            direct_groups=[
                name
                for name, group in self.inventory["groups"].items()
                if "localhost" in group["hosts"]
            ],
            groups=[
                name
                for name in self.inventory["groups"]
                if "localhost" in self.group_hosts(name)
            ],
        )
        for group in TARGET_GROUPS:
            if group not in self.inventory["groups"] or self.group_hosts(group) != [
                "localhost"
            ]:
                raise ValueError(
                    "Every approved target group must resolve to localhost"
                )
        for template in self._templates.values():
            if (
                template["target_group"] not in TARGET_GROUPS
                or playbook_ref(template["playbook"]) not in self._files
            ):
                raise ValueError("Invalid built-in job template")

    def group_hosts(self, name):
        pending, visited, hosts = [name], set(), set()
        while pending:
            name = pending.pop()
            if name in visited:
                continue
            visited.add(name)
            group = self.inventory["groups"][name]
            hosts.update(group["hosts"])
            pending.extend(group["children"])
        return sorted(hosts)

    def template(self, template_id):
        return self._snapshot(template_id, self._templates[template_id])

    def _snapshot(self, template_id, definition):
        template = {
            "id": template_id,
            **definition,
            "inventory": {"id": self.inventory["id"], "name": self.inventory["name"]},
            "target_hosts": self.group_hosts(definition["target_group"]),
            "source_hashes": {
                name: sha256(content.encode("utf-8")).hexdigest()
                for name, content in self._files[
                    playbook_ref(definition["playbook"])
                ].items()
            },
        }
        template["revision"] = sha256(
            json.dumps(template, sort_keys=True).encode("utf-8")
        ).hexdigest()
        return template

    def describe(self):
        return {
            "templates": [
                self.template(template_id) for template_id in self._templates
            ],
            "inventories": [self.inventory],
            "playbooks": [
                {"id": ref, "name": definition["name"]}
                for ref, definition in PLAYBOOKS.items()
            ],
            "template_targets": [
                {"inventory_id": INVENTORY_ID, "groups": list(TARGET_GROUPS)}
            ],
        }

    def execution_files(self, template_id):
        return self._files[
            playbook_ref(self._templates[template_id]["playbook"])
        ].copy()

    def custom_snapshot(self, row):
        if (
            row["inventory_id"] != INVENTORY_ID
            or row["target_group"] not in TARGET_GROUPS
        ):
            raise ValueError("Select an approved inventory and target group")
        if row["playbook_id"] not in self._files:
            raise ValueError("Select an approved playbook")
        definition = {
            key: row[key] for key in ("name", "description", "group", "target_group")
        }
        definition["playbook"] = PLAYBOOKS[row["playbook_id"]]["path"]
        return self._snapshot(row["id"], definition), self._files[
            row["playbook_id"]
        ].copy()

    def approves_snapshot(self, template, files):
        # The saved definition can change after the queue commit; it is metadata,
        # not authorization. Revalidate execution inputs against the startup bytes.
        return (
            template.get("inventory", {}).get("id") == INVENTORY_ID
            and template.get("target_group") in TARGET_GROUPS
            and template.get("target_hosts") == ["localhost"]
            and self._files.get(playbook_ref(template.get("playbook"))) == files
        )
