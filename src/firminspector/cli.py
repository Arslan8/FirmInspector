"""Command-line interface for a portable, offline firmware report."""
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
    inspect.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = inspect_firmware(args.elf, use_dwarf=not args.no_dwarf,
                                  signature_packs=args.signatures)
        encoded = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            args.output.write_text(encoded, encoding="utf-8")
        else:
            sys.stdout.write(encoded)
    except (ValueError, ELFError, OSError) as error:
        parser.exit(2, f"firminspector: {error}\n")
    return 0
