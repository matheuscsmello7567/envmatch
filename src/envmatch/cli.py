"""Command-line entry point: ``envmatch [--example FILE] [FILE ...]``."""

from __future__ import annotations

import argparse
import io
import os
import stat
import sys
from collections.abc import Sequence
from pathlib import Path

from envmatch import __version__
from envmatch.compare import compare
from envmatch.parser import EnvFile, parse
from envmatch.report import Checked, Run, render_json, render_text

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
  2  bad usage, a file could not be read, or an internal error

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
        "--skip-missing",
        action="store_true",
        help="skip FILEs that do not exist instead of failing (useful in CI and hooks)",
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
    if not path.exists():
        raise ReadError(f"{name}: file not found")
    try:
        # One open, then checks on the open descriptor: the file cannot be swapped
        # or grow past the cap between the check and the read.
        with path.open("rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise ReadError(f"{name}: not a regular file")
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError as error:
        reason = "not a regular file" if path.is_dir() else f"cannot read file ({error.strerror})"
        raise ReadError(f"{name}: {reason}") from None
    if len(data) > MAX_FILE_BYTES:
        raise ReadError(f"{name}: larger than {MAX_FILE_BYTES} bytes")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ReadError(f"{name}: not valid UTF-8") from None
    return parse(text)


def _use_color(disabled: bool) -> bool:
    return not disabled and not os.environ.get("NO_COLOR") and sys.stdout.isatty()


def _run(args: argparse.Namespace) -> int:
    try:
        run = Run(args.example, read_env(args.example), strict=args.strict)
        for name in args.files:
            if args.skip_missing and not Path(name).exists():
                run.skipped.append(name)
                continue
            run.checked.append(Checked(name, compare(run.reference, read_env(name))))
    except ReadError as error:
        print(f"envmatch: error: {error}", file=sys.stderr)
        return EXIT_USAGE

    if args.format == "json":
        sys.stdout.write(render_json(run))
    else:
        sys.stdout.write(render_text(run, color=_use_color(args.no_color)))
    return EXIT_OK if run.ok else EXIT_FINDINGS


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    # File names come from the command line and may not fit a legacy console
    # encoding; escape them instead of crashing.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    try:
        return _run(args)
    except Exception as error:  # a crash must not look like "findings" (exit 1) to CI
        print(f"envmatch: internal error ({type(error).__name__})", file=sys.stderr)
        return EXIT_USAGE
