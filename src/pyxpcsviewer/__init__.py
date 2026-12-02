# Copyright © UChicago Argonne LLC
# See LICENSE file for details
from importlib.metadata import PackageNotFoundError, version

from pyxpcsviewer.core.xpcs_file import XpcsFile

# The name the package is installed and published under (``project.name`` in
# pyproject.toml). It differs from the import name, and the version is looked
# up by this one.
DISTRIBUTION_NAME = "xpcs-viewer"

try:
    __version__ = version(DISTRIBUTION_NAME)
except PackageNotFoundError:
    # Run from a source tree that was never installed, or from a bundle built
    # without the package metadata.
    __version__ = "0+unknown"

__author__ = "Miaoqi Chu"
__credits__ = "Argonne National Laboratory"
