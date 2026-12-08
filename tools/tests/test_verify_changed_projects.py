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
import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
SCRIPTS = REPO_ROOT / ".github" / "scripts"
SCRIPT = SCRIPTS / "verify_changed_projects.py"
PROJECTS_DIR = REPO_ROOT / "projects"
sys.path.insert(0, str(SCRIPTS))
import verify_changed_projects as vcp  # noqa: E402


def _write(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_fixture_projects(root: pathlib.Path) -> None:
    """Three synthetic projects under root/projects:

    alpha - every script exits 0 and appends its name to a per-project log
    beta  - setup/test/demo/verify exist but test.sh exits 3 (a real failure)
    gamma - no scripts/ at all (a missing mandatory script is a failure, never PASS)
    """
    (root / "log").mkdir(parents=True, exist_ok=True)
    for project in ("alpha", "beta"):
        log = root / "log" / project
        for script in vcp.REQUIRED_SCRIPTS:
            body = f"#!/usr/bin/env bash\necho {script} >> {log}\n"
            if project == "beta" and script == "test.sh":
                body += "exit 3\n"
            _write(root / "projects" / project / "scripts" / script, body)
    (root / "projects" / "gamma").mkdir(parents=True, exist_ok=True)


class AllFlagBehaviorTests(unittest.TestCase):
    """In-process behavior of the --all/--only selection (fixture projects)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = pathlib.Path(self._tmp.name)
        make_fixture_projects(self.root)
        self.projects_dir = self.root / "projects"

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = vcp.main(argv, projects_dir=self.projects_dir)
            except SystemExit as exc:  # argparse usage errors exit(2) by design
                code = exc.code if isinstance(exc.code, int) else 2
        return code, out.getvalue(), err.getvalue()

    def test_all_list_only_prints_every_project_as_json(self):
        code, out, err = self.run_main(["--all", "--list-only"])
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(out.strip()), ["alpha", "beta", "gamma"])

    def test_all_verifies_every_project_without_change_detection(self):
        # --all must not touch git: the fixture root has no repository at all,
        # so any change-detection call would fail loudly.
        code, out, _ = self.run_main(["--all"])
        self.assertEqual(code, 1, out)
        for project in ("alpha", "beta"):
            self.assertIn(f"RUN {project}", out)
        # gamma has no scripts/ at all: reported as a missing-mandatory-script
        # failure (never PASS), with no RUN line to fake an execution.
        self.assertNotIn("RUN gamma", out)
        self.assertIn("FAIL gamma: missing mandatory script scripts/setup.sh", out)
        self.assertIn("FAIL beta: scripts/test.sh exit 3", out)
        self.assertIn("monorepo verify FAILED", out)
        # beta's failure did not hide alpha: every alpha script ran, in order.
        alpha_log = (self.root / "log" / "alpha").read_text().split()
        self.assertEqual(alpha_log, vcp.REQUIRED_SCRIPTS)

    def test_only_verifies_exactly_the_named_project(self):
        code, out, _ = self.run_main(["--only", "alpha"])
        self.assertEqual(code, 0, out)
        self.assertIn("PASS alpha", out)
        self.assertNotIn("beta", out.replace("alpha", ""))
        self.assertTrue((self.root / "log" / "alpha").exists())
        self.assertFalse((self.root / "log" / "beta").exists())

    def test_only_rejects_an_unknown_project(self):
        code, _, err = self.run_main(["--only", "no-such-project"])
        self.assertEqual(code, 2)
        self.assertIn("no-such-project", err)

    def test_list_only_without_selection_is_a_usage_error(self):
        code, _, err = self.run_main(["--list-only"])
        self.assertEqual(code, 2)
        self.assertIn("--all", err)

    def test_all_and_only_are_mutually_exclusive(self):
        code, _, err = self.run_main(["--all", "--only", "alpha"])
        self.assertEqual(code, 2)
        self.assertIn("not allowed", err)

    def test_default_changed_mode_still_uses_change_detection(self):
        # Regression guard for the required check: without --all/--only the
        # script still verifies exactly the changed projects it detects.
        with mock.patch.object(vcp, "changed_files",
                               return_value={"projects/beta/scripts/test.sh"}), \
             mock.patch.object(vcp, "PROJECTS_DIR", self.projects_dir):
            code, out, _ = self.run_main([])
        self.assertEqual(code, 1, out)
        self.assertIn("FAIL beta: scripts/test.sh exit 3", out)
        self.assertNotIn("alpha", out.replace("beta", "gamma"))
        self.assertTrue((self.root / "log" / "beta").exists())
        self.assertFalse((self.root / "log" / "alpha").exists())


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
