"""Pydantic models for profile.yaml (schema_version 1). Unknown keys are rejected (typo guard)."""
from __future__ import annotations

import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

_DUR = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*(ms|s|m)?\s*$")


def parse_duration(v: Any) -> float:
    """'10s' / '500ms' / '2m' / 3 -> seconds (float)."""
    if isinstance(v, (int, float)):
        return float(v)
    m = _DUR.match(str(v))
    if not m:
        raise ValueError(f"bad duration {v!r}")
    n, unit = float(m.group(1)), (m.group(2) or "s")
    return n * {"ms": 0.001, "s": 1.0, "m": 60.0}[unit]


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EquipmentSection(_Base):
    mdln: str
    softrev: str
    device_id: int = 1


class HsmsSection(_Base):
    bind: str = "127.0.0.1"
    port: int = 15000
    mode: Literal["passive"] = "passive"          # MVP: passive only
    timers: dict[str, float] = Field(default_factory=lambda: {"t3": 45, "t5": 10, "t6": 5, "t7": 10, "t8": 5})
    linktest_interval: float = 30


class GemSection(_Base):
    initial_control_state: Literal["offline", "on_line_local", "on_line_remote"] = "on_line_remote"
    allow_dynamic_report: bool = True


class SVDef(_Base):
    id: int
    name: str
    type: str
    units: str = ""
    source: Optional[Literal["clock", "control_state", "processing_state"]] = None
    idle: Optional[Any] = None


class DVDef(_Base):
    id: int
    name: str
    type: str


class ECDef(_Base):
    id: int
    name: str
    type: str
    units: str = ""
    min: Optional[float] = None
    max: Optional[float] = None
    default: Any = None


class VariablesSection(_Base):
    sv: list[SVDef] = Field(default_factory=list)
    dv: list[DVDef] = Field(default_factory=list)
    ec: list[ECDef] = Field(default_factory=list)


class EventDef(_Base):
    id: int
    name: str
    enabled: bool = False       # GEM: events start disabled until Host sends S2F37


class ReportDef(_Base):
    rptid: int
    vids: list[int]


class LinkDef(_Base):
    ceid: int
    rptids: list[int]


class AlarmDef(_Base):
    id: int
    text: str
    category: int = 6           # ALCD low 7 bits
    enabled: bool = True


class ParamDef(_Base):
    name: str
    type: str = "A"
    required: bool = True


class CommandDef(_Base):
    name: str
    params: list[ParamDef] = Field(default_factory=list)
    allowed_control_states: list[str] = Field(default_factory=lambda: ["on_line_remote"])
    ack: Literal["sync", "async"] = "async"


class ProcessBehaviorCfg(_Base):
    duration: float = 10.0
    tick: float = 0.5
    temp_target: float = 200.0
    complete_event: str = "ProcessCompleted"
    # Real tools usually keep processing when the link drops; design doc §13 says to stop
    # timers on disconnect. Kept configurable -- DECIDE which one your EAP tests need.
    abort_on_disconnect: bool = True

    @field_validator("duration", "tick", mode="before")
    @classmethod
    def _dur(cls, v: Any) -> float:
        return parse_duration(v)


class Profile(_Base):
    schema_version: int = 1
    equipment: EquipmentSection
    hsms: HsmsSection = Field(default_factory=HsmsSection)
    gem: GemSection = Field(default_factory=GemSection)
    variables: VariablesSection = Field(default_factory=VariablesSection)
    events: list[EventDef] = Field(default_factory=list)
    predefined_reports: list[ReportDef] = Field(default_factory=list)
    predefined_links: list[LinkDef] = Field(default_factory=list)
    alarms: list[AlarmDef] = Field(default_factory=list)
    commands: list[CommandDef] = Field(default_factory=list)
    process_behavior: ProcessBehaviorCfg = Field(default_factory=ProcessBehaviorCfg)
