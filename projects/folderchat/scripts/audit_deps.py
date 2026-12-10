#!/usr/bin/env python3
"""Dependency + license + network-posture + model-pin audit (S5 — A18).

Plan row A18: "License inventory for dependencies and models; seeded violation
caught." Every check below is a DETECTOR; a detector that finds nothing proves
nothing unless it can be shown to trip — run with --seed-violation for the
negative control that must trip every detector class.

Checks (each names its detector class, used by the seeded control):
  D1  requirements pins   every requirements.txt pin is installed at exactly
                          that version (the inventory is the REAL installed
                          tree of this project's venv, not a wish list); two
                          versions of one package in the venv is a violation.
  D2  license inventory  every installed dependency carries a resolvable
                          license (PEP 639 License-Expression, the License
                          field, classifiers, the packaged license file, or
                          a documented override); UNKNOWN is a violation.
                          Every pinned MODEL carries a known license.
  D3a telemetry deps     no installed package (prod or dev) matches the
                          analytics/telemetry/crash-SDK blocklist.
  D3b network posture   src/ references no remote origin outside the
                          documented allowlist (the Drive API hosts for the
                          owner-gated direct connection + drive.google.com
                          share links + localhost binds), no telemetry
                          collection marker anywhere, and the UI static layer
                          loads no remote resource at all (fully local UI).
  D4  model pins         every model in scripts/model_manifest.json has a
                          40-hex revision, a 64-hex sha256 where bytes are
                          pinned, a recorded license, a resolve URL built
                          from repo+revision+file on huggingface.co — and
                          every CACHED artifact byte-hashes to its pin.
  D5  vendored assets   the vendored web assets ship with a LICENSES.md that
                          names each asset and its license.

Exit semantics (written down, asserted exactly by the tests):
  0    the audited tree is CLEAN (real mode), or — impossible in seeded mode.
  1    VIOLATIONS FOUND: in seeded mode this is the control TRIPPING as
       expected (recorded as negative-control evidence); in real mode it is
       a genuine failure.
  2    seeded mode only: a detector class FAILED TO TRIP — the audit itself
       is broken (a real failure).

Modes:
  python scripts/audit_deps.py [--write-evidence DIR]
          audit the real tree; optionally write DIR/license_inventory.json
          and DIR/audit_deps.txt. Exit 0 iff clean.
  python scripts/audit_deps.py --seed-violation [--write-evidence DIR]
          NEGATIVE CONTROL: audit a synthetic tree seeded with known
          violations (a fake telemetry SDK, an unlicenced package, a missing
          pin, a remote-origin UI asset, a broken model pin + wrong cached
          bytes). Every detector class MUST trip: exit 1 with the violations
          listed = the control TRIPPED (expected); exit 2 = broken audit.
"""
from __future__ import annotations

import argparse
import datetime
import email.parser
import hashlib
import json
import pathlib
import platform
import re
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]

# ---------------------------------------------------------------------------
# detector inputs
# ---------------------------------------------------------------------------

TELEMETRY_DEP_BLOCKLIST = [
    r"google-analytics", r"googletagmanager|(^|[-_])gtm($|[-_])", r"(^|[-_])gtag([-_]|$)",
    r"(^|[-_/@])segment(-analytics)?([-_/]|$)", r"mixpanel", r"amplitude", r"posthog",
    r"hotjar", r"fullstory", r"clarity", r"statsig", r"heap-analytics",
    r"sentry|bugsnag|datadog|newrelic|raygun|rollbar|crashlytics",
    r"(^|[-_])(telemetry|analytics)([-_]|$)", r"matomo|plausible|chartbeat|quantcast",
    r"kissmetrics|indicative|heapanalytics|inspectlet|mouseflow|luckyorange",
]
TELEMETRY_MARKER_HOSTS = [
    "google-analytics.com", "googletagmanager.com", "segment.io/analytics.js",
    "cdn.segment.com", "mixpanel.com", "api2.amplitude.com", "posthog.com",
    "hotjar.com", "fullstory.com", "clarity.ms", "statsig.com", "sentry.io",
    "ingest.sentry.io", "bugsnag.com", "browser-intake.datadoghq.com",
]
# The product's documented remote surface: the Drive API hosts (owner-gated
# direct connection, read-only — A15), drive.google.com share links (built,
# never fetched), and the localhost binds. Model weights download from
# huggingface.co at SETUP time by scripts/fetch_model.py, never from src/.
SRC_REMOTE_ALLOWLIST = {
    "www.googleapis.com", "oauth2.googleapis.com", "drive.google.com",
    "localhost", "127.0.0.1",
}
HF_HOST = "huggingface.co"

