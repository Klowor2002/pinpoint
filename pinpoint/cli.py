"""Command line: python3 -m pinpoint [PATH] [--json] [--html FILE] [--strict].

Exit codes are CI-shaped: 0 clean, 1 findings that fail the gate, 2 usage/IO.
"""
import argparse, json, os, sys
from pathlib import Path

from . import __version__
from .audit import audit
from .report import render, render_html


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pinpoint", description=__doc__)
    parser.add_argument("path", nargs="?", default=".", help="project folder (or one .py file)")
    parser.add_argument("--json", action="store_true", help="machine-readable report")
    parser.add_argument("--html", metavar="FILE", help="also write a winter HTML report")
    parser.add_argument("--strict", action="store_true", help="warnings also fail (exit 1)")
    parser.add_argument("--no-color", action="store_true", help="plain output, no ANSI colour")
    parser.add_argument("--version", action="version", version=f"pinpoint {__version__}")
    args = parser.parse_args(argv)
    if not Path(args.path).exists():
        print(f"pinpoint: no such path: {args.path}", file=sys.stderr)
        return 2
    try:
        result = audit(args.path)
        if args.html:
            Path(args.html).write_text(render_html(result), encoding="utf-8")
    except Exception as err:  # last-resort net: hostile input gets exit 2, never a traceback
        print(f"pinpoint: {err}", file=sys.stderr)
        return 2
    color = sys.stdout.isatty() and not args.no_color and "NO_COLOR" not in os.environ
    try:
        print(json.dumps(result, indent=2) if args.json else render(result, color), end="")
    except BrokenPipeError:
        return 0  # `pinpoint . | head` is not an error
    failed = result["summary"]["errors"] or (args.strict and result["summary"]["warnings"])
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
