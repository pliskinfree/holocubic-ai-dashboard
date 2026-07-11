from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import signal
import sys
import threading

from . import __version__
from .config import load_config
from .launch_agent import install_launch_agent, uninstall_launch_agent
from .service import DashboardService


def default_runtime_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "HoloCubic AI Dashboard" / "runtime"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="holocubic-dashboard")
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name in ("serve", "once"):
        command = subparsers.add_parser(name)
        command.add_argument("--config", type=Path, required=True)
        command.add_argument("--runtime-dir", type=Path, default=default_runtime_dir())

    check = subparsers.add_parser("check-config")
    check.add_argument("--config", type=Path, required=True)

    install = subparsers.add_parser("install-service")
    install.add_argument("--config", type=Path, required=True)
    install.add_argument("--runtime-dir", type=Path, default=default_runtime_dir())

    subparsers.add_parser("uninstall-service")
    status = subparsers.add_parser("status")
    status.add_argument("--runtime-dir", type=Path, default=default_runtime_dir())
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.command == "check-config":
            load_config(args.config)
            print(f"config OK: {args.config.expanduser().resolve()}")
            return 0
        if args.command == "install-service":
            load_config(args.config)
            path = install_launch_agent(Path(sys.executable), args.config, args.runtime_dir)
            print(f"installed and loaded: {path}")
            return 0
        if args.command == "uninstall-service":
            removed = uninstall_launch_agent()
            print("service removed" if removed else "service was not installed")
            return 0
        if args.command == "status":
            path = args.runtime_dir.expanduser().resolve() / "status.json"
            print(json.dumps(json.loads(path.read_text(encoding="utf-8")), indent=2, ensure_ascii=False))
            return 0

        config = load_config(args.config)
        service = DashboardService(config, args.runtime_dir)
        if args.command == "once":
            service.refresh(force=True)
            print(f"snapshot written: {service.status_file}")
            return 0

        stop_event = threading.Event()
        previous_handlers = {}
        for signum in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[signum] = signal.getsignal(signum)
            signal.signal(signum, lambda _signum, _frame: stop_event.set())
        try:
            service.serve_forever(stop_event)
        finally:
            for signum, handler in previous_handlers.items():
                signal.signal(signum, handler)
        return 0
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
