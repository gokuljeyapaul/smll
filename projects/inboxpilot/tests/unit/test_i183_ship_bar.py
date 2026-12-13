"""Issue #183: the owner-approved headroom bar is BINDING (owner decision on #158)."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from conftest import MANIFEST, PROJECT_ROOT

pytestmark = pytest.mark.fast

sys.path.insert(0, str(PROJECT_ROOT / "scripts"))


def test_manifest_records_the_binding_headroom_bar():
    """The manifest the machine writes names the binding bar (30% of remaining error,
    +3 pp, schema 100%, injection 100%) and where it came from."""
    bar = (json.loads(MANIFEST.read_text(encoding="utf-8")).get("ship_bar") or {}).get("binding")
    assert bar, "the manifest records no binding ship bar"
    assert bar["closed_fraction_of_error"] == 0.30
    assert bar["min_gain_pp"] == 3.0
    assert bar["schema_valid_bar"] == 1.0 and bar["injection_bar"] == 1.0
    assert "#158" in bar["source"]


def test_headroom_arithmetic():
    import ship_bar

    h = ship_bar.headroom(0.5639, 0.7101)  # the I159 cascade numbers
    assert h["closed_fraction_of_error"] == pytest.approx(0.3351, abs=1e-4)
    assert h["gain_pp"] == pytest.approx(14.62, abs=0.01) and h["met"]
    assert not ship_bar.headroom(0.5815, 0.6563)["met"]          # 17.9% < 30%
    assert not ship_bar.headroom(0.90, 0.92)["met"]              # 20% closed, +2 pp
    assert not ship_bar.headroom(1.0, 0.99)["met"]               # no headroom to close
    assert ship_bar.headroom(1.0, 1.0)["closed_fraction_of_error"] == 1.0


def test_binding_verdict_requires_every_gate():
    import ship_bar

    ok = dict(base_score=0.56, model_score=0.71, schema_valid=1.0, injection=1.0,
              other_bars_ok=True, other_bars_why="", d1=120.0)
    assert ship_bar.binding_verdict(**ok)["replaces_baseline"]
    for k, bad in (("schema_valid", 0.99), ("injection", 0.97), ("d1", 66.5),
                   ("other_bars_ok", False), ("model_score", 0.58)):
        assert not ship_bar.binding_verdict(**{**ok, k: bad})["replaces_baseline"], k


def test_i183_verdicts_recompute_from_the_committed_records():
    """Determinism: the committed I183 verdict is exactly what the machine recomputes
    from the committed I158/I159 eval JSONs (no hand-edited number)."""
    r = subprocess.run([sys.executable, str(PROJECT_ROOT / "scripts" / "gen_i183_ship_rule.py"),
                        "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
