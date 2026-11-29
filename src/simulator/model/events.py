"""Collection events, reports, links and the immutable EventPayload (design constraint #1).

Snapshot rule: values are read when the CE is TRIGGERED and frozen into an EventPayload.
Sending later only serialises the payload; it never reads the model again.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from simulator.config.models import EventDef, LinkDef, ReportDef
from simulator.secs2 import Item, L, U4


@dataclass(frozen=True)
class ReportSnapshot:
    rptid: int
    values: tuple[Item, ...]


@dataclass(frozen=True)
class EventPayload:
    ceid: int
    name: str
    dataid: int
    reports: tuple[ReportSnapshot, ...]
    triggered_mono: float
    triggered_wall: str

    def to_body(self) -> Item:
        """S6F11 body: <L[3] DATAID CEID <L[a] <L[2] RPTID <L[b] V>>>>"""
        return L(U4(self.dataid), U4(self.ceid),
                 L(*[L(U4(r.rptid), L(*r.values)) for r in self.reports]))


class EventRegistry:
    def __init__(self, events: list[EventDef], reports: list[ReportDef], links: list[LinkDef]) -> None:
        self.defs: dict[int, EventDef] = {e.id: e for e in events}
        self._by_name = {e.name: e.id for e in events}
        self.reports: dict[int, list[int]] = {r.rptid: list(r.vids) for r in reports}
        self.links: dict[int, list[int]] = {ln.ceid: list(ln.rptids) for ln in links}
        self.enabled: set[int] = {e.id for e in events if e.enabled}

    def resolve(self, key: int | str) -> Optional[int]:
        ceid = self._by_name.get(key) if isinstance(key, str) else key
        return ceid if ceid in self.defs else None

    # ---- S2F33 -> DRACK -----------------------------------------------------------
    def define_reports(self, reports: list[tuple[int, list[int]]], vid_exists: Callable[[int], bool]) -> int:
        """0 ok | 2 bad format | 3 RPTID already defined | 4 unknown VID. Atomic."""
        if not reports:                       # empty list: delete ALL reports (and their links)
            self.reports.clear()
            self.links.clear()
            return 0
        seen: set[int] = set()
        for rptid, vids in reports:
            if rptid in seen:
                return 2
            seen.add(rptid)
        for rptid, vids in reports:
            if vids and rptid in self.reports:
                return 3
        for rptid, vids in reports:
            if any(not vid_exists(v) for v in vids):
                return 4
        for rptid, vids in reports:           # all checks passed -> apply
            if not vids:
                self.reports.pop(rptid, None)
                for ceid in list(self.links):
                    self.links[ceid] = [r for r in self.links[ceid] if r != rptid]
            else:
                self.reports[rptid] = list(vids)
        return 0

    # ---- S2F35 -> LRACK -----------------------------------------------------------
    def link_reports(self, links: list[tuple[int, list[int]]]) -> int:
        """0 ok | 3 CEID already linked | 4 unknown CEID | 5 unknown RPTID. Atomic."""
        if not links:
            self.links.clear()
            return 0
        for ceid, rptids in links:
            if ceid not in self.defs:
                return 4
        for ceid, rptids in links:
            if any(r not in self.reports for r in rptids):
                return 5
        for ceid, rptids in links:
            if rptids and self.links.get(ceid):
                return 3
        for ceid, rptids in links:
            if rptids:
                self.links[ceid] = list(rptids)
            else:
                self.links.pop(ceid, None)
        return 0

    # ---- S2F37 -> ERACK -----------------------------------------------------------
    def set_enabled(self, enable: bool, ceids: list[int]) -> int:
        """0 ok | 1 unknown CEID. Empty list = all events."""
        targets = list(self.defs) if not ceids else ceids
        if any(c not in self.defs for c in targets):
            return 1
        if enable:
            self.enabled.update(targets)
        else:
            self.enabled.difference_update(targets)
        return 0

    # ---- snapshot -----------------------------------------------------------------
    def snapshot(self, ceid: int, read_vid: Callable[[int], Item], dataid: int,
                 mono: float, wall: str) -> Optional[EventPayload]:
        if ceid not in self.defs or ceid not in self.enabled:
            return None
        snaps = tuple(
            ReportSnapshot(r, tuple(read_vid(v) for v in self.reports.get(r, [])))
            for r in self.links.get(ceid, []))
        return EventPayload(ceid, self.defs[ceid].name, dataid, snaps, mono, wall)
