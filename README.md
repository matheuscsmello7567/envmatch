# envmatch

[![CI](https://github.com/matheuscsmello7567/envmatch/actions/workflows/ci.yml/badge.svg)](https://github.com/matheuscsmello7567/envmatch/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/envmatch.svg)](https://pypi.org/project/envmatch/)
[![Python](https://img.shields.io/pypi/pyversions/envmatch.svg)](https://pypi.org/project/envmatch/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/matheuscsmello7567/envmatch/blob/main/LICENSE)

> **A command-line check that your `.env` files define every key `.env.example` promises, so a deploy never fails on a forgotten variable, and it never prints a secret while doing it.**

![envmatch finding a missing, a duplicated and an invalid key, then passing after the fix](https://raw.githubusercontent.com/matheuscsmello7567/envmatch/main/docs/demo.gif)

## Run

```bash
uvx envmatch
```

That compares `./.env` with `./.env.example`. No install, no dependencies. To keep it
installed: `pipx install envmatch` or `uv tool install envmatch`.

## Usage

```text
envmatch [-e REFERENCE] [--strict] [--skip-missing] [-f text|json] [FILE ...]
```

| Command | What it does |
|---|---|
| `envmatch` | check `.env` against `.env.example` |
| `envmatch .env.dev .env.prod` | check several files against the same reference |
| `envmatch -e config/env.template .env` | use another reference file |
| `envmatch --strict` | also fail on extra keys and empty values |
| `envmatch --format json` | machine-readable report (schema below) |
| `envmatch --skip-missing` | skip files that do not exist (for CI, where `.env` is git-ignored) |

### What it reports

| Finding | Severity | Example |
|---|---|---|
| key in the reference, missing from the file | error | `missing REDIS_URL` |
| key defined twice | error | `duplicate SECRET_KEY (lines 2, 3)` |
| line that is not `KEY=value` | error | `line 6: missing '='` |
| key not in the reference | warning | `extra SENTRY_DSN` |
| key with an empty value | warning | `empty DEBUG` |

Warnings fail the run only with `--strict`. Problems in the reference file itself
(duplicates, invalid lines) are reported too and always fail.

### Exit status

| Code | Meaning |
|---|---|
| `0` | every file matches (warnings allowed unless `--strict`) |
| `1` | something is missing, duplicated or unparsable |
| `2` | bad usage, a file could not be read, or an internal error |

`1` always means "your files disagree", never "the tool crashed", so CI can tell
the two apart.

### In CI and pre-commit

GitHub Actions, checking the env templates committed for each environment:

```yaml
- run: pipx run envmatch deploy/staging.env deploy/production.env
```

[pre-commit](https://pre-commit.com) hook (`.env` is git-ignored, so the hook skips
it when absent):

```yaml
repos:
  - repo: https://github.com/matheuscsmello7567/envmatch
    rev: v0.1.1
    hooks:
      - id: envmatch
```

### JSON output

```json
{
  "schema_version": 1,
  "ok": false,
  "strict": false,
  "reference": {"path": ".env.example", "keys": 4, "duplicates": {}, "invalid": []},
  "files": [
    {
      "path": ".env",
      "ok": false,
      "missing": ["REDIS_URL"],
      "extra": ["SENTRY_DSN"],
      "empty": ["DEBUG"],
      "duplicates": {"SECRET_KEY": [2, 3]},
      "invalid": [{"line": 6, "reason": "missing '='"}]
    }
  ],
  "skipped": []
}
```

`schema_version` changes only when a field is removed or changes meaning.

## Supported `.env` syntax

```bash
# comments and blank lines are ignored
export DATABASE_URL=postgres://db/app   # `export` prefix and inline comments
SECRET_KEY='single quoted'
PRIVATE_KEY="-----BEGIN KEY-----
multi-line values need quotes
-----END KEY-----"
MESSAGE="escaped \" quote"
```

Keys follow shell rules (`[A-Za-z_][A-Za-z0-9_]*`). An inline comment needs a space
before `#` (`COLOR=#fff` is the value `#fff`), as in Docker Compose and
python-dotenv. Variable interpolation (`${OTHER}`) is not expanded; envmatch only
needs to know that a key exists and whether it is empty.

## Security

- **Values are never kept.** The parser stores key names, line numbers and an
  "is empty" flag; the value is dropped as soon as the line is read. No output,
  error message, traceback or `repr` can contain one, and tests assert it with a
  sentinel secret.
- **A broken file cannot leak a secret as a key name.** Only LF/CRLF/CR end a line
  (`str.splitlines()` would also split on form feeds and Unicode separators), and an
  unquoted multi-line PEM block is reported as one invalid line, so a padded base64
  line like `QUJD==` is never printed as a "key". The same goes for a wrapped base64
  value without quotes: after an unquoted value of 16+ base64 characters, a following
  chunk such as `U2VjcmV0UGFydFR3bw=` is reported as an invalid line, without its text.
  A short chunk in a single letter case (`QUJD=`) looks exactly like a key (`DEBUG=`)
  and cannot be told apart, so always quote multi-line values.
- **Hostile input stays cheap.** Files over 1 MiB, non-regular files and invalid
  UTF-8 are refused (exit `2`), size and type are checked on the open file
  descriptor, and an unterminated quote is scanned in linear time.
- **Supply chain.** Zero runtime dependencies. Releases are published by GitHub
  Actions through [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/)
  (OIDC, no API token exists), from a tag that must be on `main`, with every
  third-party action pinned to a commit SHA.

## Stack

- Python 3.10+ standard library only (`argparse`, `re`, `json`), fully typed (`mypy --strict`).
- Tests: pytest, 100% line coverage, on Linux and Windows × Python 3.10–3.14.
- Lint: ruff · Build: hatchling · Packaging: uv · CI/CD: GitHub Actions.

## Test

```bash
uv run pytest
```

## Release

Push a tag `vX.Y.Z` matching the version in `pyproject.toml`. The
[release workflow](https://github.com/matheuscsmello7567/envmatch/blob/main/.github/workflows/release.yml) tests and builds once, publishes to
TestPyPI, installs that exact version back from TestPyPI and runs it, and only then
publishes the same files to PyPI.

## Technical decisions

- **Why this project.** Deploys break on a variable someone added to the code and
  to `.env.example` but not to the server. The check is easy to explain, useful on
  any stack, and a good test of secure-by-default design: a tool that reads secret
  files must prove it never leaks them. Ideas considered and dropped: a TODO-age
  scanner (needs `git blame`, weaker value) and a "who is using this port" tool
  (needs `psutil`, a compiled, OS-specific dependency).
- **Own parser instead of python-dotenv.** It removes the only dependency, and it
  lets the parser discard values by construction instead of by discipline. The
  trade-off is dialect drift on rare edge cases, mitigated by a documented grammar
  and table-driven tests.
- **Errors vs. warnings.** A missing key breaks a deploy; an extra or empty one
  usually does not (optional features, local overrides). `--strict` makes them
  errors for teams that want parity.
- **Exit codes 0/1/2**, following `diff` and `grep`: CI can distinguish "files
  differ" from "the tool could not run".
- **Name.** `envdiff` was free on PyPI but too close to the existing `env-diff`, and
  PyPI rejects confusable names at upload; `envmatch` says what the tool checks.

## License

[MIT](https://github.com/matheuscsmello7567/envmatch/blob/main/LICENSE)
