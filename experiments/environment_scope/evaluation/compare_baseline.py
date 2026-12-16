"""Reapply the unchanged typed gate to the reviewer's original fixtures."""

import contextlib
import io
import json
import runpy
import sys
from pathlib import Path


def main():
    trial = Path(__file__).with_name("trial.py.txt")
    old_argv = sys.argv
    try:
        # The frozen harness only consumes the repository path; keep its
        # assertions and suppress its separate wrapper transcript here.
        sys.argv = [str(trial), "."]
        with contextlib.redirect_stdout(io.StringIO()):
            reviewer = runpy.run_path(str(trial))
    finally:
        sys.argv = old_argv

    gate = reviewer["oracle"].typed_gate
    fixtures, copy_module, patch = (
        reviewer[name] for name in ("fixture", "copy", "patch")
    )
    complete = {"trials": 0, "positive_accepted": 0, "wrong_decoy_accepted": 0}
    for i, (_, changes) in enumerate(reviewer["mutations"]):
        env = "staging" if i == 0 else ("development", "staging", "production")[i % 3]
        lang = "en" if i % 2 else "fr"
        case = fixtures(i, lang, env)
        altered = list(copy_module.deepcopy(case))
        for pos, key, val in changes:
            if key is None:
                altered[pos] = val
            else:
                patch(altered[pos], key, val)
        complete["trials"] += 1
        complete["positive_accepted"] += gate(*case[:3])["status"] == "consistent"
        complete["wrong_decoy_accepted"] += gate(*altered[:3])["status"] == "consistent"
    print(json.dumps(complete, sort_keys=True))


if __name__ == "__main__":
    main()
