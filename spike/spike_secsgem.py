#!/usr/bin/env python3
"""Step 0 Spike for secsgem 0.3.0 (design doc v1.5 section 4.3).

Run (from the project root, venv active, project installed with `pip install -e ".[dev,secsgem]"`):

    python3 spike/spike_secsgem.py              # all checks, 10 restart loops
    python3 spike/spike_secsgem.py --loops 100  # the full restart test (slow: ~1 s per loop)
    python3 spike/spike_secsgem.py --only C5 C6

The "host" side is a RAW SOCKET client written in this file, NOT secsgem's host handler,
so equipment and host cannot share the same misunderstanding of the protocol.

Compatible with Python 3.8+ (no `X | Y` runtime unions, no match statements).
"""
from __future__ import annotations

import argparse
import logging
import os
import platform
import socket
import struct
import sys
import threading
import time
import traceback
from collections import namedtuple
from typing import Callable, List, Optional

import secsgem
from secsgem.common import DeviceType
from secsgem.hsms import (HsmsConnectMode, HsmsMessage, HsmsProtocol, HsmsRejectReqHeader, HsmsSettings,
                          HsmsSType)
from secsgem.hsms.connection_state_machine import ConnectionState

from simulator.secs2 import A, B, L, U1, U4
from simulator.secs2_codec import decode_body, encode_item

logging.getLogger("secsgem").setLevel(logging.CRITICAL)
logging.getLogger("communication").setLevel(logging.CRITICAL)

SESSION = 1
T = dict(select=1, deselect=3, linktest=5, linktest_rsp=6, reject=7, separate=9)


# ======================================================================================
# raw HSMS host (client)
# ======================================================================================
Frame = namedtuple("Frame", "session b2 b3 ptype stype system body")
CLOSED = "CLOSED"


def frame_stream(f):
    return f.b2 & 0x7F


def frame_wbit(f):
    return bool(f.b2 & 0x80)


class RawHost:
    def __init__(self, port: int, timeout: float = 3.0) -> None:
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        self.buf = b""
        self._sb = 0x100

    def next_sb(self) -> int:
        self._sb += 1
        return self._sb

    def send_raw(self, session, b2, b3, stype, system, body=b"", ptype=0) -> int:
        header = struct.pack(">HBBBBL", session, b2, b3, ptype, stype, system)
        self.sock.sendall(struct.pack(">L", len(header) + len(body)) + header + body)
        return system

    def send_data(self, stream, function, wbit=True, body=b"", system=None, session=SESSION) -> int:
        system = self.next_sb() if system is None else system
        return self.send_raw(session, (0x80 if wbit else 0) | stream, function, 0, system, body)

    def send_control(self, stype, system=None) -> int:
        system = self.next_sb() if system is None else system
        return self.send_raw(0xFFFF if stype in (5, 6, 9) else SESSION, 0, 0, stype, system)

    def recv(self, timeout: float = 2.0):
        """One frame, None on timeout, CLOSED when the peer closed the connection."""
        end = time.monotonic() + timeout
        while True:
            if len(self.buf) >= 4:
                n = struct.unpack(">L", self.buf[:4])[0]
                if len(self.buf) >= 4 + n:
                    raw, self.buf = self.buf[4:4 + n], self.buf[4 + n:]
                    session, b2, b3, ptype, stype, system = struct.unpack(">HBBBBL", raw[:10])
                    return Frame(session, b2, b3, ptype, stype, system, raw[10:])
            left = end - time.monotonic()
            if left <= 0:
                return None
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                return None
            except OSError:
                return CLOSED
            if not chunk:
                return CLOSED
            self.buf += chunk

    def select(self) -> bool:
        self.send_control(T["select"])
        f = self.recv(2.0)
        return isinstance(f, Frame) and f.stype == 2

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ======================================================================================
# equipment side: secsgem HSMS protocol with interception (the design we want to validate)
# ======================================================================================
def _summ(direction, message) -> dict:
    h = message.header
    return {"dir": direction, "stype": h.s_type.value, "stream": getattr(h, "stream", 0),
            "function": getattr(h, "function", 0), "system": h.system, "len": len(message.data)}


