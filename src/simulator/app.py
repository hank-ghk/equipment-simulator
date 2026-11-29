"""Composition root: wires adapter, model, handlers, history, sender."""
from __future__ import annotations

import logging
from typing import Optional

from simulator.adapters.base import Message, ProtocolAdapter
from simulator.behavior.process import ProcessBehavior
from simulator.config.models import Profile
from simulator.control.history import MessageHistory
from simulator.gem.dispatcher import Dispatcher
from simulator.gem.handlers import register_all
from simulator.gem.outbound import OutboundSender
from simulator.logging_setup import message_log_hook
from simulator.model.clock import Clock
from simulator.model.equipment import Equipment
from simulator.model.state_machines import CommState

log = logging.getLogger("simulator.app")

# Until communication is established only these are answered (S1F1/S1F13); others -> S{n}F0.
# TODO: make this policy configurable per profile (design doc v1.5 §6.2).
_ALWAYS_ALLOWED = {"S1F1", "S1F13"}


class Simulator:
    def __init__(self, profile: Profile, adapter: ProtocolAdapter, clock: Optional[Clock] = None,
                 threaded_sender: bool = True) -> None:
        self.profile = profile
        self.adapter = adapter
        self.eq = Equipment(profile, clock)
        self.history = MessageHistory()
        self.behavior = ProcessBehavior(self.eq, profile.process_behavior)
        self.dispatcher = Dispatcher(profile.equipment.device_id, adapter.send_nowait, gate=self._gate)
        register_all(self.dispatcher, self.eq, self.behavior)
        adapter.set_dispatcher(self.dispatcher.dispatch)
        adapter.add_message_hook(self.history.record)
        adapter.add_message_hook(message_log_hook)
        adapter.set_connection_callback(self._on_connection)
        self.sender = OutboundSender(self.eq, adapter, self.history, threaded=threaded_sender)

    def _gate(self, msg: Message) -> bool:
        return self.eq.comm == CommState.COMMUNICATING or msg.sf in _ALWAYS_ALLOWED

    def _on_connection(self, connected: bool) -> None:
        if not connected:
            with self.eq.lock:
                self.eq.comm = CommState.NOT_COMMUNICATING
            self.behavior.on_disconnect()

    def start(self) -> None:
        self.adapter.start()
        self.sender.start()

    def stop(self) -> None:
        self.behavior.reset()
        self.sender.stop()
        self.adapter.stop()

    def reset(self) -> None:
        """Back to the profile's initial state without restarting the process (test isolation)."""
        self.behavior.reset()
        self.eq.reset()