# Documented per-package license overrides where the dist metadata is absent,
# ambiguous ("Dual License", "UNKNOWN") or non-SPDX. Every entry cites where
# the license was actually read from — no entry is guessed from memory.
LICENSE_OVERRIDES: dict[str, tuple[str, str]] = {
    # METADATA License field literally says "UNKNOWN"; the packaged LICENSE
    # file states the terms (read at S5 audit time).
    "ptyprocess": ("MIT", "METADATA License field says UNKNOWN; packaged LICENSE file is the MIT license text"),
    "socksio": ("MPL-2.0", "METADATA License field says UNKNOWN; packaged LICENSE is the Mozilla Public License 2.0"),
    # "Dual License" in the License field; the packaged LICENSE file states both options.
    "python-dateutil": ("Apache-2.0 OR BSD-3-Clause",
                         'License field says "Dual License"; packaged LICENSE is the Apache/BSD dual text'),
    # Bare "BSD" needs the clause count from the packaged license file.
    "pyasn1-modules": ("BSD-3-Clause", 'License field says "BSD"; packaged LICENSE states the 3-clause BSD license'),
    "qrcode": ("BSD-3-Clause", 'License field says "BSD"; packaged LICENSE states the 3-clause BSD license'),
    "sympy": ("BSD-3-Clause", 'License field says "BSD"; packaged LICENSE states the 3-clause BSD license'),
    # hnswlib ships PEP 639 License-File only (no License field/classifiers);
    # the packaged LICENSE is Apache-2.0.
    "hnswlib": ("Apache-2.0", "no License field (PEP 639 License-File only); packaged LICENSE is Apache License 2.0"),
    # License field is long prose; the packaged LICENSE file names the terms.
    "scipy": ("BSD-3-Clause",
              "License field is a copyright prose paragraph; packaged LICENSE is the 3-clause BSD license"),
    "reportlab": ("BSD-3-Clause",
                  'License field says "BSD license (see license.txt)"; packaged license.txt is 3-clause BSD'),
}

SPDX_CANON = {
    "mit": "MIT", "mit license": "MIT", "the mit license (mit)": "MIT",
    "apache": "Apache-2.0", "apache 2.0": "Apache-2.0", "apache-2.0": "Apache-2.0",
    "apache license, version 2.0": "Apache-2.0", "apache license 2.0": "Apache-2.0",
    "apache 2.0 license": "Apache-2.0", "apache software license": "Apache-2.0",
    "bsd": "BSD", "bsd license": "BSD", "new bsd license": "BSD-3-Clause",
    "bsd-3-clause": "BSD-3-Clause", "3-clause bsd license": "BSD-3-Clause",
    "bsd-2-clause": "BSD-2-Clause", "bsd-2": "BSD-2-Clause",
    "isc": "ISC", "isc license": "ISC",
    "mpl-2.0": "MPL-2.0", "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
    "psf-2.0": "PSF-2.0", "psfl": "PSF-2.0", "python software foundation license": "PSF-2.0",
    "zlib": "Zlib", "0bsd": "0BSD", "cc0-1.0": "CC0-1.0",
    "unlicense": "Unlicense", "public domain": "Public-Domain",
    "mit-cmu": "MIT-CMU", "mit-0": "MIT-0",
}
CLASSIFIER_CANON = {
    "MIT License": "MIT", "Apache Software License": "Apache-2.0",
    "BSD License": "BSD", "GNU Lesser General Public License v3 (LGPLv3)": "LGPL-3.0-or-later",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "GNU General Public License v3 (GPLv3)": "GPL-3.0-only",
    "Python Software Foundation License": "PSF-2.0",
    "ISC License": "ISC",
}


def canon_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name or "").strip().lower()


def site_packages_dirs(root: pathlib.Path) -> list[pathlib.Path]:
    """The project venv's OWN site-packages (never the ambient interpreter's
    path additions): the audit must be reproducible on a fresh CI venv."""
    dirs = []
    for venv in (root / ".venv",):
        if not venv.is_dir():
            continue
        for lib in venv.glob("lib/python*/site-packages"):
            if lib.is_dir():
                dirs.append(lib)
    return dirs