class SpikeProtocol(HsmsProtocol):
    """Intercepts ALL data messages (so unknown S/F / bad bodies reach us) + records rx/tx."""

    def __init__(self, settings) -> None:
        super().__init__(settings)
        self.log: List[dict] = []
        self.on_data: Optional[Callable] = None
        self.separate_seen = 0
        self.raw_data_seen: List[tuple] = []

    def _on_disconnected(self, data):
        super()._on_disconnected(data)
        # secsgem 0.3.0 bug: ProtocolDispatcher.stop() never stops the DISPATCHER thread, so every
        # connection leaks one idle thread. Stop it ourselves.
        d = self._thread
        d._stop_dispatcher_thread = True
        d._dispatcher_thread_trigger.set()

    def send_message(self, message):                       # tx hook (everything goes through here)
        self.log.append(_summ("tx", message))
        return super().send_message(message)

    def _on_connection_message_received(self, source, message):
        h = message.header
        self.log.append(_summ("rx", message))
        if h.s_type.value > 0:                              # HSMS control message
            if h.s_type == HsmsSType.SEPARATE_REQ:
                self.separate_seen += 1                     # NO reply (per HSMS)
                return
            return super()._on_connection_message_received(source, message)
        if self._connection_state.current != ConnectionState.CONNECTED_SELECTED:
            self.send_message(HsmsMessage(HsmsRejectReqHeader(h.system, h.s_type, 4), b""))
            return
        if h.system in self._response_queues:               # a reply to one of OUR primaries
            self._response_queues[h.system].put_nowait(message)
            return
        self.raw_data_seen.append((h.stream, h.function, h.require_response, bytes(message.data)))
        if self.on_data:
            self.on_data(self, message)


class SpikeSettings(HsmsSettings):
    safe_connection = True            # False = secsgem's stock TcpServerConnection (for the C2 comparison)

    def create_protocol(self):
        return SpikeProtocol(self)

    def create_connection(self):
        if self.safe_connection and self.connect_mode == HsmsConnectMode.PASSIVE:
            from simulator.adapters.safe_server_connection import SafeServerConnection
            return SafeServerConnection(self)
        return super().create_connection()


class RawFunction:
    """Shim accepted by protocol.send_response / send_and_waitfor_response / send_stream_function."""

    def __init__(self, stream: int, function: int, reply_required: bool, data: bytes) -> None:
        self.stream, self.function, self.is_reply_required, self._data = stream, function, reply_required, data

    def encode(self) -> bytes:
        return self._data

    def __str__(self) -> str:
        return "S%dF%d %s" % (self.stream, self.function, self._data.hex())


def start_equipment(port: int, t3: float = 2.0, on_data=None, safe: bool = True) -> SpikeProtocol:
    st = SpikeSettings(connect_mode=HsmsConnectMode.PASSIVE, address="127.0.0.1", port=port,
                       session_id=SESSION, device_type=DeviceType.EQUIPMENT, t3=t3)
    st.safe_connection = safe
    proto = st.create_protocol()
    proto.on_data = on_data or simple_replier
    proto.enable()
    return proto


def simple_replier(proto, message) -> None:
    h = message.header
    if (h.stream, h.function) == (1, 13):
        body = encode_item(L(B(0), L(A("SPIKE"), A("0"))))
        proto.send_response(RawFunction(1, 14, False, body), h.system)
    elif (h.stream, h.function) == (1, 1):
        proto.send_response(RawFunction(1, 2, False, encode_item(L(A("SPIKE"), A("0")))), h.system)


# ======================================================================================
# checks
# ======================================================================================
Result = namedtuple("Result", "id title status detail")   # status: PASS / FAIL / INFO


