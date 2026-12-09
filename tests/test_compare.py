from envmatch.compare import compare
from envmatch.parser import parse

REFERENCE = parse("A=\nB=\nC=default\n")


def test_matching_file_has_no_findings() -> None:
    result = compare(REFERENCE, parse("A=1\nB=2\nC=3"))
    assert result.missing == []
    assert result.extra == []
    assert result.empty == []
    assert not result.has_errors
    assert not result.has_warnings


def test_order_does_not_matter() -> None:
    assert not compare(REFERENCE, parse("C=3\nA=1\nB=2")).has_errors


def test_missing_keys_are_errors_in_reference_order() -> None:
    result = compare(REFERENCE, parse("B=2"))
    assert result.missing == ["A", "C"]
    assert result.has_errors


def test_extra_keys_are_warnings_in_target_order() -> None:
    result = compare(REFERENCE, parse("A=1\nB=2\nC=3\nZ=9\nY=8"))
    assert result.extra == ["Z", "Y"]
    assert not result.has_errors
    assert result.has_warnings


def test_empty_values_in_target_are_warnings() -> None:
    result = compare(REFERENCE, parse("A=\nB=2\nC=''"))
    assert result.empty == ["A", "C"]
    assert not result.has_errors
    assert result.has_warnings


def test_parse_problems_in_target_are_errors() -> None:
    duplicated = compare(REFERENCE, parse("A=1\nB=2\nC=3\nA=4"))
    assert duplicated.has_errors
    invalid = compare(REFERENCE, parse("A=1\nB=2\nC=3\noops"))
    assert invalid.has_errors
