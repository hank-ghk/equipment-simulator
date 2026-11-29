from __future__ import annotations

from pathlib import Path

import pytest

from simulator.adapters.fake_adapter import FakeAdapter
from simulator.app import Simulator
from simulator.config.loader import load_profile
from simulator.secs2 import A, B, BOOL, F4, L, U4, Item

PROFILE = Path(__file__).resolve().parents[1] / "config" / "profile.generic.yaml"


class Host:
    """Tiny Host-side helper that builds request bodies and talks through the FakeAdapter."""

    def __init__(self, adapter: FakeAdapter) -> None:
        self.a = adapter

    def send(self, s: int, f: int, body: Item | None = None, **kw):
        return self.a.host_send(s, f, body, **kw)

    def establish(self):
        return self.send(1, 13, L())

    def define_report(self, rptid: int, vids: list[int]):
        return self.send(2, 33, L(U4(0), L(L(U4(rptid), L(*[U4(v) for v in vids])))))

    def link(self, ceid: int, rptids: list[int]):
        return self.send(2, 35, L(U4(0), L(L(U4(ceid), L(*[U4(r) for r in rptids])))))

    def enable(self, ceids: list[int] | None = None, on: bool = True):
        return self.send(2, 37, L(BOOL(on), L(*[U4(c) for c in (ceids or [])])))

    def start(self, lot: str = "LOT001", ppid: str = "RECIPE_A"):
        return self.send(2, 41, L(A("START"), L(L(A("LotID"), A(lot)), L(A("PPID"), A(ppid)))))

    def stop(self):
        return self.send(2, 41, L(A("STOP"), L()))


def ack(reply) -> int:
    """First byte of a B ack item."""
    return reply.body.value[0]


@pytest.fixture
def profile():
    p = load_profile(PROFILE)
    p.process_behavior.duration = 0.3      # fast runs for tests
    p.process_behavior.tick = 0.05
    return p


@pytest.fixture
def sim(profile):
    adapter = FakeAdapter(profile.equipment.device_id)
    s = Simulator(profile, adapter, threaded_sender=False)   # tests call sim.sender.pump()
    s.start()
    yield s
    s.stop()


@pytest.fixture
def host(sim):
    return Host(sim.adapter)


@pytest.fixture
def online(sim, host):
    """Simulator with GEM communication established."""
    host.establish()
    return sim
