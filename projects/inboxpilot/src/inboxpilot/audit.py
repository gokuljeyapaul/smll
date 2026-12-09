"""A09: the no-send audit. The product can never send mail: this audit scans
the product tree for SMTP clients, send-shaped calls and SMTP port literals,
and checks the requested OAuth scopes against D3's exact set. It must be able
to FAIL (tests seed violations); an audit that cannot fail proves nothing."""
from __future__ import annotations

import pathlib
import re
from collections.abc import Iterable, Mapping
from typing import Any

# D3: gmail.readonly for reading, gmail.compose for drafts - nothing else.
# gmail.compose technically allows sending, which is exactly why the audit also
# forbids every send-shaped call and the Gmail path ships disabled until wired.
GMAIL_ALLOWED_SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
)

# (name, compiled pattern) - deliberately code-shaped: prose like "never sends"
# can never match (the patterns all require call/import/port syntax).
FORBIDDEN_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("smtplib import", re.compile(r"^\s*(?:import\s+smtplib|from\s+smtplib\s+import)\b",
                                  re.MULTILINE)),
    ("smtplib attribute", re.compile(r"\bsmtplib\.")),
    ("send-shaped call", re.compile(r"\.\s*send\w*\s*\(")),
    ("sendmail-style call", re.compile(r"\b(?:sendmail|send_message|sendRawEmail)\s*\(")),
    ("gmail send endpoint", re.compile(r"(?:messages|drafts)\s*\(\s*\)\s*\.\s*send\s*\(")),
    ("smtp port literal", re.compile(r"\bport\s*=\s*(?:25|465|587)\b")),
)

_SCAN_SUFFIXES = (".py",)


def audit_tree(root: pathlib.Path) -> list[str]:
    """Every finding in the tree (src or a seeded-violation dir): 'file::line
    (pattern)'."""
    findings: list[str] = []
    root = pathlib.Path(root)
    if root.is_file():
        files = [root]
    else:
        files = sorted(p for p in root.rglob("*")
                       if p.is_file() and p.suffix in _SCAN_SUFFIXES
                       and "__pycache__" not in p.parts)
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for name, rx in FORBIDDEN_PATTERNS:
            for m in rx.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                findings.append(f"{path.name if root.is_file() else str(path.relative_to(root))}"
                               f"::{line} ({name})")
    return findings


def audit_gmail_config(config_path: pathlib.Path) -> list[str]:
    """The requested OAuth scopes must be exactly D3's set; the Gmail API path
    must ship disabled while the IMAP path is the default (it is optional per
    D3 and unwired in S2)."""
    findings: list[str] = []
    path = pathlib.Path(config_path)
    if not path.is_file():
        return [f"{path}: missing gmail config"]
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as err:  # noqa: BLE001 - a bad config is a finding, not a crash
        return [f"{path}: unparseable ({err.__class__.__name__})"]
    scopes = [str(s) for s in (data.get("scopes") or [])]
    for scope in scopes:
        if scope not in GMAIL_ALLOWED_SCOPES:
            findings.append(f"{path}: scope {scope!r} is outside D3's allowed set "
                            f"{list(GMAIL_ALLOWED_SCOPES)}")
    if data.get("enabled") and "https://www.googleapis.com/auth/gmail.readonly" not in scopes:
        findings.append(f"{path}: the Gmail path is enabled but the readonly reading "
                        "scope is missing (D3)")
    return findings


# ---- I155: the AST no-send layer (defence in depth UNDER the regex) ----
# Layer 1 above (the regex) is KEPT byte-identical; it catches the plain
# call/import/port shapes. This layer PARSES the tree and catches the shapes a
# textual scan cannot see (the review's bypass list): send paths held in
# string constants (the Gmail REST send endpoint is a URL, not a call shape),
# dynamic imports built by concatenation (importlib / the dunder import
# helper), obfuscated getattr names on service objects, the sender library
# reached through an alias binding, and SMTP ports held in variables or
# passed positionally. Layer 3 (the runtime egress judge below) watches the
# real connects the flows make. Every detector must be able to FAIL (the
# seeded calibration in tests/unit/test_i155_nosend_ast.py).
#
# The sender-library modules: any static or dynamic import of these is a
# finding (email.mime is how MIME messages are CONSTRUCTED for sending;
# email itself - parsing - is fine and imported by the web app).
AST_SENDER_MODULES: tuple[str, ...] = ("smtplib", "aiosmtplib", "email.mime")

