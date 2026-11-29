from datetime import datetime

from simulator.model.clock import Clock


def test_set_wall_changes_offset_not_monotonic():
    t = {"m": 100.0, "w": 1_700_000_000.0}
    c = Clock(mono=lambda: t["m"], wall=lambda: t["w"])
    before = c.monotonic()
    c.set_wall(datetime(2030, 1, 1, 12, 0, 0))
    assert c.monotonic() == before              # internal timers unaffected (design constraint #3)
    assert c.format_wall(16).startswith("20300101120000")
    t["m"] += 5
    assert c.format_wall(16).startswith("20300101120005")


def test_parse_formats():
    assert Clock.parse_wall("300101120000").year == 2030
    assert Clock.parse_wall("2030010112000000").hour == 12
