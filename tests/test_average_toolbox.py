# Copyright © UChicago Argonne LLC
# See LICENSE file for details
"""Tests for AverageToolbox.do_average_multiprocess on real Multitau files.

The Average tab always asks for ``g2_partial``/``g2_partial_err`` alongside
g2, but not every result file carries them. The worker has to drop the absent
fields and average the rest.
"""

import logging
import os
import shutil

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import h5py
import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6 import QtWidgets

from pyxpcsviewer.core.file_io.aps_8idi import key as hdf_key
from pyxpcsviewer.gui.control.average_toolbox import AverageToolbox

KEYMAP = hdf_key["nexus"]
# what XpcsViewer.submit_job requests with "g2" and "saxs" ticked
GUI_FIELDS = ["g2", "g2_err", "g2_partial", "g2_partial_err", "saxs_1d", "saxs_2d"]


@pytest.fixture
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


@pytest.fixture
def files_without_g2_partial(multitau_path, tmp_path):
    """Two copies of the Multitau fixture, guaranteed to carry no g2_partial fields."""
    flist = []
    for n in range(2):
        dst = tmp_path / f"sample_r{n:05d}_results.hdf"
        shutil.copyfile(multitau_path, dst)
        with h5py.File(dst, "a") as f:
            for field in ("g2_partial", "g2_partial_err"):
                if KEYMAP[field] in f:
                    del f[KEYMAP[field]]
        flist.append(str(dst))
    return flist


def _run(flist, save_path, **kwargs):
    # the GUI creates the (empty) output file up front to probe write permission
    save_path.touch()
    worker = AverageToolbox(flist=flist)
    finished = []
    worker.signals.finished.connect(finished.append)
    ret = worker.do_average_multiprocess(save_path=str(save_path), fields=list(GUI_FIELDS), num_workers=2, **kwargs)
    return ret, finished


def test_average_skips_absent_g2_partial(qapp, files_without_g2_partial, tmp_path, caplog):
    save_path = tmp_path / "Average_out.hdf"
    with caplog.at_level(logging.INFO):
        ret, finished = _run(files_without_g2_partial, save_path, avg_blmin=0.0, avg_blmax=10.0)

    assert finished == [True]
    assert sorted(ret) == ["g2", "g2_err", "saxs_1d", "saxs_2d"]
    # an absent optional field is a skip, not an error
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []

    with h5py.File(files_without_g2_partial[0], "r") as f:
        g2 = f[KEYMAP["g2"]][()]
        g2_err = f[KEYMAP["g2_err"]][()]
    with h5py.File(save_path, "r") as f:
        assert KEYMAP["g2_partial"] not in f
        assert KEYMAP["g2_partial_err"] not in f
        # averaging two identical files: g2 unchanged, error bar down by sqrt(2)
        np.testing.assert_allclose(f[KEYMAP["g2"]][()], g2, rtol=1e-6)
        np.testing.assert_allclose(f[KEYMAP["g2_err"]][()], g2_err / np.sqrt(2), rtol=1e-6)
