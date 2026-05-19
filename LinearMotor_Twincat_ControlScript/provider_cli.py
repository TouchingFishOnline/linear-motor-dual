# -*- coding: utf-8 -*-
"""Command line entry points for the linear motor provider."""

from __future__ import annotations

import argparse
import sys
from typing import Callable, Optional, Sequence, TextIO

from provider_doctor import CheckStatus, DoctorReport, render_text_report, run_doctor


DoctorRunner = Callable[..., DoctorReport]


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    stdout: Optional[TextIO] = None,
    doctor_runner: DoctorRunner = run_doctor,
) -> int:
    stdout = stdout or sys.stdout
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "doctor":
        report = doctor_runner(
            ads_probe=args.ads_probe,
            api_url=args.api_url,
            timeout_s=args.timeout_s,
            target_ip=args.target_ip,
        )
        if args.json:
            stdout.write(report.to_json())
            stdout.write("\n")
        else:
            stdout.write(render_text_report(report))
        if report.overall_status == CheckStatus.FAIL:
            return 2
        if args.strict and report.overall_status == CheckStatus.WARN:
            return 1
        return 0

    parser.print_help(file=stdout)
    return 1


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="provider_cli.py", description="Linear motor provider command line tools.")
    subparsers = parser.add_subparsers(dest="command")

    doctor = subparsers.add_parser("doctor", help="Run local ADS/provider readiness diagnostics.")
    doctor.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    doctor.add_argument("--strict", action="store_true", help="Return a non-zero exit code when warnings are present.")
    doctor.add_argument("--ads-probe", action="store_true", help="Open an ADS connection and read PLC state.")
    doctor.add_argument("--api-url", default="http://127.0.0.1:8000", help="Provider API base URL to probe.")
    doctor.add_argument("--timeout-s", type=float, default=1.0, help="Timeout for network and shell probes.")
    doctor.add_argument("--target-ip", default=None, help="PLC target IP when it differs from AMS NetId first four octets.")

    return parser


if __name__ == "__main__":
    raise SystemExit(main())
