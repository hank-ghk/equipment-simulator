"""SV / DV / EC store. SV are read-only for the Host; only EC are writable (S2F15)."""
from __future__ import annotations

from typing import Any, Callable, Optional

from simulator.config.models import Profile
from simulator.secs2 import (FLOAT_FMTS, INT_FMTS, FormatError, Item, L, A, U4, as_float, as_int,
                             as_str, default_value, make_item)

NUMERIC = INT_FMTS | FLOAT_FMTS


class VariableStore:
    def __init__(self, profile: Profile, providers: dict[str, Callable[[], Any]]) -> None:
        v = profile.variables
        self._providers = providers
        self.sv = {x.id: x for x in v.sv}
        self.dv = {x.id: x for x in v.dv}
        self.ec = {x.id: x for x in v.ec}
        self._sv_vals: dict[int, Any] = {
            x.id: (x.idle if x.idle is not None else default_value(x.type)) for x in v.sv}
        self._dv_vals: dict[int, Any] = {x.id: default_value(x.type) for x in v.dv}
        self._ec_vals: dict[int, Any] = {
            x.id: (x.default if x.default is not None else default_value(x.type)) for x in v.ec}
        self._names: dict[str, int] = {x.name: x.id for x in list(v.sv) + list(v.dv) + list(v.ec)}

    # lookup --------------------------------------------------------------
    def resolve(self, key: int | str) -> int:
        return self._names[key] if isinstance(key, str) else key

    def vid_exists(self, vid: int) -> bool:
        return vid in self.sv or vid in self.dv or vid in self.ec

    def is_sv(self, vid: int) -> bool:
        return vid in self.sv

    def all_sv_ids(self) -> list[int]:
        return list(self.sv)

    def all_ec_ids(self) -> list[int]:
        return list(self.ec)

    # reads ---------------------------------------------------------------
    def sv_value(self, vid: int) -> Any:
        d = self.sv[vid]
        if d.source:
            return self._providers[d.source]()
        return self._sv_vals[vid]

    def read_vid(self, vid: int) -> Item:
        """Value of any VID as an Item (empty list if unknown). Used for reports/snapshots."""
        if vid in self.sv:
            return make_item(self.sv[vid].type, self.sv_value(vid))
        if vid in self.dv:
            return make_item(self.dv[vid].type, self._dv_vals[vid])
        if vid in self.ec:
            return make_item(self.ec[vid].type, self._ec_vals[vid])
        return L()

    def sv_item(self, vid: int) -> Item:
        return self.read_vid(vid)

    def ec_item(self, ecid: int) -> Item:
        return self.read_vid(ecid)

    # writes (model side) ---------------------------------------------------
    def set_sv(self, key: int | str, value: Any) -> None:
        vid = self.resolve(key)
        if self.sv[vid].source:
            raise ValueError(f"SV {self.sv[vid].name!r} is driven by the state machine / clock")
        self._sv_vals[vid] = value

    def set_dv(self, key: int | str, value: Any) -> None:
        self._dv_vals[self.resolve(key)] = value

    def get(self, key: int | str) -> Any:
        vid = self.resolve(key)
        if vid in self.sv:
            return self.sv_value(vid)
        if vid in self.dv:
            return self._dv_vals[vid]
        return self._ec_vals[vid]

    # EC writes from Host (S2F15): all-or-nothing --------------------------------
    def write_ec_batch(self, pairs: list[tuple[int, Item]]) -> int:
        """Returns EAC: 0 ok, 1 unknown ECID, 3 out of range. Nothing is applied unless all pass."""
        parsed: list[tuple[int, Any]] = []
        for ecid, item in pairs:
            if ecid not in self.ec:
                return 1
            d = self.ec[ecid]
            if d.type in NUMERIC:
                if item.fmt not in NUMERIC:
                    raise FormatError(f"EC {d.name}: expected numeric")
                val: Any = as_int(item) if d.type in INT_FMTS else as_float(item)
                if (d.min is not None and val < d.min) or (d.max is not None and val > d.max):
                    return 3
            elif d.type == "A":
                val = as_str(item)
            else:
                val = item.value
            parsed.append((ecid, val))
        for ecid, val in parsed:
            self._ec_vals[ecid] = val
        return 0
