# Copyright © UChicago Argonne LLC
# See LICENSE file for details
"""The console entry point."""

import multiprocessing
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from pyxpcsviewer import cli


def test_main_hands_over_to_multiprocessing_before_parsing_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    """A packaged build restarts itself to start workers, with arguments the parser would reject."""
    events: list[str] = []
    monkeypatch.setattr(multiprocessing, "freeze_support", lambda: events.append("freeze_support"))

    def parse(value: str) -> str:
        events.append("parsed")
        return value

    monkeypatch.setattr(cli, "_label_style_type", parse)
    monkeypatch.setattr("sys.argv", ["pyxpcsviewer", "--label-style", "0_2", "--version"])

    with pytest.raises(SystemExit) as exit_info:
        cli.main()

    assert exit_info.value.code == 0
    assert events == ["freeze_support", "parsed"]
