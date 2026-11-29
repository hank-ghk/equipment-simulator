"""GEM message handlers (Phase 1-3 + minimal S2F41). Each handler: Message -> Optional[Message].

All handlers read the model through ``eq.<x>`` at call time (never cache sub-objects) so that
``eq.reset()`` is safe. Mutations happen under ``eq.lock``.

TODO (not yet implemented, see README): S1F23/F24 is done; S6F15/F19, S5F5/F7, S2F49, S7*, S2F43...
"""
from __future__ import annotations

import logging
from typing import Optional

from simulator.adapters.base import Message
from simulator.behavior.process import ProcessBehavior
from simulator.gem.dispatcher import Dispatcher
from simulator.model.equipment import Equipment
from simulator.model.state_machines import CommState
from simulator.secs2 import (A, B, FormatError, Item, L, U4, as_bool, as_int, as_list, as_str,
                             INT_FMTS, item_to_py)

log = logging.getLogger("simulator.gem")


def _reply(msg: Message, function: int, body: Optional[Item]) -> Message:
    return Message(msg.stream, function, False, body, msg.system_bytes, msg.session_id, msg.connection_id)


def _ids(body: Optional[Item]) -> list[int]:
    return [as_int(i) for i in as_list(body)]


def register_all(d: Dispatcher, eq: Equipment, behavior: ProcessBehavior) -> None:
    p = eq.profile.equipment

    # ------------------------------------------------------------------ S1
    def s1f1(msg):                                   # Are You There -> On Line Data
        with eq.lock:
            offline = eq.control.state.name == "EQUIPMENT_OFFLINE"
        return _reply(msg, 2, L() if offline else L(A(p.mdln), A(p.softrev)))

    def s1f13(msg):                                  # Establish Communications
        with eq.lock:
            eq.comm = CommState.COMMUNICATING
        return _reply(msg, 14, L(B(0), L(A(p.mdln), A(p.softrev))))

    def s1f3(msg):                                   # Selected Equipment Status
        ids = _ids(msg.body)
        with eq.lock:
            ids = ids or eq.variables.all_sv_ids()
            vals = [eq.variables.sv_item(i) if eq.variables.is_sv(i) else L() for i in ids]
        return _reply(msg, 4, L(*vals))

    def s1f11(msg):                                  # SV Namelist
        ids = _ids(msg.body)
        with eq.lock:
            ids = ids or eq.variables.all_sv_ids()
            rows = []
            for i in ids:
                if eq.variables.is_sv(i):
                    sv = eq.variables.sv[i]
                    rows.append(L(U4(i), A(sv.name), A(sv.units)))
                else:
                    rows.append(L(U4(i), A(""), A("")))
        return _reply(msg, 12, L(*rows))

    def s1f15(msg):                                  # Request OFF-LINE -> OFLACK
        with eq.lock:
            return _reply(msg, 16, B(eq.control.host_request_offline()))

    def s1f17(msg):                                  # Request ON-LINE -> ONLACK
        with eq.lock:
            return _reply(msg, 18, B(eq.control.host_request_online()))

    def s1f23(msg):                                  # Collection Event Namelist
        ids = _ids(msg.body)
        with eq.lock:
            ids = ids or list(eq.events.defs)
            rows = []
            for c in ids:
                if c in eq.events.defs:
                    vids = [v for r in eq.events.links.get(c, []) for v in eq.events.reports.get(r, [])]
                    rows.append(L(U4(c), A(eq.events.defs[c].name), L(*[U4(v) for v in vids])))
                else:
                    rows.append(L(U4(c), A(""), L()))
        return _reply(msg, 24, L(*rows))

    # ------------------------------------------------------------------ S2
    def s2f13(msg):                                  # EC Request
        ids = _ids(msg.body)
        with eq.lock:
            ids = ids or eq.variables.all_ec_ids()
            vals = [eq.variables.ec_item(i) if i in eq.variables.ec else L() for i in ids]
        return _reply(msg, 14, L(*vals))

    def s2f15(msg):                                  # EC Send -> EAC (atomic)
        pairs = []
        for row in as_list(msg.body):
            ecid, val = as_list(row, 2)
            pairs.append((as_int(ecid), val))
        with eq.lock:
            return _reply(msg, 16, B(eq.variables.write_ec_batch(pairs)))

    def s2f29(msg):                                  # EC Namelist
        ids = _ids(msg.body)
        with eq.lock:
            ids = ids or eq.variables.all_ec_ids()
            rows = []
            for i in ids:
                if i in eq.variables.ec:
                    d = eq.variables.ec[i]
                    rows.append(L(U4(i), A(d.name), _num(d.type, d.min),
                                  _num(d.type, d.max), _num(d.type, d.default), A(d.units)))
                else:
                    rows.append(L(U4(i), A(""), L(), L(), L(), A("")))
        return _reply(msg, 30, L(*rows))

    def s2f17(msg):                                  # Date and Time Request
        return _reply(msg, 18, A(eq.clock.format_wall(16)))

    def s2f31(msg):                                  # Date and Time Set -> TIACK
        from simulator.model.clock import Clock
        try:
            dt = Clock.parse_wall(msg.body.value if msg.body is not None and msg.body.fmt == "A" else "")
        except ValueError:
            return _reply(msg, 32, B(1))
        with eq.lock:
            eq.clock.set_wall(dt)                    # offset only; internal timers untouched
        return _reply(msg, 32, B(0))

    def s2f33(msg):                                  # Define Report -> DRACK
        _dataid, rlist = as_list(msg.body, 2)
        reports = []
        for r in as_list(rlist):
            rptid, vids = as_list(r, 2)
            reports.append((as_int(rptid), [as_int(v) for v in as_list(vids)]))
        with eq.lock:
            if not eq.profile.gem.allow_dynamic_report:
                return _reply(msg, 34, B(2))
            return _reply(msg, 34, B(eq.events.define_reports(reports, eq.variables.vid_exists)))

    def s2f35(msg):                                  # Link Event Report -> LRACK
        _dataid, llist = as_list(msg.body, 2)
        links = []
        for ln in as_list(llist):
            ceid, rptids = as_list(ln, 2)
            links.append((as_int(ceid), [as_int(r) for r in as_list(rptids)]))
        with eq.lock:
            return _reply(msg, 36, B(eq.events.link_reports(links)))

    def s2f37(msg):                                  # Enable/Disable Event Report -> ERACK
        ceed, ceids = as_list(msg.body, 2)
        enable = as_bool(ceed)
        ids = [as_int(c) for c in as_list(ceids)]
        with eq.lock:
            return _reply(msg, 38, B(eq.events.set_enabled(enable, ids)))

    def s2f41(msg):                                  # Host Command -> HCACK + CPACK list
        rcmd, plist = as_list(msg.body, 2)
        if rcmd.fmt != "A":
            return _reply(msg, 42, L(B(1), L()))     # numeric RCMD codes not supported in MVP
        name = as_str(rcmd)
        params: dict = {}
        for row in as_list(plist):
            cpname, cpval = as_list(row, 2)
            params[as_str(cpname)] = cpval
        with eq.lock:
            cmd = eq.commands.get(name)
            if cmd is None:
                return _reply(msg, 42, L(B(1), L()))                       # HCACK 1: no such command
            if eq.control.state.slug not in cmd.allowed_control_states:
                return _reply(msg, 42, L(B(2), L()))                       # HCACK 2: cannot perform now
            bad: list[tuple[str, int]] = []
            declared = {x.name: x for x in cmd.params}
            for pname, item in params.items():
                if pname not in declared:
                    bad.append((pname, 1))                                 # CPACK 1: name unknown
                elif item.fmt != declared[pname].type and not (item.fmt in INT_FMTS and declared[pname].type in INT_FMTS):
                    bad.append((pname, 3))                                 # CPACK 3: illegal format
            for x in cmd.params:
                if x.required and x.name not in params:
                    bad.append((x.name, 2))                                # TODO align CPACK for "missing" with spec
            if bad:
                return _reply(msg, 42, L(B(3), L(*[L(A(n), B(c)) for n, c in bad])))
            hcack = behavior.handle(name, {k: item_to_py(v) for k, v in params.items()})
            return _reply(msg, 42, L(B(hcack), L()))

    # ------------------------------------------------------------------ S5
    def s5f3(msg):                                   # Enable/Disable Alarm -> ACKC5
        aled, alid = as_list(msg.body, 2)
        enable = bool(aled.value[0] & 0x80) if aled.fmt == "B" and aled.value else as_bool(aled)
        ids = [] if alid.fmt == "L" else [as_int(alid)]
        with eq.lock:
            return _reply(msg, 4, B(eq.alarms.set_enabled(enable, ids)))

    for sf, h in {
        (1, 1): s1f1, (1, 3): s1f3, (1, 11): s1f11, (1, 13): s1f13, (1, 15): s1f15, (1, 17): s1f17,
        (1, 23): s1f23, (2, 13): s2f13, (2, 15): s2f15, (2, 17): s2f17, (2, 29): s2f29,
        (2, 31): s2f31, (2, 33): s2f33, (2, 35): s2f35, (2, 37): s2f37, (2, 41): s2f41,
        (5, 3): s5f3,
    }.items():
        d.register(sf[0], sf[1], h)


def _num(fmt: str, v) -> Item:
    from simulator.secs2 import make_item
    return make_item(fmt, v if v is not None else 0)