class Dist:
    __slots__ = ("name", "version", "dir", "expression", "field", "classifiers", "license_files")

    def __init__(self, dist_dir: pathlib.Path) -> None:
        meta = email.parser.Parser().parsestr(
            (dist_dir / "METADATA").read_text(encoding="utf-8", errors="replace"), headersonly=True)
        self.name = (meta.get("Name") or "").strip()
        self.version = (meta.get("Version") or "").strip()
        self.dir = dist_dir
        self.expression = (meta.get("License-Expression") or "").strip()
        self.field = (meta.get("License") or "").strip()
        self.classifiers = [c for c in (meta.get_all("Classifier") or []) if "License" in c]
        self.license_files = [f for f in (meta.get_all("License-File") or []) if f]


def collect_installed(site_dirs: list[pathlib.Path]) -> list[Dist]:
    out: list[Dist] = []
    for site in site_dirs:
        for d in sorted(site.glob("*.dist-info")):
            if (d / "METADATA").is_file():
                out.append(Dist(d))
    return out


def _license_file_text(dist: Dist) -> str:
    for rel in dist.license_files:
        p = dist.dir / rel
        if p.is_file():
            return p.read_text(encoding="utf-8", errors="replace")[:4000]
    for cand in ("LICENSE", "LICENSE.txt", "LICENSE.md", "LICENSE.rst"):
        p = dist.dir.parent / cand
        if p.is_file():
            return p.read_text(encoding="utf-8", errors="replace")[:4000]
    p = dist.dir / "licenses" / "LICENSE"
    if p.is_file():
        return p.read_text(encoding="utf-8", errors="replace")[:4000]
    return ""


def _canon_expression(expr: str) -> str:
    def fix(tok: str) -> str:
        return SPDX_CANON.get(tok.strip().lower(), tok.strip())
    parts = re.split(r"\s+(AND|OR|WITH|AND_NOT)\s+", expr)
    return " ".join(fix(parts[0].split(" ")[0]) if i == 0 else
                    (t if t in ("AND", "OR", "WITH", "AND_NOT") else fix(t))
                    for i, t in enumerate(parts))


def resolve_license(dist: Dist) -> tuple[str, str, str]:
    """Returns (license, source, note) — license 'UNKNOWN' is a violation."""
    key = canon_name(dist.name)
    if key in LICENSE_OVERRIDES:
        lic, note = LICENSE_OVERRIDES[key]
        return lic, "override", note
    if dist.expression:
        return _canon_expression(dist.expression), "expression", ""
    field = dist.field
    if field and len(field) < 400 and "\n" not in field:
        low = field.strip()
        # comma / " OR "-joined multi-licenses stay a single expression
        canon = _canon_expression(low)
        if canon and not canon.lower().startswith(low.lower()) or canon != low:
            if canon.upper() == "UNKNOWN":
                pass  # fall through to license-file + classifiers
            else:
                return canon, "field", ""
        else:
            return canon, "field", ""
    text = _license_file_text(dist)
    if text:
        if re.search(r"Apache License\s+Version\s*2\.0|SPDX-License-Identifier:\s*Apache-2.0", text[:1500]):
            return "Apache-2.0", "license-file", "detected in the packaged license file"
        if re.search(r"GNU LESSER GENERAL PUBLIC LICENSE|SPDX-License-Identifier:\s*LGPL", text[:1500]):
            return "LGPL-3.0-or-later", "license-file", "detected in the packaged license file"
        if re.search(r"Permission is hereby granted, free of charge|SPDX-License-Identifier:\s*MIT", text[:1500]):
            return "MIT", "license-file", "detected in the packaged license file"
        if re.search(r"Mozilla Public License\s+Version\s*2\.0|SPDX-License-Identifier:\s*MPL-2\.0", text[:1500]):
            return "MPL-2.0", "license-file", "detected in the packaged license file"
    for c in dist.classifiers:
        m = re.search(r"License :: (?:OSI Approved :: )?(.+)$", c)
        if m and m.group(1).strip() in CLASSIFIER_CANON:
            return CLASSIFIER_CANON[m.group(1).strip()], "classifier", c.strip()
    return "UNKNOWN", "none", "no resolvable license in metadata or packaged files"


