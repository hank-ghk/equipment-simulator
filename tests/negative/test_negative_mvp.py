"""MVP must-pass negative tests (design doc v1.5 §15.2): N1 N3 N5 N6 N7 N8 N9 (+ process flow).

Principle: 'message got through' is not 'semantics correct'. Each test provokes the condition
and checks the simulator does NOT behave leniently.
"""
import time

from simulator.secs2 import A, B, F4, L, U4
from simulator.model.state_machines import ControlState, ProcessingState
from tests.conftest import ack


def hcack(reply) -> int:
    return reply.body.value[0].value[0]


# ---- N1: Local mode must reject START ------------------------------------------------
def test_n1_local_rejects_start(online, host):
    online.eq.control.operator_set(ControlState.ONLINE_LOCAL)
    host.enable()                                              # all events on
    online.sender.pump()                                       # drop ControlStateChange noise
    cursor = online.history.cursor()
    reply = host.start()
    assert reply.sf == "S2F42" and hcack(reply) == 2           # must refuse
    assert online.eq.processing.state == ProcessingState.IDLE  # state unchanged
    online.sender.pump()
    started = [m for m in online.adapter.sent_sf("S6F11") if m.body.value[1].value == 1001]
    assert started == []                                       # no ProcessStarted event
    assert online.history.expect_no("tx", "S6F11", {"ceid": 1001}, within=0.1, since=cursor)


# ---- N3: event snapshot is frozen at trigger time -------------------------------------
def test_n3_event_snapshot_not_polluted_by_later_changes(online, host):
    assert ack(host.define_report(11, [101])) == 0             # RPTID 11 = {ChamberTemp}
    assert ack(host.link(1010, [11])) == 0                     # hang it on ControlStateChange
    assert ack(host.enable([1010])) == 0
    online.eq.variables.set_sv("ChamberTemp", 25.0)
    online.eq.control.operator_set(ControlState.ONLINE_LOCAL)  # trigger CE -> snapshot now
    online.eq.variables.set_sv("ChamberTemp", 999.0)           # change BEFORE the message is sent
    online.sender.pump()
    ev = online.adapter.sent_sf("S6F11")[-1]
    rpt = ev.body.value[2].value[0]                            # first report
    assert rpt.value[0].value == 11
    assert rpt.value[1].value[0].value == 25.0                 # the value at trigger time, not 999


# ---- N5: EC write out of range -------------------------------------------------------
def test_n5_ec_out_of_range_rejected_value_unchanged(online, host):
    before = online.eq.variables.get("ChamberTempHighLimit")
    reply = host.send(2, 15, L(L(U4(301), F4(600.0))))         # max is 500
    assert reply.sf == "S2F16" and ack(reply) == 3
    assert online.eq.variables.get("ChamberTempHighLimit") == before
    assert ack(host.send(2, 15, L(L(U4(301), F4(300.0))))) == 0
    assert online.eq.variables.get("ChamberTempHighLimit") == 300.0
    assert ack(host.send(2, 15, L(L(U4(9999), F4(1.0))))) == 1  # unknown ECID


def test_n5_ec_batch_is_atomic(online, host):
    reply = host.send(2, 15, L(L(U4(301), F4(300.0)), L(U4(302), Item_u2(99999))))
    assert ack(reply) == 3
    assert online.eq.variables.get("ChamberTempHighLimit") == 250.0   # first write NOT applied


def Item_u2(n):
    from simulator.secs2 import U2
    return U2(n)


# ---- N6: S2F33 with unknown VID -> DRACK=4, nothing applied -----------------------------
def test_n6_define_report_unknown_vid_is_atomic(online, host):
    reply = host.send(2, 33, L(U4(0), L(L(U4(11), L(U4(101))), L(U4(12), L(U4(9999))))))
    assert ack(reply) == 4
    assert online.eq.events.reports == {}                      # report 11 must NOT be half-applied


def test_n6_redefining_existing_report_rejected(online, host):
    assert ack(host.define_report(11, [101])) == 0
    assert ack(host.define_report(11, [102])) == 3             # DRACK 3: already defined
    assert online.eq.events.reports[11] == [101]


