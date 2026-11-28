"""A10 + D4: the share-text renderer — numbered quoted citations, a link per
source, local-file links flagged as machine-only, Drive links flagged as
needing permission."""
from folderchat.share import format_location, link_for, render_share_text


def _local_c(n=1, quote="Reimbursement is capped at $500 per trip.", file="travel_policy_2026.md",
             page=3, abs_path="/docs/policies/travel_policy_2026.md", **kw):
    return {"n": n, "quote": quote, "file": file, "page": page, "heading": None,
            "abs_path": abs_path, **kw}


def test_share_text_has_question_answer_quotes_and_links():
    text = render_share_text(
        "What is the travel reimbursement limit?",
        ["The reimbursement cap is $500 per trip."],
        [_local_c()])
    assert "Q: What is the travel reimbursement limit?" in text
    assert "The reimbursement cap is $500 per trip." in text
    assert "[1] \"Reimbursement is capped at $500 per trip.\"" in text
    assert "file:///docs/policies/travel_policy_2026.md#page=3" in text


def test_a10_local_links_flagged_machine_only():
    text = render_share_text("q?", ["a"], [_local_c()])
    assert "opens only on the machine running folderchat" in text
    assert "Local-file links open only on the computer that indexed these documents." in text


def test_a10_drive_links_flagged_permission_needed():
    drive = _local_c(n=2, quote="Shared doc quote.", file="strategy.gdoc",
                     page=None, abs_path="", drive_link="https://drive.google.com/file/d/ABC/view")
    text = render_share_text("q?", ["a"], [_local_c(), drive])
    assert "https://drive.google.com/file/d/ABC/view" in text
    assert "recipients need Drive permission to open it" in text
    assert "recipients need access to the file to open them" in text
    # local flag still present alongside the Drive link
    assert "opens only on the machine running folderchat" in text


def test_no_drive_links_no_drive_note():
    text = render_share_text("q?", ["a"], [_local_c()])
    assert "Drive" not in text.replace("Google Drive links require", "")  # no drive clause without drive links
    assert "Google Drive" not in text


def test_numbered_citations_sorted_and_located():
    c2 = _local_c(n=2, file="per_diem.pdf", page=7, abs_path="/x/per_diem.pdf")
    c1 = _local_c(n=1)
    text = render_share_text("q?", ["a"], [c2, c1])  # deliberately unsorted input
    assert text.index("[1]") < text.index("[2]")
    assert "per_diem.pdf, p. 7" in text


def test_heading_location_format():
    c = _local_c(page=None, heading="Remote work reimbursement")
    assert "— Remote work reimbursement" in format_location(c)
    assert "p." not in format_location(c)


def test_link_for_prefers_drive_link():
    url, note = link_for({"drive_link": "https://d/x", "file": "f", "page": 1})
    assert url == "https://d/x"
    assert "Drive permission" in note