def read_pins(requirements: pathlib.Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    for line in requirements.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-", "h", "f")) and "==" not in line:
            continue
        m = re.fullmatch(r"([A-Za-z0-9._-]+)==([^\s]+)", line)
        if m:
            pins[canon_name(m.group(1))] = m.group(2)
    return pins


def sha256_file(path: pathlib.Path, limit_bytes: int | None = None) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


REMOTE_RE = re.compile(r"https?://([A-Za-z0-9.-]+)")


def scan_src(src_dir: pathlib.Path) -> tuple[list[str], list[str]]:
    """Returns (violations, origins_found) over the app source + static layer."""
    violations: list[str] = []
    origins: set[str] = set()
    for p in sorted(src_dir.rglob("*")):
        if p.suffix not in (".py", ".js", ".css") or not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        rel = p.relative_to(src_dir)
        for host in REMOTE_RE.findall(text):
            host = host.lower().rstrip(".")
            origins.add(host)
            if host not in SRC_REMOTE_ALLOWLIST:
                if "static" in rel.parts:
                    violations.append(
                        f"D3b: UI static asset {rel} references remote origin {host} "
                        "— the UI must load no remote resource")
                else:
                    violations.append(
                        f"D3b: {rel} references remote origin {host} outside the documented "
                        f"allowlist {sorted(SRC_REMOTE_ALLOWLIST)}")
        for marker in TELEMETRY_MARKER_HOSTS:
            if marker in text:
                violations.append(f"D3b: telemetry collection marker {marker!r} in {rel}")
    return violations, sorted(origins)


def check_model_pins(manifest: dict, models_dir: pathlib.Path) -> tuple[list[str], list[dict]]:
    problems: list[str] = []
    records: list[dict] = []

    def struct_problems(entry: dict, what: str) -> None:
        rev = entry.get("revision", "")
        if entry.get("kind") not in ("baseline",) and not re.fullmatch(r"[0-9a-f]{40}", rev or ""):
            problems.append(f"D4: {what}: revision {rev!r} is not a 40-hex commit SHA")
        lic = entry.get("license", "")
        if entry.get("kind") not in ("baseline",) and (not lic or lic.lower() in ("unknown",)):
            problems.append(f"D4: {what}: no recorded license")
        sha = entry.get("sha256", "")
        if entry.get("kind") == "single_file" or sha:
            if not re.fullmatch(r"[0-9a-f]{64}", sha or ""):
                problems.append(f"D4: {what}: sha256 {sha!r} is not 64-hex")
        url = entry.get("url", "")
        if url:
            m = re.fullmatch(r"https://hugging\.co/([^/]+)/([^/]+)/resolve/([^/]+)/(.+)", url) \
                or re.fullmatch(r"https://([a-z0-9.-]+)/([^/]+)/([^/]+)/resolve/([^/]+)/(.+)", url)
            if not m or m.group(1) != HF_HOST:
                problems.append(f"D4: {what}: url {url!r} is not on the pinned host {HF_HOST}")
            else:
                repo = f"{m.group(2)}/{m.group(3)}"
                if repo != entry.get("repo") or m.group(4) != entry.get("revision") or m.group(5) != entry.get("file"):
                    problems.append(
                        f"D4: {what}: url {url!r} does not match the repo/revision/file pin")
        for f in entry.get("files", []) or []:
            if not re.fullmatch(r"[0-9a-f]{64}", f.get("sha256", "")):
                problems.append(f"D4: {what}: file pin {f.get('path')!r} sha256 is not 64-hex")

    def byte_verify(rel_path: pathlib.Path, sha: str, size: int | None, what: str) -> dict:
        p = models_dir / rel_path
        rec = {"what": what, "cached": p.is_file(), "sha256_match": None, "size_match": None}
        if p.is_file():
            actual_sha = sha256_file(p)
            rec["sha256_match"] = actual_sha == sha
            if size is not None:
                rec["size_match"] = p.stat().st_size == size
            if actual_sha != sha:
                problems.append(f"D4: cached {rel_path} does NOT byte-hash to the pinned sha256 ({what})")
            if size is not None and p.stat().st_size != size:
                problems.append(f"D4: cached {rel_path} size {p.stat().st_size} != pinned {size} ({what})")
        return rec

    def snapshot_subdir(entry: dict) -> pathlib.Path:
        # scripts/fetch_model.py fetch_snapshot(): base = MODELS_DIR / repo.split("/")[-1]
        return pathlib.Path(str(entry.get("repo", "")).split("/")[-1])

    def aux_subdir(entry: dict) -> pathlib.Path:
        # scripts/fetch_model.py fetch_single(): MODELS_DIR / (name or "aux") + "-aux"
        return pathlib.Path(f"{entry.get('name', 'aux')}-aux")

    for role, entry in (manifest.get("roles") or {}).items():
        what = f"role {role}"
        struct_problems(entry, what)
        rec = {"role": role, "repo": entry.get("repo"), "revision": entry.get("revision"),
               "license": entry.get("license"), "cached": []}
        if entry.get("file"):
            rec["cached"].append(byte_verify(pathlib.Path(entry["file"]), entry.get("sha256", ""),
                                             entry.get("size_bytes"), what))
        patch = entry.get("patch") or {}
        if patch.get("output_file"):
            rec["cached"].append(byte_verify(pathlib.Path(patch["output_file"]), patch.get("sha256", ""),
                                             patch.get("size_bytes"), f"{what} patch"))
        for aux in entry.get("aux_files") or []:
            rec["cached"].append(byte_verify(aux_subdir(entry) / str(aux.get("path") or ""),
                                             aux.get("sha256", ""),
                                             aux.get("size_bytes"), f"{what} aux {aux.get('path')}"))
        for f in entry.get("files") or []:
            rec["cached"].append(byte_verify(snapshot_subdir(entry) / str(f.get("path") or ""),
                                             f.get("sha256", ""),
                                             f.get("size_bytes"), f"{what} file {f.get('path')}"))
        records.append(rec)

    for role, entry in (manifest.get("bench_roles") or {}).items():
        # I161: measurement-side roles (the NLI judge, the reranker candidates) —
        # pinned like every model in the manifest (D4), fetched host-bench only
        # (never by setup.sh/CI), so `cached: false` is the honest CI state and
        # only a PRESENT-but-mismatching artifact is a problem.
        what = f"bench role {role}"
        struct_problems(entry, what)
        rec = {"role": f"bench:{role}", "repo": entry.get("repo"), "revision": entry.get("revision"),
               "license": entry.get("license"), "cached": []}
        for f in entry.get("files") or []:
            rec["cached"].append(byte_verify(snapshot_subdir(entry) / str(f.get("path") or ""),
                                             f.get("sha256", ""),
                                             f.get("size_bytes"), f"{what} file {f.get('path')}"))
        records.append(rec)

    for cand, entry in (manifest.get("candidates") or {}).items():
        what = f"candidate {cand}"
        struct_problems(entry, what)
        if entry.get("kind") == "single_file" and entry.get("file"):
            byte_verify(pathlib.Path(entry["file"]), entry.get("sha256", ""),
                        entry.get("size_bytes"), what)
            patch = entry.get("patch") or {}
            if patch.get("output_file"):
                byte_verify(pathlib.Path(patch["output_file"]), patch.get("sha256", ""),
                            patch.get("size_bytes"), f"{what} patch")
            for aux in entry.get("aux_files") or []:
                byte_verify(aux_subdir(entry) / str(aux.get("path") or ""),
                             aux.get("sha256", ""), aux.get("size_bytes"), f"{what} aux {aux.get('path')}")
        for f in entry.get("files") or []:
            byte_verify(snapshot_subdir(entry) / str(f.get("path") or ""),
                        f.get("sha256", ""), f.get("size_bytes"), f"{what} file {f.get('path')}")
    return problems, records


# ---------------------------------------------------------------------------
# the audit itself (one code path for the real tree and the seeded control —
# only the inputs differ)
# ---------------------------------------------------------------------------

def run_audit(site_dirs: list[pathlib.Path], requirements: pathlib.Path,
              src_dir: pathlib.Path, manifest_path: pathlib.Path,
              models_dir: pathlib.Path) -> tuple[list[str], dict]:
    problems: list[str] = []
    installed = collect_installed(site_dirs)
    by_name: dict[str, list[Dist]] = {}
    for d in installed:
        by_name.setdefault(canon_name(d.name), []).append(d)

    # D1 — pins
    pins = read_pins(requirements)
    for pin, want in sorted(pins.items()):
        got = by_name.get(pin, [])
        if not got:
            problems.append(f"D1: pinned dependency {pin}=={want} is NOT installed in the project venv")
        elif not any(d.version == want for d in got):
            versions = ", ".join(sorted({d.version for d in got}))
            problems.append(f"D1: pinned {pin}=={want} but the venv has {versions}")
    for name, ds in sorted(by_name.items()):
        if len({d.version for d in ds}) > 1:
            problems.append(f"D1: two versions of {name} installed: "
                            f"{sorted({d.version for d in ds})} (unclean tree)")

    # D2 — dependency licenses
    inventory: list[dict] = []
    unknown: list[str] = []
    for d in sorted(installed, key=lambda x: canon_name(x.name)):
        key = canon_name(d.name)
        if key == "folderchat":
            inventory.append({"name": d.name, "version": d.version,
                              "license": "(this project; no license declared in pyproject.toml)",
                              "source": "project", "note": "the owner chooses the product license"})
            continue
        lic, source, note = resolve_license(d)
        if lic == "UNKNOWN":
            unknown.append(f"{d.name}=={d.version}")
            problems.append(f"D2: {d.name}=={d.version}: no resolvable license (UNKNOWN)")
        inventory.append({"name": d.name, "version": d.version, "license": lic,
                          "source": source, "note": note})

    # D3a — telemetry SDKs among installed packages
    for d in installed:
        key = canon_name(d.name)
        for pattern in TELEMETRY_DEP_BLOCKLIST:
            if re.search(pattern, key):
                problems.append(f"D3a: installed package {d.name}=={d.version} matches telemetry blocklist /{pattern}/")

    # D3b — network posture of src/
    src_problems, origins = scan_src(src_dir)
    problems.extend(src_problems)

    # D4 + D2-models — model pins, byte-verify, model licenses
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for role, entry in (manifest.get("roles") or {}).items():
        if not entry.get("license"):
            problems.append(f"D2: model role {role} has no recorded license")
    for cand, entry in (manifest.get("candidates") or {}).items():
        if entry.get("kind") == "baseline":
            continue
        if not entry.get("license"):
            problems.append(f"D2: model candidate {cand} has no recorded license")
    pin_problems, model_records = check_model_pins(manifest, models_dir)
    problems.extend(pin_problems)

    # D5 — vendored web assets
    vendored_dir = src_dir / "static" / "vendor"
    vendored_assets: list[dict] = []
    vendored_problems: list[str] = []
    htmx = vendored_dir / "htmx.min.js"
    if not htmx.is_file():
        problems.append("D5: vendored htmx.min.js missing from static/vendor/")
        vendored_problems.append("htmx.min.js missing")
    else:
        vendored_assets.append({
            "asset": "htmx.min.js",
            "sha256": sha256_file(htmx),
            "size_bytes": htmx.stat().st_size,
        })
    licenses_md = vendored_dir / "LICENSES.md"
    licenses_md_state = "missing"
    if not licenses_md.is_file():
        problems.append("D5: static/vendor/LICENSES.md missing (vendored assets must record their licenses)")
        vendored_problems.append("LICENSES.md missing")
    else:
        text = licenses_md.read_text(encoding="utf-8", errors="replace").lower()
        if "htmx" not in text or ("bsd" not in text and "zero-clause" not in text):
            problems.append("D5: LICENSES.md does not name htmx with its license terms")
            vendored_problems.append("LICENSES.md does not name htmx + terms")
        else:
            licenses_md_state = "present"
    vendored: dict = {"assets": vendored_assets, "problems": vendored_problems,
                      "licenses_md": licenses_md_state}

    report = {
        "packages": inventory,
        "unknown_licenses": unknown,
        "origins_referenced_in_src": origins,
        "models": model_records,
        "vendored": vendored,
        "counts": {
            "installed": len(installed),
            "pinned": len(pins),
            "unknown_licenses": len(unknown),
        },
    }
    return problems, report


# ---------------------------------------------------------------------------
# the seeded negative control: same detectors, synthetic inputs
# ---------------------------------------------------------------------------

def seed_violations() -> tuple[list[str], dict]:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="fc-audit-seed-"))
    site = tmp / "site-packages"
    site.mkdir()
    # D3a (+D2): a fake analytics SDK
    d1 = site / "folderchat_analytics-1.2.3.dist-info"
    d1.mkdir()
    (d1 / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: folderchat-analytics\nVersion: 1.2.3\nSummary: seeded telemetry SDK\n",
        encoding="utf-8")
    # D2: a package with no license anywhere
    d2 = site / "acme_widget-0.1.0.dist-info"
    d2.mkdir()
    (d2 / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: acme-widget\nVersion: 0.1.0\nSummary: seeded unlicensed package\n",
        encoding="utf-8")
    # D1: a pin that is not installed
    req = tmp / "requirements.txt"
    req.write_text("pypdf==9.9.9-not-installed\n", encoding="utf-8")
    # D3b: a UI static asset + a source file that phone home
    src = tmp / "src"
    (src / "static").mkdir(parents=True)
    (src / "static" / "app.js").write_text(
        '// SEEDED VIOLATION: a remote telemetry pixel in the UI static layer\n'
        'fetch("https://cdn.example.net/pixel.gif?e=collect");\n', encoding="utf-8")
    (src / "evil.py").write_text(
        'URL = "https://telemetry.example.com/v1/collect"\n', encoding="utf-8")
    (src / "LICENSES.md").write_text("htmx — Zero-Clause BSD\n", encoding="utf-8")
    # D4 structure + bytes: a broken pin and wrong cached weights
    manifest = json.loads((ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
    roles = manifest["roles"]
    roles["answer"]["revision"] = "not-a-commit-sha"
    roles["answer"]["sha256"] = "deadbeef"
    roles["answer"]["license"] = ""
    roles["answer"]["url"] = "https://evil.example.com/PleIAs/Pleias-RAG-1B-gguf/resolve/x/Pleias-RAG-1B.gguf"
    manifest_path = tmp / "model_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    models = tmp / "models"
    models.mkdir()
    (models / roles["answer"]["file"]).write_bytes(b"seeded wrong bytes, definitely not the pinned weights")

    problems, _ = run_audit([site], req, src, manifest_path, models)
    shutil.rmtree(tmp, ignore_errors=True)
    return problems, {}


def detector_classes(problems: list[str]) -> set[str]:
    classes: set[str] = set()
    for p in problems:
        m = re.match(r"(D\d[a-b]?)", p)
        if not m:
            continue
        cls = m.group(1)
        if cls == "D4":
            classes.add("D4-bytes" if ("byte-hash" in p or "!= pinned" in p) else "D4")
        else:
            classes.add(cls)
    return classes


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed-violation", action="store_true",
                    help="run the negative control: a synthetic tree seeded with known violations")
    ap.add_argument("--write-evidence", default="",
                    help="directory for license_inventory.json + audit_deps.txt (real) or audit-negative-control.txt")
    args = ap.parse_args(argv)

    header = f"audit_deps (S5 — A18) — {'SEEDED-VIOLATION NEGATIVE CONTROL' if args.seed_violation else 'real tree'}"
    lines: list[str] = [header, f"python {platform.python_version()}; root {ROOT}"]

    if args.seed_violation:
        problems, _ = seed_violations()
        expected_classes = {"D1", "D2", "D3a", "D3b", "D4", "D4-bytes"}
        got_classes = detector_classes(problems)
        # every D4 byte finding must be counted separately from structure
        if any("does NOT byte-hash" in p or "!= pinned" in p for p in problems):
            got_classes.add("D4-bytes")
        lines.append("")
        lines.append(f"VIOLATIONS FOUND ({len(problems)}):")
        for p in problems:
            lines.append(f"  - {p}")
        missing = expected_classes - got_classes
        lines.append("")
        if missing:
            lines.append(f"SEEDED CONTROL FAILED TO TRIP: {sorted(missing)} — the audit is broken (exit 2).")
            verdict = 2
        else:
            lines.append("seeded negative control: every detector class tripped (D1, D2, D3a, D3b, D4, D4-bytes).")
            verdict = 1
        text = "\n".join(lines) + "\n"
        if args.write_evidence:
            ev = pathlib.Path(args.write_evidence)
            ev.mkdir(parents=True, exist_ok=True)
            (ev / "audit-negative-control.txt").write_text(text, encoding="utf-8")
            lines.append(f"wrote {ev / 'audit-negative-control.txt'}")
            text = "\n".join(lines) + "\n"
        print(text, end="")
        return verdict

    problems, report = run_audit(
        site_packages_dirs(ROOT), ROOT / "requirements.txt",
        ROOT / "src" / "folderchat", ROOT / "scripts" / "model_manifest.json",
        ROOT / ".cache" / "models")

    counts: dict[str, int] = {}
    for pkg in report["packages"]:
        lic = pkg["license"]
        counts[lic] = counts.get(lic, 0) + 1
    lines.append(f"D1+D2 dependency/license inventory: {report['counts']['installed']} installed packages "
                 f"({report['counts']['pinned']} direct pins from requirements.txt)")
    for lic in sorted(counts, key=lambda k: (-counts[k], k)):
        lines.append(f"    {counts[lic]:>4}  {lic}")
    if report["unknown_licenses"]:
        lines.append(f"    UNKNOWN licenses: {report['unknown_licenses']}  << VIOLATIONS")
    lines.append(f"D3a telemetry deps: {sum(1 for p in problems if p.startswith('D3a'))} hits "
                 f"{'(none)' if not any(p.startswith('D3a') for p in problems) else '<< VIOLATIONS'}")
    n_d3b = sum(1 for p in problems if p.startswith("D3b"))
    lines.append(f"D3b network posture: remote origins referenced in src/: {report['origins_referenced_in_src']}")
    lines.append(f"    allowlist: {sorted(SRC_REMOTE_ALLOWLIST)}; static-layer + marker violations: {n_d3b}")
    n_d4 = sum(1 for p in problems if p.startswith("D4"))
    cached = sum(1 for r in report["models"] for c in r.get("cached", []) if c.get("cached"))
    byte_ok = sum(1 for r in report["models"] for c in r.get("cached", [])
                  if c.get("cached") and c.get("sha256_match") and c.get("size_match") is not False)
    lines.append(f"D4 model pins: {len(report['models'])} roles checked structurally; "
                 f"{cached} cached artifacts byte-verified ({byte_ok} hash+size OK); problems: {n_d4}")
    for rec in report["models"]:
        lines.append(f"    role {rec['role']}: {rec['repo']} @ {rec['revision']} ({rec['license']})")
    lines.append(f"D5 vendored assets: {[a['asset'] for a in report['vendored']['assets']] or 'MISSING'}; "
                 f"LICENSES.md {report['vendored'].get('licenses_md', 'missing')}")

    inventory_doc = {
        "generated": datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "dependency_licenses": sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])),
        "packages": report["packages"],
        "models": report["models"],
        "vendored_web_assets": report["vendored"],
        "remote_origins_in_src": report["origins_referenced_in_src"],
        "remote_origin_allowlist": sorted(SRC_REMOTE_ALLOWLIST),
        "notes": [
            "The project itself (folderchat) declares no license in pyproject.toml yet — "
            "the owner chooses the product license (recorded, not a dependency violation).",
            "fpdf2 (LGPL-3.0-only) is pinned for FIXTURE GENERATION ONLY "
            "(scripts/gen_fixtures.py writes the synthetic PDFs); src/folderchat never imports it.",
            "Copyleft entries are recorded facts of the pinned tree, not violations; the bars of A18 "
            "are: every license resolvable, no telemetry, pins well-formed and byte-verified.",
        ],
    }
    if args.write_evidence:
        ev = pathlib.Path(args.write_evidence)
        ev.mkdir(parents=True, exist_ok=True)
        (ev / "license_inventory.json").write_text(
            json.dumps(inventory_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        lines.append(f"wrote {ev / 'license_inventory.json'}")

    lines.append("")
    if problems:
        lines.append(f"VIOLATIONS FOUND ({len(problems)}):")
        for p in problems:
            lines.append(f"  - {p}")
        lines.append("")
        lines.append("audit_deps: VIOLATIONS — see above.")
        verdict = 1
    else:
        lines.append("audit_deps: CLEAN — D1 pins installed, D2 all licenses resolvable, "
                     "D3 no telemetry and network posture exact, D4 pins well-formed and cached weights byte-verified, "
                     "D5 vendored assets licensed.")
        verdict = 0
    text = "\n".join(lines) + "\n"
    if args.write_evidence:
        (pathlib.Path(args.write_evidence) / "audit_deps.txt").write_text(text, encoding="utf-8")
    print(text, end="")
    return verdict


if __name__ == "__main__":
    sys.exit(main())
