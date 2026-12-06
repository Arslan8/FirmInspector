"""Inspect firmware, observe supported guests and visualize their JSON reports."""
import argparse
import json
import sys
from pathlib import Path

from elftools.common.exceptions import ELFError

from . import inspect_firmware


def main(argv=None):
    parser = argparse.ArgumentParser(prog="firminspector")
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="inspect a linked firmware ELF")
    inspect.add_argument("elf", type=Path)
    inspect.add_argument("--no-dwarf", action="store_true")
    inspect.add_argument("--signatures", type=Path, action="append", default=[],
                         help="additional independently built kernel-object signature pack")
    output_help = "write JSON, or use an .html suffix for one standalone interactive report"
    inspect.add_argument("-o", "--output", type=Path, help=output_help)
    visualize = commands.add_parser("visualize", help="turn an inspection or observation JSON report into offline HTML")
    visualize.add_argument("report", type=Path, help="FirmInspector report (.json or .json.gz)")
    visualize.add_argument("-o", "--output", type=Path, help="HTML output (default: beside the input, with .html suffix)")
    observe = commands.add_parser("observe-tasks", help="observe bounded task dispatch on QEMU MPS2-AN385")
    workload = commands.add_parser("observe-workload", help="observe FreeRTOS tasks using kernel objects on QEMU MPS2-AN385")
    observe.add_argument("--max-dispatches", type=int, default=64)
    workload.add_argument("--max-events", type=int, default=128, help="observed API event budget")
    for command in (observe, workload):
        command.add_argument("elf", type=Path)
        command.add_argument("--qemu", default="qemu-system-arm")
        command.add_argument("--gdb", default="gdb-multiarch")
        command.add_argument("--timeout", type=float, default=20.0, help="wall-clock time limit in seconds")
        command.add_argument("-o", "--output", type=Path, help=output_help)
    args = parser.parse_args(argv)
    try:
        if args.command == "visualize":
            from .visualize import default_output, write_report
            print(write_report(args.report, args.output or default_output(args.report)))
            return 0
        if args.command == "observe-tasks":
            from .runtime_observation import observe_tasks
            report = observe_tasks(args.elf, qemu=args.qemu, gdb=args.gdb,
                                   max_dispatches=args.max_dispatches, timeout=args.timeout)
        elif args.command == "observe-workload":
            from .object_observation import observe_workload
            report = observe_workload(args.elf, qemu=args.qemu, gdb=args.gdb,
                                      max_events=args.max_events, timeout=args.timeout)
        else:
            report = inspect_firmware(args.elf, use_dwarf=not args.no_dwarf,
                                      signature_packs=args.signatures)
        if args.output and args.output.suffix.lower() == ".html":
            from .visualize import export_html
            export_html(report, args.elf, args.output)
        else:
            encoded = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
            if args.output:
                args.output.write_text(encoded, encoding="utf-8")
            else:
                sys.stdout.write(encoded)
    except (ValueError, ELFError, OSError) as error:
        parser.exit(2, f"firminspector: {error}\n")
    if args.command in ("observe-tasks", "observe-workload") and report["status"] != "completed_window":
        return 3 if report["status"] == "partial_timeout" else 2
    return 0