def check_c1_handshake(a) -> Result:
    port = free_port()
    eq = start_equipment(port)
    host = None
    try:
        time.sleep(0.3)
        host = RawHost(port)
        pre = host.send_data(1, 1)                           # data BEFORE select
        f0 = host.recv(1.0)
        pre_info = "reject(stype=7)" if isinstance(f0, Frame) and f0.stype == 7 else "other:%r" % (f0,)
        ok_select = host.select()
        host.send_control(T["linktest"])
        lt = host.recv(1.5)
        ok_lt = isinstance(lt, Frame) and lt.stype == 6
        sb = host.send_data(1, 13, True, encode_item(L()))
        r = host.recv(2.0)
        ok_13 = isinstance(r, Frame) and (frame_stream(r), r.b3, r.system) == (1, 14, sb)
        mdln = None
        if ok_13:
            body = decode_body(r.body)
            mdln = body.value[1].value[0].value
        sb2 = host.send_data(1, 1)
        r2 = host.recv(2.0)
        ok_1 = isinstance(r2, Frame) and (frame_stream(r2), r2.b3, r2.system) == (1, 2, sb2)
        ok = ok_select and ok_lt and ok_13 and ok_1
        return Result("C1", "Passive endpoint + Select/Linktest/S1F13/S1F1 (spike #1)",
                      "PASS" if ok else "FAIL",
                      "select=%s linktest=%s S1F14=%s(MDLN=%s) S1F2=%s; data-before-select -> %s"
                      % (ok_select, ok_lt, ok_13, mdln, ok_1, pre_info))
    finally:
        if host:
            host.close()
        eq.disable()


def _run_with_timeout(fn, seconds: float) -> bool:
    """True if fn() returned within `seconds`; False if it hangs (daemon thread is abandoned)."""
    t = threading.Thread(target=fn, daemon=True)
    t.start()
    t.join(seconds)
    return not t.is_alive()


def check_c2_restart(a) -> List[Result]:
    results = []
    # the stock library's server thread dies with a noisy traceback in C2a; keep the output readable
    threading.excepthook = lambda args: None
    # ---- C2a: stock secsgem TcpServerConnection ------------------------------------------------
    outcomes = []
    for scenario in ("idle (nobody connected)", "peer connected then closed"):
        port = free_port()
        eq = start_equipment(port, safe=False)
        time.sleep(0.4)
        host = None
        if scenario.startswith("peer"):
            host = RawHost(port)
            host.select()
            host.close()
            time.sleep(0.3)
        returned = _run_with_timeout(eq.disable, 6.0)
        outcomes.append("%s -> disable() %s" % (scenario, "returned" if returned else "HANGS (>6s)"))
    stock_ok = all("returned" in o for o in outcomes)
    results.append(Result("C2a", "STOCK secsgem passive endpoint: disable() (spike #2)",
                          "PASS" if stock_ok else "FAIL", "; ".join(outcomes)))
    # ---- C2b: patched SafeServerConnection, N start/stop cycles ----------------------------------
    port = free_port()
    threads_before = threading.active_count()
    t0 = time.monotonic()
    failures = []
    for i in range(a.loops):
        eq = host = None
        try:
            eq = start_equipment(port, safe=True)
            host = RawHost(port)
            if not host.select():
                failures.append("loop %d: select failed" % i)
            if i % 2 == 0:
                host.close()                                  # alternate: peer closes first / we stop first
                time.sleep(0.2)
        except Exception as exc:                              # noqa: BLE001
            failures.append("loop %d: %r" % (i, exc))
        finally:
            done = _run_with_timeout(eq.disable, 5.0) if eq else True
            if not done:
                failures.append("loop %d: disable() hung" % i)
            if host:
                host.close()
    time.sleep(1.0)
    leak = threading.active_count() - threads_before
    ok = not failures and leak <= 2
    results.append(Result("C2b", "PATCHED SafeServerConnection: %d start/stop cycles in one process" % a.loops,
                          "PASS" if ok else "FAIL",
                          "failures=%d thread-growth=%d elapsed=%.1fs %s"
                          % (len(failures), leak, time.monotonic() - t0, failures[:2])))
    return results


def check_c5_separate(a) -> Result:
    port = free_port()
    eq = start_equipment(port)
    host = None
    try:
        time.sleep(0.3)
        host = RawHost(port)
        assert host.select()
        host.send_control(T["separate"])
        got = host.recv(1.2)
        replied = isinstance(got, Frame)
        closed = got == CLOSED
        host.send_control(T["linktest"])
        lt = host.recv(1.2)
        still_up = isinstance(lt, Frame) and lt.stype == 6
        status = "PASS" if (not replied) else "FAIL"
        return Result("C5", "Separate.req is not answered (spike #5)", status,
                      "reply_to_separate=%s peer_closed_after_separate=%s link_still_answers_linktest=%s "
                      "(our hook saw Separate: %d). NOTE: secsgem does not close on Separate by itself -> adapter must."
                      % (replied, closed, still_up, eq.separate_seen))
    finally:
        if host:
            host.close()
        eq.disable()


