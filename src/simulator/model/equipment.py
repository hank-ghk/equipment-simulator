"""Equipment aggregate: owns the model and the single RLock that serialises ALL mutations
(secsgem callbacks, REST thread and the process thread all go through ``eq.lock``)."""
from __future__ import annotations

import itertools
import logging
import queue
import threading
from typing import Any, Optional

from simulator.adapters.base import Message
from simulator.config.models import Profile
from simulator.model.alarms import AlarmRegistry
from simulator.model.clock import Clock
from simulator.model.events import EventRegistry
from simulator.model.state_machines import (CommState, ControlMachine, ControlState,
                                            ProcessingMachine, ProcessingState)
from simulator.model.variables import VariableStore

log = logging.getLogger("simulator.model")


class Equipment:
    def __init__(self, profile: Profile, clock: Optional[Clock] = None) -> None:
        self.profile = profile
        self.clock = clock or Clock()
        self.lock = threading.RLock()
        self.comm = CommState.NOT_COMMUNICATING     # survives reset(): the link itself is unchanged
        self.outbox: "queue.Queue[Message]" = queue.Queue()   # equipment -> host primaries
        self.commands = {c.name: c for c in profile.commands}
        self._dataid = itertools.count(1)
        self._build()

    def _build(self) -> None:
        p = self.profile
        self.control = ControlMachine(ControlState.from_slug(p.gem.initial_control_state))
        self.processing = ProcessingMachine()
        self.variables = VariableStore(p, {
            "clock": lambda: self.clock.format_wall(16),
            "control_state": lambda: int(self.control.state),
            "processing_state": lambda: int(self.processing.state),
        })
        self.events = EventRegistry(p.events, p.predefined_reports, p.predefined_links)
        self.alarms = AlarmRegistry(p.alarms)
        self.control.on_change(lambda o, n: self.trigger_event("ControlStateChange"))
        self.processing.on_change(lambda o, n: self.trigger_event("ProcessStateChange"))

    def reset(self) -> None:
        with self.lock:
            while not self.outbox.empty():
                self.outbox.get_nowait()
            self._build()

    # ---- events / alarms --------------------------------------------------------
    def trigger_event(self, key: int | str) -> bool:
        """Freeze the event data NOW (snapshot) and queue the S6F11 for sending."""
        with self.lock:
            ceid = self.events.resolve(key)
            if ceid is None:
                return False
            payload = self.events.snapshot(
                ceid, self.variables.read_vid, dataid=next(self._dataid),
                mono=self.clock.monotonic(), wall=self.clock.format_wall())
            if payload is None:
                log.debug("event %s suppressed (disabled)", key)
                return False
            self.outbox.put(Message(6, 11, True, payload.to_body()))
            return True

    def raise_alarm(self, alid: int) -> bool:
        with self.lock:
            body = self.alarms.raise_(alid)
            if body is not None:
                self.outbox.put(Message(5, 1, True, body))
            return body is not None

    def clear_alarm(self, alid: int) -> bool:
        with self.lock:
            body = self.alarms.clear(alid)
            if body is not None:
                self.outbox.put(Message(5, 1, True, body))
            return body is not None

    # ---- introspection (REST /state) ----------------------------------------------------
    def snapshot_state(self) -> dict[str, Any]:
        with self.lock:
            v = self.variables
            return {
                "comm": self.comm.value,
                "control": self.control.state.slug,
                "processing": self.processing.state.name.title(),
                "sv": {d.name: v.sv_value(i) for i, d in v.sv.items()},
                "dv": {d.name: v.get(i) for i, d in v.dv.items()},
                "ec": {d.name: v.get(i) for i, d in v.ec.items()},
                "enabled_events": sorted(self.events.enabled),
                "reports": {k: list(x) for k, x in self.events.reports.items()},
                "links": {k: list(x) for k, x in self.events.links.items()},
                "active_alarms": sorted(self.alarms.active),
                "clock_offset_s": self.clock.offset,
                "outbox_depth": self.outbox.qsize(),
            }
