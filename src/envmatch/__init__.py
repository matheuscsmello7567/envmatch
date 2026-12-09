"""Check that .env files define every key .env.example promises, without printing secrets."""

from importlib.metadata import version

# Single source of truth: the version in pyproject.toml.
__version__ = version("envmatch")