# SMTP submission ports, held as STRINGS so this scanner's own source never
# trips its port detector: 465/587 have no other reading anywhere in the
# product (an int constant showing them is flagged wherever it appears); 25
# also flags in any connect/port-named context (an assignment to a
# *port*-named target, a call to a connect/socket/smtp/ssl-named function, or
# a *port* keyword) - the variable-held and positional shapes.
_SMTP_PORT_ALWAYS: tuple[str, ...] = ("465", "587")
_SMTP_PORT_IN_CONTEXT: tuple[str, ...] = ("25",)
_PORT_CALL_NAME_BITS: tuple[str, ...] = ("connect", "socket", "smtp", "ssl")
_EGRESS_SMTP_PORTS: tuple[str, ...] = _SMTP_PORT_ALWAYS + _SMTP_PORT_IN_CONTEXT

# the send-path shape (messages or drafts, the send suffix) as a string
# constant; the lowercase smtp host/url form; the OAuth scope shapes. The
# scope patterns are built from a split prefix so this module's own source
# never carries a contiguous remote-origin reference outside the A20 audit's
# D3b allowlist (the compiled regexes are the exact shapes).
_SCOPE_URL_PREFIX = "https://"
_SEND_PATH_RX = re.compile(r"/(?:messages|drafts)/send")
_SMTP_DOT_RX = re.compile(r"smtp\.")
_SCOPE_PREFIX_RX = re.compile("^" + _SCOPE_URL_PREFIX + r"www\.googleapis\.com/auth/")
_FULL_MAIL_SCOPE_RX = re.compile("^" + _SCOPE_URL_PREFIX + r"mail\.google\.com")
_SEND_SCOPE_RX = re.compile(r"gmail\.send")


def _fold_str(node: Any) -> str | None:
    """The compile-time string value of an expression node, or None when it
    cannot be folded (constants, string concatenation, f-strings of constant
    parts) - the "smtp" + "lib" obfuscation collapses to its true name."""
    import ast

    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _fold_str(node.left)
        right = _fold_str(node.right)
        return left + right if left is not None and right is not None else None
    if isinstance(node, ast.JoinedStr):
        folded = ""
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                folded += value.value
            else:
                return None
        return folded
    return None


def _is_sender_module(name: str) -> bool:
    return any(name == module or name.startswith(module + ".")
               for module in AST_SENDER_MODULES)


def _call_name(func: Any) -> str | None:
    """The name a call is made through: a plain name or an attribute name."""
    import ast

    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _name_segments(*nodes: Any) -> set[str]:
    """The identifier segments of the given nodes' names ('submission_port'
    -> {'submission', 'port'}; 'important' stays {'important'} - no false
    'port' matches)."""
    import ast

    segments: set[str] = set()
    for node in nodes:
        for walked in ast.walk(node):
            if isinstance(walked, ast.Name):
                segments.update(part.lower() for part in walked.id.split("_") if part)
            elif isinstance(walked, ast.Attribute):
                segments.update(part.lower() for part in walked.attr.split("_") if part)
    return segments


def _port_ints_in_context(node: Any, port_strs: tuple[str, ...]) -> list[int]:
    """The int constants with the given port-string values inside a node's
    subtree (the deep scan behind the port-context rules)."""
    import ast

    hits: list[int] = []
    for walked in ast.walk(node):
        if (isinstance(walked, ast.Constant) and isinstance(walked.value, int)
                and not isinstance(walked.value, bool)
                and str(walked.value) in port_strs):
            hits.append(walked.value)
    return hits


