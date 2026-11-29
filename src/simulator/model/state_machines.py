"""Communication / control / processing state machines (design doc v1.5 §7)."""
from __future__ import annotations

import threading
from enum import Enum, IntEnum
from typing import Callable, Generic, TypeVar

T = TypeVar("T")


class CommState(Enum):
    DISABLED = "disabled"
    NOT_COMMUNICATING = "not_communicating"
    COMMUNICATING = "communicating"


class ControlState(IntEnum):
    EQUIPMENT_OFFLINE = 1
    ATTEMPT_ONLINE = 2
    HOST_OFFLINE = 3
    ONLINE_LOCAL = 4
    ONLINE_REMOTE = 5

    @property
    def slug(self) -> str:
        return _SLUGS[self]

    @classmethod
    def from_slug(cls, slug: str) -> "ControlState":
        for k, v in _SLUGS.items():
            if v == slug:
                return k
        raise ValueError(f"unknown control state {slug!r}")


_SLUGS = {
    ControlState.EQUIPMENT_OFFLINE: "offline",
    ControlState.ATTEMPT_ONLINE: "attempt_online",
    ControlState.HOST_OFFLINE: "host_offline",
    ControlState.ONLINE_LOCAL: "on_line_local",
    ControlState.ONLINE_REMOTE: "on_line_remote",
}


class ProcessingState(IntEnum):
    INIT = 0
    IDLE = 1
    SETUP = 2
    READY = 3
    EXECUTING = 4
    PAUSE = 5


class _Machine(Generic[T]):
    def __init__(self, initial: T) -> None:
        self.state: T = initial
        self._listeners: list[Callable[[T, T], None]] = []

    def on_change(self, cb: Callable[[T, T], None]) -> None:
        self._listeners.append(cb)

    def set(self, new: T) -> bool:
        old = self.state
        if new == old:
            return False
        self.state = new
        for cb in self._listeners:
            cb(old, new)
        return True


class ProcessingMachine(_Machine[ProcessingState]):
    def __init__(self) -> None:
        super().__init__(ProcessingState.IDLE)


class ControlMachine(_Machine[ControlState]):
    """Control state. Return codes follow SEMI E30 (OFLACK / ONLACK)."""

    def __init__(self, initial: ControlState) -> None:
        super().__init__(initial)
        # which ON-LINE sub-state a Host-requested ONLINE returns to
        self.online_pref = ControlState.ONLINE_REMOTE

    @property
    def is_online(self) -> bool:
        return self.state in (ControlState.ONLINE_LOCAL, ControlState.ONLINE_REMOTE)

    def host_request_offline(self) -> int:           # S1F15 -> OFLACK
        if self.is_online:
            self.set(ControlState.HOST_OFFLINE)
        return 0

    def host_request_online(self) -> int:            # S1F17 -> ONLACK
        if self.is_online:
            return 2                                  # already online
        if self.state == ControlState.EQUIPMENT_OFFLINE:
            return 1                                  # operator must release it first
        self.set(self.online_pref)                    # from HOST_OFFLINE / ATTEMPT_ONLINE
        return 0

    def operator_set(self, new: ControlState) -> None:  # REST /control_state, "front panel"
        if new in (ControlState.ONLINE_LOCAL, ControlState.ONLINE_REMOTE):
            self.online_pref = new
        self.set(new)
