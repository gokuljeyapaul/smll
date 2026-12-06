#!/usr/bin/env python3
"""Record the build environment: the full dependency closure (direct + transitive -
the opentelemetry lesson), the interpreter/platform, and each pinned model's real
GGUF metadata (context length read from the artifact bytes with the gguf package).

Writes docs/evidence/<slice>/versions.json and fills the measured context_length
fields back into scripts/model_manifest.json (roles + candidates) - the manifest's
context_length is then a measured value, never a copied claim.

Usage: gen_versions.py [--slice S0]   (exit 0 = recorded)
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import platform
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent


def installed_distributions() -> dict[str, str]:
    from importlib import metadata

    out: dict[str, str] = {}
    for dist in metadata.distributions():
        name = dist.metadata.get("Name", "")
        if name:
            out[name.lower().replace("-", "_")] = dist.metadata.get("Version", "")
    return dict(sorted(out.items()))


def gguf_context_length(path: pathlib.Path) -> int | None:
    """Read the context length from the GGUF metadata (pure-python gguf reader).

    Different model families name the field differently ('llama.context_length',
    '{arch}.context_length', 'general.context_length'), so every field whose name
    ends in 'context_length' is considered (lowest wins if several - the safe
    operating envelope)."""
    try:
        import gguf
        import numpy as np

        reader = gguf.GGUFReader(str(path))
        values = []
        for field in reader.fields.values():
            name = str(getattr(field, "name", b""))
            if name.endswith("context_length"):
                try:
                    raw = np.asarray(field.parts[field.data[0]], dtype=np.int64).reshape(-1)[0]
                    values.append(int(raw))
                except (IndexError, TypeError, ValueError):
                    continue
        return min(values) if values else None
    except Exception:  # noqa: BLE001 - metadata is best-effort; the sha256 is the guarantee
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--slice", default="S0")
    args = parser.parse_args()
    venv = ROOT / ".venv"
    py = venv / "bin" / "python"
    if not py.is_file():
        print("gen_versions: FAIL no .venv (run scripts/setup.sh first)", file=sys.stderr)
        return 1
    manifest = json.loads((HERE / "model_manifest.json").read_text(encoding="utf-8"))
    models_dir = ROOT / ".cache" / "models"

    models: dict[str, dict] = {}
    updated = False
    for section in ("roles", "candidates"):
        for name, entry in (manifest.get(section) or {}).items():
            if not entry.get("file"):
                continue
            p = models_dir / str(entry["file"])
            info = {"file": entry["file"], "present": p.is_file(),
                    "sha256_pinned": entry.get("sha256"),
                    "size_bytes_pinned": entry.get("size_bytes")}
            if p.is_file():
                ctx = gguf_context_length(p)
                info["context_length_measured"] = ctx
                if ctx and entry.get("context_length") != ctx:
                    entry["context_length"] = ctx
                    manifest[section][name] = entry  # type: ignore[index]
                    updated = True
            models[f"{section}.{name}"] = info

    record = {
        "slice": args.slice,
        "generated": "scripts/gen_versions.py",
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "cgroup_cpu_max": (pathlib.Path("/sys/fs/cgroup/cpu.max").read_text(encoding="utf-8").strip()
                           if pathlib.Path("/sys/fs/cgroup/cpu.max").is_file() else "unknown"),
        "llama_cpp_python": installed_distributions().get("llama_cpp_python"),
        "distributions": installed_distributions(),
        "requirements_txt_sha256": __import__("hashlib").sha256(
            (ROOT / "requirements.txt").read_bytes()).hexdigest(),
        "models": models,
    }
    ev = ROOT / "docs" / "evidence" / args.slice / "versions.json"
    ev.parent.mkdir(parents=True, exist_ok=True)
    ev.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    if updated:
        (HERE / "model_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"gen_versions: wrote {ev}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
