"""In-memory adapter: lets unit/negative tests drive the core without any HSMS/secsgem.

NOTE: this does NOT test the HSMS layer (Separate, T3, Select...). Those are covered by
tests that need the real adapter (see tests/negative/test_needs_hsms.py).
"""
from __future__ import annotations

import itertools
from typing import Callable, Optional

from simulator.adapters.base import Message, ProtocolAdapter, build_header
from simulator.secs2 import B, Item


class FakeAdapter(ProtocolAdapter):
    def __init__(self, device_id: int = 1, auto_ack: bool = True) -> None:
        super().__init__()
        self.device_id = device_id
        self.auto_ack = auto_ack            # auto-reply S6F12 / S5F2 to equipment primaries
        self.running = False
        self.sent: list[Message] = []       # everything the equipment sent (primaries + S9...)
        self.reply_factory: Optional[Callable[[Message], Optional[Message]]] = None
        self._sb = itertools.count(1)

    # lifecycle
    def start(self) -> None:
        self.running = True
        self._notify_connection(True)

    def stop(self) -> None:
        if self.running:
            self.running = False
            self._notify_connection(False)

    def simulate_disconnect(self) -> None:
        self._notify_connection(False)

    def simulate_connect(self) -> None:
        self._notify_connection(True)

    # equipment -> host
    def send_primary(self, msg: Message, wait: bool = True) -> Optional[Message]:
        if not msg.system_bytes:
            msg.system_bytes = next(self._sb) + 0x1000
        msg.session_id = self.device_id
        msg.header = build_header(msg)
        self.sent.append(msg)
        self._fire_hooks("tx", msg)
        if not (wait and msg.wbit):
            return None
        if self.reply_factory:
            reply = self.reply_factory(msg)
        elif self.auto_ack:
            reply = Message(msg.stream, msg.function + 1, False, B(0), msg.system_bytes, self.device_id)
        else:
            reply = None  # simulates T3 timeout
        if reply is not None:
            self._fire_hooks("rx", reply)
        return reply

    def send_nowait(self, msg: Message) -> None:
        if not msg.system_bytes:
            msg.system_bytes = next(self._sb) + 0x2000
        msg.session_id = self.device_id
        self.sent.append(msg)
        self._fire_hooks("tx", msg)

    # host -> equipment (test helper)
    def host_send(self, stream: int, function: int, body: Optional[Item] = None,
                  wbit: bool = True, session_id: Optional[int] = None) -> Optional[Message]:
        msg = Message(stream, function, wbit, body, system_bytes=next(self._sb),
                      session_id=self.device_id if session_id is None else session_id)
        msg.header = build_header(msg)
        self._fire_hooks("rx", msg)
        assert self._dispatcher is not None, "dispatcher not wired"
        reply = self._dispatcher(msg)
        if reply is not None:
            reply.header = build_header(reply)
            self._fire_hooks("tx", reply)
        return reply

    def sent_sf(self, sf: str) -> list[Message]:
        return [m for m in self.sent if m.sf == sf]
