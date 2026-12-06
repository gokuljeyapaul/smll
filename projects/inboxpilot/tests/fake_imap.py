"""A local, pure-Python IMAP4rev1 test server (the plan's D2/D6 fixtures line:
started by the tests, no containers or system packages), driven by the recorded
sanitized contract fixtures in fixtures/imap_contracts/ and exercised by the REAL
stdlib imaplib client - deterministic, offline, no real account, no credentials
(G3: the synthetic pair from the committed contract authenticates against this
server only).

Speaks enough IMAP for the S2 approval executor and the A10/A11 flows:
greeting, CAPABILITY, LOGIN, LIST, APPEND (the Drafts save path - D3), plus the
read side used to prove "found it in the Drafts folder": SELECT, STATUS, SEARCH,
FETCH (RFC822). Every command the client sends is recorded (normalized tags) so
the tests can prove "nothing touches the mailbox until approved": the log itself
is the negative control. Unknown commands answer BAD and are recorded too.
"""
from __future__ import annotations

import json
import pathlib
import socket
import threading

HERE = pathlib.Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
CONTRACTS = PROJECT_ROOT / "fixtures" / "imap_contracts"
CRLF = b"\r\n"


class FakeImapServer:
    """A threaded socket server speaking the contract's IMAP dialect."""

    def __init__(self, contracts_dir: pathlib.Path = CONTRACTS) -> None:
        self.contracts = pathlib.Path(contracts_dir)
        spec = json.loads((self.contracts / "server_responses.json").read_text(encoding="utf-8"))
        self.spec = spec
        self.credentials: dict[str, str] = spec["credentials"]
        self.folders: list[str] = list(spec["folders"])
        self.drafts_folder: str = str(spec["drafts_folder"])
        # the mailbox state: folder -> list of appended {"flags","internaldate","data"}
        self.mailboxes: dict[str, list[dict]] = {f: [] for f in self.folders}
        self.commands: list[str] = []          # normalized: tag stripped, upper-cased verb first
        self.raw_commands: list[str] = []      # the literal line as sent (tags kept)
        self.appends: list[dict] = []          # {"folder","flags","internaldate","data"}
        self._srv: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    # -- lifecycle ----------------------------------------------------------
    def start(self) -> FakeImapServer:
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(8)
        self.port = self._srv.getsockname()[1]
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._srv is not None:
            self._srv.close()
            self._srv = None
        self._thread = None

    def _accept_loop(self) -> None:
        assert self._srv is not None
        while True:
            try:
                conn, _ = self._srv.accept()
            except OSError:
                return  # closed -> shutdown
            threading.Thread(target=self._serve_client, args=(conn,), daemon=True).start()

    # -- the protocol -------------------------------------------------------
    def _serve_client(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(30)
            self._send(conn, self.spec["greeting"])
            authed = False
            buffer = b""
            while True:
                while CRLF not in buffer:
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    buffer += chunk
                line, buffer = buffer.split(CRLF, 1)
                if not line:
                    continue
                raw = line.decode("utf-8", "replace")
                self.raw_commands.append(raw)
                parts = raw.split(" ", 2)
                tag = parts[0]
                verb = (parts[1] if len(parts) > 1 else "").upper()
                rest = parts[2] if len(parts) > 2 else ""
                self.commands.append(self._normalize(raw))

                if verb == "LOGOUT":
                    self._send(conn, "* BYE inboxpilot contract server logging out")
                    self._send(conn, f"{tag} OK LOGOUT completed")
                    return
                if verb == "CAPABILITY":
                    self._send(conn, self.spec["capability"])
                    self._send(conn, f"{tag} OK CAPABILITY completed")
                    continue
                if verb == "NOOP":
                    self._send(conn, f"{tag} OK NOOP completed")
                    continue
                if verb == "LOGIN":
                    # imaplib quotes args only when they contain specials; parse
                    # tolerantly (the contract pair is committed space-free)
                    args = rest.replace('"', " ").split()
                    if len(args) >= 2 and args[:2] == [self.credentials["user"],
                                                     self.credentials["password"]]:
                        authed = True
                        self._send(conn, f"{tag} OK LOGIN completed")
                    else:
                        self._send(conn, f"{tag} NO LOGIN invalid credentials")
                    continue
                if not authed:
                    self._send(conn, f"{tag} NO not authenticated")
                    continue
                if verb == "LIST":
                    for f in self.folders:
                        self._send(conn, f'* LIST () "/" {f}')
                    self._send(conn, f"{tag} OK LIST completed")
                    continue
                if verb == "APPEND":
                    handled = self._handle_append(conn, tag, rest, buffer)
                    if handled is None:
                        return
                    buffer = handled
                    continue
                if verb in ("SELECT", "EXAMINE"):
                    folder = rest.strip().strip('"')
                    msgs = self.mailboxes.get(folder)
                    if msgs is None:
                        self._send(conn, f"{tag} NO no such mailbox")
                        continue
                    readonly = verb == "EXAMINE"
                    self._send(conn, f"* {len(msgs)} EXISTS")
                    self._send(conn, "* FLAGS (\\Draft \\Seen \\Answered)")
                    self._send(conn, "* OK [UIDVALIDITY 1] UIDs valid")
                    self._send(conn, f"* OK [UIDNEXT {len(msgs) + 1}] next uid")
                    access = "READ-ONLY" if readonly else "READ-WRITE"
                    self._send(conn, f"{tag} OK [{access}] {verb} completed")
                    continue
                if verb == "STATUS":
                    # STATUS "Drafts" (MESSAGES)
                    bits = rest.replace("(", " ").replace(")", " ").split()
                    folder = bits[0].strip('"')
                    msgs = self.mailboxes.get(folder)
                    if msgs is None:
                        self._send(conn, f"{tag} NO no such mailbox")
                        continue
                    wanted = [b for b in bits[1:] if b]
                    parts = []
                    for item in wanted:
                        key = item.upper()
                        if key == "MESSAGES":
                            parts.append(f"MESSAGES {len(msgs)}")
                        elif key == "UNSEEN":
                            unseen = sum(1 for m in msgs if "\\Seen" not in m["flags"])
                            parts.append(f"UNSEEN {unseen}")
                        elif key == "UIDNEXT":
                            parts.append(f"UIDNEXT {len(msgs) + 1}")
                    self._send(conn, f"* STATUS {folder} ({' '.join(parts)})")
                    self._send(conn, f"{tag} OK STATUS completed")
                    continue
                if verb == "SEARCH":
                    msgs = self.mailboxes.get(self._selected_default(rest))
                    ids = " ".join(str(i) for i in range(1, len(msgs) + 1)) if msgs is not None else ""
                    self._send(conn, f"* SEARCH {ids}".rstrip())
                    self._send(conn, f"{tag} OK SEARCH completed")
                    continue
                if verb == "FETCH":
                    ok = self._handle_fetch(conn, tag, rest)
                    if ok is False:
                        self._send(conn, f"{tag} BAD FETCH not supported here")
                    continue
                self._send(conn, f"{tag} BAD unsupported command {verb}")
        except OSError:
            return
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _selected_default(self, rest: str) -> str:
        """SEARCH/FETCH run against the folder named in the command if present,
        else the Drafts folder (the only one the S2 flows SELECT)."""
        for folder in self.folders:
            if folder in rest:
                return folder
        return self.drafts_folder

    def _handle_append(self, conn: socket.socket, tag: str, rest: str, buffer: bytes) -> bytes | None:
        # APPEND "Drafts" (\Draft) "07-Dec-2026 09:30:00 +0000" {N}
        folder, flags, internaldate, size = self._parse_append(rest)
        if folder not in self.folders:
            self._send(conn, f"{tag} NO [TRYCREATE] no such mailbox")
            return buffer
        self._send(conn, "+ Ready for literal data")
        data = b""
        while len(data) < size:
            if buffer:
                take = min(size - len(data), len(buffer))
                data += buffer[:take]
                buffer = buffer[take:]
                continue
            chunk = conn.recv(4096)
            if not chunk:
                return None
            data += chunk
        # the literal is followed by CRLF from the client
        while len(buffer) < 2:
            chunk = conn.recv(4096)
            if not chunk:
                return None
            buffer += chunk
        buffer = buffer[2:]
        self.mailboxes[folder].append({"flags": flags, "internaldate": internaldate, "data": data})
        self.appends.append({"folder": folder, "flags": flags,
                             "internaldate": internaldate, "data": data})
        self._send(conn, f"{tag} OK {self.spec['append_ok']}")
        return buffer

    def _parse_append(self, rest: str) -> tuple[str, list[str], str, int]:
        folder = rest.split(" ", 1)[0].strip('"') if rest else ""
        flags: list[str] = []
        internaldate = ""
        import re

        m = re.search(r"\(([^)]*)\)", rest)
        if m:
            flags = [f.strip() for f in m.group(1).split() if f.strip()]
        m = re.search(r'"([^"]+)"', rest)
        if m:
            internaldate = m.group(1)
        m = re.search(r"\{(\d+)\+?\}", rest)
        size = int(m.group(1)) if m else 0
        return folder, flags, internaldate, size

    def _handle_fetch(self, conn: socket.socket, tag: str, rest: str) -> bool:
        import re

        folder = self._selected_default(rest)
        msgs = self.mailboxes.get(folder)
        if msgs is None:
            return False
        m = re.match(r"(\d+)(?::(\d+))?", rest.strip().split(" ")[0])
        if not m:
            return False
        seqs = [int(m.group(1))]
        if m.group(2):
            seqs = list(range(int(m.group(1)), min(int(m.group(2)), len(msgs)) + 1))
        for seq in seqs:
            if not 1 <= seq <= len(msgs):
                continue
            data = msgs[seq - 1]["data"]
            literal = f"* {seq} FETCH (RFC822 {{{len(data)}}}".encode() + CRLF
            self._send_raw(conn, literal)
            self._send_raw(conn, data)
            self._send(conn, ")")
        self._send(conn, f"{tag} OK FETCH completed")
        return True

    def _send(self, conn: socket.socket, line: str) -> None:
        self._send_raw(conn, line.encode() + CRLF)

    @staticmethod
    def _send_raw(conn: socket.socket, blob: bytes) -> None:
        conn.sendall(blob)

    @staticmethod
    def _normalize(raw: str) -> str:
        parts = raw.split(" ", 1)
        return parts[1] if len(parts) > 1 else raw

    # -- assertion helpers ----------------------------------------------------
    def drafts(self) -> list[dict]:
        return self.mailboxes[self.drafts_folder]

    def reset_log(self) -> None:
        self.commands.clear()
        self.raw_commands.clear()


CONTRACT_CREDENTIALS = json.loads(
    (CONTRACTS / "server_responses.json").read_text(encoding="utf-8"))["credentials"]
