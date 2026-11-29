"""Monotonic clock + wall-clock offset (design constraint #3).

* All internal timers use ``monotonic()``; they are never affected by S2F31.
* The ``Clock`` SV is ``wall_now()`` = start wall time + elapsed monotonic + offset.
  S2F31 only changes ``offset``.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Callable


class Clock:
    def __init__(self, mono: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time) -> None:
        self._mono = mono
        self._base_mono = mono()
        self._base_wall = wall()
        self.offset = 0.0

    def monotonic(self) -> float:
        return self._mono()

    def wall_ts(self) -> float:
        return self._base_wall + (self._mono() - self._base_mono) + self.offset

    def set_wall(self, dt: datetime) -> None:
        self.offset = dt.timestamp() - (self._base_wall + (self._mono() - self._base_mono))

    def format_wall(self, digits: int = 16) -> str:
        dt = datetime.fromtimestamp(self.wall_ts())
        if digits == 12:
            return dt.strftime("%y%m%d%H%M%S")
        return dt.strftime("%Y%m%d%H%M%S") + f"{dt.microsecond // 10000:02d}"

    @staticmethod
    def parse_wall(s: str) -> datetime:
        """Accepts 12 chars (YYMMDDhhmmss) or 16 chars (YYYYMMDDhhmmsscc)."""
        if len(s) == 12:
            return datetime.strptime(s, "%y%m%d%H%M%S")
        if len(s) == 16:
            return datetime.strptime(s[:14], "%Y%m%d%H%M%S").replace(microsecond=int(s[14:16]) * 10000)
        raise ValueError(f"bad time string {s!r}")
