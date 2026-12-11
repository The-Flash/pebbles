import os
import shutil
import subprocess
import sys
from pathlib import Path


def test_openapi_reads_the_version_from_the_shipped_project(tmp_path):
    """A release changes project metadata, without editing application source."""
    project = Path(__file__).resolve().parents[1]
    shutil.copytree(
        project / "pebble_notes",
        tmp_path / "pebble_notes",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "pebble-notes"\nversion = "2.3.4"\n'
    )
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from pebble_notes.main import app; print(app.openapi()['info']['version'])",
        ],
        cwd=tmp_path,
        env=dict(os.environ, PYTHONPATH=str(tmp_path)),
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert result.stdout.strip() == "2.3.4"
