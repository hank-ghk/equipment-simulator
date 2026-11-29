from simulator.secs2 import A, L, U4
from simulator.model.state_machines import CommState
from tests.conftest import ack


def test_s1f13_establishes_communication(sim, host):
    assert sim.eq.comm == CommState.NOT_COMMUNICATING
    reply = host.establish()
    assert reply.sf == "S1F14"
    assert reply.body.value[0].value == b"\x00"                       # COMMACK=0
    assert reply.body.value[1].value[0].value == "SIM-ETCH-01"        # MDLN
    assert sim.eq.comm == CommState.COMMUNICATING


def test_s1f1_are_you_there(online, host):
    reply = host.send(1, 1, None)
    assert reply.sf == "S1F2" and reply.body.value[0].value == "SIM-ETCH-01"


def test_messages_before_communication_are_aborted(sim, host):
    reply = host.send(1, 3, L())
    assert reply.sf == "S1F0"                                         # not communicating -> abort


def test_s1f3_reads_sv(online, host):
    reply = host.send(1, 3, L(U4(101), U4(9999)))
    assert reply.sf == "S1F4"
    assert reply.body.value[0].value == 25.0                          # ChamberTemp idle
    assert reply.body.value[1].fmt == "L" and reply.body.value[1].value == ()   # unknown SVID -> L[0]


def test_system_bytes_echoed(online, host):
    reply = host.send(1, 1, None)
    assert reply.system_bytes != 0


def test_online_offline_requests(online, host):
    assert ack(host.send(1, 15, None)) == 0                           # OFLACK
    assert online.eq.control.state.slug == "host_offline"
    assert ack(host.send(1, 17, None)) == 0                           # ONLACK
    assert online.eq.control.state.slug == "on_line_remote"
    assert ack(host.send(1, 17, None)) == 2                           # already online


def test_s2f31_changes_clock_only(online, host):
    reply = host.send(2, 31, A("2030010112000000"))
    assert ack(reply) == 0
    assert online.eq.variables.get("Clock").startswith("20300101")