def check_c6_unknown_sf(a) -> List[Result]:
    results = []
    # ---- variant A: our interception ----------------------------------------------------
    port = free_port()
    eq = start_equipment(port, on_data=lambda p, m: None)
    host = None
    try:
        time.sleep(0.3)
        host = RawHost(port)
        assert host.select()
        host.send_data(99, 1, True, b"")                      # unknown stream
        host.send_data(1, 99, True, b"")                      # unknown function
        host.send_data(1, 3, True, encode_item(A("x")))       # illegal body for S1F3 (we decode it ourselves)
        host.send_data(88, 1, False, b"")                     # unknown stream, no W-bit
        host.send_data(1, 3, True, b"\xff\xff")               # garbage that is not even valid SECS-II
        time.sleep(0.8)
        seen = [(s, f, w) for (s, f, w, _) in eq.raw_data_seen]
        want = [(99, 1, True), (1, 99, True), (1, 3, True), (88, 1, False), (1, 3, True)]
        ok = seen == want
        results.append(Result("C6a", "interception: every data message reaches OUR code (spike #6)",
                              "PASS" if ok else "FAIL", "delivered=%s" % seen))
    finally:
        if host:
            host.close()
        eq.disable()
    # ---- variant B: stock secsgem SecsHandler (informational) --------------------------------
    port = free_port()
    st = HsmsSettings(connect_mode=HsmsConnectMode.PASSIVE, address="127.0.0.1", port=port,
                      session_id=SESSION, device_type=DeviceType.EQUIPMENT)
    handler = secsgem.secs.SecsHandler(st)
    handler.enable()
    host = None
    try:
        time.sleep(0.3)
        host = RawHost(port)
        assert host.select()
        out = []
        for (s, f, w) in [(99, 1, True), (1, 99, True), (88, 1, False)]:
            host.send_data(s, f, w, b"")
            r = host.recv(1.0)
            out.append("S%dF%d%s -> %s" % (s, f, " W" if w else "",
                                           "S%dF%d" % (frame_stream(r), r.b3) if isinstance(r, Frame) else "(nothing)"))
        results.append(Result("C6b", "stock secsgem SecsHandler behaviour for unknown S/F (informational)", "INFO",
                              "; ".join(out)))
    finally:
        if host:
            host.close()
        handler.disable()
    return results


def check_c7_concurrency_t3(a) -> List[Result]:
    results = []
    port = free_port()
    eq = start_equipment(port, t3=1.5)
    host = None
    try:
        time.sleep(0.3)
        host = RawHost(port)
        assert host.select()
        replies = {}

        def send_primary(marker: int) -> None:
            fn = RawFunction(6, 11, True, encode_item(L(U4(0), U4(1000 + marker), L())) + b"")
            # marker travels in a separate trailing U1 inside a list so the host can echo it
            fn = RawFunction(6, 11, True, encode_item(L(U1(marker))))
            replies[marker] = eq.send_and_waitfor_response(fn)

        t1 = threading.Thread(target=send_primary, args=(1,))
        t2 = threading.Thread(target=send_primary, args=(2,))
        t1.start()
        time.sleep(0.05)
        t2.start()
        reqs = [host.recv(2.0), host.recv(2.0)]
        assert all(isinstance(r, Frame) for r in reqs), reqs
        # answer in REVERSE order, echoing each request's marker
        for r in reversed(reqs):
            marker = decode_body(r.body).value[0].value
            host.send_data(6, 12, False, encode_item(L(U1(marker))), system=r.system)
            time.sleep(0.05)
        t1.join(3)
        t2.join(3)
        got = {}
        for marker, resp in replies.items():
            got[marker] = None if resp is None else decode_body(resp.data).value[0].value
        ok = got == {1: 1, 2: 2}
        results.append(Result("C7a", "two concurrent W-bit primaries, replies in reverse order (spike #7)",
                              "PASS" if ok else "FAIL", "marker returned to each caller=%s" % got))
        # ---- T3: host stays silent --------------------------------------------------------
        t0 = time.monotonic()
        res = eq.send_and_waitfor_response(RawFunction(6, 11, True, encode_item(L(U1(9)))))
        dt = time.monotonic() - t0
        host.recv(0.5)                                          # swallow the request
        ok = res is None and 1.2 <= dt <= 3.0
        results.append(Result("C7b", "T3 timeout returns None (N12 mechanism)", "PASS" if ok else "FAIL",
                              "result=%r after %.2fs (t3=1.5)" % (res, dt)))
    finally:
        if host:
            host.close()
        eq.disable()
    return results


