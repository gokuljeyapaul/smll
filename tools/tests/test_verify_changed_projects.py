"""verify_changed_projects.py --all mode (issue #148): verify EVERY project.

The required check's changed-project mode stays byte-identical (the `verify`
check name is stable and required); --all/--only add a change-detection-free
selection used by the scheduled / full-verify workflow:
  --all         verify every project under projects/ (no diff against a base)
  --only NAME   verify exactly one project (the per-project matrix shard, so one
                failure cannot hide another)
  --list-only   print the selected project list as one JSON line (matrix
                generation) instead of running anything
RED first (issue #148): on main the flag does not exist (the script does not
parse argv at all), so `--all --list-only` does not print the JSON list of every
project — the anchor below fails for exactly that missing behavior. List-only
must never run a project script.
"""
import json
import pathlib
import subprocess
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
SCRIPT = REPO_ROOT / ".github" / "scripts" / "verify_changed_projects.py"
PROJECTS_DIR = REPO_ROOT / "projects"


class AllFlagCliTests(unittest.TestCase):
    """The script's CLI surface, exercised exactly the way the workflow calls it."""

    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            capture_output=True, text=True, cwd=REPO_ROOT,
        )

    def test_all_list_only_prints_every_real_project_as_one_json_line(self):
        result = self.run_script("--all", "--list-only")
        self.assertNotIn(
            "RUN ", result.stdout,
            "--list-only must never execute a project script",
        )
        try:
            listed = json.loads(result.stdout.strip())
        except ValueError:
            self.fail(
                "--all --list-only must print one JSON line naming every "
                f"project; got exit {result.returncode} and: "
                f"{(result.stdout + result.stderr).strip()[:300]!r} "
                "(the --all flag does not exist yet)"
            )
        self.assertEqual(result.returncode, 0)
        expected = sorted(p.name for p in PROJECTS_DIR.iterdir() if p.is_dir())
        self.assertEqual(listed, expected)

    def test_unknown_flag_is_rejected(self):
        result = self.run_script("--definitely-not-a-flag")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unrecognized", result.stderr)


if __name__ == "__main__":
    unittest.main()
