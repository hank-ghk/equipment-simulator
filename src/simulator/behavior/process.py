"""Built-in process behaviour (replaces a scenario engine in the MVP, design doc §13).

START -> HCACK=4, Executing, events, temp ramp, ProcessCompleted, Idle.
Every run owns a ``threading.Event`` cancel flag: STOP / reset / disconnect set it, and
the worker re-checks it under the equipment lock before touching the model, so a stale
timer can never change state after it was cancelled.
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Optional

from simulator.config.models import ProcessBehaviorCfg
from simulator.model.equipment import Equipment
from simulator.model.state_machines import ProcessingState

log = logging.getLogger("simulator.process")

TEMP_SV = "ChamberTemp"


class ProcessBehavior:
    def __init__(self, eq: Equipment, cfg: ProcessBehaviorCfg) -> None:
        self.eq = eq
        self.cfg = cfg
        self._cancel: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None

    # ---- command entry (called from S2F41 handler) ---------------------------------
    def handle(self, name: str, params: dict[str, Any]) -> int:
        """Returns HCACK: 0 ok | 4 accepted, completes later | 5 already in desired state."""
        with self.eq.lock:
            if name == "START":
                return self._start(params)
            if name == "STOP":
                return self._stop()
            return 1

    def _start(self, params: dict[str, Any]) -> int:
        eq = self.eq
        if eq.processing.state != ProcessingState.IDLE:
            return 5                                    # never start twice
        eq.variables.set_dv("LotID", params.get("LotID", ""))
        eq.variables.set_dv("PPID", params.get("PPID", ""))
        eq.processing.set(ProcessingState.EXECUTING)    # -> ProcessStateChange (auto)
        eq.trigger_event("ProcessStarted")
        cancel = threading.Event()
        self._cancel = cancel
        t = threading.Thread(target=self._run, args=(cancel,), name="process-run", daemon=True)
        self._thread = t
        t.start()
        return 4

    def _stop(self) -> int:
        if self.eq.processing.state != ProcessingState.EXECUTING:
            return 5
        self.abort()
        self._back_to_idle()
        return 0

    # ---- cancellation ---------------------------------------------------------------
    def abort(self) -> None:
        with self.eq.lock:
            if self._cancel is not None:
                self._cancel.set()
                self._cancel = None

    def on_disconnect(self) -> None:
        if self.cfg.abort_on_disconnect:
            with self.eq.lock:
                running = self.eq.processing.state == ProcessingState.EXECUTING
                self.abort()
                if running:
                    self._back_to_idle()

    def reset(self) -> None:
        self.abort()                                    # eq.reset() rebuilds the model

    def _back_to_idle(self) -> None:
        self._set_temp(self._idle_temp())
        self.eq.processing.set(ProcessingState.IDLE)    # -> ProcessStateChange (auto)

    # ---- worker -------------------------------------------------------------------
    def _idle_temp(self) -> float:
        return float(self.eq.variables.sv[self.eq.variables.resolve(TEMP_SV)].idle or 0.0)

    def _set_temp(self, value: float) -> None:
        try:
            self.eq.variables.set_sv(TEMP_SV, value)
        except KeyError:
            pass                                        # profile without a ChamberTemp SV

    def _run(self, cancel: threading.Event) -> None:
        clock, cfg = self.eq.clock, self.cfg
        start_t, idle = clock.monotonic(), self._idle_temp()
        while True:
            remaining = cfg.duration - (clock.monotonic() - start_t)
            if remaining <= 0:
                break
            if cancel.wait(min(cfg.tick, remaining)):
                return
            with self.eq.lock:
                if cancel.is_set():
                    return
                frac = min(1.0, (clock.monotonic() - start_t) / cfg.duration)
                self._set_temp(idle + (cfg.temp_target - idle) * frac)
        with self.eq.lock:
            if cancel.is_set():
                return
            self.eq.trigger_event(cfg.complete_event)
            self._cancel = None
            self._back_to_idle()
