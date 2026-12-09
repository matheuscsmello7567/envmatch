"""Compare a parsed ``.env`` file against the reference (usually ``.env.example``)."""

from __future__ import annotations

from dataclasses import dataclass

from envmatch.parser import EnvFile


@dataclass(frozen=True)
class Comparison:
    """What differs between a target file and the reference.

    Errors (missing keys, duplicates, unparsable lines) always fail a check.
    Warnings (extra keys, empty values) fail only in strict mode.
    """

    target: EnvFile
    missing: list[str]
    extra: list[str]
    empty: list[str]

    @property
    def has_errors(self) -> bool:
        return bool(self.missing) or self.target.has_problems

    @property
    def has_warnings(self) -> bool:
        return bool(self.extra or self.empty)


def compare(reference: EnvFile, target: EnvFile) -> Comparison:
    """Return the keys ``target`` lacks, adds or leaves empty, relative to ``reference``."""
    return Comparison(
        target=target,
        missing=[key for key in reference.keys if key not in target.keys],
        extra=[key for key in target.keys if key not in reference.keys],
        empty=[key for key, entry in target.keys.items() if entry.empty],
    )
