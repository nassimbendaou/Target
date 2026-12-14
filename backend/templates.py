"""Local administrator-owned definitions. Definitions store references, never code."""

import unicodedata
import uuid

from .catalog import INVENTORY_ID, PLAYBOOKS, TARGET_GROUPS
from .storage import now

FIELDS = ("name", "description", "group", "playbook_id", "inventory_id", "target_group")
MAX_ACTIVE = 100
TEXT_LIMITS = {"name": 80, "description": 300, "group": 48}


class TemplateConflict(ValueError):
    pass


def validate(value, operation):
    allowed = set(FIELDS) if operation != "archive" else set()
    if operation != "create":
        allowed.add("version")
    if not isinstance(value, dict) or set(value) != allowed:
        raise ValueError("Only template fields and the expected version are accepted")
    if "version" in value and (
        type(value["version"]) is not int or not 1 <= value["version"] <= 2**53 - 1
    ):
        raise ValueError("Invalid template version")
    if operation == "archive":
        return value
    clean = value.copy()
    for field in FIELDS:
        item = value[field]
        if not isinstance(item, str):
            raise ValueError("Template fields must be text")
        clean[field] = unicodedata.normalize("NFC", item).replace("\r\n", "\n").strip()
    for field, limit in TEXT_LIMITS.items():
        item = clean[field]
        if (
            len(item) > limit
            or (not item and field != "description")
            or any(
                unicodedata.category(char) in {"Cc", "Cs"}
                and not (field == "description" and char == "\n")
                for char in item
            )
        ):
            raise ValueError(
                f"{field.replace('_', ' ').capitalize()} must be valid text up to {limit} characters"
            )
    if clean["playbook_id"] not in PLAYBOOKS:
        raise ValueError("Choose an approved playbook")
    if (
        clean["inventory_id"] != INVENTORY_ID
        or clean["target_group"] not in TARGET_GROUPS
    ):
        raise ValueError("Choose an approved inventory and target group")
    return clean


class TemplateStore:
    def __init__(self, store, on_input_change=None):
        self.store = store
        self.on_input_change = on_input_change
        with self.store.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS custom_templates (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL,
                "group" TEXT NOT NULL,
                playbook_id TEXT NOT NULL,
                inventory_id TEXT NOT NULL,
                target_group TEXT NOT NULL,
                version INTEGER NOT NULL,
                updated_at TEXT NOT NULL,
                archived_at TEXT
            )""")

    def current(self):
        with self.store.connect() as db:
            return [
                dict(row)
                for row in db.execute(
                    "SELECT * FROM custom_templates WHERE archived_at IS NULL ORDER BY name COLLATE NOCASE, id"
                )
            ]

    def get(self, db, template_id):
        row = db.execute(
            "SELECT * FROM custom_templates WHERE id = ? AND archived_at IS NULL",
            (template_id,),
        ).fetchone()
        if row is None:
            raise KeyError(template_id)
        return dict(row)

    def save(self, payload, operation, template_id=None):
        value = validate(payload, operation)
        at = now()
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if operation == "create":
                if (
                    db.execute(
                        "SELECT COUNT(*) FROM custom_templates WHERE archived_at IS NULL"
                    ).fetchone()[0]
                    >= MAX_ACTIVE
                ):
                    raise TemplateConflict("Archive a template before adding another")
                template_id = f"custom-{uuid.uuid4()}"
                db.execute(
                    """INSERT INTO custom_templates
                        (id, name, description, "group", playbook_id, inventory_id, target_group, version, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                    (template_id, *(value[field] for field in FIELDS), at),
                )
            else:
                current = self.get(db, template_id)
                if current["version"] != value["version"]:
                    raise TemplateConflict(
                        "This template changed. Refresh and reopen it."
                    )
                if operation == "archive":
                    db.execute(
                        "UPDATE custom_templates SET archived_at = ?, updated_at = ?, version = version + 1 WHERE id = ?",
                        (at, at, template_id),
                    )
                    if self.on_input_change:
                        self.on_input_change(db, template_id, True)
                    return {"id": template_id, "archived": True}
                db.execute(
                    """UPDATE custom_templates SET name = ?, description = ?, "group" = ?,
                        playbook_id = ?, inventory_id = ?, target_group = ?, version = version + 1, updated_at = ?
                        WHERE id = ?""",
                    (*(value[field] for field in FIELDS), at, template_id),
                )
                if self.on_input_change and any(
                    current[field] != value[field]
                    for field in ("playbook_id", "inventory_id", "target_group")
                ):
                    self.on_input_change(db, template_id, False)
            return self.get(db, template_id)
