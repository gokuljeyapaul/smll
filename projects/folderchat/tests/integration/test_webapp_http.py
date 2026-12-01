"""S1 integration: the web app over real HTTP (SSE events, viewer, uploads, removal).

Drives `folderchat serve` as a subprocess (never imports the app in-process) with
stdlib http.client — so at RED time every test fails on the missing serve
behaviour, not on an import.
"""
import pathlib
import sqlite3

import pytest

from tests.helpers import cli_run, http_get, http_post, multipart_body, sse_events, start_server, stop_server

QUESTION = "What is the travel reimbursement limit?"


@pytest.fixture(scope="module")
def web_server(tmp_path_factory):
    """One server for this module, with the fixture corpus indexed (embeds once).
    Lazy: the start assertion surfaces inside a test (FAILED), not as a setup ERROR."""
    state: dict = {}

    def start():
        if "srv" not in state:
            data_dir = tmp_path_factory.mktemp("web-http") / "data"
            r = cli_run(data_dir, ["add", "fixtures/corpus"])
            assert r.returncode == 0, r.stderr
            state["srv"] = start_server(data_dir)
        return state["srv"]

    class Lazy:
        def __getattr__(self, name):
            return getattr(start(), name)

    yield Lazy()
    if "srv" in state:
        stop_server(state["srv"])


def _db(data_dir):
    conn = sqlite3.connect(str(data_dir) + "/index.db")
    conn.row_factory = sqlite3.Row
    return conn


def _ask_shell(srv, question=QUESTION, mode="auto"):
    import urllib.parse
    q = urllib.parse.quote(question)
    status, body, _ = http_get(srv.url(f"/ask?q={q}&mode={mode}"))
    return status, body


def test_ask_returns_sse_shell(web_server):
    status, body = _ask_shell(web_server)
    assert status == 200, body[:400]
    assert "sse-connect" in body, "the ask response must wire the SSE stream (streaming answers)"
    assert "/ask/stream" in body and "mode=" in body


def test_ask_over_limit_question_refused(web_server):
    q = "x" * 1001
    status, body = _ask_shell(web_server, question=q)
    assert status == 200
    assert "Question too long: 1001 > 1000" in body, f"specific D12 refusal missing:\n{body[:300]}"
    assert "sse-connect" not in body, "an over-limit question must not start a stream"


def test_sse_stream_default_mode_events(web_server):
    """"Passages default: the stream must emit status, numbered passages and done —
    incrementally on the wire (streaming, A08 at the protocol level)."""
    status, shell = _ask_shell(web_server)
    connect = shell.split('sse-connect="')[1].split('"')[0]
    events = list(sse_events(web_server.url(connect)))
    names = [e for e, _ in events]
    assert "status" in names, f"no status event: {names}"
    assert "passage" in names, f"no passage events: {names}"
    assert names[-1] == "done", f"the last event must be done: {names}"
    passage_data = "".join(d for e, d in events if e == "passage")
    assert "[1]" in passage_data, "passages must be numbered citations"
    assert "/view/" in passage_data, "each passage must link the server-side viewer (UC07/D10)"
    done = "".join(d for e, d in events if e == "done")
    assert "share-text" in done, "the done event must carry the share text (A09)"
    assert "file://" in done, "the share text must link the source file (D4)"
    assert "opens only on the machine running folderchat" in done, \
        "the share text must flag local-file links (A10)"
    # the shipped default never fabricates an answer
    assert "according to" not in (passage_data + done).lower()


def test_sse_stream_unanswerable_question(web_server):
    """A06 semantics through the UI: unanswerable → closest passages, never a guess."""
    status, shell = _ask_shell(web_server, question="What is the CEO's favourite colour?")
    connect = shell.split('sse-connect="')[1].split('"')[0]
    events = list(sse_events(web_server.url(connect)))
    names = [e for e, _ in events]
    assert names[-1] == "done", names
    blob = "".join(d for _, d in events)
    assert "[1]" in blob, "closest passages must be listed"
    assert "according to" not in blob.lower(), "the default mode must never fabricate prose"


def test_viewer_serves_only_indexed_chunks(web_server):
    conn = _db(web_server.data_dir)
    chunk_id = conn.execute("SELECT c.id FROM chunks c JOIN files f ON c.file_id=f.id "
                            "WHERE f.relpath='travel_policy_2026.md' LIMIT 1").fetchone()[0]
    conn.close()
    status, body, _ = http_get(web_server.url(f"/view/{chunk_id}"))
    assert status == 200, f"viewer refused an indexed chunk: {status}"
    assert 'id="cited"' in body, "the cited chunk must be marked in the viewer"
    assert "travel_policy_2026.md" in body
    status, body, _ = http_get(web_server.url("/view/99999999"))
    assert status == 404, f"a chunk id that is not in the index must 404, got {status}"
    assert "not in the index" in body.lower()


