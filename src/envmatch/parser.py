"""A small, documented ``.env`` parser that records keys, never values.

Supported grammar, one assignment per line::

    # comment               blank lines and comments are ignored
    KEY=value               unquoted; ``value # note`` drops the inline comment
                            (the '#' needs whitespace before it: ``KEY=#x`` is "#x")
    export KEY=value        the ``export`` prefix is accepted
    KEY='single quoted'     quotes may span several lines
    KEY="double \\" quoted"  backslash escapes the closing quote

Keys follow POSIX shell rules: ``[A-Za-z_][A-Za-z0-9_]*``. Only LF, CRLF and CR end
a line. An unquoted value may not span lines: an unquoted PEM block, or a value
starting with '=', is reported as one invalid line. So is a wrapped base64 value
without quotes: after an unquoted value of 16+ base64 characters, the chunks that
follow (``U2VjcmV0UGFydFR3bw=`` would otherwise read as a key) become one invalid
line. A short chunk in one letter case (``QUJD=``) cannot be told from a real key
(``DEBUG=``) and stays a key: quote multi-line values.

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
_NEWLINE = re.compile(r"\r\n|\r|\n")
# An unquoted value that looks like the first line of a wrapped base64 secret.
_BASE64_VALUE = re.compile(r"[A-Za-z0-9+/]{16,}={0,2}")
# A whole line shaped like a base64 chunk (the padding may make it look like KEY=).
_BASE64_LINE = re.compile(r"[A-Za-z0-9+/]+={0,2}")
_CONTINUATION = "unquoted multi-line value; wrap it in double quotes"
_LONG_CHUNK = 16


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
    def __init__(self, reason: str, resume: int | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.resume = resume  # next line to parse, when the error spans several lines


def _closing_quote(text: str, quote: str, start: int) -> tuple[int, int]:
    """Find the unescaped closing ``quote`` in ``text`` from ``start``.

    Returns ``(index, -1)`` when found, or ``(-1, resume)`` where ``resume`` is where
    the next scan continues once more text is appended. Resuming instead of
    rescanning keeps an unterminated quote in a large file linear, not quadratic.
    """
    i = start
    while i < len(text):
        char = text[i]
        if char == "\\" and quote == '"':
            i += 2
            continue
        if char == quote:
            return i, -1
        i += 1
    return -1, i


def _is_empty_unquoted(value: str) -> bool:
    # A comment needs whitespace before '#' (Docker Compose and python-dotenv agree):
    # "A= # note" is empty, "A=#x" is the value "#x".
    return not _INLINE_COMMENT.split(value, maxsplit=1)[0].strip()


def parse(text: str) -> EnvFile:
    """Parse ``.env`` text into an :class:`EnvFile`."""
    env = EnvFile()
    # Only CR, LF and CRLF end a line. str.splitlines() would also split on form
    # feeds and Unicode separators, hiding text from validation and shifting numbers.
    lines = _NEWLINE.split(text)
    index = 0
    # True right after an unquoted value that looks like wrapped base64.
    base64_run = False
    while index < len(lines):
        number = index + 1
        raw = lines[index].strip()
        index += 1
        if not raw or raw.startswith("#"):
            base64_run = False
            continue
        if base64_run and _is_base64_continuation(raw):
            index = _skip_base64_block(lines, index)
            env.invalid.append(Invalid(number, _CONTINUATION))
            base64_run = False
            continue
        base64_run = False
        try:
            key, value = _split_assignment(raw)
            stripped = value.lstrip()
            quote = stripped[:1]
            if quote in {'"', "'"}:
                body = stripped[1:]
                end, resume = _closing_quote(body, quote, 0)
                while end == -1 and index < len(lines):
                    body += "\n" + lines[index]
                    index += 1
                    end, resume = _closing_quote(body, quote, resume)
                if end == -1:
                    raise _LineError("unterminated quote")
                rest = body[end + 1 :].strip()
                if rest and not rest.startswith("#"):
                    raise _LineError("unexpected text after closing quote")
                empty = end == 0
            else:
                _reject_unquoted_continuation(stripped, lines, index)
                empty = _is_empty_unquoted(value)
                base64_run = _BASE64_VALUE.fullmatch(stripped.rstrip()) is not None
        except _LineError as error:
            env.invalid.append(Invalid(number, error.reason))
            if error.resume is not None:
                index = error.resume
            continue
        _record(env, key, number, empty=empty)
    return env


def _reject_unquoted_continuation(value: str, lines: list[str], index: int) -> None:
    """Refuse unquoted values whose next lines would parse as keys.

    An unquoted PEM or base64 secret spread over several lines is not valid .env,
    and its padded lines (``QUJD==``) look like assignments. Reporting them as keys
    would print a piece of the secret, so the whole block becomes one invalid line,
    reported without any text, and parsing resumes after its END line.
    """
    if value.startswith("="):
        raise _LineError("value starts with '=' (part of an unquoted multi-line value?)")
    if value.startswith("-----BEGIN") and "-----END" not in value:
        while index < len(lines) and "-----END" not in lines[index]:
            index += 1
        raise _LineError("unquoted multi-line value; wrap it in double quotes", index + 1)


def _is_base64_continuation(line: str) -> bool:
    """Whether ``line`` reads as the next chunk of a wrapped base64 value.

    Only asked right after an unquoted base64-looking value. A chunk ending in a
    single '=' parses as ``CHUNK=`` (a key with an empty value) and would be printed
    as a key name. A real key is told apart by its shape: ``DEBUG=`` or ``debug=``
    stays a key; a long or mixed-case chunk such as ``U2VjcmV0UGFydFR3bw=`` does not.
    """
    if _BASE64_LINE.fullmatch(line) is None:
        return False
    if "=" not in line:
        return True  # "missing '='" anyway: report it with the block, not alone
    body = line.rstrip("=")
    if len(body) >= _LONG_CHUNK or "+" in body or "/" in body:
        return True
    has_lower = any(c.islower() for c in body)
    has_upper_or_digit = any(c.isupper() or c.isdigit() for c in body)
    return has_lower and has_upper_or_digit


def _skip_base64_block(lines: list[str], index: int) -> int:
    """Index of the first line after the run of continuation chunks starting at ``index``."""
    while index < len(lines) and _is_base64_continuation(lines[index].strip()):
        index += 1
    return index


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
    return key, value


def _record(env: EnvFile, key: str, line: int, *, empty: bool) -> None:
    if key in env.keys:
        env.duplicates.setdefault(key, [env.keys[key].line]).append(line)
    else:
        env.keys[key] = Entry(line, empty)
