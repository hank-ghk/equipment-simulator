"""Minimal SECS-II binary codec for ``simulator.secs2.Item`` (no third-party dependency).

Item header byte = (format_code << 2) | number_of_length_bytes (1..3); then the length; then data.
For lists the length is the NUMBER OF ELEMENTS, for everything else the number of BYTES.

Numeric / boolean items with more than one element decode to an Item whose value is a tuple;
the accessors in secs2.py (as_int, ...) reject such arrays with FormatError (MVP limitation).
"""
from __future__ import annotations

import struct
from typing import Optional, Tuple

from simulator.secs2 import FormatError, Item

_CODE = {"L": 0o00, "B": 0o10, "BOOLEAN": 0o11, "A": 0o20,
         "I8": 0o30, "I1": 0o31, "I2": 0o32, "I4": 0o34,
         "F8": 0o40, "F4": 0o44, "U8": 0o50, "U1": 0o51, "U2": 0o52, "U4": 0o54}
_FMT = {v: k for k, v in _CODE.items()}
_JIS8 = 0o21                       # recognised but unsupported
_STRUCT = {"I1": ">b", "I2": ">h", "I4": ">i", "I8": ">q",
           "U1": ">B", "U2": ">H", "U4": ">I", "U8": ">Q", "F4": ">f", "F8": ">d"}
_MAX_DEPTH = 64


def _header(code: int, length: int) -> bytes:
    if length < 0x100:
        n = 1
    elif length < 0x10000:
        n = 2
    elif length < 0x1000000:
        n = 3
    else:
        raise FormatError("item too long")
    return bytes([(code << 2) | n]) + length.to_bytes(n, "big")


def encode_item(item: Item) -> bytes:
    fmt, v = item.fmt, item.value
    if fmt == "L":
        return _header(_CODE["L"], len(v)) + b"".join(encode_item(i) for i in v)
    if fmt == "A":
        data = v.encode("latin-1", errors="replace")
    elif fmt == "B":
        data = bytes(v)
    elif fmt == "BOOLEAN":
        vals = v if isinstance(v, tuple) else (v,)
        data = bytes(1 if x else 0 for x in vals)
    else:
        vals = v if isinstance(v, tuple) else (v,)
        data = b"".join(struct.pack(_STRUCT[fmt], x) for x in vals)
    return _header(_CODE[fmt], len(data)) + data


def _decode_at(data: bytes, pos: int, depth: int) -> Tuple[Item, int]:
    if depth > _MAX_DEPTH:
        raise FormatError("nesting too deep")
    if pos >= len(data):
        raise FormatError("truncated item header")
    first = data[pos]
    code, nlen = first >> 2, first & 0x03
    if nlen == 0:
        raise FormatError("zero length-of-length bytes")
    if pos + 1 + nlen > len(data):
        raise FormatError("truncated length")
    length = int.from_bytes(data[pos + 1:pos + 1 + nlen], "big")
    pos += 1 + nlen
    if code == _JIS8:
        raise FormatError("JIS-8 items are not supported")
    fmt = _FMT.get(code)
    if fmt is None:
        raise FormatError(f"unknown format code 0o{code:o}")
    if fmt == "L":
        items = []
        for _ in range(length):
            it, pos = _decode_at(data, pos, depth + 1)
            items.append(it)
        return Item("L", tuple(items)), pos
    if pos + length > len(data):
        raise FormatError("truncated item data")
    raw = data[pos:pos + length]
    pos += length
    if fmt == "A":
        return Item("A", raw.decode("latin-1")), pos
    if fmt == "B":
        return Item("B", bytes(raw)), pos
    if fmt == "BOOLEAN":
        vals = tuple(bool(b) for b in raw)
        return Item("BOOLEAN", vals[0] if len(vals) == 1 else vals), pos
    size = struct.calcsize(_STRUCT[fmt])
    if length % size:
        raise FormatError(f"{fmt} length {length} is not a multiple of {size}")
    vals = tuple(struct.unpack(_STRUCT[fmt], raw[i:i + size])[0] for i in range(0, length, size))
    return Item(fmt, vals[0] if len(vals) == 1 else vals), pos


def decode_item(data: bytes) -> Item:
    item, pos = _decode_at(data, 0, 0)
    if pos != len(data):
        raise FormatError("trailing bytes after item")
    return item


def decode_body(data: bytes) -> Optional[Item]:
    """Message body -> Item (None for an empty body)."""
    return decode_item(data) if data else None


def encode_body(item: Optional[Item]) -> bytes:
    return b"" if item is None else encode_item(item)