def test_sources_page_and_remove_folder_purges(web_server, tmp_path):
    """A21: sources are listed; Remove folder purges every chunk/embedding of the source
    and leaves the files on disk byte-identical, with no copies in the data dir."""
    import hashlib
    # add a second, tiny source via the CLI into the same index
    small = tmp_path / "small-source"
    small.mkdir()
    (small / "tiny_note.txt").write_text("The widget audit happens every October 17th.")
    r = cli_run(web_server.data_dir, ["add", str(small)])
    assert r.returncode == 0, r.stderr
    status, body, _ = http_get(web_server.url("/sources"))
    assert status == 200
    assert "tiny_note.txt" in body or "small-source" in body, "the added folder must be listed"
    conn = _db(web_server.data_dir)
    sid = conn.execute("SELECT id FROM sources WHERE path LIKE '%small-source'").fetchone()[0]
    conn.close()
    # hash the source tree before removal
    before = hashlib.sha256((small / "tiny_note.txt").read_bytes()).hexdigest()
    status, body, hdrs = http_post(web_server.url(f"/sources/{sid}/remove"), b"",
                                  "application/x-www-form-urlencoded",
                                  headers={"X-Folderchat": "1"})
    assert status in (200, 303), f"remove returned {status}: {body[:300]}"
    conn = _db(web_server.data_dir)
    rows = conn.execute("SELECT COUNT(*) FROM chunks WHERE file_id IN "
                        "(SELECT id FROM files WHERE source_id=?)", (sid,)).fetchone()[0]
    src = conn.execute("SELECT COUNT(*) FROM sources WHERE id=?", (sid,)).fetchone()[0]
    conn.close()
    assert rows == 0, "chunks of the removed source must be purged"
    assert src == 0, "the source row must be gone"
    assert (small / "tiny_note.txt").is_file(), "Remove folder must never delete files on disk"
    assert hashlib.sha256((small / "tiny_note.txt").read_bytes()).hexdigest() == before
    # no copy of any source file in the data dir (D9: only the index lives there)
    allowed = {"index.db", "index.db-wal", "index.db-shm"}
    strays = [p for p in web_server.data_dir.rglob("*")
              if p.is_file() and p.name not in allowed
              # R2 (issue #110): the transient conversation spool
              # (tmp/sessions/*.jsonl) is a documented app artifact — bounded
              # conversation text, wiped on end/shutdown/reset/TTL (A29) —
              # never a copy of a source file; excluded from the stray check
              # without weakening it: any other file still fails.
              and not p.relative_to(web_server.data_dir).match("tmp/sessions/*")]
    assert not strays, f"unexpected files in the data dir: {strays}"


def test_upload_adds_answers_and_delete_purges(web_server, tmp_path):
    """A22 at the HTTP layer: an upload lands in 'Phone uploads', is answerable with
    citations, and deleting it removes the file and its chunks."""
    pdf = pathlib.Path("fixtures/corpus/per_diem.pdf").resolve()
    body, ctype = multipart_body("file", "per_diem.pdf", pdf.read_bytes())
    status, resp, _ = http_post(web_server.url("/upload"), body, ctype,
                                headers={"X-Folderchat": "1"})
    assert status == 200, f"upload returned {status}: {resp[:400]}"
    assert "per_diem.pdf" in resp and "indexed" in resp.lower()
    assert "Phone uploads" in resp
    conn = _db(web_server.data_dir)
    up = conn.execute("SELECT s.id FROM sources s WHERE s.kind='uploads'").fetchone()
    assert up, "the upload must land in an 'uploads' source"
    frow = conn.execute(
        "SELECT f.id FROM files f JOIN sources s ON f.source_id=s.id "
        "WHERE f.relpath='per_diem.pdf' AND s.kind='uploads'").fetchone()
    assert frow, "the uploaded file must be recorded in the uploads source"
    chunks = conn.execute("SELECT COUNT(*) FROM chunks WHERE file_id=?", (frow[0],)).fetchone()[0]
    assert chunks > 0, "the uploaded file must be chunked"
    # answerable with citations
    status, shell = _ask_shell(web_server, question="What is the per diem rate?")
    connect = shell.split('sse-connect="')[1].split('"')[0]
    events = list(sse_events(web_server.url(connect)))
    blob = "".join(d for _, d in events)
    assert "per_diem.pdf" in blob, "the uploaded file must be citable"
    # delete the upload → file + chunks gone
    status, resp, _ = http_post(web_server.url(f"/uploads/{frow[0]}/delete"), b"",
                               "application/x-www-form-urlencoded",
                               headers={"X-Folderchat": "1"})
    assert status == 200, resp[:300]
    conn2 = _db(web_server.data_dir)
    assert conn2.execute("SELECT COUNT(*) FROM chunks WHERE file_id=?", (frow[0],)).fetchone()[0] == 0
    gone = conn2.execute("SELECT COUNT(*) FROM files WHERE id=?", (frow[0],)).fetchone()[0]
    conn2.close()
    assert gone == 0
    assert not (web_server.data_dir / "uploads" / "per_diem.pdf").exists(), \
        "the uploaded file must be deleted from disk"


def test_upload_refusals_are_specific(web_server):
    # unsupported type
    body, ctype = multipart_body("file", "junk.xyz", b"not really")
    status, resp, _ = http_post(web_server.url("/upload"), body, ctype,
                                headers={"X-Folderchat": "1"})
    assert status == 200, resp[:300]
    assert "unsupported format: .xyz" in resp, f"specific refusal missing:\n{resp[:300]}"
    # over the size limit: a genuinely oversized sparse file (51 MB > 50 MB, D12)
    big = web_server.data_dir.parent / "big51.txt"
    with open(big, "wb") as f:
        f.truncate(51 * 1024 * 1024)
    body, ctype = multipart_body("file", "big51.txt", big.read_bytes())
    status, resp, _ = http_post(web_server.url("/upload"), body, ctype,
                                headers={"X-Folderchat": "1"}, timeout=120)
    assert status == 200, resp[:300]
    assert "too large" in resp and "50 MB" in resp, f"specific size refusal missing:\n{resp[:300]}"


def test_mutation_without_folderchat_header_refused(web_server):
    """Cross-site hardening: a mutating POST without the app's own header is refused."""
    body, ctype = multipart_body("file", "x.txt", b"hi")
    status, resp, _ = http_post(web_server.url("/upload"), body, ctype)
    assert status == 403, f"header-less mutation returned {status} — CSRFable endpoint"

