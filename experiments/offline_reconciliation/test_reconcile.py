import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from reconcile import InvalidExport, reconcile


def change(**updates):
    return dict(
        dict(
            change_id="C-01",
            instance="awx-a",
            job_id="7",
            expected_targets=["host-a", "host-b"],
        ),
        **updates,
    )


def execution(**updates):
    return dict(
        dict(
            instance="awx-a",
            job_id="7",
            observed_targets=["host-a", "host-b"],
            target_list_complete=True,
        ),
        **updates,
    )


class Feasibility(unittest.TestCase):
    def test_twelve_dossiers(self):
        cases = [
            ("exact", [change()], [execution()], True, True, 1, []),
            (
                "same job ID, different instance",
                [change()],
                [execution(instance="awx-b")],
                True,
                True,
                0,
                ["execution_not_found_in_export"],
            ),
            (
                "missing reference",
                [change(job_id=None)],
                [execution()],
                True,
                True,
                0,
                ["missing_reference"],
            ),
            (
                "duplicate execution",
                [change()],
                [execution(), execution()],
                True,
                True,
                0,
                ["duplicate_execution_reference"],
            ),
            (
                "duplicate expected reference",
                [change(), change(change_id="C-02")],
                [execution()],
                True,
                True,
                0,
                ["duplicate_change_reference"],
            ),
            (
                "partial execution export",
                [change()],
                [execution()],
                True,
                False,
                1,
                ["partial_execution_export"],
            ),
            (
                "partial change export",
                [change()],
                [execution()],
                False,
                True,
                1,
                ["partial_change_export"],
            ),
            (
                "unknown expected scope",
                [change(expected_targets=None)],
                [execution()],
                True,
                True,
                1,
                ["expected_scope_unavailable"],
            ),
            (
                "unknown observed scope",
                [change()],
                [execution(observed_targets=None)],
                True,
                True,
                1,
                ["observed_scope_unavailable"],
            ),
            (
                "missing and extra targets",
                [change()],
                [execution(observed_targets=["host-a", "host-c"])],
                True,
                True,
                1,
                ["scope_discrepancy"],
            ),
            (
                "equal-but-partial target list",
                [change()],
                [execution(target_list_complete=False)],
                True,
                True,
                1,
                ["partial_target_list"],
            ),
            (
                "malformed duplicate targets",
                [change()],
                [execution(observed_targets=["host-a", "host-b", "host-b"])],
                True,
                True,
                1,
                ["observed_scope_unavailable"],
            ),
        ]
        for name, changes, runs, c_ok, e_ok, matches, reasons in cases:
            with self.subTest(name=name):
                output = reconcile(
                    dict(complete=c_ok, changes=changes),
                    dict(complete=e_ok, executions=runs),
                )
                self.assertEqual(
                    (matches, len(changes)),
                    (output["reference_matches"], output["change_rows"]),
                )
                for row in output["changes"]:
                    self.assertEqual(reasons, row["issues"])
                    self.assertEqual(
                        not reasons,
                        row["status"] == "coverage_verified_in_supplied_exports",
                    )
                if name == "missing and extra targets":
                    row = output["changes"][0]
                    self.assertEqual(["host-b"], row["missing_in_export"])
                    self.assertEqual(["host-c"], row["outside_expected_scope"])

    def test_duplicates_by_change_id_never_verify(self):
        changes = dict(complete=True, changes=[change(), change(job_id="8")])
        runs = dict(complete=True, executions=[execution(), execution(job_id="8")])
        report = reconcile(changes, runs)
        self.assertEqual(2, report["reference_matches"])
        self.assertEqual(
            ["coverage_not_verified"] * 2, [row["status"] for row in report["changes"]]
        )
        self.assertEqual({"duplicate_change_id": 2}, report["issue_counts"])

    def test_malformed_exports_are_refused(self):
        changes = dict(complete=True, changes=[change()])
        runs = dict(complete=True, executions=[execution()])
        for left, right in (
            (dict(complete=True, changes=[change(change_id=None)]), runs),
            (dict(complete=True, changes=[42]), runs),
            (changes, dict(complete=True, executions=[42])),
            (changes, dict(complete=True, executions=[execution(job_id=None)])),
            (changes, dict(complete="true", executions=[])),
            ([], runs),
        ):
            with self.subTest(left=left, right=right), self.assertRaises(InvalidExport):
                reconcile(left, right)

    def test_cli_malformed_rejection_is_controlled(self):
        with tempfile.TemporaryDirectory() as temp:
            changes, runs = (
                Path(temp) / name for name in ("changes.json", "runs.json")
            )
            for payload in ('{"complete":true,"changes":[42]}', '{"canary_<hidden>":'):
                changes.write_text(payload, encoding="utf-8")
                runs.write_text('{"complete":true,"executions":[]}', encoding="utf-8")
                proc = subprocess.run(
                    [
                        sys.executable,
                        str(Path(__file__).with_name("reconcile.py")),
                        str(changes),
                        str(runs),
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(2, proc.returncode)
                self.assertEqual("", proc.stdout)
                self.assertIn("reconciliation refused:", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertNotIn("canary_", proc.stderr)


if __name__ == "__main__":
    unittest.main()
