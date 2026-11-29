from __future__ import annotations

from typing import Optional

from simulator.config.models import AlarmDef
from simulator.secs2 import A, B, Item, L, U4


class AlarmRegistry:
    def __init__(self, alarms: list[AlarmDef]) -> None:
        self.defs = {a.id: a for a in alarms}
        self.enabled = {a.id for a in alarms if a.enabled}
        self.active: set[int] = set()

    def _body(self, alid: int, is_set: bool) -> Item:
        d = self.defs[alid]
        alcd = (0x80 if is_set else 0x00) | (d.category & 0x7F)   # bit 8: 1 = alarm SET
        return L(B(alcd), U4(alid), A(d.text))

    def raise_(self, alid: int) -> Optional[Item]:
        """Marks the alarm active; returns the S5F1 body if reporting is enabled."""
        if alid not in self.defs:
            raise KeyError(alid)
        self.active.add(alid)
        return self._body(alid, True) if alid in self.enabled else None

    def clear(self, alid: int) -> Optional[Item]:
        if alid not in self.defs:
            raise KeyError(alid)
        self.active.discard(alid)
        return self._body(alid, False) if alid in self.enabled else None

    def set_enabled(self, enable: bool, alids: list[int]) -> int:
        """S5F3 -> ACKC5: 0 ok | 1 unknown ALID. Empty list = all."""
        targets = list(self.defs) if not alids else alids
        if any(a not in self.defs for a in targets):
            return 1
        (self.enabled.update if enable else self.enabled.difference_update)(targets)
        return 0