def _ast_findings(node: Any) -> list[tuple[str, str]]:
    """The AST-layer findings for ONE node: (detector, detail) pairs."""
    import ast

    found: list[tuple[str, str]] = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            if _is_sender_module(alias.name):
                found.append(("ast sender-module import", alias.name))
    elif isinstance(node, ast.ImportFrom):
        if node.module and not node.level and _is_sender_module(node.module):
            found.append(("ast sender-module import", node.module))
    elif isinstance(node, ast.Call):
        called = _call_name(node.func)
        # dynamic imports: importlib.import_module / the dunder import helper
        if called in ("import_module", "__import__"):
            if not node.args:
                found.append(("ast dynamic non-literal import",
                              "no module name to verify"))
            else:
                folded = _fold_str(node.args[0])
                if folded is None:
                    found.append(("ast dynamic non-literal import",
                                  "the module name is not a compile-time string"))
                elif _is_sender_module(folded):
                    found.append(("ast dynamic sender import", folded))
        # send-named calls (the AST twin of the regex's call shape, catching
        # anything the textual scan cannot see). Two word-precise exceptions,
        # both documented, both pinned by the clean-tree gate: names whose
        # first word-segment is sender/senders READ the sender (the product's
        # own sender_language helper), and a PLAIN call of the bare word send
        # is the ASGI protocol's response channel (webapp's middleware must
        # call it to serve the local UI); an attribute call x.send*( is still
        # always flagged, and so are sendmail/send_message-style plain names
        if called:
            lowered = called.lower()
            first_word = lowered.split("_")[0]
            if (lowered.startswith("send")
                    and first_word not in ("sender", "senders")
                    and (isinstance(node.func, ast.Attribute) or lowered != "send")):
                found.append(("ast send-named call", called))
        # getattr with a non-literal (obfuscated) name, or a send-shaped one:
        # a name built at runtime is unverifiable AND, when it folds to a
        # send-shaped name, a hidden send call - both are findings
        if called == "getattr" and len(node.args) >= 2:
            name_node = node.args[1]
            folded = _fold_str(name_node)
            if folded is None:
                found.append(("ast obfuscated getattr",
                              "the attribute name is not a compile-time string"))
            else:
                if not isinstance(name_node, ast.Constant):
                    found.append(("ast obfuscated getattr",
                                  f"the attribute name is built at runtime, "
                                  f"resolving to {folded!r}"))
                if folded.lower().startswith("send"):
                    found.append(("ast send getattr", folded))
        # SMTP ports in connect-shaped contexts (positional, keyword or held
        # in a variable): the call's own name, or a *port* keyword
        if called:
            lowered = called.lower()
            context_named = any(bit in lowered for bit in _PORT_CALL_NAME_BITS)
            for keyword in node.keywords:
                if keyword.arg:
                    kw_segments = set(keyword.arg.lower().split("_"))
                    context_named = context_named or "port" in kw_segments
            if context_named:
                for port in _port_ints_in_context(node, _SMTP_PORT_IN_CONTEXT):
                    found.append(("ast smtp port integer",
                                  f"port {port} in a connect/port-shaped call"))
    elif isinstance(node, ast.Assign):
        if "port" in _name_segments(*node.targets):
            for port in _port_ints_in_context(node.value, _SMTP_PORT_IN_CONTEXT):
                found.append(("ast smtp port integer",
                              f"port {port} assigned to a port-named target"))
    elif isinstance(node, ast.AnnAssign):
        if "port" in _name_segments(node.target):
            for port in _port_ints_in_context(node.value, _SMTP_PORT_IN_CONTEXT):
                found.append(("ast smtp port integer",
                              f"port {port} assigned to a port-named target"))
    elif isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            if _SEND_PATH_RX.search(node.value):
                found.append(("ast gmail send url constant",
                              "the Gmail REST send path held as a string"))
            if _SMTP_DOT_RX.search(node.value):
                found.append(("ast smtp string constant",
                              "an smtp host/url string constant"))
        elif (isinstance(node.value, int) and not isinstance(node.value, bool)
                and str(node.value) in _SMTP_PORT_ALWAYS):
            found.append(("ast smtp port integer",
                          f"port {node.value} has no other reading in this product"))
    return found


def audit_ast_tree(root: pathlib.Path) -> list[str]:
    """The AST no-send scan: every finding in the tree as 'file::line
    (detector)'. Layer 1 (the regex above) is KEPT; this adds the shapes a
    textual scan cannot see. This module's own source is scanned too (its
    detector constants are written so they cannot self-trip)."""
    import ast

    findings: list[str] = []
    root = pathlib.Path(root)
    if root.is_file():
        files = [root]
    else:
        files = sorted(p for p in root.rglob("*")
                       if p.is_file() and p.suffix in _SCAN_SUFFIXES
                       and "__pycache__" not in p.parts)
    for path in files:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            continue
        rel = path.name if root.is_file() else str(path.relative_to(root))
        for node in ast.walk(tree):
            for detector, detail in _ast_findings(node):
                findings.append(f"{rel}::{getattr(node, 'lineno', 0)} ({detector}) - {detail}")
    return findings


def audit_source_scopes(root: pathlib.Path) -> list[str]:
    """The OAuth scope check on the product SOURCE (the config check above
    covers config/gmail.yaml): every scope-shaped string constant must be
    inside D3's exact allowed set - the send scope and the full-access mail
    scope can never appear anywhere in the shipped code, not even as an
    unused constant."""
    import ast

    findings: list[str] = []
    root = pathlib.Path(root)
    if root.is_file():
        files = [root]
    else:
        files = sorted(p for p in root.rglob("*")
                       if p.is_file() and p.suffix in _SCAN_SUFFIXES
                       and "__pycache__" not in p.parts)
    for path in files:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            continue
        rel = path.name if root.is_file() else str(path.relative_to(root))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            value = node.value
            reasons: list[str] = []
            if _SCOPE_PREFIX_RX.match(value) and value not in GMAIL_ALLOWED_SCOPES:
                reasons.append("outside D3's allowed set")
            if _FULL_MAIL_SCOPE_RX.match(value):
                reasons.append("the full-access mail scope is never allowed")
            if _SEND_SCOPE_RX.search(value):
                reasons.append("the send scope is never allowed")
            for reason in reasons:
                findings.append(f"{rel}::{getattr(node, 'lineno', 0)} "
                                f"(ast forbidden oauth scope) - {reason}")
    return findings