def check_c8_hooks(a) -> Result:
    port = free_port()
    eq = start_equipment(port)
    host = None
    try:
        time.sleep(0.3)
        host = RawHost(port)
        assert host.select()
        sent = [host.send_data(1, 13, True, encode_item(L())), host.send_data(1, 1), host.send_data(1, 13)]
        got = [host.recv(1.5) for _ in sent]
        time.sleep(0.2)
        rx = [e for e in eq.log if e["dir"] == "rx" and e["stype"] == 0]
        tx = [e for e in eq.log if e["dir"] == "tx" and e["stype"] == 0]
        ok = [e["system"] for e in rx] == sent and sorted(e["system"] for e in tx) == sorted(sent)
        return Result("C8", "hook sees every rx/tx data message incl. System Bytes (spike #8)",
                      "PASS" if ok else "FAIL",
                      "rx systems match sent=%s, tx systems match=%s" %
                      ([e["system"] for e in rx] == sent, sorted(e["system"] for e in tx) == sorted(sent)))
    finally:
        if host:
            host.close()
        eq.disable()


def check_c9_codec_crosscheck(a) -> Result:
    from secsgem.secs import variables as V
    from simulator.secs2 import F4, BOOL
    from simulator.secs2_codec import decode_item
    cases = [(A("abc"), V.String("abc")), (U4(7), V.U4(7)), (U1(200), V.U1(200)), (F4(1.5), V.F4(1.5)),
             (B(1, 2), V.Binary(b"\x01\x02")), (BOOL(True), V.Boolean(True))]
    bad = []
    for ours, lib in cases:
        if encode_item(ours) != lib.encode():
            bad.append((ours.fmt, encode_item(ours).hex(), lib.encode().hex()))
        elif decode_item(lib.encode()) != ours:
            bad.append((ours.fmt, "decode mismatch"))
    return Result("C9", "own SECS-II codec == secsgem encoder for scalars", "PASS" if not bad else "FAIL",
                  "cases=%d mismatches=%s" % (len(cases), bad))


CHECKS = [("C1", check_c1_handshake), ("C2", check_c2_restart), ("C5", check_c5_separate),
          ("C6", check_c6_unknown_sf), ("C7", check_c7_concurrency_t3), ("C8", check_c8_hooks),
          ("C9", check_c9_codec_crosscheck)]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--loops", type=int, default=10)
    ap.add_argument("--only", nargs="*", help="e.g. C5 C6")
    args = ap.parse_args()
    import importlib.metadata as md
    print("python   :", platform.python_version(), platform.platform())
    print("secsgem  :", md.version("secsgem"))
    print()
    results: List[Result] = []
    for cid, fn in CHECKS:
        if args.only and cid not in args.only:
            continue
        try:
            r = fn(args)
            results.extend(r if isinstance(r, list) else [r])
        except Exception as exc:                               # noqa: BLE001
            results.append(Result(cid, fn.__name__, "FAIL", "exception: %r\n%s" % (exc, traceback.format_exc())))
    print("| id | status | check | detail |")
    print("|---|---|---|---|")
    for r in results:
        print("| %s | %s | %s | %s |" % (r.id, r.status, r.title, r.detail.replace("\n", " / ")))
    print()
    print("Copy this table (and the two version lines above) back into the chat.")
    sys.stdout.flush()
    os._exit(0)          # the stock library leaves non-daemon threads behind (C2a); do not wait for them


if __name__ == "__main__":
    raise SystemExit(main())
