"""CLI:  simulator validate <profile.yaml>   |   simulator run <profile.yaml> [--adapter fake|secsgem]"""
from __future__ import annotations

import argparse
import sys

from simulator.config.loader import load_profile
from simulator.config.validator import ConfigError


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="simulator")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("validate", help="validate a profile and exit")
    v.add_argument("profile")
    r = sub.add_parser("run", help="run the simulator (HSMS + REST control plane)")
    r.add_argument("profile")
    r.add_argument("--adapter", choices=["fake", "secsgem"], default="secsgem")
    r.add_argument("--api-host", default="127.0.0.1")     # keep local; 0.0.0.0 only on isolated test nets
    r.add_argument("--api-port", type=int, default=8080)
    r.add_argument("--log-level", default="INFO")
    r.add_argument("--log-file", default=None)
    args = ap.parse_args(argv)

    try:
        profile = load_profile(args.profile)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.cmd == "validate":
        print("profile OK")
        return 0

    import uvicorn

    from simulator import logging_setup
    from simulator.app import Simulator
    from simulator.control.api import create_app

    logging_setup.configure(args.log_level, args.log_file)
    if args.adapter == "fake":
        from simulator.adapters.fake_adapter import FakeAdapter
        adapter = FakeAdapter(profile.equipment.device_id)
    else:
        from simulator.adapters.secsgem_adapter import SecsgemAdapter
        adapter = SecsgemAdapter(profile)
    if args.api_host not in ("127.0.0.1", "localhost", "::1"):
        print(f"WARNING: control API bound to {args.api_host}; use only on an isolated test network",
              file=sys.stderr)
    sim = Simulator(profile, adapter)
    sim.start()
    try:
        uvicorn.run(create_app(sim), host=args.api_host, port=args.api_port, log_level="warning")
    finally:
        sim.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
