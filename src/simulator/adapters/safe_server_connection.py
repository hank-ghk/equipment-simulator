"""Replacement for secsgem 0.3.0's ``TcpServerConnection`` (passive / listening side).

Why: in 0.3.0 the stock class cannot be stopped reliably. ``disable()`` closes the listening socket
while the server thread sits in ``select()``; the thread dies with OSError and never clears
``_stop_server_thread``, so ``disable()`` spins forever (found in the Step 0 Spike, check C2).
Its threads are also non-daemon, so the process cannot exit while listening.

This class keeps the library's connection contract (``_sock`` / ``_connected`` / ``_start_receiver`` /
``on_connected`` ...) but:
  * the accept loop is a DAEMON thread that polls a stop flag (no reliance on a closed fd waking select)
  * disable() is idempotent, bounded in time, and never hangs
  * HSMS-SS semantics: listen -> accept ONE connection -> stop listening; after the peer disconnects,
    listen again (retrying the bind until it succeeds)
Pinned to secsgem 0.3.0 internals; re-check when upgrading.
"""
from __future__ import annotations

import logging
import socket
import threading
from typing import Optional

from secsgem.common.tcp_connection import TcpConnection

log = logging.getLogger("simulator.adapters.safe_server")


class SafeServerConnection(TcpConnection):
    poll = 0.2                      # accept-loop wake-up interval (s)

    def __init__(self, settings) -> None:
        super().__init__(settings)
        self._enabled = False
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._listen_sock: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None
        self._listening = threading.Event()
        self.on_disconnected.register(self._after_disconnect)

    # ---- public API (Connection contract) -------------------------------------------------
    def enable(self) -> None:
        with self._lock:
            if self._enabled:
                return
            self._enabled = True
            self._stop.clear()
            self._start_accept_thread()
        self._listening.wait(3.0)    # port is bound when enable() returns (or bind keeps retrying)

    def disable(self) -> None:
        with self._lock:
            if not self._enabled:
                return
            self._enabled = False
            self._stop.set()
            self._close_listen_socket()
            thread = self._accept_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self.disconnect()            # library: stops the receiver thread if a peer is connected

    # ---- internals ------------------------------------------------------------------------
    def _close_listen_socket(self) -> None:
        sock, self._listen_sock = self._listen_sock, None
        self._listening.clear()
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _start_accept_thread(self) -> None:
        t = threading.Thread(target=self._accept_loop, daemon=True,
                             name=f"sim_hsms_accept_{self._settings.address}:{self._settings.port}")
        self._accept_thread = t
        t.start()

    def _bind(self) -> Optional[socket.socket]:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((self._settings.address, self._settings.port))
            sock.listen(1)
            sock.settimeout(self.poll)
            return sock
        except OSError as exc:
            sock.close()
            log.warning("bind %s:%s failed (%s); retrying", self._settings.address, self._settings.port, exc)
            return None

    def _accept_loop(self) -> None:
        sock: Optional[socket.socket] = None
        while not self._stop.is_set():
            if sock is None:
                sock = self._bind()
                if sock is None:
                    self._stop.wait(0.5)
                    continue
                with self._lock:
                    if self._stop.is_set():
                        sock.close()
                        return
                    self._listen_sock = sock
                self._listening.set()
            try:
                conn, _addr = sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return                                # listening socket closed by disable()
            # one connection at a time (HSMS-SS): stop listening while connected
            with self._lock:
                self._close_listen_socket()
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            conn.setblocking(False)
            self._sock = conn
            self._connected = True
            # ORDER MATTERS: tell the protocol layer "connected" BEFORE the receiver thread starts.
            # (The stock class does it the other way round: a Select.req sent immediately after
            #  connect can then reach the state machine while it is still NOT_CONNECTED ->
            #  WrongSourceStateError and a half-working session. Found in the Spike.)
            try:
                self.on_connected({"source": self})
            except Exception:                         # noqa: BLE001
                log.exception("on_connected handler failed")
            self._start_receiver()
            return

    def _after_disconnect(self, _data) -> None:
        with self._lock:
            if self._enabled and not self._stop.is_set():
                self._start_accept_thread()
