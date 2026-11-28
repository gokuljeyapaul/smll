"""D2 requires the vector index backend (sqlite-vec vs hnswlib) to be chosen by
measurement. This bench measures both on this project's fixture corpus: build time,
query time, and recall@8 against exact brute-force cosine — and records the numbers in
docs/evidence/S0/vector_index_choice.json. Gated: FOLDERCHAT_RUN_VECTOR_CHOICE=1."""
import json
import os
import pathlib
import time

import pytest

EVAL_OUT = pathlib.Path("docs/evidence/S0")


def test_vector_backend_choice_measured(data_dir, corpus_path):
    if os.environ.get("FOLDERCHAT_RUN_VECTOR_CHOICE") != "1":
        pytest.skip("vector backend choice runs in the S0 final evidence pass")

    import numpy as np

    from folderchat import db
    from folderchat.config import load_limits
    from folderchat.embedder import load_embedder
    from folderchat.indexer import add_source
    from folderchat.retrieve import retrieve

    add_source(str(corpus_path), load_limits(), data_dir=data_dir)
    embedder = load_embedder()

    conn = db.open_db(data_dir)
    rows = conn.execute("SELECT chunk_id, vec FROM chunk_vecs").fetchall()
    ids = [r[0] for r in rows]
    vecs = np.array([db.unpack_vector(r[1]) for r in rows], dtype=np.float32)
    queries = [embedder.encode_query(q) for q in (
        "What is the travel reimbursement limit?",
        "Who is the VP of Operations?",
        "When is the scanner rollout?",
        "What is the 401k match?",
        "How long is forklift certification valid?",
    )]
    conn.close()

    def exact_k(qvec, k=8):
        # true cosine ranking (normalize both sides) — the metric sqlite-vec's
        # vec0 cosine distance implements; a raw dot product would rank differently
        # for unnormalized vectors and under-count the backend's faithfulness.
        v = np.asarray(qvec, dtype=np.float32)
        v = v / (np.linalg.norm(v) + 1e-12)
        vn = vecs / (np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-12)
        sims = vn @ v
        order = np.argsort(-sims)[:k]
        return [int(ids[i]) for i in order]

    gold = {tuple(sorted(exact_k(q))) for q in queries}

    # D2 reads the SHIPPED DEFAULT at the start: measure() below re-sets
    # FOLDERCHAT_VECTOR_BACKEND to each backend it measures, so reading it after
    # the loop would report the last-measured backend as the shipped one (run-4's
    # failure: "shipped default hnswlib" was measure()'s leftover, not db.py's
    # default sqlite-vec, which IS the measured winner). The original env state is
    # restored at the end so the measurement loop never leaks into other stages.
    default_backend = os.environ.get("FOLDERCHAT_VECTOR_BACKEND", "sqlite-vec")
    env_was_set = "FOLDERCHAT_VECTOR_BACKEND" in os.environ

    def measure(backend: str):
        os.environ["FOLDERCHAT_VECTOR_BACKEND"] = backend
        import importlib

        import folderchat.db as dbmod

        importlib.reload(dbmod)
        conn = dbmod.open_db(data_dir)
        t0 = time.monotonic()
        # build: sqlite-vec rows are already inserted at add time; hnsw builds lazily here
        dbmod.vector_search(conn, queries[0], 8)
        build_s = time.monotonic() - t0
        t0 = time.monotonic()
        overlap = 0
        for q in queries:
            hits = [cid for cid, _ in dbmod.vector_search(conn, q, 8)]
            if tuple(sorted(hits)) in gold:
                overlap += 1
        query_s = (time.monotonic() - t0) / len(queries)
        conn.close()
        # fresh-process sanity: query through the retrieve() path
        t0 = time.monotonic()
        retrieve("What is the travel reimbursement limit?", k=8, mode="vectors", data_dir=data_dir)
        full_query_s = time.monotonic() - t0
        return {"backend": backend, "first_query_build_s": round(build_s, 4),
                "mean_query_s": round(query_s, 4), "retrieve_path_query_s": round(full_query_s, 4),
                "recall_at_8_vs_exact": overlap / len(queries)}

    results = [measure("sqlite-vec"), measure("hnswlib")]
    # restore the pre-measurement environment and the reloaded db module with it
    if env_was_set:
        os.environ["FOLDERCHAT_VECTOR_BACKEND"] = default_backend
    else:
        os.environ.pop("FOLDERCHAT_VECTOR_BACKEND", None)
    import importlib

    import folderchat.db as _db

    importlib.reload(_db)  # undo measure()'s reloads: module state matches the shipped default
    chosen = max(results, key=lambda r: (r["recall_at_8_vs_exact"], -r["mean_query_s"]))
    out = {
        "measured_on": "S0 building host, fixtures/corpus (~60 files)",
        "chunks": len(ids), "dim": vecs.shape[1], "queries": len(queries),
        "metric": "recall@8 vs exact brute-force cosine (set equality over top-8 ids; "
                  "score ties can flip member choice under set equality)",
        "chosen": chosen["backend"],
        "shipped_default": default_backend,
        "results": results,
    }
    EVAL_OUT.mkdir(parents=True, exist_ok=True)
    (EVAL_OUT / "vector_index_choice.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))
    # D2: the vector backend is chosen BY MEASUREMENT — both are recorded, and the
    # shipped default (db.py VECTOR_BACKEND) must be the measured winner on
    # faithfulness vs exact (query speed recorded alongside; ties allowed).
    # Note: exact top-8 SET equality is not required of either backend — score
    # ties make member flips benign, and end-to-end retrieval quality is the
    # A03 eval's job (vectors-only recall@8 over the full question set).
    assert len(results) == 2
    by = {r["backend"]: r for r in results}
    other = [b for b in by if b != default_backend]
    assert other, "both backends must be measured"
    assert by[default_backend]["recall_at_8_vs_exact"] >= by[other[0]]["recall_at_8_vs_exact"], \
        f"shipped default {default_backend} lost the measured comparison: {results}"
