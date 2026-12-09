"""Render comparison results as human text or machine-readable JSON.

Both renderers receive only key names, line numbers and fixed reason strings, so
nothing they print can contain a value from an ``.env`` file.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from envmatch.compare import Comparison
from envmatch.parser import EnvFile

SCHEMA_VERSION = 1

_RED, _YELLOW, _GREEN, _BOLD, _RESET = "\x1b[31m", "\x1b[33m", "\x1b[32m", "\x1b[1m", "\x1b[0m"


@dataclass(frozen=True)
class Checked:
    """One target file and its comparison against the reference."""

    path: str
    result: Comparison


def fails(result: Comparison, *, strict: bool) -> bool:
    return result.has_errors or (strict and result.has_warnings)


def _lines_of(file: EnvFile) -> list[tuple[str, str]]:
    """Parse problems as (severity, text) pairs."""
    rows = [
        ("error", f"duplicate  {key} (lines {', '.join(map(str, lines))})")
        for key, lines in file.duplicates.items()
    ]
    rows += [("error", f"line {issue.line}: {issue.reason}") for issue in file.invalid]
    return rows


def render_text(
    reference_path: str,
    reference: EnvFile,
    checked: Sequence[Checked],
    *,
    strict: bool,
    color: bool,
) -> str:
    def paint(text: str, code: str) -> str:
        return f"{code}{text}{_RESET}" if color else text

    fail_tag = paint("FAIL", _RED + _BOLD)
    out: list[str] = []

    if reference.has_problems:
        out.append(f"{fail_tag}  {reference_path} (reference)")
        out += [f"      {text}" for _, text in _lines_of(reference)]

    for item in checked:
        result = item.result
        if not fails(result, strict=strict) and not result.has_warnings:
            count = len(reference.keys)
            out.append(
                f"{paint('ok', _GREEN)}    {item.path} matches {reference_path} ({count} keys)"
            )
            continue
        tag = fail_tag if fails(result, strict=strict) else paint("WARN", _YELLOW)
        out.append(f"{tag}  {item.path}")
        rows: list[tuple[str, str]] = []
        if result.missing:
            rows.append(("error", f"missing    {', '.join(result.missing)}"))
        rows += _lines_of(result.target)
        if result.extra:
            rows.append(("warning", f"extra      {', '.join(result.extra)} (warning)"))
        if result.empty:
            rows.append(("warning", f"empty      {', '.join(result.empty)} (warning)"))
        for severity, text in rows:
            out.append(f"      {paint(text, _RED if severity == 'error' else _YELLOW)}")

    failed = sum(fails(item.result, strict=strict) for item in checked)
    if failed:
        out.append(
            paint(f"{failed} of {len(checked)} file(s) do not match {reference_path}", _RED)
        )
    elif reference.has_problems:
        out.append(paint(f"{reference_path} has problems; fix it first", _RED))
    else:
        out.append(paint(f"all {len(checked)} file(s) match {reference_path}", _GREEN))
    return "\n".join(out) + "\n"


def _problems(file: EnvFile) -> dict[str, object]:
    return {
        "duplicates": dict(file.duplicates),
        "invalid": [{"line": i.line, "reason": i.reason} for i in file.invalid],
    }


def render_json(
    reference_path: str,
    reference: EnvFile,
    checked: Sequence[Checked],
    *,
    strict: bool,
) -> str:
    files = [
        {
            "path": item.path,
            "ok": not fails(item.result, strict=strict),
            "missing": item.result.missing,
            "extra": item.result.extra,
            "empty": item.result.empty,
            **_problems(item.result.target),
        }
        for item in checked
    ]
    ok = not reference.has_problems and all(entry["ok"] for entry in files)
    document = {
        "schema_version": SCHEMA_VERSION,
        "ok": ok,
        "strict": strict,
        "reference": {"path": reference_path, "keys": len(reference.keys), **_problems(reference)},
        "files": files,
    }
    return json.dumps(document, indent=2) + "\n"
