"""Message history ring buffer + expect()/expect_no() + violation log (design constraint #4)."""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from simulator.adapters.base import Message
from simulator.secs2 import as_int, as_list, as_str, item_to_py


@dataclass
class HistoryEntry:
    seq: int
    direction: str            # "rx" | "tx"
    wall: float
    mono: float
    sf: str
    wbit: bool
    system_bytes: int
    connection_id: str
    sml: str
    fields: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def extract_fields(msg: Message) -> dict[str, Any]:
    """Small structured view of a message for matching. Extend as needed."""
    try:
        if msg.sf == "S2F41":
            rcmd, plist = as_list(msg.body, 2)
            return {"rcmd": item_to_py(rcmd),
                    "params": {as_str(as_list(r, 2)[0]): item_to_py(as_list(r, 2)[1]) for r in as_list(plist)}}
        if msg.sf == "S6F11":
            return {"ceid": as_int(as_list(msg.body, 3)[1])}
        if msg.sf == "S5F1":
            return {"alid": as_int(as_list(msg.body, 3)[1])}
    except Exception:
        pass
    return {}


def _matches(e: HistoryEntry, direction: Optional[str], sf: Optional[str], match: dict) -> bool:
    if direction and e.direction != direction:
        return False
    if sf and e.sf != sf:
        return False
    for k, v in match.items():
        if k == "sml_contains":
            if v not in e.sml:
                return False
        elif k == "params":
            got = e.fields.get("params", {})
            if any(got.get(pk) != pv for pk, pv in v.items()):
                return False
        elif e.fields.get(k) != v:
            return False
    return True


class MessageHistory:
    def __init__(self, maxlen: int = 5000) -> None:
        self._buf: deque[HistoryEntry] = deque(maxlen=maxlen)
        self._cv = threading.Condition()
        self._seq = 0
        self.violations: list[dict] = []

    def record(self, direction: str, msg: Message) -> None:
        with self._cv:
            self._seq += 1
            self._buf.append(HistoryEntry(self._seq, direction, time.time(), time.monotonic(), msg.sf,
                                          msg.wbit, msg.system_bytes, msg.connection_id, msg.sml(),
                                          extract_fields(msg)))
            self._cv.notify_all()

    def violation(self, kind: str, detail: str) -> None:
        with self._cv:
            self.violations.append({"kind": kind, "detail": detail, "wall": time.time()})

    def cursor(self) -> int:
        with self._cv:
            return self._seq

    def query(self, direction: Optional[str] = None, sf: Optional[str] = None,
              since: int = 0, match: Optional[dict] = None) -> list[HistoryEntry]:
        with self._cv:
            return [e for e in self._buf if e.seq > since and _matches(e, direction, sf, match or {})]

    def wait_for(self, direction: Optional[str], sf: Optional[str], match: Optional[dict] = None,
                 within: float = 5.0, since: int = 0) -> Optional[HistoryEntry]:
        """Block until a matching message exists (already-recorded ones count). None on timeout."""
        end = time.monotonic() + within
        with self._cv:
            while True:
                hits = [e for e in self._buf if e.seq > since and _matches(e, direction, sf, match or {})]
                if hits:
                    return hits[0]
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self._cv.wait(left)

    def expect_no(self, direction: Optional[str], sf: Optional[str], match: Optional[dict] = None,
                  within: float = 1.0, since: int = 0) -> bool:
        """True if NO matching message shows up within ``within`` seconds."""
        return self.wait_for(direction, sf, match, within, since) is None
