"""A local, pure-Python IMAP4rev1 test server (the plan's D2/D6 fixtures line:
started by the tests, no containers or system packages), driven by the recorded
sanitized contract fixtures in fixtures/imap_contracts/ and exercised by the REAL
stdlib imaplib client - deterministic, offline, no real account, no credentials
(G3: the synthetic pair from the committed contract authenticates against this
server only).

S2 spoke the drafts-save dialect: greeting, CAPABILITY, LOGIN, LIST, APPEND (the
Drafts save path - D3), plus the read side used to prove "found it in the Drafts
folder": SELECT, STATUS, SEARCH, FETCH (RFC822).

S3 extends it into a real mailbox for the sync + executor contracts (A13/A14):
per-message UIDs, per-folder UIDVALIDITY (mutable between connections to
simulate the reset), EXAMINE (read-only select), STATUS (UIDVALIDITY/UIDNEXT),
UID SEARCH, UID FETCH with BODY.PEEK vs BODY semantics (a PEEK never sets
\\Seen - a non-PEEK BODY[] does, so the PEEK proof is real), UID STORE
(+FLAGS/-FLAGS, logged), UID MOVE (RFC 6851 shape with COPYUID + EXPUNGE).
Every command the client sends is recorded (normalized tags) so the tests can
prove "reads never STORE" and "nothing touches the mailbox until approved": the
log itself is the negative control. Unknown commands answer BAD and are
recorded too. `drop_next_n` closes the first N accepted connections before the
greeting (bounded-retry/backoff contracts); message mutation helpers let tests
simulate arrivals, moves, flag edits, expunges and UIDVALIDITY resets.

I151 (issue #151) adds an OPTIONAL TLS mode: ``start(tls_certfile=...)`` wraps
every accepted connection with that certificate before the greeting (the IMAPS
shape), so the TLS-verification proofs run against the same contract dialect.
The plaintext shape every existing fixture uses is unchanged (loopback,
``ssl=False``) - the product's loopback allowance keeps them working.
"""
from __future__ import annotations

