"""Render a check run as human text or machine-readable JSON.

Both renderers receive only key names, line numbers and fixed reason strings, so
nothing they print can contain a value from an ``.env`` file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from envmatch.compare import Comparison
from envmatch.parser import EnvFile

SCHEMA_VERSION = 1

_RED, _YELLOW, _GREEN, _BOLD, _RESET = "\x1b[31m", "\x1b[33m", "\x1b[32m", "\x1b[1m", "\x1b[0m"


@dataclass(frozen=True)
class Checked:
    """One target file and its comparison against the reference."""

    path: str
    result: Comparison


@dataclass(frozen=True)
class Run:
    """Everything one invocation checked, and the pass/fail rules applied to it."""

    reference_path: str
    reference: EnvFile
    checked: list[Checked] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    strict: bool = False

    def fails(self, result: Comparison) -> bool:
        return result.has_errors or (self.strict and result.has_warnings)

    @property
    def ok(self) -> bool:
        return not self.reference.has_problems and not any(
            self.fails(item.result) for item in self.checked
        )


def _problem_rows(file: EnvFile) -> list[tuple[str, str]]:
    """Parse problems as (severity, text) pairs."""
    rows = [
        ("error", f"duplicate  {key} (lines {', '.join(map(str, lines))})")
        for key, lines in file.duplicates.items()
    ]
    rows += [("error", f"line {issue.line}: {issue.reason}") for issue in file.invalid]
    return rows


def _finding_rows(result: Comparison) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    if result.missing:
        rows.append(("error", f"missing    {', '.join(result.missing)}"))
    rows += _problem_rows(result.target)
    if result.extra:
        rows.append(("warning", f"extra      {', '.join(result.extra)} (warning)"))
    if result.empty:
        rows.append(("warning", f"empty      {', '.join(result.empty)} (warning)"))
    return rows


def render_text(run: Run, *, color: bool) -> str:
    def paint(text: str, code: str) -> str:
        return f"{code}{text}{_RESET}" if color else text

    def indent(rows: list[tuple[str, str]]) -> list[str]:
        return [f"      {paint(text, _RED if sev == 'error' else _YELLOW)}" for sev, text in rows]

    fail_tag = paint("FAIL", _RED + _BOLD)
    reference = run.reference_path
    out: list[str] = []

    if run.reference.has_problems:
        out.append(f"{fail_tag}  {reference} (reference)")
        out += indent(_problem_rows(run.reference))

    out += [f"{paint('skip', _YELLOW)}  {name} (not found)" for name in run.skipped]

    for item in run.checked:
        result = item.result
        if run.fails(result):
            out.append(f"{fail_tag}  {item.path}")
        elif result.has_warnings:
            out.append(f"{paint('WARN', _YELLOW)}  {item.path}")
        else:
            keys = len(run.reference.keys)
            out.append(f"{paint('ok', _GREEN)}    {item.path} matches {reference} ({keys} keys)")
        out += indent(_finding_rows(result))

    failed = sum(run.fails(item.result) for item in run.checked)
    if failed:
        summary = paint(f"{failed} of {len(run.checked)} file(s) do not match {reference}", _RED)
    elif run.reference.has_problems:
        summary = paint(f"{reference} has problems; fix it first", _RED)
    else:
        summary = paint(f"all {len(run.checked)} file(s) match {reference}", _GREEN)
    return "\n".join([*out, summary]) + "\n"


def _problems(file: EnvFile) -> dict[str, object]:
    return {
        "duplicates": dict(file.duplicates),
        "invalid": [{"line": i.line, "reason": i.reason} for i in file.invalid],
    }


def render_json(run: Run) -> str:
    document = {
        "schema_version": SCHEMA_VERSION,
        "ok": run.ok,
        "strict": run.strict,
        "reference": {
            "path": run.reference_path,
            "keys": len(run.reference.keys),
            **_problems(run.reference),
        },
        "files": [
            {
                "path": item.path,
                "ok": not run.fails(item.result),
                "missing": item.result.missing,
                "extra": item.result.extra,
                "empty": item.result.empty,
                **_problems(item.result.target),
            }
            for item in run.checked
        ],
        "skipped": run.skipped,
    }
    return json.dumps(document, indent=2) + "\n"
