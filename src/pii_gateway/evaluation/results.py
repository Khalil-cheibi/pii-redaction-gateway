"""Run metadata and JSON result files."""

import json
import platform
import subprocess
from collections.abc import Mapping
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Final

from pii_gateway import __version__

_LIBRARIES = ("phonenumbers", "faker", "fastapi", "httpx", "pydantic")
_GIT_TIMEOUT_S = 5
# Decimals kept for timings in the result files. The renderer prints as many, no fewer
# (a stored timing would be rounded twice) and no more (digits that were never measured).
TIMING_DECIMALS: Final = 3  # in-process timings in ms: detection, gateway overhead
LLM_LATENCY_DECIMALS: Final = 1  # round trips through the LLM, in ms


def git_commit() -> str:
    """Short commit hash of the working directory, '-dirty' if it has local changes."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 - git from PATH is intended
            capture_output=True,
            text=True,
            check=True,
            timeout=_GIT_TIMEOUT_S,
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            timeout=_GIT_TIMEOUT_S,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return f"{head}-dirty" if status else head


def _library_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "not installed"


def run_metadata(*, hardware: str, parameters: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "date": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "hardware": hardware,
        "python": platform.python_version(),
        "platform": platform.platform(terse=True),
        "package_version": __version__,
        "libraries": {name: _library_version(name) for name in _LIBRARIES},
        "parameters": dict(parameters),
    }


def write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else None
