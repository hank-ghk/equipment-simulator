# SECS/GEM Equipment Simulator (MVP skeleton)

Implements the **v1.5 MVP design** (Python + secsgem). The core (model, GEM handlers, REST control
plane, tests) runs today against an in-memory `FakeAdapter`. The real HSMS transport
(`adapters/secsgem_adapter.py`) is a **skeleton** until the Step 0 Spike is done.

## Quick start

```bash
pip install -e ".[dev]"            # core + tests (no secsgem needed; Python 3.9+)
pytest -q                          # 33 passed, 3 skipped (the skips need real HSMS)
simulator validate config/profile.generic.yaml
simulator run config/profile.generic.yaml --adapter fake      # REST on http://127.0.0.1:8080/docs
```

## Status

| Area | Status |
|---|---|
| Config models + startup validator (`config/`) | done |
| `secs2.Item` model + SML printer | done (scalars only, no multi-element arrays) |
| State machines: comm / control / processing | done |
| SV/DV/EC store, EC atomic write + EAC | done |
| Events: Report/Link/Enable (S2F33/35/37, atomic), **snapshot at trigger time** | done |
| Alarms (S5F1 set/clear, S5F3) | done |
| Handlers | S1F1 F3 F11 F13 F15 F17 F23 · S2F13 F15 F17 F29 F31 F33 F35 F37 F41 · S5F3 |
| S9F1/F3/F5/F7 default rules + `S{n}F0` gate before S1F13 | done (S9F9/F11 helpers exist, not triggered yet) |
| Built-in process behaviour (START/STOP) | done |
| Message history, `expect` / `expect_no`, violations, JSON logs | done |
| REST control plane | done |
| `FakeAdapter` | done |
| `adapters/safe_server_connection.py` | done (replaces secsgem's buggy passive server connection; see spike/README.md) |
| `secs2_codec.py` | done (own SECS-II binary codec, cross-checked against secsgem) |
| **`SecsgemAdapter`** | **skeleton; Spike DONE on the sandbox (spike/README.md) -> next: implement it** |
| Not implemented (MVP scope) | S1F23 ok; S6F15/F19, S5F5/F7, S2F49, S7 (Recipe), Trace, Spool, GEM300, Active mode |

## Step 0 Spike

Done in the sandbox (Python 3.9.25 + secsgem 0.3.0). Run it on your machine: `python3 spike/spike_secsgem.py`
and paste the table into `spike/README.md`. Key result: secsgem is used as **HSMS transport only**, with our own
connection class, protocol subclass (interception + hooks) and SECS-II codec.

## Layout

```
config/profile.generic.yaml      minimal virtual tool
src/simulator/
  secs2.py                       neutral Item model (core never imports secsgem)
  adapters/base.py               ProtocolAdapter + Message
  adapters/fake_adapter.py       in-memory adapter for tests
  adapters/secsgem_adapter.py    SKELETON (SPIKE markers)
  config/                        pydantic models, validator, loader
  model/                         clock, state machines, variables, events, alarms, equipment (RLock)
  gem/                           dispatcher (S9 rules), handlers, outbound sender, s9_policy
  behavior/process.py            built-in START/STOP behaviour (cancel flag per run)
  control/                       history/expect, REST API
  app.py                         composition root (Simulator)
tests/                           unit / protocol / negative (N1 N3 N5 N6 N7 N8 N9) / integration
spike/README.md                  Step 0 checklist -> fill in results
```

## Design rules worth keeping

* All model mutations happen under `eq.lock` (secsgem callbacks, REST thread, process thread).
* Events are **snapshotted when triggered**; `OutboundSender` only serialises.
* `Clock` SV = monotonic base + offset; S2F31 changes the offset only.
* Defaults are strict (Separate not answered, S9 rules, `S{n}F0` before communication).
* Control API binds to 127.0.0.1 by default; HSMS default port 15000.

## Decisions you still need to make

1. `process_behavior.abort_on_disconnect` (default `true`, follows design doc §13). Real tools usually
   keep processing when the link drops; set `false` if your EAP tests should see that.
2. After the Spike: pin the secsgem version in `pyproject.toml` and decide which parts of the
   library you use (HSMS only, or more).
3. S9 + W-bit: `Dispatcher(abort_after_s9=...)` default `False`; confirm against the spec / target tool manual.
4. CPACK code for a *missing required* parameter (marked TODO in `handlers.py`).
