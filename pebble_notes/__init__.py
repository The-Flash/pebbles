"""Pebble Notes: a tiny notes API."""

import tomllib
from pathlib import Path

# This self-contained app ships pyproject.toml both locally and in its image.
__version__ = tomllib.loads(
    (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
)["project"]["version"]
