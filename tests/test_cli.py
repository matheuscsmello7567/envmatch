import json
import runpy
import sys
from pathlib import Path

import pytest

from envmatch import __version__
from envmatch.cli import EXIT_FINDINGS, EXIT_OK, EXIT_USAGE, MAX_FILE_BYTES, main

SECRET = "s3cr3t-sentinel-value"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("NO_COLOR", raising=False)
    (tmp_path / ".env.example").write_text("DATABASE_URL=\nSECRET_KEY=\nDEBUG=false\n")
    return tmp_path


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def test_matching_env_exits_zero(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / ".env").write_text("DATABASE_URL=x\nSECRET_KEY=y\nDEBUG=true\n")
    code, out, err = run(capsys)
    assert code == EXIT_OK
    assert ".env matches .env.example (3 keys)" in out
    assert err == ""


def test_missing_key_exits_one(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / ".env").write_text(f"DATABASE_URL={SECRET}\nDEBUG=true\n")
    code, out, _ = run(capsys)
    assert code == EXIT_FINDINGS
    assert "missing" in out
    assert "SECRET_KEY" in out
    assert "1 of 1 file(s) do not match .env.example" in out


def test_warnings_pass_unless_strict(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / ".env").write_text("DATABASE_URL=\nSECRET_KEY=y\nDEBUG=1\nEXTRA_KEY=1\n")
    code, out, _ = run(capsys)
    assert code == EXIT_OK
    assert "empty" in out
    assert "DATABASE_URL" in out
    assert "extra" in out
    assert "EXTRA_KEY" in out
    assert "warning" in out

    code, out, _ = run(capsys, "--strict")
    assert code == EXIT_FINDINGS


def test_several_files_against_custom_reference(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "ref.env").write_text("A=\nB=\n")
    (project / "dev.env").write_text("A=1\nB=2\n")
    (project / "prod.env").write_text("A=1\n")
    code, out, _ = run(capsys, "--example", "ref.env", "dev.env", "prod.env")
    assert code == EXIT_FINDINGS
    assert "dev.env matches ref.env" in out
    assert "1 of 2 file(s) do not match ref.env" in out


def test_duplicate_and_invalid_lines_are_reported_without_values(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / ".env").write_text(
        f"DATABASE_URL={SECRET}\nSECRET_KEY={SECRET}\nDEBUG=1\n"
        f"SECRET_KEY={SECRET}\n{SECRET}\nBAD-KEY={SECRET}\n"
    )
    code, out, err = run(capsys)
    assert code == EXIT_FINDINGS
    assert "SECRET_KEY (lines 2, 4)" in out
    assert "line 5: missing '='" in out
    assert "line 6: invalid key name" in out
    assert SECRET not in out + err

    code, out, err = run(capsys, "--format", "json")
    assert SECRET not in out + err


def test_problems_in_the_reference_fail_the_run(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / ".env.example").write_text("A=\nA=\nnot a line\n")
    (project / ".env").write_text("A=1\n")
    code, out, _ = run(capsys)
    assert code == EXIT_FINDINGS
    assert ".env.example (reference)" in out
    assert "A (lines 1, 2)" in out


def test_json_output_schema(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / ".env").write_text("DATABASE_URL=x\nDEBUG=\nNEW=1\nNEW=2\noops\n")
    code, out, _ = run(capsys, "--format", "json")
    assert code == EXIT_FINDINGS
    report = json.loads(out)
    assert report == {
        "schema_version": 1,
        "ok": False,
        "strict": False,
        "reference": {"path": ".env.example", "keys": 3, "duplicates": {}, "invalid": []},
        "files": [
            {
                "path": ".env",
                "ok": False,
                "missing": ["SECRET_KEY"],
                "extra": ["NEW"],
                "empty": ["DEBUG"],
                "duplicates": {"NEW": [3, 4]},
                "invalid": [{"line": 5, "reason": "missing '='"}],
            }
        ],
        "skipped": [],
    }


def test_color_only_when_requested_by_terminal(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".env").write_text("DATABASE_URL=x\n")
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    _, out, _ = run(capsys)
    assert "\x1b[" in out

    _, out, _ = run(capsys, "--no-color")
    assert "\x1b[" not in out

    monkeypatch.setenv("NO_COLOR", "1")
    _, out, _ = run(capsys)
    assert "\x1b[" not in out


