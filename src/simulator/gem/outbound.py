"""Sends queued EventPayloads / alarms. Serialises only: never reads the model (snapshot rule).

MVP: no spooling. If the link is not COMMUNICATING the message is dropped and logged.
If a W-bit primary gets no Secondary (T3) a violation is recorded (N12).
"""
from __future__ import annotations

import logging
import queue
import threading
from typing import Optional

from simulator.adapters.base import Message, ProtocolAdapter
from simulator.control.history import MessageHistory
from simulator.model.equipment import Equipment
from simulator.model.state_machines import CommState

log = logging.getLogger("simulator.outbound")


class OutboundSender:
    def __init__(self, eq: Equipment, adapter: ProtocolAdapter, history: MessageHistory,
                 threaded: bool = True) -> None:
        self.eq, self.adapter, self.history, self.threaded = eq, adapter, history, threaded
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._busy = False

    def start(self) -> None:
        if self.threaded and self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="outbound", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                msg = self.eq.outbox.get(timeout=0.1)
            except queue.Empty:
                continue
            self._busy = True
            try:
                self._send(msg)
            finally:
                self._busy = False

    def pump(self) -> int:
        """Synchronously drain the queue (tests)."""
        n = 0
        while True:
            try:
                msg = self.eq.outbox.get_nowait()
            except queue.Empty:
                return n
            self._send(msg)
            n += 1

    def flush(self, timeout: float = 2.0) -> bool:
        import time
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.eq.outbox.empty() and not self._busy:
                return True
            time.sleep(0.01)
        return False

    def _send(self, msg: Message) -> None:
        if self.eq.comm != CommState.COMMUNICATING:
            log.info("dropping %s: not communicating (no spooling in MVP)", msg.sf)
            return
        reply = self.adapter.send_primary(msg, wait=msg.wbit)
        if msg.wbit and reply is None:
            self.history.violation("no_reply_t3", f"no Secondary for {msg.sf} (sb={msg.system_bytes})")
