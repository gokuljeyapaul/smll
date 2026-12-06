"""Runs a bare FakeImapServer for the negative-evidence CLI controls: prints
its port as JSON on stdout, then serves for five minutes (the evidence script
pkills it by this file's name - never a leaked survivor process)."""
from __future__ import annotations

import json
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from fake_imap import FakeImapServer  # noqa: E402

srv = FakeImapServer(HERE.parent / "fixtures" / "imap_contracts").start()
print(json.dumps({"port": srv.port}), flush=True)
time.sleep(300)