@pytest.mark.parametrize(
    ("setup", "argv", "message"),
    [
        (lambda p: None, [], "envmatch: error: .env.example: file not found"),
        (lambda p: (p / "dir").mkdir(), ["--example", "dir"], "dir: not a regular file"),
        (
            lambda p: (p / "bin.env").write_bytes(b"\xff\xfe\x00A=1"),
            ["--example", "bin.env"],
            "bin.env: not valid UTF-8",
        ),
        (
            lambda p: (p / "big.env").write_bytes(b"A=1\n" * (MAX_FILE_BYTES // 4 + 1)),
            ["--example", "big.env"],
            f"big.env: larger than {MAX_FILE_BYTES} bytes",
        ),
    ],
)
def test_unreadable_reference_exits_two(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    setup: object,
    argv: list[str],
    message: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    setup(tmp_path)  # type: ignore[operator]
    code, out, err = run(capsys, *argv)
    assert code == EXIT_USAGE
    assert out == ""
    assert message in err


def test_missing_target_exits_two(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys, "nope.env")
    assert code == EXIT_USAGE
    assert "nope.env: file not found" in err


def test_permission_error_exits_two(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".env").write_text("DATABASE_URL=x\n")

    def deny(self: Path, *args: object, **kwargs: object) -> object:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "open", deny)
    code, _, err = run(capsys)
    assert code == EXIT_USAGE
    assert ".env.example: cannot read file (Permission denied)" in err


def test_byte_order_mark_is_ignored(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / ".env").write_bytes(b"\xef\xbb\xbfDATABASE_URL=1\nSECRET_KEY=2\nDEBUG=3\n")
    code, _, _ = run(capsys)
    assert code == EXIT_OK


def test_version_and_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as version:
        main(["--version"])
    assert version.value.code == 0
    assert capsys.readouterr().out.strip() == f"envmatch {__version__}"

    with pytest.raises(SystemExit) as help_:
        main(["--help"])
    assert help_.value.code == 0
    out = capsys.readouterr().out
    assert "--strict" in out
    assert "exit status" in out


def test_bad_option_exits_two(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as bad:
        main(["--format", "xml"])
    assert bad.value.code == EXIT_USAGE
    assert "invalid choice" in capsys.readouterr().err


def test_runs_as_module(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".env").write_text("DATABASE_URL=x\nSECRET_KEY=y\n")
    monkeypatch.setattr(sys, "argv", ["envmatch"])
    with pytest.raises(SystemExit) as done:
        runpy.run_module("envmatch", run_name="__main__")
    assert done.value.code == EXIT_FINDINGS
    assert "DEBUG" in capsys.readouterr().out


def test_skip_missing_targets(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "--skip-missing")
    assert code == EXIT_OK
    assert "skip  .env (not found)" in out

    code, out, _ = run(capsys, "--skip-missing", "--format", "json")
    assert code == EXIT_OK
    assert json.loads(out)["skipped"] == [".env"]


def test_strict_json_marks_warnings_as_failures(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / ".env").write_text("DATABASE_URL=x\nSECRET_KEY=y\nDEBUG=\n")
    code, out, _ = run(capsys, "--strict", "--format", "json")
    report = json.loads(out)
    assert code == EXIT_FINDINGS
    assert report["strict"] is True
    assert report["ok"] is False
    assert report["files"][0]["empty"] == ["DEBUG"]


def test_reference_problems_in_json(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (project / ".env.example").write_text("A=\nA=\noops\n")
    (project / ".env").write_text("A=1\n")
    code, out, _ = run(capsys, "--format", "json")
    reference = json.loads(out)["reference"]
    assert code == EXIT_FINDINGS
    assert reference["duplicates"] == {"A": [1, 2]}
    assert reference["invalid"] == [{"line": 3, "reason": "missing '='"}]


def test_non_regular_file_is_refused(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A FIFO or device opens fine but is not a .env file (and may never end).
    monkeypatch.setattr("envmatch.cli.stat.S_ISREG", lambda mode: False)
    code, _, err = run(capsys)
    assert code == EXIT_USAGE
    assert ".env.example: not a regular file" in err


def test_internal_error_exits_two_without_details(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (project / ".env").write_text("DATABASE_URL=x\n")

    def boom(*args: object) -> None:
        raise RuntimeError(SECRET)

    monkeypatch.setattr("envmatch.cli.compare", boom)
    code, out, err = run(capsys)
    assert code == EXIT_USAGE
    assert "internal error (RuntimeError)" in err
    assert SECRET not in out + err
