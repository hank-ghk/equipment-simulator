"""REST control plane (design doc v1.5 §12). Bind to 127.0.0.1 only (see main.py)."""
from __future__ import annotations

from typing import Any, Optional, Union

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from simulator.app import Simulator
from simulator.config.models import parse_duration
from simulator.model.state_machines import ControlState


class ExpectReq(BaseModel):
    msg: str                                  # e.g. "S2F41"
    direction: str = "rx"                     # rx = received from Host, tx = sent by equipment
    match: dict[str, Any] = Field(default_factory=dict)   # {"rcmd": "START", "params": {...}} / {"ceid": 1001} / {"sml_contains": "..."}
    within: Union[float, str] = 5.0
    since: int = 0


class ControlReq(BaseModel):
    state: str


class EventReq(BaseModel):
    event: Union[int, str]


class AlarmReq(BaseModel):
    alid: int


class SetSvReq(BaseModel):
    name: Union[str, int]
    value: Any


def create_app(sim: Simulator) -> FastAPI:
    app = FastAPI(title="SECS/GEM equipment simulator", version="0.1.0")

    @app.get("/state")
    def state() -> dict:
        s = sim.eq.snapshot_state()
        s["history_cursor"] = sim.history.cursor()
        return s

    @app.get("/cursor")
    def cursor() -> dict:
        return {"cursor": sim.history.cursor()}

    @app.get("/messages")
    def messages(dir: Optional[str] = None, sf: Optional[str] = None, since: int = 0, limit: int = 200) -> list[dict]:
        return [e.to_dict() for e in sim.history.query(dir, sf, since)][-limit:]

    @app.get("/violations")
    def violations() -> list[dict]:
        return sim.history.violations

    @app.post("/expect")
    def expect(req: ExpectReq) -> dict:
        e = sim.history.wait_for(req.direction, req.msg, req.match, parse_duration(req.within), req.since)
        return {"ok": e is not None, "entry": e.to_dict() if e else None}

    @app.post("/expect_no")
    def expect_no(req: ExpectReq) -> dict:
        return {"ok": sim.history.expect_no(req.direction, req.msg, req.match, parse_duration(req.within), req.since)}

    @app.post("/control_state")
    def control_state(req: ControlReq) -> dict:
        try:
            new = ControlState.from_slug(req.state)
        except ValueError:
            raise HTTPException(400, f"unknown control state {req.state!r}")
        with sim.eq.lock:
            sim.eq.control.operator_set(new)
        return {"control": sim.eq.control.state.slug}

    @app.post("/trigger_event")
    def trigger_event(req: EventReq) -> dict:
        return {"queued": sim.eq.trigger_event(req.event)}      # False: unknown or disabled

    @app.post("/raise_alarm")
    def raise_alarm(req: AlarmReq) -> dict:
        try:
            return {"queued": sim.eq.raise_alarm(req.alid)}
        except KeyError:
            raise HTTPException(404, "unknown ALID")

    @app.post("/clear_alarm")
    def clear_alarm(req: AlarmReq) -> dict:
        try:
            return {"queued": sim.eq.clear_alarm(req.alid)}
        except KeyError:
            raise HTTPException(404, "unknown ALID")

    @app.post("/set_sv")
    def set_sv(req: SetSvReq) -> dict:
        try:
            with sim.eq.lock:
                sim.eq.variables.set_sv(req.name, req.value)
        except (KeyError, ValueError) as exc:
            raise HTTPException(400, str(exc))
        return {"ok": True}

    @app.post("/reset")
    def reset() -> dict:
        sim.reset()
        return {"ok": True}

    return app
