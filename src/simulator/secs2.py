"""Neutral SECS-II item model used by the whole simulator.

The core (model / gem / behavior / control) only ever sees these ``Item`` objects.
Conversion from/to secsgem's own variable types lives in adapters/secsgem_adapter.py.

MVP limitation: numeric / boolean items hold ONE scalar (no multi-element arrays).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

INT_FMTS = {"I1", "I2", "I4", "I8", "U1", "U2", "U4", "U8"}
FLOAT_FMTS = {"F4", "F8"}
VALID_FMTS = {"L", "A", "B", "BOOLEAN"} | INT_FMTS | FLOAT_FMTS


class FormatError(Exception):
    """Message body does not have the expected SECS-II structure (-> S9F7)."""


@dataclass(frozen=True)
class Item:
    fmt: str
    value: Any  # L: tuple[Item]; A: str; B: bytes; BOOLEAN: bool; ints: int; floats: float

    def __post_init__(self) -> None:
        if self.fmt not in VALID_FMTS:
            raise ValueError(f"unknown SECS-II format {self.fmt!r}")


# ---- constructors -----------------------------------------------------------
def L(*items: Item) -> Item:
    return Item("L", tuple(items))


def A(s: str) -> Item:
    return Item("A", str(s))


def B(*values: int) -> Item:
    return Item("B", bytes(values))


def BOOL(v: bool) -> Item:
    return Item("BOOLEAN", bool(v))


def U1(n: int) -> Item:
    return Item("U1", int(n))


def U2(n: int) -> Item:
    return Item("U2", int(n))


def U4(n: int) -> Item:
    return Item("U4", int(n))


def F4(x: float) -> Item:
    return Item("F4", float(x))


def make_item(fmt: str, value: Any) -> Item:
    """Build an item of a given format from a python value (used by variable store)."""
    if fmt == "L":
        return L(*value)
    if fmt == "A":
        return A(value)
    if fmt == "B":
        return Item("B", bytes([value]) if isinstance(value, int) else bytes(value))
    if fmt == "BOOLEAN":
        return BOOL(value)
    if fmt in INT_FMTS:
        return Item(fmt, int(value))
    if fmt in FLOAT_FMTS:
        return Item(fmt, float(value))
    raise ValueError(f"unknown format {fmt!r}")


def default_value(fmt: str) -> Any:
    if fmt == "A":
        return ""
    if fmt == "B":
        return b""
    if fmt == "BOOLEAN":
        return False
    if fmt in INT_FMTS:
        return 0
    if fmt in FLOAT_FMTS:
        return 0.0
    raise ValueError(fmt)


# ---- accessors (raise FormatError on mismatch) --------------------------------
def as_list(item: Optional[Item], n: Optional[int] = None) -> tuple:
    if item is None or item.fmt != "L":
        raise FormatError("expected list")
    if n is not None and len(item.value) != n:
        raise FormatError(f"expected list of {n}, got {len(item.value)}")
    return item.value


def _scalar(item: Item):
    if isinstance(item.value, tuple) and item.fmt != "L":
        raise FormatError(f"array {item.fmt} items are not supported (MVP)")
    return item.value


def as_int(item: Item) -> int:
    if item.fmt in INT_FMTS:
        return _scalar(item)
    if item.fmt == "B" and len(item.value) == 1:  # ACK-style single byte
        return item.value[0]
    raise FormatError(f"expected integer item, got {item.fmt}")


def as_float(item: Item) -> float:
    if item.fmt in FLOAT_FMTS or item.fmt in INT_FMTS:
        return float(_scalar(item))
    raise FormatError(f"expected numeric item, got {item.fmt}")


def as_str(item: Item) -> str:
    if item.fmt != "A":
        raise FormatError(f"expected ASCII item, got {item.fmt}")
    return item.value


def as_bool(item: Item) -> bool:
    if item.fmt == "BOOLEAN":
        return bool(_scalar(item))
    if item.fmt == "B" and len(item.value) == 1:
        return bool(item.value[0])
    raise FormatError(f"expected boolean item, got {item.fmt}")


def item_to_py(item: Item) -> Any:
    if item.fmt == "L":
        return [item_to_py(i) for i in item.value]
    return item.value


# ---- SML --------------------------------------------------------------------
def to_sml(item: Item, indent: int = 0) -> str:
    pad = "  " * indent
    if item.fmt == "L":
        if not item.value:
            return f"{pad}<L[0]>"
        inner = "\n".join(to_sml(i, indent + 1) for i in item.value)
        return f"{pad}<L[{len(item.value)}]\n{inner}\n{pad}>"
    if item.fmt == "A":
        return f'{pad}<A "{item.value}">'
    if item.fmt == "B":
        if not item.value:
            return f"{pad}<B>"
        return f"{pad}<B " + " ".join(f"0x{b:02X}" for b in item.value) + ">"
    if item.fmt == "BOOLEAN":
        return f"{pad}<BOOLEAN {'T' if item.value else 'F'}>"
    return f"{pad}<{item.fmt} {item.value}>"


def message_to_sml(stream: int, function: int, wbit: bool, body: Optional[Item]) -> str:
    head = f"S{stream}F{function}" + (" W" if wbit else "")
    return head + ("\n" + to_sml(body) if body is not None else "") + "\n."
