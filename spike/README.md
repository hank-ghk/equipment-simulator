# Step 0 Spike (about half a day) -- fill in the result column

Goal: decide whether secsgem can carry the MVP (design doc v1.5 §4.3). Record the **installed version**.

secsgem version tested: ________   Python: ________

| # | Check | Pass criterion | Result / notes |
|---|---|---|---|
| 1 | Passive endpoint + a Host (secsgem Host handler) completes S1F13 | both sides COMMUNICATING | |
| 2 | start/stop the handler ~100 times in ONE process | no leftover state | |
| 3 | Trigger a CE, change an SV after trigger / before send | S6F11 carries the OLD value (else we build S6F11 ourselves via `send_primary`) | |
| 4 | Host sends S2F33 with unknown VID | DRACK=4, nothing applied | |
| 5 | Host sends Separate.req | equipment does NOT reply | |
| 6 | Unknown Stream / Function / illegal format reach OUR dispatcher | we can emit S9F3 / S9F5 / S9F7 | |
| 7 | Two Primaries in flight, slow replies | System Bytes pair correctly | |
| 8 | Hook every rx/tx message (with System Bytes) | history/log/expect can be fed | |

Decision rules:
* 1, 3 (or our own S6F11 build) and 8 must pass.
* 2 fails -> keep the simulator in its own process (already the default design).
* 4-7 fail -> patch in `SecsgemAdapter`, or replace the HSMS layer later (core is unaffected).
* 1 or 8 impossible -> hand-roll HSMS behind `ProtocolAdapter`.

Important: let OUR dispatcher/handlers answer every S/F. Do not rely on secsgem's built-in GEM
handlers for S1/S2/S5/S6 -- we need our own ACK codes, atomicity, snapshot and S9 behaviour.