# ---- N7: S2F35 with unknown CEID / RPTID --------------------------------------------------
def test_n7_link_unknown_ceid_and_rptid(online, host):
    host.define_report(11, [101])
    assert ack(host.link(9999, [11])) == 4                     # unknown CEID
    assert ack(host.link(1001, [77])) == 5                     # unknown RPTID
    assert online.eq.events.links == {}
    assert ack(host.link(1001, [11])) == 0
    assert ack(host.link(1001, [11])) == 3                     # already linked


def test_s2f37_unknown_ceid(online, host):
    assert ack(host.enable([9999])) == 1
    assert online.eq.events.enabled == set()                   # nothing enabled


# ---- N8: unknown stream / function / illegal data -> S9F3 / S9F5 / S9F7 ----------------------
def test_n8_s9_rules(online, host):
    host.send(99, 1, None)
    host.send(1, 99, None)
    host.send(1, 3, A("not a list"))                           # illegal data
    host.send(1, 3, L(A("bad")))                               # list of wrong item type
    sent = [m.sf for m in online.adapter.sent if m.stream == 9]
    assert sent == ["S9F3", "S9F5", "S9F7", "S9F7"]
    assert len(online.adapter.sent_sf("S9F3")[0].body.value) == 10   # carries the 10-byte header


def test_wrong_device_id_gives_s9f1(online, host):
    host.send(1, 1, None, session_id=42)
    assert [m.sf for m in online.adapter.sent if m.stream == 9] == ["S9F1"]


# ---- N9 + full process flow -----------------------------------------------------------------
def test_n9_duplicate_start_not_executed_twice(online, host):
    online.eq.profile.process_behavior.duration = 5.0
    online.behavior.cfg.duration = 5.0
    assert hcack(host.start()) == 4                            # accepted, async
    assert hcack(host.start()) == 5                            # already in desired state
    assert online.eq.processing.state == ProcessingState.EXECUTING
    assert hcack(host.stop()) == 0
    assert online.eq.processing.state == ProcessingState.IDLE
    assert hcack(host.stop()) == 5


def test_start_flow_event_order(online, host):
    host.enable()                                              # enable all events
    online.sender.pump()
    online.adapter.sent.clear()
    assert hcack(host.start()) == 4
    deadline = time.monotonic() + 3
    while online.eq.processing.state != ProcessingState.IDLE and time.monotonic() < deadline:
        time.sleep(0.02)
    assert online.eq.processing.state == ProcessingState.IDLE
    online.sender.pump()
    ceids = [m.body.value[1].value for m in online.adapter.sent_sf("S6F11")]
    # ProcessStateChange(Executing), ProcessStarted, ProcessCompleted, ProcessStateChange(Idle)
    assert ceids == [1003, 1001, 1002, 1003]
    assert online.eq.variables.get("ChamberTemp") == 25.0      # back to idle value


def test_start_with_bad_params(online, host):
    from simulator.secs2 import L, A
    r = host.send(2, 41, L(A("START"), L(L(A("LotID"), A("L1")))))          # PPID missing
    assert hcack(r) == 3
    r = host.send(2, 41, L(A("START"), L(L(A("LotID"), A("L1")), L(A("PPID"), A("R")), L(A("Bogus"), A("x")))))
    assert hcack(r) == 3 and online.eq.processing.state == ProcessingState.IDLE
    assert hcack(host.send(2, 41, L(A("NOPE"), L()))) == 1


def test_disconnect_aborts_running_process(online, host):
    online.behavior.cfg.duration = 5.0
    host.start()
    online.adapter.simulate_disconnect()
    assert online.eq.processing.state == ProcessingState.IDLE
    assert online.eq.comm.value == "not_communicating"


# ---- alarms ------------------------------------------------------------------------------------
def test_alarm_set_and_clear_both_reported(online, host):
    assert online.eq.raise_alarm(5001) and online.eq.clear_alarm(5001)
    online.sender.pump()
    s5 = online.adapter.sent_sf("S5F1")
    assert [m.body.value[0].value[0] for m in s5] == [0x86, 0x06]    # bit8 set / cleared, category 6
    assert s5[0].body.value[1].value == 5001


def test_disabled_alarm_not_reported_but_tracked(online, host):
    r = host.send(5, 3, L(B(0x00), U4(5001)))                  # ALED=0 -> disable
    assert r.sf == "S5F4" and ack(r) == 0
    assert online.eq.raise_alarm(5001) is False
    online.sender.pump()
    assert online.adapter.sent_sf("S5F1") == []
    assert 5001 in online.eq.alarms.active
