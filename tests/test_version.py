# Copyright © UChicago Argonne LLC
# See LICENSE file for details
"""The version the package reports is the one it was installed with."""

from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import pytest

import pyxpcsviewer

PYPROJECT = Path(__file__).parent.parent / "pyproject.toml"


def test_version_is_looked_up_under_the_published_name() -> None:
    """The import name and the distribution name differ; the lookup needs the latter."""
    tomllib = pytest.importorskip("tomllib")  # Python >= 3.11
    with PYPROJECT.open("rb") as handle:
        project = tomllib.load(handle)["project"]
    assert project["name"] == pyxpcsviewer.DISTRIBUTION_NAME


def test_version_matches_the_installed_distribution() -> None:
    try:
        installed = version(pyxpcsviewer.DISTRIBUTION_NAME)
    except PackageNotFoundError:
        pytest.skip("the package is not installed")
    assert pyxpcsviewer.__version__ == installed
