# Step 0 Spike -- secsgem 0.3.0

Script: `spike/spike_secsgem.py` (raw-socket HSMS host, so equipment and host do not share one library's
misunderstandings). Compatible with Python 3.8+.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,secsgem]"                 # project + secsgem 0.3.0
python3 spike/spike_secsgem.py                  # all checks, 10 start/stop loops (~1 min)
python3 spike/spike_secsgem.py --loops 100      # the full restart test
python3 spike/spike_secsgem.py --only C5 C6     # selected checks
```

## Result of the run in the Claude sandbox (Linux, Python 3.9.25, secsgem 0.3.0)

| # (design doc §4.3) | Check | Result | Finding |
|---|---|---|---|
| 1 | Passive endpoint, Select / Linktest / S1F13 / S1F1 (C1) | PASS | Data before Select gets a Reject (stype 7). |
| 2 | start/stop in one process (C2a stock, C2b patched) | **stock FAIL / patched PASS** | Stock `disable()` **hangs forever** (idle endpoint, or right after the peer disconnects). Cause: it closes the listening socket under the server thread, the thread dies, `_stop_server_thread` is never reset. -> `adapters/safe_server_connection.py`. |
| 3 | Event snapshot | n/a | We build S6F11 ourselves from a frozen `EventPayload`; the library is only the transport. |
| 4 | S2F33 atomicity | n/a (our code) | Covered by `tests/negative` (N6). |
| 5 | Separate.req not answered (C5) | PASS | No reply. **But secsgem does not close the connection on Separate** -> adapter must. |
| 6 | Unknown S/F reach our code (C6a / C6b) | PASS with interception | Stock `SecsHandler` answers **nothing** for unknown S/F (not even S9F5): the message dies in its decode step. We override `_on_connection_message_received` and handle every data message ourselves (own SECS-II codec). |
| 7 | Concurrent transactions, T3 (C7a / C7b) | PASS | Replies pair by System Bytes even when answered in reverse order; T3 returns `None` at ~t3. |
| 8 | Hook on every rx/tx message (C8) | PASS | Override `_on_connection_message_received` (rx) and `send_message` (tx). |
| - | Own SECS-II codec vs secsgem encoder (C9) | PASS | Scalars match byte for byte. |

### Other library defects found (all worked around in the adapter design)
* **Race on connect**: stock `TcpServerConnection` starts the receiver thread *before* firing `on_connected`; a Select.req sent
  immediately after TCP connect can hit the state machine while it is still NOT_CONNECTED (`WrongSourceStateError`).
  `SafeServerConnection` fires `on_connected` first.
* **Thread leak**: `ProtocolDispatcher.stop()` never stops the dispatcher thread -> one idle thread per connection.
  Mitigated in `SpikeProtocol._on_disconnected`.
* Stock server threads are non-daemon (process may not exit) -> `SafeServerConnection` uses daemon threads.
* Select.rsp status is always 0; `Separate` handling and T7 (not-selected timeout) are not implemented by the library.

### Decision (design doc §4.3 rules)
1, 7, 8 pass -> **secsgem is usable as the HSMS transport**, with: our own connection class, our own protocol subclass
(interception + hooks), our own SECS-II codec. We do NOT use secsgem's GEM / SecsHandler layers.

## Your run on macOS (fill in)

secsgem version: ______ (0.3.0)   Python: ______ (3.9.6)

Paste the table printed by `python3 spike/spike_secsgem.py` here. Differences from the sandbox are expected only in
C2a (macOS socket semantics) -- but the stock-library hang is very likely there too.
