"""Routes received Primaries to handlers and applies the default S9Fx rules."""
from __future__ import annotations

import logging
from typing import Callable, Optional

from simulator.adapters.base import Message
from simulator.gem import s9_policy
from simulator.secs2 import FormatError

log = logging.getLogger("simulator.gem")

Handler = Callable[[Message], Optional[Message]]


class Dispatcher:
    def __init__(self, device_id: int, send_nowait: Callable[[Message], None],
                 gate: Optional[Callable[[Message], bool]] = None,
                 abort_after_s9: bool = False) -> None:
        self.device_id = device_id
        self._send = send_nowait
        self._gate = gate
        self.abort_after_s9 = abort_after_s9      # W-bit + unknown msg: also reply S{n}F0? (spec/vendor dependent)
        self._handlers: dict[tuple[int, int], Handler] = {}

    def register(self, stream: int, function: int, handler: Handler) -> None:
        self._handlers[(stream, function)] = handler

    def _abort_reply(self, msg: Message) -> Message:
        return Message(msg.stream, 0, False, None, msg.system_bytes, msg.session_id, msg.connection_id)

    def dispatch(self, msg: Message) -> Optional[Message]:
        if not msg.is_primary:
            return None                            # unsolicited Secondary: adapter's job (N14 later)
        if msg.session_id is not None and msg.session_id != self.device_id:
            self._send(s9_policy.s9f1_unrecognized_device_id(msg))
            return None
        streams = {s for s, _ in self._handlers}
        if msg.stream not in streams:
            self._send(s9_policy.s9f3_unrecognized_stream(msg))
            return self._abort_reply(msg) if (msg.wbit and self.abort_after_s9) else None
        handler = self._handlers.get((msg.stream, msg.function))
        if handler is None:
            self._send(s9_policy.s9f5_unrecognized_function(msg))
            return self._abort_reply(msg) if (msg.wbit and self.abort_after_s9) else None
        if self._gate is not None and not self._gate(msg):
            return self._abort_reply(msg) if msg.wbit else None
        try:
            return handler(msg)
        except FormatError as exc:
            log.warning("illegal data in %s: %s", msg.sf, exc)
            self._send(s9_policy.s9f7_illegal_data(msg))
            return self._abort_reply(msg) if (msg.wbit and self.abort_after_s9) else None
