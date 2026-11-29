import pytest
from fastapi.testclient import TestClient

from simulator.control.api import create_app


@pytest.fixture
def client(sim):
    return TestClient(create_app(sim))


def test_state_and_control_state(client, sim, host):
    host.establish()
    s = client.get("/state").json()
    assert s["comm"] == "communicating" and s["control"] == "on_line_remote"
    assert client.post("/control_state", json={"state": "on_line_local"}).json()["control"] == "on_line_local"
    assert client.post("/control_state", json={"state": "bogus"}).status_code == 400


def test_expect_and_expect_no(client, sim, host):
    host.establish()
    sim.eq.control.operator_set(sim.eq.control.state.__class__.ONLINE_LOCAL)
    cur = client.get("/cursor").json()["cursor"]
    host.start()
    r = client.post("/expect", json={"msg": "S2F41", "direction": "rx", "since": cur,
                                     "match": {"rcmd": "START", "params": {"LotID": "LOT001"}}, "within": "1s"})
    assert r.json()["ok"] is True
    assert client.post("/expect_no", json={"msg": "S6F11", "direction": "tx", "since": cur,
                                           "match": {"ceid": 1001}, "within": 0.1}).json()["ok"] is True


def test_trigger_and_reset(client, sim, host):
    host.establish()
    assert client.post("/trigger_event", json={"event": "ProcessStarted"}).json()["queued"] is False  # disabled
    host.enable()
    assert client.post("/trigger_event", json={"event": "ProcessStarted"}).json()["queued"] is True
    client.post("/reset")
    assert client.get("/state").json()["outbox_depth"] == 0
    assert client.get("/state").json()["enabled_events"] == []
