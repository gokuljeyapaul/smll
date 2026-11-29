"""S2 unit tests — the share text for Drive sources (D4, A10).

The renderer exists since S1 (it already flags Drive webViewLinks); S2 adds the
readable Drive location for synced-folder files ("Google Drive › My Drive ›
Policies › travel.pdf, p. 3" — the synced folder does not expose the file's
Drive link). These tests run against the real renderer, so at RED time they
fail behaviourally: the synced citations come out as machine-only file:// links.
"""
from __future__ import annotations

from folderchat.share import link_for, render_share_text

SYNCED_CITATION = {
    "n": 1,
    "quote": "The per-diem meal reimbursement limit is 45 dollars per day.",
    "file": "My Drive/Policies/expense_policy.md",
    "page": 1,
    "drive_location": "Google Drive › My Drive › Policies › expense_policy.md",
    "chunk_id": 7,
}

DIRECT_CITATION = {
    "n": 2,
    "quote": "The Aurora project kickoff budget is 12,400 dollars.",
    "file": "Aurora Notes",
    "page": None,
    "heading": None,
    "drive_link": "https://drive.google.com/file/d/1v4rS9pYCuBbq4fEeOaYcOQ2WlIhjKxLmNpQrStUvW/view",
    "chunk_id": 8,
}

LOCAL_CITATION = {
    "n": 3,
    "quote": "The travel reimbursement limit is 2000 dollars.",
    "file": "travel_policy_2026.md",
    "page": 3,
    "abs_path": "/home/user/docs/travel_policy_2026.md",
    "chunk_id": 9,
}


def test_synced_file_uses_readable_drive_location():
    url, note = link_for(SYNCED_CITATION)
    assert url == "Google Drive › My Drive › Policies › expense_policy.md, p. 1", (url, note)
    assert "drive" in note.lower() and "permission" in note.lower(), \
        "a synced-file location must carry the Drive-permission note (A10)"


def test_synced_share_text_has_no_file_url():
    text = render_share_text("What is the meal limit?", ["45 dollars per day."], [SYNCED_CITATION])
    assert "Google Drive › My Drive › Policies › expense_policy.md" in text
    assert "file://" not in text, \
        "a synced Drive file is not a local file: no machine-only file:// link may appear"
    assert "recipients need" in text.lower() or "permission" in text.lower()


def test_direct_file_keeps_web_view_link():
    url, note = link_for(DIRECT_CITATION)
    assert url == DIRECT_CITATION["drive_link"]
    assert "permission" in note.lower()


def test_mixed_sources_carry_both_notes():
    text = render_share_text("q", ["answer line"], [SYNCED_CITATION, DIRECT_CITATION, LOCAL_CITATION])
    assert "recipients need" in text.lower() or "permission" in text.lower()
    assert "only on the computer" in text, "the machine-only note for local links must survive (A10)"
    assert "Google Drive › My Drive › Policies › expense_policy.md" in text
    assert "https://drive.google.com/file/d/1v4r" in text
    assert "file:///home/user/docs/travel_policy_2026.md#page=3" in text
