import pytest

from simulator.secs2 import A, B, BOOL, F4, FormatError, Item, L, U1, U2, U4, as_int
from simulator.secs2_codec import decode_body, decode_item, encode_item


def roundtrip(item):
    assert decode_item(encode_item(item)) == item


def test_roundtrip_scalars():
    for it in [A("hello"), A(""), B(0, 255), B(), BOOL(True), BOOL(False), U1(7), U2(65535), U4(4_000_000_000),
               F4(1.5), Item("I1", -5), Item("I2", -300), Item("I4", -70000), Item("I8", -2**40),
               Item("U8", 2**40), Item("F8", 3.25)]:
        roundtrip(it)


def test_roundtrip_nested_lists():
    roundtrip(L())
    roundtrip(L(A("x"), L(U4(1), L(B(1))), L()))


def test_known_bytes():
    assert encode_item(U4(7)).hex() == "b104" + "00000007"
    assert encode_item(A("abc")).hex() == "4103616263"
    assert encode_item(L(A("a"), U1(1))).hex() == "0102" + "410161" + "a501" + "01"


def test_long_item_uses_two_length_bytes():
    it = A("x" * 300)
    enc = encode_item(it)
    assert enc[0] & 0x03 == 2
    roundtrip(it)


def test_empty_body_is_none():
    assert decode_body(b"") is None


@pytest.mark.parametrize("bad", [
    b"\x41",                    # truncated length
    b"\x41\x05abc",             # truncated data
    b"\x01\x02\x41\x01a",       # list claims 2 elements, only 1 present
    b"\x41\x01a\x00",           # trailing garbage
    b"\xfc\x01\x00",            # unknown format code
    b"\xb1\x03\x00\x00\x01",    # U4 with length 3
])
def test_malformed_raises_format_error(bad):
    with pytest.raises(FormatError):
        decode_item(bad)


def test_array_items_decode_but_accessors_reject():
    it = decode_item(bytes([0xB1, 8]) + (1).to_bytes(4, "big") + (2).to_bytes(4, "big"))
    assert it.fmt == "U4" and it.value == (1, 2)
    with pytest.raises(FormatError):
        as_int(it)
