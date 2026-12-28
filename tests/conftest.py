"""Pytest configuration shared by the test suite."""

import os
import shutil
import tempfile
from pathlib import Path

import pytest

TEST_TEMP_DIR = Path(__file__).parent / ".tmp"
TEST_TEMP_DIR.mkdir(parents=True, exist_ok=True)

# Some Windows environments restrict the user's system TEMP directory. Keep
# all test-generated files inside the writable project workspace instead.
os.environ["TMP"] = str(TEST_TEMP_DIR)
os.environ["TEMP"] = str(TEST_TEMP_DIR)
os.environ["TMPDIR"] = str(TEST_TEMP_DIR)
tempfile.tempdir = str(TEST_TEMP_DIR)


def _clean_test_temp_dir() -> None:
    """Remove every file and directory left inside the test temp folder."""
    for entry in TEST_TEMP_DIR.iterdir():
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            try:
                entry.unlink()
            except OSError:
                pass


@pytest.fixture(scope="session", autouse=True)
def _isolated_test_temp_dir():
    """Start and end the test session with an empty workspace temp folder.

    Several tests create temporary configs, leases or screenshot files
    directly through ``tempfile``; cleaning the shared folder once per session
    keeps those leftovers from accumulating across runs.
    """
    _clean_test_temp_dir()
    yield
    _clean_test_temp_dir()
