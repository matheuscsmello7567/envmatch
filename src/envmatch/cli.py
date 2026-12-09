"""Command-line entry point: ``envmatch [--example FILE] [FILE ...]``."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from envmatch import __version__
from envmatch.compare import compare
from envmatch.parser import EnvFile, parse
from envmatch.report import Checked, fails, render_json, render_text

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2

# A real .env file is a few kilobytes. The cap stops a mistyped path (a log, a
# dump, a device) from being read into memory whole.
MAX_FILE_BYTES = 1024 * 1024

_EPILOG = """\
exit status:
  0  every file matches the reference (warnings allowed unless --strict)
  1  a key is missing, duplicated or unparsable (or any warning with --strict)
  2  bad usage, or a file could not be read

envmatch never prints values, only key names and line numbers, so it is safe
to run in CI logs.
"""


class ReadError(Exception):
    """A file could not be read; the message is safe to show."""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="envmatch",
        description=(
            "Check that .env files define every key the reference (.env.example)\n"
            "promises, without ever printing a secret."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "files",
        nargs="*",
        default=[".env"],
        metavar="FILE",
        help="env files to check (default: .env)",
    )
    parser.add_argument(
        "-e",
        "--example",
        default=".env.example",
        metavar="FILE",
        help="reference file listing the expected keys (default: .env.example)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="also fail on extra keys and empty values",
    )
    parser.add_argument(
        "-f",
        "--format",
        choices=("text", "json"),
        default="text",
        help="output format (default: text)",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="disable colored output (also honors the NO_COLOR variable)",
    )
    parser.add_argument("-V", "--version", action="version", version=f"envmatch {__version__}")
    return parser


def read_env(name: str) -> EnvFile:
    """Read and parse one file, turning every I/O failure into a :class:`ReadError`."""
    path = Path(name)
    try:
        if not path.exists():
            raise ReadError(f"{name}: file not found")
        if not path.is_file():
            raise ReadError(f"{name}: not a regular file")
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ReadError(f"{name}: larger than {MAX_FILE_BYTES} bytes")
        data = path.read_bytes()
    except OSError as error:
        raise ReadError(f"{name}: cannot read file ({error.strerror})") from None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ReadError(f"{name}: not valid UTF-8") from None
    return parse(text)


def _use_color(disabled: bool) -> bool:
    return not disabled and not os.environ.get("NO_COLOR") and sys.stdout.isatty()


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        reference = read_env(args.example)
        checked = [Checked(name, compare(reference, read_env(name))) for name in args.files]
    except ReadError as error:
        print(f"envmatch: error: {error}", file=sys.stderr)
        return EXIT_USAGE

    if args.format == "json":
        output = render_json(args.example, reference, checked, strict=args.strict)
    else:
        output = render_text(
            args.example,
            reference,
            checked,
            strict=args.strict,
            color=_use_color(args.no_color),
        )
    sys.stdout.write(output)

    failed = reference.has_problems or any(fails(c.result, strict=args.strict) for c in checked)
    return EXIT_FINDINGS if failed else EXIT_OK
