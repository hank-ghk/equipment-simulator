"""secsgem-backed ProtocolAdapter  --  SKELETON, to be completed after the Step 0 Spike.

Nothing here is verified against a real secsgem version. secsgem's API differs a lot between
releases (module layout, handler classes, variable types), so every place that touches the
library is marked ``SPIKE``. Pin the exact version in pyproject.toml once the Spike passes.

Responsibilities (see design doc v1.5 §4.2 / §4.4):
  * start/stop an HSMS passive equipment endpoint from ``profile.hsms`` (bind/port/device_id/timers)
  * route EVERY received Primary into ``self._dispatcher`` (our handlers own the GEM semantics;
    do NOT let the library's built-in GEM handlers answer S1/S2/S5/S6 -- we need our ACK codes,
    atomic S2F33/35/37, snapshotting and S9 rules)
  * call ``self._fire_hooks("rx"/"tx", msg)`` for every message so history/logging/expect work
  * call ``self._notify_connection(True/False)`` on HSMS SELECTED / disconnect
  * convert library variables <-> ``simulator.secs2.Item``
"""
from __future__ import annotations

from typing import Optional

from simulator.adapters.base import Message, ProtocolAdapter
from simulator.config.models import Profile
from simulator.secs2 import Item


class SecsgemAdapter(ProtocolAdapter):
    def __init__(self, profile: Profile) -> None:
        super().__init__()
        self.profile = profile
        self._handler = None          # SPIKE: secsgem handler instance

    # ---- lifecycle -------------------------------------------------------------
    def start(self) -> None:
        try:
            import secsgem  # noqa: F401  (lazy: the core must run without it)
        except ImportError as exc:
            raise RuntimeError("secsgem is not installed: pip install -e '.[secsgem]'") from exc
        # SPIKE #1/#8: create the passive HSMS endpoint using the installed version's API,
        #   settings from self.profile.hsms (bind, port, device_id, T3/T5/T6/T7/T8, linktest).
        # SPIKE #8:   register a catch-all (or one per known S/F) receive callback that builds a
        #   Message, fires the "rx" hook, calls self._dispatcher(msg), sends the reply and fires "tx".
        # SPIKE #1:   wire HSMS select/disconnect events to self._notify_connection(...).
        # SPIKE #5:   confirm Separate.req is NOT answered; #6: confirm unknown S/F reaches us
        #   (so our dispatcher can emit S9F3/S9F5) instead of being swallowed by the library.
        raise NotImplementedError("complete after the Step 0 Spike (spike/README.md)")

    def stop(self) -> None:
        # SPIKE #2: make sure repeated start()/stop() leaves no state behind
        raise NotImplementedError

    # ---- sending ---------------------------------------------------------------
    def send_primary(self, msg: Message, wait: bool = True) -> Optional[Message]:
        # SPIKE #7: concurrent transactions must pair by System Bytes (no cross-talk);
        #   return None on T3 timeout so OutboundSender can record the violation (N12).
        raise NotImplementedError

    def send_nowait(self, msg: Message) -> None:
        raise NotImplementedError

    # ---- conversion (library variable types <-> Item) --------------------------------
    @staticmethod
    def to_item(lib_value) -> Item:
        raise NotImplementedError   # SPIKE

    @staticmethod
    def from_item(item: Item):
        raise NotImplementedError   # SPIKE
