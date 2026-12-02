# Copyright © UChicago Argonne LLC
# See LICENSE file for details
"""Regression test: replotting intensity-vs-time must not leak the previous plots.

The region-selection <-> zoom-plot handlers in ``intt.plot`` used to be
closures holding the plot items they were connected to. That is a reference
cycle through a Qt signal connection, which Python's garbage collector cannot
see, so every replot (every selection change on the tab) left its three plots
and all their curves alive for the rest of the session. Besides the memory,
pyqtgraph does work per live ViewBox whenever a ViewBox is created or
destroyed, so each leaked plot made every later replot in the app -- most
visibly the G2 tab's, with one subplot per q-bin -- a bit slower.
"""

import gc
import os
import weakref

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

pytest.importorskip("PySide6")

import pyqtgraph as pg

from pyxpcsviewer.gui.control.plot import intt


@pytest.fixture
def qapp():
    from PySide6 import QtWidgets

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


class _FakeXpcsFile:
    """Minimal stand-in for XpcsFile, covering only what intt.plot() touches."""

    def __init__(self, label, num_frames=200):
        rng = np.random.default_rng(0)
        self.label = label
        self.t0 = 1e-3
        self.Int_t = np.stack([np.arange(num_frames), 1.0 + 0.1 * rng.random(num_frames)])
        self.Int_t_fft = np.stack([np.arange(num_frames // 2), rng.random(num_frames // 2)])


def test_replotting_releases_the_previous_plots(qapp):
    widget = pg.GraphicsLayoutWidget()
    xf_list = [_FakeXpcsFile("fileA"), _FakeXpcsFile("fileB")]

    intt.plot(xf_list, widget, window=1, sampling=1)
    old_plots = [weakref.ref(item) for item in widget.ci.items]
    assert len(old_plots) == 3

    for _ in range(3):
        intt.plot(xf_list, widget, window=1, sampling=1)
    qapp.processEvents()
    gc.collect()

    leaked = [ref() for ref in old_plots if ref() is not None]
    assert leaked == [], f"{len(leaked)} of 3 plots from an earlier replot are still alive"
    widget.close()


def test_region_and_zoom_plot_stay_linked(qapp):
    """The handlers hold the items weakly now; they must still do their job."""
    widget = pg.GraphicsLayoutWidget()
    intt.plot([_FakeXpcsFile("fileA")], widget, window=1, sampling=1)
    main_plot, _fft_plot, zoom_plot = list(widget.ci.items)
    region = next(item for item in main_plot.items if isinstance(item, pg.LinearRegionItem))

    region.setRegion((20.0, 60.0))
    assert zoom_plot.getViewBox().viewRange()[0] == pytest.approx([20.0, 60.0])

    zoom_plot.setXRange(100.0, 150.0, padding=0)
    assert list(region.getRegion()) == pytest.approx([100.0, 150.0])
    widget.close()
