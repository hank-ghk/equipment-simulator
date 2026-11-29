"""S9Fx construction (design doc v1.5 §11). S9 bodies carry the offending message header."""
from __future__ import annotations

from simulator.adapters.base import Message, build_header
from simulator.secs2 import B


def _s9(function: int, offending: Message) -> Message:
    hdr = offending.header or build_header(offending)
    return Message(9, function, wbit=False, body=B(*hdr), session_id=offending.session_id,
                   connection_id=offending.connection_id)


def s9f1_unrecognized_device_id(m: Message) -> Message: return _s9(1, m)
def s9f3_unrecognized_stream(m: Message) -> Message: return _s9(3, m)      # spec says SHEAD; same 10 bytes here
def s9f5_unrecognized_function(m: Message) -> Message: return _s9(5, m)
def s9f7_illegal_data(m: Message) -> Message: return _s9(7, m)
def s9f9_transaction_timeout(m: Message) -> Message: return _s9(9, m)
def s9f11_data_too_long(m: Message) -> Message: return _s9(11, m)
