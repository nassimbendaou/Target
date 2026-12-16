"""Synthetic, offline reconciliation of explicit execution references."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def identifier(value):
    return (
        value if isinstance(value, str) and value and value == value.strip() else None
    )


def key(row):
    instance = identifier(row.get("instance"))
    job = identifier(row.get("job_id"))
    return (instance, job) if instance and job else None


def targets(values):
    if not isinstance(values, list) or not values:
        return None
    if not all(identifier(value) for value in values) or len(set(values)) != len(
        values
    ):
        return None
    return set(values)


def group(rows):
    by_key = defaultdict(list)
    for row in rows:
        if (ref := key(row)) is not None:
            by_key[ref].append(row)
    return by_key


class InvalidExport(ValueError):
    """Malformed synthetic input; messages never include input values."""


def export_rows(export, field):
    if (
        not isinstance(export, dict)
        or type(export.get("complete")) is not bool
        or not isinstance(export.get(field), list)
        or not all(isinstance(row, dict) for row in export[field])
    ):
        raise InvalidExport(f"invalid {field} export structure")
    return export[field]


def reconcile(changes, executions):
    expected_rows = export_rows(changes, "changes")
    execution_rows = export_rows(executions, "executions")
    if any(identifier(row.get("change_id")) is None for row in expected_rows):
        raise InvalidExport("invalid required change_id")
    if any(key(row) is None for row in execution_rows):
        raise InvalidExport("invalid required execution reference")
    by_execution = group(execution_rows)
    change_ids = Counter(row["change_id"] for row in expected_rows)
    by_change = group(expected_rows)
    accepted = 0
    results = []
    for row in expected_rows:
        ref = key(row)
        matches = by_execution.get(ref, [])
        expected = targets(row.get("expected_targets"))
        result = dict(change_id=identifier(row.get("change_id")), reference=ref)
        issues = []
        if ref is None:
            issues.append("missing_reference")
        elif len(by_change[ref]) != 1:
            issues.append("duplicate_change_reference")
        elif len(matches) > 1:
            issues.append("duplicate_execution_reference")
        elif not matches:
            issues.append("execution_not_found_in_export")
        else:
            accepted += 1
        if change_ids[row["change_id"]] > 1:
            issues.append("duplicate_change_id")
        if expected is None:
            issues.append("expected_scope_unavailable")
        if changes.get("complete") is not True:
            issues.append("partial_change_export")
        if executions.get("complete") is not True:
            issues.append("partial_execution_export")
        if ref is not None and len(by_change[ref]) == len(matches) == 1:
            observed = targets(matches[0].get("observed_targets"))
            if observed is None:
                issues.append("observed_scope_unavailable")
            if matches[0].get("target_list_complete") is not True:
                issues.append("partial_target_list")
            if expected is not None and observed is not None:
                result.update(
                    missing_in_export=sorted(expected - observed),
                    outside_expected_scope=sorted(observed - expected),
                    observed_expected=sorted(expected & observed),
                )
                if expected != observed:
                    issues.append("scope_discrepancy")
        result["status"] = (
            "coverage_verified_in_supplied_exports"
            if not issues
            else "coverage_not_verified"
        )
        result["issues"] = issues
        results.append(result)
    totals = Counter(reason for result in results for reason in result["issues"])
    return dict(
        reference_matches=accepted,
        change_rows=len(expected_rows),
        issue_counts=dict(sorted(totals.items())),
        changes=results,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("change_export", type=Path)
    parser.add_argument("execution_export", type=Path)
    args = parser.parse_args()
    try:
        changes, executions = (
            json.loads(path.read_text(encoding="utf-8"))
            for path in (args.change_export, args.execution_export)
        )
        result = reconcile(changes, executions)
    except InvalidExport as error:
        parser.exit(2, f"reconciliation refused: {error}\n")
    except (ValueError, OSError, RecursionError):
        parser.exit(2, "reconciliation refused: unable to read valid JSON exports\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
