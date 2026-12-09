"""A small, documented ``.env`` parser that records keys, never values.

Supported grammar, one assignment per line::

    # comment               blank lines and comments are ignored
    KEY=value               unquoted; ``value # note`` drops the inline comment
    export KEY=value        the ``export`` prefix is accepted
    KEY='single quoted'     quotes may span several lines
    KEY="double \\" quoted"  backslash escapes the closing quote

Keys follow POSIX shell rules: ``[A-Za-z_][A-Za-z0-9_]*``.

Security: the parser keeps only key names, line numbers and an "is empty" flag.
Values and raw line text are dropped as soon as they are read, so no report, error
message or ``repr`` can ever leak a secret.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_EXPORT = re.compile(r"export\s+")
_INLINE_COMMENT = re.compile(r"\s#")


@dataclass(frozen=True)
class Entry:
    """Where a key was first defined and whether its value is empty."""

    line: int
    empty: bool


@dataclass(frozen=True)
class Invalid:
    """A line that could not be parsed. Holds the reason, never the text."""

    line: int
    reason: str


@dataclass
class EnvFile:
    """Keys found in one ``.env`` file, in order of first appearance."""

    keys: dict[str, Entry] = field(default_factory=dict)
    duplicates: dict[str, list[int]] = field(default_factory=dict)
    invalid: list[Invalid] = field(default_factory=list)

    @property
    def has_problems(self) -> bool:
        return bool(self.duplicates or self.invalid)


class _LineError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _closing_quote(text: str, quote: str) -> int:
    """Index of the unescaped closing ``quote`` in ``text``, or -1."""
    i = 0
    while i < len(text):
        char = text[i]
        if char == "\\" and quote == '"':
            i += 2
            continue
        if char == quote:
            return i
        i += 1
    return -1


def _is_empty_unquoted(value: str) -> bool:
    value = value.strip()
    if value.startswith("#"):
        return True
    return not _INLINE_COMMENT.split(value, maxsplit=1)[0].strip()


def parse(text: str) -> EnvFile:
    """Parse ``.env`` text into an :class:`EnvFile`."""
    env = EnvFile()
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        number = index + 1
        raw = lines[index].strip()
        index += 1
        if not raw or raw.startswith("#"):
            continue
        try:
            key, value = _split_assignment(raw)
            quote = value[:1]
            if quote in {'"', "'"}:
                body = value[1:]
                end = _closing_quote(body, quote)
                while end == -1 and index < len(lines):
                    body += "\n" + lines[index]
                    index += 1
                    end = _closing_quote(body, quote)
                if end == -1:
                    raise _LineError("unterminated quote")
                rest = body[end + 1 :].strip()
                if rest and not rest.startswith("#"):
                    raise _LineError("unexpected text after closing quote")
                empty = end == 0
            else:
                empty = _is_empty_unquoted(value)
        except _LineError as error:
            env.invalid.append(Invalid(number, error.reason))
            continue
        _record(env, key, number, empty=empty)
    return env


def _split_assignment(line: str) -> tuple[str, str]:
    line = _EXPORT.sub("", line, count=1) if _EXPORT.match(line) else line
    key, sep, value = line.partition("=")
    if not sep:
        raise _LineError("missing '='")
    key = key.strip()
    if not key:
        raise _LineError("missing key before '='")
    if not _KEY.fullmatch(key):
        raise _LineError("invalid key name")
    return key, value.lstrip()


def _record(env: EnvFile, key: str, line: int, *, empty: bool) -> None:
    if key in env.keys:
        env.duplicates.setdefault(key, [env.keys[key].line]).append(line)
    else:
        env.keys[key] = Entry(line, empty)
