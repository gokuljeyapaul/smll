"""file_verify_failures.py: pure logic of the scheduled full-verify report/filer.

Issue #148: the report job of scheduled / full-verify reads THIS run's matrix
jobs, prints per-project results, and opens or updates exactly ONE open issue
labelled bug + <project> per failing project. These tests cover the pure
parsing/planning functions against fixture job payloads; the live REST path is
exercised by the real scheduled run (receipts in tools/evidence/I148/).
"""
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SCRIPTS = HERE.parent.parent / ".github" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import file_verify_failures as filer  # noqa: E402


JOBS = [
    {"name": "list projects", "conclusion": "success"},
    {"name": "verify coaching-privacy-pipeline", "conclusion": "success",
     "html_url": "https://example/jobs/1"},
    {"name": "verify folderchat", "conclusion": "failure",
     "html_url": "https://example/jobs/2"},
    {"name": "verify inboxpilot", "conclusion": "success",
     "html_url": "https://example/jobs/3"},
    {"name": "verify postclip", "conclusion": "timed_out",
     "html_url": "https://example/jobs/4"},
    {"name": "report results + file bug issues", "conclusion": "success"},
]


class ProjectResultsTests(unittest.TestCase):
    def test_only_matrix_jobs_with_the_prefix_are_results(self):
        results = filer.project_results(JOBS, "verify ")
        self.assertEqual(results, {
            "coaching-privacy-pipeline": "success",
            "folderchat": "failure",
            "inboxpilot": "success",
            "postclip": "timed_out",
        })

    def test_an_unfinished_job_is_never_a_pass(self):
        jobs = JOBS + [{"name": "verify receiptledger", "conclusion": None}]
        results = filer.project_results(jobs, "verify ")
        self.assertEqual(results["receiptledger"], "not_run")

    def test_every_non_success_conclusion_fails(self):
        failed = filer.failing_projects(filer.project_results(JOBS, "verify "))
        self.assertEqual(failed, ["folderchat", "postclip"])

    def test_no_failures_when_all_succeed(self):
        green = [j for j in JOBS if j.get("conclusion") == "success"]
        self.assertEqual(filer.failing_projects(filer.project_results(green, "verify ")), [])


class IssueContentTests(unittest.TestCase):
    def test_title_and_labels_name_the_project(self):
        self.assertEqual(
            filer.issue_title("folderchat"),
            "scheduled full-verify: folderchat fails its from-scratch setup/test/demo/verify",
        )
        body = filer.issue_body("folderchat", "failure", "https://run", "https://job")
        for needle in ("folderchat", "failure", "https://run", "https://job",
                       "verify_changed_projects.py --only folderchat"):
            self.assertIn(needle, body)

    def test_comment_body_links_the_run_and_job(self):
        comment = filer.comment_body("postclip", "timed_out", "https://run", "https://job")
        self.assertIn("Still failing", comment)
        self.assertIn("https://run", comment)
        self.assertIn("https://job", comment)


if __name__ == "__main__":
    unittest.main()
