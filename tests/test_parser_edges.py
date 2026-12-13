"""Grammar edge cases and the attacks found in the security review."""

import pytest

from envmatch.parser import parse

PEM_LINE = "QUJDREVGR0hJSktMTU5PUA"


@pytest.mark.parametrize(
    ("text", "keys", "empty"),
    [
        ("\tA=1", ["A"], False),
        ("A=#x", ["A"], False),
        ("A=\t# tab before comment", ["A"], True),
        ('A="x"#c', ["A"], False),
        ("A='a\\'", ["A"], False),
        ('A="a\\\\"', ["A"], False),
        ('A=  "padded"', ["A"], False),
        ("A=-----BEGIN KEY-----\\nabc\\n-----END KEY-----", ["A"], False),
    ],
)
def test_grammar_edges(text: str, keys: list[str], empty: bool) -> None:
    env = parse(text)
    assert list(env.keys) == keys
    assert env.invalid == []
    assert env.keys["A"].empty is empty


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("export =1", "missing key before '='"),
        ("export", "missing '='"),
        ("A==x", "value starts with '=' (part of an unquoted multi-line value?)"),
        ("A='x'\nB='open", "unterminated quote"),
    ],
)
def test_more_invalid_lines(text: str, reason: str) -> None:
    assert [i.reason for i in parse(text).invalid] == [reason]


@pytest.mark.parametrize("separator", ["\x0c", "\x0b", "\x1c", "\x1d", "\x1e", "\x85", "\u2028"])
def test_only_cr_and_lf_end_a_line(separator: str) -> None:
    # str.splitlines() would turn the tail of a value into a key name and print it.
    env = parse(f"PASSWORD=hunter{separator}sekret=1\nNEXT=2")
    assert list(env.keys) == ["PASSWORD", "NEXT"]
    assert env.keys["NEXT"].line == 2


def test_old_mac_line_endings() -> None:
    env = parse("A=1\rB=2\r")
    assert list(env.keys) == ["A", "B"]


def test_unquoted_pem_block_is_one_invalid_line_without_names() -> None:
    text = (
        f"KEY=-----BEGIN TEST KEY-----\n{PEM_LINE}\n{PEM_LINE[:12]}==\n"
        f"{PEM_LINE[:10]}=\n-----END TEST KEY-----\nNEXT=1"
    )
    env = parse(text)
    assert list(env.keys) == ["NEXT"]
    assert env.keys["NEXT"].line == 6
    assert [(i.line, i.reason) for i in env.invalid] == [
        (1, "unquoted multi-line value; wrap it in double quotes")
    ]
    assert PEM_LINE[:10] not in repr(env)


def test_unquoted_pem_without_end_swallows_the_rest() -> None:
    env = parse(f"KEY=-----BEGIN KEY-----\n{PEM_LINE[:8]}=\nNEXT=1")
    assert env.keys == {}
    assert len(env.invalid) == 1


def test_unterminated_quote_in_big_file_is_linear() -> None:
    # A rescan per appended line would take hours here; a resumed scan takes ms.
    env = parse('A="' + "x\n" * 200_000)
    assert [(i.line, i.reason) for i in env.invalid] == [(1, "unterminated quote")]


def test_backslash_newline_inside_double_quotes_continues_the_value() -> None:
    env = parse('A="first line\\\nsecond line"\nB=1')
    assert list(env.keys) == ["A", "B"]
    assert env.invalid == []


SECRET_CHUNK = "U2VjcmV0UGFydFR3bw"


@pytest.mark.parametrize(
    "tail",
    [
        f"{SECRET_CHUNK}=",  # long chunk, single padding: used to read as a key
        "aGk0=",  # short mixed-case chunk
        "ab+c=",  # '+' and '/' never appear in a key
        f"{SECRET_CHUNK}\n{SECRET_CHUNK[:9]}x=",  # several chunks, one error
    ],
)
def test_unquoted_base64_continuation_is_invalid_without_text(tail: str) -> None:
    env = parse(f"KEY=MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy\n{tail}\nNEXT=1")
    assert list(env.keys) == ["KEY", "NEXT"]
    assert [(i.line, i.reason) for i in env.invalid] == [
        (2, "unquoted multi-line value; wrap it in double quotes")
    ]
    assert SECRET_CHUNK not in repr(env)
    assert "aGk0" not in repr(env)


@pytest.mark.parametrize("line", ["DEBUG=", "debug=", "PORT=8080", "QUJD=", "A_B="])
def test_key_after_base64_value_is_still_a_key(line: str) -> None:
    env = parse(f"TOKEN=MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy\n{line}")
    assert env.invalid == []
    assert len(env.keys) == 2


def test_continuation_block_stops_at_a_real_key() -> None:
    env = parse(f"KEY=MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy\n{SECRET_CHUNK}=\nDEBUG=")
    assert list(env.keys) == ["KEY", "DEBUG"]
    assert len(env.invalid) == 1


@pytest.mark.parametrize("separator", ["", "# comment\n"])
def test_no_run_after_short_value_or_comment(separator: str) -> None:
    short = parse("KEY=abc\naGk0=")
    assert list(short.keys) == ["KEY", "aGk0"]
    broken = parse(f"KEY=MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy\n\n{separator}aGk0=")
    assert list(broken.keys) == ["KEY", "aGk0"]
