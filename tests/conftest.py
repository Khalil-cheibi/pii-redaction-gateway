"""Shared test setup."""

import pytest
from typer import rich_utils

WIDE_TERMINAL = 200


@pytest.fixture(autouse=True)
def plain_wide_cli_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep CLI output free of colours and wrapping, whatever the environment.

    Typer reads GITHUB_ACTIONS, FORCE_COLOR and PY_COLORS once, at import time, and then
    forces Rich to emit ANSI codes and wrap at 80 columns. Tests that assert on usage errors
    would pass locally and fail in CI, so the module settings are pinned here.
    """
    monkeypatch.setattr(rich_utils, "FORCE_TERMINAL", False)
    monkeypatch.setattr(rich_utils, "MAX_WIDTH", WIDE_TERMINAL)
