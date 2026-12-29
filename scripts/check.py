#!/usr/bin/env python3
"""Run the full validation suite with one command.

Executes lint, format check, typecheck and tests in a fixed order, prints the
elapsed time for each step and fails if any step fails. Extra arguments are
passed to pytest.
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _command(name: str) -> list[str]:
    """Build the command for a console tool in the active environment."""
    scripts_dir = Path(sys.executable).parent
    executable = scripts_dir / (f"{name}.exe" if os.name == "nt" else name)
    if executable.exists():
        return [str(executable)]
    found = shutil.which(name)
    if found:
        return [found]
    return [sys.executable, "-m", name]


def main(argv: list[str] | None = None) -> int:
    """Run the check pipeline.

    Args:
        argv: Command-line arguments (defaults to ``sys.argv[1:]``).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER, help="Extra arguments passed to pytest.")
    args = parser.parse_args(argv)
    pytest_args = args.pytest_args[1:] if args.pytest_args[:1] == ["--"] else args.pytest_args

    steps = [
        ("ruff check", [*_command("ruff"), "check", "."]),
        ("ruff format --check", [*_command("ruff"), "format", "--check", "."]),
        ("mypy", [*_command("mypy"), "src/wosutil/"]),
        ("pytest", [*_command("pytest"), *pytest_args]),
    ]

    failed: list[str] = []
    total_start = time.perf_counter()
    for label, command in steps:
        print(f"$ {' '.join(command)}", flush=True)
        start = time.perf_counter()
        result = subprocess.run(command, cwd=ROOT, check=False)
        elapsed = time.perf_counter() - start
        print(f"{label}: {elapsed:.2f}s (exit {result.returncode})", flush=True)
        if result.returncode != 0:
            failed.append(label)

    total_elapsed = time.perf_counter() - total_start
    if failed:
        print(f"FAILED: {', '.join(failed)} ({total_elapsed:.2f}s total)", flush=True)
        return 1
    print(f"OK: all checks passed ({total_elapsed:.2f}s total)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
