import pytest

from envmatch.parser import parse

SECRET = "s3cr3t-sentinel-value"


def keys(text: str) -> list[str]:
    return list(parse(text).keys)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("A=1", ["A"]),
        ("A=1\nB=2\n", ["A", "B"]),
        ("  A = 1  ", ["A"]),
        ("export A=1", ["A"]),
        ("export   A=1", ["A"]),
        ("_PRIVATE=1\nlower_case=2\nK9=3", ["_PRIVATE", "lower_case", "K9"]),
        ("# comment\n\n   \n  # indented comment\nA=1", ["A"]),
        ("A=1 # trailing comment", ["A"]),
        ("A=url#fragment", ["A"]),
        ("A=\r\nB=2\r\n", ["A", "B"]),
        ("", []),
    ],
)
def test_keys_are_read_in_order(text: str, expected: list[str]) -> None:
    assert keys(text) == expected


@pytest.mark.parametrize(
    ("text", "empty"),
    [
        ("A=", True),
        ("A=   ", True),
        ('A=""', True),
        ("A=''", True),
        ("A= # only a comment", True),
        ("A=0", False),
        ('A=" "', False),
        ("A='x' # comment", False),
        ('A="x#y"', False),
    ],
)
def test_empty_values_are_detected(text: str, empty: bool) -> None:
    assert parse(text).keys["A"].empty is empty


def test_line_numbers_are_one_based() -> None:
    env = parse("# header\n\nA=1\nB=2")
    assert env.keys["A"].line == 3
    assert env.keys["B"].line == 4


def test_multiline_quoted_value_spans_lines() -> None:
    env = parse('KEY="-----BEGIN-----\nabc\n-----END-----"\nNEXT=1')
    assert list(env.keys) == ["KEY", "NEXT"]
    assert env.keys["KEY"].line == 1
    assert env.keys["NEXT"].line == 4
    assert env.invalid == []


def test_escaped_quote_does_not_close_double_quoted_value() -> None:
    env = parse('A="say \\"hi\\""\nB=2')
    assert list(env.keys) == ["A", "B"]
    assert env.invalid == []


def test_duplicate_keys_keep_every_line() -> None:
    env = parse("A=1\nB=2\nA=3\nA=4")
    assert env.duplicates == {"A": [1, 3, 4]}
    assert env.keys["A"].line == 1


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("JUST_A_WORD", "missing '='"),
        ("=value", "missing key before '='"),
        ("1ABC=x", "invalid key name"),
        ("MY-KEY=x", "invalid key name"),
        ("A B=x", "invalid key name"),
        ("A='unterminated", "unterminated quote"),
        ('A="x" trailing', "unexpected text after closing quote"),
    ],
)
def test_invalid_lines_report_reason(text: str, reason: str) -> None:
    env = parse(text)
    assert env.keys == {}
    assert [(issue.line, issue.reason) for issue in env.invalid] == [(1, reason)]


def test_unterminated_multiline_quote_reports_starting_line() -> None:
    env = parse('A=1\nB="never closed\nC=3\nD=4')
    assert list(env.keys) == ["A"]
    assert [(i.line, i.reason) for i in env.invalid] == [(2, "unterminated quote")]


def test_parser_never_keeps_values() -> None:
    text = f'A={SECRET}\nB=\'{SECRET}\'\nC="{SECRET}\nmore"\n{SECRET}\nD="{SECRET}" x'
    env = parse(text)
    assert SECRET not in repr(env)
