"""ProtocolAdapter: the ONLY thing the core knows about the transport/protocol library.

Business code never imports secsgem. If secsgem turns out unsuitable (see spike/README.md),
write another adapter (e.g. a hand-rolled HSMS layer) and nothing else changes.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Callable, Optional

from simulator.secs2 import Item, message_to_sml


@dataclass
class Message:
    stream: int
    function: int
    wbit: bool = False
    body: Optional[Item] = None
    system_bytes: int = 0
    session_id: Optional[int] = None   # HSMS-SS: device id; None = unknown/unchecked
    connection_id: str = "default"
    header: bytes = b""                # raw 10-byte header if known (needed for S9Fx bodies)

    @property
    def sf(self) -> str:
        return f"S{self.stream}F{self.function}"

    @property
    def is_primary(self) -> bool:
        return self.function % 2 == 1

    def sml(self) -> str:
        return message_to_sml(self.stream, self.function, self.wbit, self.body)


def build_header(msg: Message) -> bytes:
    """10-byte HSMS data-message header (used as MHEAD in S9Fx bodies)."""
    sid = (msg.session_id or 0).to_bytes(2, "big")
    b2 = ((0x80 if msg.wbit else 0) | (msg.stream & 0x7F)).to_bytes(1, "big")
    b3 = (msg.function & 0xFF).to_bytes(1, "big")
    return sid + b2 + b3 + b"\x00\x00" + (msg.system_bytes & 0xFFFFFFFF).to_bytes(4, "big")


# dispatcher: called for every received Primary; returns the Secondary (or None)
DispatchFn = Callable[[Message], Optional[Message]]
# hook: called for every message crossing the adapter ("rx" / "tx")
MessageHook = Callable[[str, Message], None]
# connection callback: True = HSMS SELECTED, False = disconnected/separated
ConnectionCallback = Callable[[bool], None]


class ProtocolAdapter(ABC):
    def __init__(self) -> None:
        self._dispatcher: Optional[DispatchFn] = None
        self._hooks: list[MessageHook] = []
        self._conn_cb: Optional[ConnectionCallback] = None

    # wiring -------------------------------------------------------------
    def set_dispatcher(self, fn: DispatchFn) -> None:
        self._dispatcher = fn

    def add_message_hook(self, hook: MessageHook) -> None:
        self._hooks.append(hook)

    def set_connection_callback(self, cb: ConnectionCallback) -> None:
        self._conn_cb = cb

    def _fire_hooks(self, direction: str, msg: Message) -> None:
        for h in self._hooks:
            h(direction, msg)

    def _notify_connection(self, connected: bool) -> None:
        if self._conn_cb:
            self._conn_cb(connected)

    # lifecycle ----------------------------------------------------------
    @abstractmethod
    def start(self) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...

    # sending ------------------------------------------------------------
    @abstractmethod
    def send_primary(self, msg: Message, wait: bool = True) -> Optional[Message]:
        """Send a Primary. If ``wait`` and the msg has W-bit: block until the Secondary
        arrives (returned) or T3 expires (returns None)."""

    @abstractmethod
    def send_nowait(self, msg: Message) -> None:
        """Send a message without expecting a reply (e.g. S9Fx)."""
