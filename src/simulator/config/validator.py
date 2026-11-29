"""Startup validation (design doc v1.5 §8.3). Collects ALL problems, then fails fast."""
from __future__ import annotations

from collections import Counter

from simulator.config.models import Profile
from simulator.secs2 import VALID_FMTS

CONTROL_STATE_SLUGS = {"offline", "attempt_online", "host_offline", "on_line_local", "on_line_remote"}
SCALAR_FMTS = VALID_FMTS - {"L"}


class ConfigError(Exception):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("invalid profile:\n  - " + "\n  - ".join(errors))


def _dups(label: str, values: list) -> list[str]:
    return [f"duplicate {label}: {v!r}" for v, n in Counter(values).items() if n > 1]


def validate_profile(p: Profile) -> list[str]:
    errs: list[str] = []
    v = p.variables

    # VID space (SV / DV / EC share it)
    vids = [x.id for x in v.sv] + [x.id for x in v.dv] + [x.id for x in v.ec]
    errs += _dups("VID (SVID/DVID/ECID share one space)", vids)
    errs += _dups("variable name", [x.name for x in v.sv] + [x.name for x in v.dv] + [x.name for x in v.ec])
    errs += _dups("CEID", [e.id for e in p.events])
    errs += _dups("event name", [e.name for e in p.events])
    errs += _dups("ALID", [a.id for a in p.alarms])
    errs += _dups("command name", [c.name for c in p.commands])
    errs += _dups("predefined RPTID", [r.rptid for r in p.predefined_reports])

    # types
    for x in list(v.sv) + list(v.dv) + list(v.ec):
        if x.type not in SCALAR_FMTS:
            errs.append(f"variable {x.name!r}: unsupported type {x.type!r} (MVP supports scalars only)")
    for c in p.commands:
        for prm in c.params:
            if prm.type not in SCALAR_FMTS:
                errs.append(f"command {c.name!r} param {prm.name!r}: bad type {prm.type!r}")

    # EC ranges
    for ec in v.ec:
        if ec.min is not None and ec.max is not None and ec.min > ec.max:
            errs.append(f"EC {ec.name!r}: min > max")
        if ec.default is not None and isinstance(ec.default, (int, float)):
            if ec.min is not None and ec.default < ec.min:
                errs.append(f"EC {ec.name!r}: default < min")
            if ec.max is not None and ec.default > ec.max:
                errs.append(f"EC {ec.name!r}: default > max")

    # references
    vid_set, ceid_set = set(vids), {e.id for e in p.events}
    rptid_set = {r.rptid for r in p.predefined_reports}
    for r in p.predefined_reports:
        for vid in r.vids:
            if vid not in vid_set:
                errs.append(f"predefined report {r.rptid}: unknown VID {vid}")
    for ln in p.predefined_links:
        if ln.ceid not in ceid_set:
            errs.append(f"predefined link: unknown CEID {ln.ceid}")
        for rid in ln.rptids:
            if rid not in rptid_set:
                errs.append(f"predefined link CEID {ln.ceid}: unknown RPTID {rid}")
    for c in p.commands:
        for s in c.allowed_control_states:
            if s not in CONTROL_STATE_SLUGS:
                errs.append(f"command {c.name!r}: unknown control state {s!r}")
    names = {e.name for e in p.events}
    if p.process_behavior.complete_event not in names:
        errs.append(f"process_behavior.complete_event {p.process_behavior.complete_event!r} is not a defined event")
    for src in ("clock", "control_state", "processing_state"):
        if sum(1 for s in v.sv if s.source == src) > 1:
            errs.append(f"more than one SV with source {src!r}")
    return errs