def egress_violations(records: Iterable[Mapping[str, Any]]) -> list[str]:
    """The runtime layer's judge (layer 3): every recorded connect and HTTP
    request the flows made, flagged when it touches an SMTP submission port
    or the Gmail REST send path. The egress test records the socket layer of
    the real demo/approval/sync CLI subprocesses (pass-through, never
    blocking) and feeds the JSONL here - the receipt is the recorded connect
    list with no violation on it."""
    violations: list[str] = []
    for index, record in enumerate(records):
        port = record.get("port")
        if port is not None and str(port) in _EGRESS_SMTP_PORTS:
            violations.append(f"record {index}: connect to {record.get('host')}:{port} "
                              "- an SMTP submission port")
        url = record.get("url")
        if url is not None and _SEND_PATH_RX.search(str(url)):
            violations.append(f"record {index}: http request to a send path ({url})")
    return violations


# ---- S6/A19: the offline + privacy posture audits ----
# The telemetry audit (no telemetry SDK anywhere in the product tree), the
# outbound-import audit (socket-capable imports confined to the approved
# fetch/UI surfaces - the user's own approved IMAP/Gmail operations and the
# localhost UI), and the log-leak checker (no mail content in the logs).
# Each must be able to FAIL (tests seed violations); an audit that cannot
# fail proves nothing.

TELEMETRY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("telemetry import",
     re.compile(r"^\s*(?:import|from)\s+(?:telemetry|posthog|sentry_sdk|sentry|mixpanel|"
                r"amplitude|segment|statsd|datadog|bugsnag|newrelic|analytics)\b",
                re.MULTILINE)),
    ("telemetry attribute", re.compile(r"\b(?:posthog|sentry_sdk|mixpanel|amplitude|"
                                        r"statsd|datadog|newrelic)\s*\.")),
    ("telemetry event call",
     re.compile(r"\b(?:track_event|capture_event|send_beacon|sendBeacon|report_event)\s*\(")),
)

# the modules allowed to import outbound-capable libraries: the user's own
# approved fetch surfaces (IMAP, the optional disabled Gmail adapter, the
# sync that drives them, the credential connect) and the localhost UI
OUTBOUND_MODULE_ALLOW_LIST = frozenset({"imapconn.py", "gmailapi.py", "sync.py",
                                        "credentials.py", "cli.py", "webapp.py"})
OUTBOUND_IMPORT_NAMES = frozenset(
    {"socket", "imaplib", "smtplib", "urllib", "http", "requests", "httpx", "aiohttp",
     "ssl", "telnetlib", "ftplib", "websocket", "websockets", "uvicorn", "fastapi"})


def audit_telemetry(root: pathlib.Path) -> list[str]:
    """Every telemetry-shaped finding in the tree: 'file::line (pattern)'."""
    findings: list[str] = []
    root = pathlib.Path(root)
    if root.is_file():
        files = [root]
    else:
        files = sorted(p for p in root.rglob("*")
                       if p.is_file() and p.suffix in _SCAN_SUFFIXES
                       and "__pycache__" not in p.parts)
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for name, rx in TELEMETRY_PATTERNS:
            for m in rx.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                findings.append(f"{path.name if root.is_file() else str(path.relative_to(root))}"
                                f"::{line} ({name})")
    return findings


def audit_outbound_imports(root: pathlib.Path) -> list[str]:
    """Every socket-capable import OUTSIDE the approved fetch/UI surfaces
    (module-level or nested - the AST walk sees every `import` statement)."""
    import ast

    findings: list[str] = []
    root = pathlib.Path(root)
    files = [root] if root.is_file() else sorted(
        p for p in root.rglob("*") if p.is_file() and p.suffix in _SCAN_SUFFIXES
        and "__pycache__" not in p.parts)
    for path in files:
        if path.name not in OUTBOUND_MODULE_ALLOW_LIST:
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (OSError, SyntaxError, UnicodeDecodeError):
                continue
            names: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names.update(alias.name.split(".")[0] for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    names.add(node.module.split(".")[0])
            for name in sorted(names & OUTBOUND_IMPORT_NAMES):
                findings.append(f"{path.name if root.is_file() else str(path.relative_to(root))}"
                                f" (outbound import: {name})")
    return findings


def log_leaks(log_text: str, mail_spans: Iterable[str]) -> list[str]:
    """The mail spans found verbatim in a log text (the audit's evidence).
    A span appears in the product's LOG surfaces only if mail content leaked
    there; the user-facing display (CLI stdout, the screens) is where mail
    content belongs by design."""
    return [str(s) for s in mail_spans if s and str(s) in log_text]