import json
import pathlib
import re
import socket
import ssl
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
        # the mailbox state: folder -> list of {uid, flags, internaldate, data, msgid}
        self.mailboxes: dict[str, list[dict]] = {f: [] for f in self.folders}
        self.uidvalidity: dict[str, str] = {f: "1" for f in self.folders}
        self.next_uid: dict[str, int] = {f: 1 for f in self.folders}
        self.commands: list[str] = []          # normalized: tag stripped
        self.raw_commands: list[str] = []       # the literal line as sent (tags kept)
        self.appends: list[dict] = []          # {"folder","flags","internaldate","data"}
        self.stores: list[str] = []            # every STORE command (the read-side control)
        self.moves: list[dict] = []            # {"src","uid","dst","dst_uid"}
        self.uid_fetches: list[str] = []       # raw UID FETCH lines (the BODY.PEEK proof)
        self.drop_next_n = 0                   # close this many connections pre-greeting
        self._srv: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._tls_ctx: ssl.SSLContext | None = None
        self.port = 0

    # -- lifecycle ----------------------------------------------------------
    def start(self, tls_certfile: str | None = None,
              tls_keyfile: str | None = None) -> FakeImapServer:
        """Start listening on 127.0.0.1 (an ephemeral port). With
        ``tls_certfile`` the server speaks IMAPS: every accepted connection is
        wrapped with that certificate (cert+key may live in one PEM; the key
        may also ride separately via ``tls_keyfile``) BEFORE the greeting, so
        a client that does not verify certificates still logs in - the I151
        proofs' premise. Without it the server is the plaintext shape every
        existing fixture speaks (loopback, ssl=False)."""
        if tls_certfile:
            self._tls_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self._tls_ctx.load_cert_chain(tls_certfile, tls_keyfile)
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(8)
        self.port = self._srv.getsockname()[1]
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        srv, self._srv = self._srv, None
        if srv is not None:
            srv.close()
        self._thread = None

    def _accept_loop(self) -> None:
        # capture the socket ONCE: stop() nulls self._srv while this loop may
        # be between the liveness check and accept() (a latent AttributeError
        # race the I151 two-servers-per-test shape exposed)
        srv = self._srv
        assert srv is not None
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return  # closed -> shutdown
            if self.drop_next_n > 0:
                # bounded-retry contract: accept then drop before the greeting
                self.drop_next_n -= 1
                try:
                    conn.close()
                except OSError:
                    pass
                continue
            if self._tls_ctx is not None:
                # the I151 IMAPS shape: the handshake runs BEFORE the greeting.
                # A client that never sends a ClientHello must not hold the
                # thread forever - the 10s handshake timeout fails it fast.
                try:
                    conn.settimeout(10)
                    conn = self._tls_ctx.wrap_socket(conn, server_side=True)
                except (OSError, ssl.SSLError):
                    try:
                        conn.close()
                    except OSError:
                        pass
                    continue
            threading.Thread(target=self._serve_client, args=(conn,), daemon=True).start()

    # -- mailbox mutation helpers (tests simulate the account's other clients) --
    def _next_uid(self, folder: str) -> int:
        # I152: a folder that appears at runtime (a test simulating the admin
        # creating the archive destination) starts its uid sequence at 1 -
        # the dict grows with the folder list, never a KeyError
        uid = self.next_uid.setdefault(folder, 1)
        self.next_uid[folder] = uid + 1
        return uid

    def add_message(self, folder: str, raw: bytes, flags: list[str] | None = None,
                    internaldate: str = "07-Dec-2026 09:00:00 +0000") -> int:
        """A new message arrives on the account (returns its UID)."""
        uid = self._next_uid(folder)
        msgid = ""
        m = re.search(rb"Message-ID:\s*<([^>]+)>", raw, re.IGNORECASE)
        if m:
            msgid = f"<{m.group(1).decode('utf-8', 'replace')}>"
        self.mailboxes[folder].append({"uid": uid, "flags": list(flags or []),
                                       "internaldate": internaldate,
                                       "data": raw, "msgid": msgid})
        return uid

    def load_corpus(self, corpus_path: pathlib.Path) -> dict[str, int]:
        """Load the committed sanitized corpus (fixtures/imap_contracts/)."""
        corpus = json.loads(pathlib.Path(corpus_path).read_text(encoding="utf-8"))
        loaded: dict[str, int] = {}
        for entry in corpus["messages"]:
            uid = self.add_message(entry["folder"], entry["raw"].encode("utf-8"),
                                  list(entry.get("flags", [])),
                                  entry.get("internaldate", "07-Dec-2026 09:00:00 +0000"))
            loaded[entry["folder"]] = max(loaded.get(entry["folder"], 0), uid)
        return loaded

    def move_message(self, folder: str, uid: int, dest: str) -> int | None:
        """Another client moves a message between folders (a new UID in dest)."""
        msgs = self.mailboxes.get(folder, [])
        for i, m in enumerate(msgs):
            if m["uid"] == uid:
                m = msgs.pop(i)
                dst_uid = self._next_uid(dest)
                m["uid"] = dst_uid
                self.mailboxes.setdefault(dest, []).append(m)
                return dst_uid
        return None

    def delete_message(self, folder: str, uid: int) -> bool:
        """Another client expunges a message (it vanishes from the mailbox)."""
        msgs = self.mailboxes.get(folder, [])
        for i, m in enumerate(msgs):
            if m["uid"] == uid:
                msgs.pop(i)
                return True
        return False

    def set_flags(self, folder: str, uid: int, flags: list[str]) -> bool:
        for m in self.mailboxes.get(folder, []):
            if m["uid"] == uid:
                m["flags"] = list(flags)
                return True
        return False

    def flags_of(self, folder: str, uid: int) -> list[str] | None:
        for m in self.mailboxes.get(folder, []):
            if m["uid"] == uid:
                return list(m["flags"])
        return None

    def set_uidvalidity(self, folder: str, value: str) -> None:
        """The folder's UIDs get reset (A13's UIDVALIDITY change contract)."""
        self.uidvalidity[folder] = value

    def messages_in(self, folder: str) -> list[dict]:
        return self.mailboxes.get(folder, [])

    # -- the protocol -------------------------------------------------------
    def _serve_client(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(30)
            self._send(conn, self.spec["greeting"])
            authed = False
            selected: str | None = None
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
                if verb == "UID":
                    self.commands.pop()
                    self.commands.append(self._normalize_uid(raw))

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
                    selected = folder
                    readonly = verb == "EXAMINE"
                    self._send(conn, f"* {len(msgs)} EXISTS")
                    self._send(conn, "* FLAGS (\\Draft \\Seen \\Answered)")
                    self._send(conn, f"* OK [UIDVALIDITY {self.uidvalidity[folder]}] UIDs valid")
                    self._send(conn, f"* OK [UIDNEXT {self.next_uid[folder]}] next uid")
                    access = "READ-ONLY" if readonly else "READ-WRITE"
                    self._send(conn, f"{tag} OK [{access}] {verb} completed")
                    continue
                if verb == "STATUS":
                    # STATUS "INBOX" (UIDVALIDITY UIDNEXT MESSAGES UNSEEN)
                    bits = rest.replace("(", " ").replace(")", " ").split()
                    folder = bits[0].strip('"') if bits else ""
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
                            parts.append(f"UIDNEXT {self.next_uid[folder]}")
                        elif key == "UIDVALIDITY":
                            parts.append(f"UIDVALIDITY {self.uidvalidity[folder]}")
                    self._send(conn, f"* STATUS {folder} ({' '.join(parts)})")
                    self._send(conn, f"{tag} OK STATUS completed")
                    continue
                if verb == "SEARCH":
                    msgs = self.mailboxes.get(selected or self._selected_default(rest))
                    ids = " ".join(str(i) for i in range(1, len(msgs) + 1)) if msgs is not None else ""
                    self._send(conn, f"* SEARCH {ids}".rstrip())
                    self._send(conn, f"{tag} OK SEARCH completed")
                    continue
                if verb == "UID":
                    sub = (raw.split(" ", 2)[2] if raw.count(" ") >= 2 else "").split(" ", 1)
                    sub_verb = sub[0].upper()
                    sub_rest = sub[1] if len(sub) > 1 else ""
                    if sub_verb == "SEARCH":
                        msgs = self.mailboxes.get(selected or self._selected_default(sub_rest))
                        ids = " ".join(str(m["uid"]) for m in msgs) if msgs is not None else ""
                        self._send(conn, f"* SEARCH {ids}".rstrip())
                        self._send(conn, f"{tag} OK UID SEARCH completed")
                        continue
                    if sub_verb == "FETCH":
                        ok = self._handle_uid_fetch(conn, tag, sub_rest, selected)
                        if ok is False:
                            self._send(conn, f"{tag} BAD UID FETCH not supported here")
                        continue
                    if sub_verb == "STORE":
                        ok = self._handle_uid_store(conn, tag, sub_rest, selected)
                        if ok is False:
                            self._send(conn, f"{tag} BAD UID STORE not supported here")
                        continue
                    if sub_verb == "MOVE":
                        ok = self._handle_uid_move(conn, tag, sub_rest, selected)
                        if ok is False:
                            self._send(conn, f"{tag} BAD UID MOVE not supported here")
                        continue
                    self._send(conn, f"{tag} BAD unsupported UID subcommand {sub_verb}")
                    continue
                if verb == "STORE":
                    # a plain (non-UID) STORE is still served: seq-based
                    ok = self._handle_seq_store(conn, tag, rest, selected)
                    if ok is False:
                        self._send(conn, f"{tag} BAD STORE not supported here")
                    continue
                if verb == "FETCH":
                    ok = self._handle_fetch(conn, tag, rest, selected)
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
        else the Drafts folder (the S2 flows SELECT Drafts before searching)."""
        for folder in self.folders:
            if folder in rest:
                return folder
        return self.drafts_folder

    def _seq_of_uid(self, folder: str, uid: int) -> int | None:
        for i, m in enumerate(self.mailboxes.get(folder, []), start=1):
            if m["uid"] == uid:
                return i
        return None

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
        uid = self._next_uid(folder)
        msgid = ""
        m = re.search(rb"Message-ID:\s*<([^>]+)>", data, re.IGNORECASE)
        if m:
            msgid = f"<{m.group(1).decode('utf-8', 'replace')}>"
        self.mailboxes[folder].append({"uid": uid, "flags": flags, "internaldate": internaldate,
                                       "data": data, "msgid": msgid})
        self.appends.append({"folder": folder, "flags": flags,
                             "internaldate": internaldate, "data": data})
        self._send(conn, f"{tag} OK {self.spec['append_ok']}")
        return buffer

    def _parse_append(self, rest: str) -> tuple[str, list[str], str, int]:
        folder = rest.split(" ", 1)[0].strip('"') if rest else ""
        flags: list[str] = []
        internaldate = ""

        m = re.search(r"\(([^)]*)\)", rest)
        if m:
            flags = [f.strip() for f in m.group(1).split() if f.strip()]
        m = re.search(r'"([^"]+)"', rest)
        if m:
            internaldate = m.group(1)
        m = re.search(r"\{(\d+)\+?\}", rest)
        size = int(m.group(1)) if m else 0
        return folder, flags, internaldate, size

    def _parse_uid_set(self, spec: str, msgs: list[dict]) -> list[int]:
        """UID ranges like '1', '4:7', '38:*' resolved against the folder's UIDs."""
        uids = [m["uid"] for m in msgs]
        if not uids:
            return []
        out: list[int] = []
        for part in spec.split(","):
            part = part.strip()
            if ":" in part:
                a, _, b = part.partition(":")
                if b == "*":
                    lo, hi = (int(a), uids[-1]) if int(a) <= uids[-1] else (uids[-1], int(a))
                else:
                    lo, hi = sorted((int(a), int(b)))
            else:
                lo = hi = int(part)
            out.extend(u for u in uids if lo <= u <= hi)
        return out

    def _handle_uid_fetch(self, conn: socket.socket, tag: str, rest: str,
                          selected: str | None) -> bool:
        self.uid_fetches.append(rest.strip())
        folder = selected or self._selected_default(rest)
        msgs = self.mailboxes.get(folder)
        if msgs is None:
            return False
        bits = rest.strip().split(" ", 1)
        if len(bits) < 2:
            return False
        spec, items = bits[0], bits[1]
        want_body = "BODY.PEEK" in items or "BODY[]" in items or "RFC822" in items
        peek = "BODY.PEEK" in items or not want_body
        want_flags_only = "FLAGS" in items and not want_body
        for uid in self._parse_uid_set(spec, msgs):
            seq = self._seq_of_uid(folder, uid)
            if seq is None:
                continue
            m = self.mailboxes[folder][seq - 1]
            if want_body and not peek:
                # a non-PEEK BODY[] read sets \Seen (the PEEK proof's control)
                if "\\Seen" not in m["flags"]:
                    m["flags"] = list(m["flags"]) + ["\\Seen"]
            head = (f"* {seq} FETCH (UID {uid} FLAGS ({' '.join(m['flags'])}) "
                    f'INTERNALDATE "{m["internaldate"]}"')
            if want_body:
                data = m["data"]
                literal = (head + f" BODY[] {{{len(data)}}}").encode() + CRLF
                self._send_raw(conn, literal)
                self._send_raw(conn, data)
                self._send(conn, ")")
            elif want_flags_only:
                self._send(conn, head + ")")
        self._send(conn, f"{tag} OK UID FETCH completed")
        return True

    def _handle_uid_store(self, conn: socket.socket, tag: str, rest: str,
                          selected: str | None) -> bool:
        self.stores.append(rest.strip())
        folder = selected or self._selected_default(rest)
        msgs = self.mailboxes.get(folder)
        if msgs is None:
            return False
        bits = rest.strip().split(" ", 2)
        if len(bits) < 3:
            return False
        spec, op, flag_part = bits
        add = op.upper().startswith("+FLAGS")
        remove = op.upper().startswith("-FLAGS")
        if not add and not remove:
            return False
        new_flags = re.findall(r"(\\?[A-Za-z0-9_-]+)", flag_part)
        for uid in self._parse_uid_set(spec, msgs):
            seq = self._seq_of_uid(folder, uid)
            if seq is None:
                continue
            m = self.mailboxes[folder][seq - 1]
            cur = list(m["flags"])
            for f in new_flags:
                f = f.strip()
                if not f:
                    continue
                if add and f not in cur:
                    cur.append(f)
                if remove and f in cur:
                    cur = [x for x in cur if x != f]
            m["flags"] = cur
            self._send(conn, f"* {seq} FETCH (UID {uid} FLAGS ({' '.join(cur)}))")
        self._send(conn, f"{tag} OK UID STORE completed")
        return True

    def _handle_uid_move(self, conn: socket.socket, tag: str, rest: str,
                         selected: str | None) -> bool:
        folder = selected or self._selected_default(rest)
        msgs = self.mailboxes.get(folder)
        if msgs is None:
            return False
        bits = rest.strip().split(" ", 1)
        if len(bits) < 2:
            return False
        spec, dest = bits[0], bits[1].strip().strip('"')
        if dest not in self.folders:
            self._send(conn, f"{tag} NO [TRYCREATE] no such mailbox")
            return True
        for uid in self._parse_uid_set(spec, msgs):
            seq = self._seq_of_uid(folder, uid)
            if seq is None:
                continue
            dst_uid = self.move_message(folder, uid, dest)
            if dst_uid is None:
                continue
            self.moves.append({"src": folder, "uid": uid, "dst": dest, "dst_uid": dst_uid})
            self._send(conn, f"* OK [COPYUID {self.uidvalidity[folder]} {uid} {dst_uid}] Moved")
            self._send(conn, f"* {seq} EXPUNGE")
        self._send(conn, f"{tag} OK UID MOVE completed")
        return True

    def _handle_seq_store(self, conn: socket.socket, tag: str, rest: str,
                          selected: str | None) -> bool:
        self.stores.append(rest.strip())
        return True

    def _handle_fetch(self, conn: socket.socket, tag: str, rest: str,
                      selected: str | None) -> bool:
        folder = selected or self._selected_default(rest)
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

    @staticmethod
    def _normalize_uid(raw: str) -> str:
        parts = raw.split(" ", 2)
        return " ".join(parts[1:]) if len(parts) > 2 else raw

    # -- assertion helpers ----------------------------------------------------
    def drafts(self) -> list[dict]:
        return self.mailboxes[self.drafts_folder]

    def reset_log(self) -> None:
        self.commands.clear()
        self.raw_commands.clear()


CONTRACT_CREDENTIALS = json.loads(
    (CONTRACTS / "server_responses.json").read_text(encoding="utf-8"))["credentials"]
