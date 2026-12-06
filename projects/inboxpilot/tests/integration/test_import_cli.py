"""Integration (A02): `inboxpilot import` threads and stores every message; counts match gold."""
from __future__ import annotations

import pytest

from conftest import DEMO_MBOX

pytestmark = pytest.mark.fast

def test_a02_import_demo_mbox_counts_match_gold(cli, data_dir, demo_gold):
    r = cli(["import", str(DEMO_MBOX)])
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    assert str(demo_gold["n_messages"]) in r.stdout
    assert str(demo_gold["n_threads"]) in r.stdout
def test_a02_import_then_store_counts_match_gold(cli, data_dir, demo_gold):
    from inboxpilot.store import Store
    r = cli(["import", str(DEMO_MBOX)])
    assert r.returncode == 0, r.stderr
    db = data_dir / "inboxpilot.sqlite"
    assert db.is_file(), "the CLI must persist to the default db under INBOXPILOT_DATA_DIR"
    s = Store(db)
    assert s.counts() == (demo_gold["n_messages"], demo_gold["n_threads"])
    threads = s.threads()
    gold_by_root = {g["root_message_id"]: g for g in demo_gold["threads"]}
    assert {t.root_message_id for t in threads} == set(gold_by_root)
    for t in threads:
        assert t.n_messages == gold_by_root[t.root_message_id]["n_messages"]
def test_import_missing_mbox_is_refused(cli, data_dir):
    r = cli(["import", "/nonexistent/inbox.mbox"])
    assert r.returncode == 1
    assert "not found" in (r.stderr + r.stdout).lower()
def test_import_explicit_db_flag(cli, data_dir, tmp_path):
    db = tmp_path / "explicit.sqlite"
    r = cli(["import", str(DEMO_MBOX), "--db", str(db)])
    assert r.returncode == 0, r.stderr
    assert db.is_file()
