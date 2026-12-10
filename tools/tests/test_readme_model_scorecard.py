"""Root README 'What the models actually do' scorecard: every evidence link exists (issue #163).

The scorecard table cites measured number after measured number; the acceptance bar
is that every number links its committed evidence and every linked path exists in
the tree (no hand-restated figures). The provenance map
(tools/evidence/I163/provenance_map.json) doubles as this test's input: each entry
maps a number string to the committed evidence file it was read from, and the test
binds the README to the map in both directions - every mapped number must appear in
the scorecard, and every mapped evidence path must be linked there and exist.
"""
import json
import pathlib
import re
import unittest

HERE = pathlib.Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
README = REPO_ROOT / "README.md"
PROVENANCE_MAP = REPO_ROOT / "tools" / "evidence" / "I163" / "provenance_map.json"

SECTION_TITLE = "What the models actually do"
BUILT_PROJECTS = ("postclip", "coaching-privacy-pipeline", "folderchat", "inboxpilot")
FAIR_BENCH_ISSUES = ("158", "159", "160", "161", "162")
MIN_FILE_LINKS = 10
MIN_MAP_ENTRIES = 20

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def readme_text() -> str:
    return README.read_text(encoding="utf-8")


def scorecard_section(text: str) -> str:
    """The scorecard's section text: its heading up to the next heading."""
    heading = re.compile(
        r"^#{1,6}[^\n]*" + re.escape(SECTION_TITLE) + r"[^\n]*$",
        re.MULTILINE,
    )
    match = heading.search(text)
    if match is None:
        raise AssertionError(
            f"README.md has no '{SECTION_TITLE}' section (issue #163's scorecard table)")
    rest = text[match.end():]
    nxt = re.search(r"^#{1,6}\s", rest, re.MULTILINE)
    return rest[: nxt.start()] if nxt else rest


def file_links(section: str) -> list:
    """Repo-relative file targets of the section's markdown links (web links excluded)."""
    links = []
    for target in LINK_RE.findall(section):
        if target.startswith(("http://", "https://", "#", "mailto:")):
            continue
        links.append(target.split("#")[0])
    return links


class ReadmeModelScorecard(unittest.TestCase):
    def test_the_scorecard_section_exists_and_covers_every_built_project(self):
        section = scorecard_section(readme_text())
        self.assertIn("\n|", section)  # the scorecard is a markdown table
        for project in BUILT_PROJECTS:
            self.assertIn(project, section, f"the scorecard must cover {project}")

    def test_every_evidence_link_in_the_scorecard_exists(self):
        section = scorecard_section(readme_text())
        links = file_links(section)
        self.assertGreaterEqual(
            len(links), MIN_FILE_LINKS,
            "the scorecard should link each project's selection evidence and known limits")
        missing = [p for p in links if not (REPO_ROOT / p).is_file()]
        self.assertEqual([], missing, "the scorecard links a path that does not exist")

    def test_the_lesson_line_links_the_fair_bench_follow_ups(self):
        section = scorecard_section(readme_text())
        for issue in FAIR_BENCH_ISSUES:
            self.assertIn(
                f"issues/{issue}", section,
                f"the lesson line must link the fair-bench follow-up #{issue}")

    def test_the_provenance_map_backs_every_number(self):
        section = scorecard_section(readme_text())
        self.assertTrue(
            PROVENANCE_MAP.is_file(),
            f"missing provenance map {PROVENANCE_MAP.relative_to(REPO_ROOT)}")
        data = json.loads(PROVENANCE_MAP.read_text(encoding="utf-8"))
        entries = data.get("entries", [])
        self.assertGreaterEqual(
            len(entries), MIN_MAP_ENTRIES,
            "the provenance map should back every number in the table")
        linked = set(file_links(section))
        for entry in entries:
            with self.subTest(entry=entry):
                self.assertIn(
                    entry["number"], section,
                    f"mapped number {entry['number']!r} is not in the scorecard")
                evidence = entry["evidence"]
                self.assertTrue(
                    (REPO_ROOT / evidence).is_file(),
                    f"mapped evidence path does not exist: {evidence}")
                self.assertIn(
                    evidence, linked,
                    f"the scorecard must link the evidence for {entry['number']!r}: {evidence}")


if __name__ == "__main__":
    unittest.main()
