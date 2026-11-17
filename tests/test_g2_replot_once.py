# Copyright © UChicago Argonne LLC
# See LICENSE file for details
"""Regression tests: one user action on the G2 tab draws the G2 plot once.

A G2 replot is the most expensive thing the viewer does on the GUI thread (one
subplot per q-bin, one curve per file in each), so drawing it more often than
needed is directly visible as an unresponsive window. Two ways it used to:

* every G2 plot ends in ``init_g2()``, which writes the auto q/t ranges (and,
  for a new target list, the tau bounds) back into the widgets that
  ``plot_g2(dryrun=True)`` reads -- so ``update_plot()``'s "did anything
  change?" comparison saw each plot as a change of its own inputs, and the
  next ``update_plot()`` redrew an identical figure;
* removing a file cleared the selection, which replotted, and then replotted
  again explicitly (the second one slipping through for the reason above).

The plot itself is stubbed out: these tests count calls to
``PlotController.plot_g2``, the seam every G2 redraw goes through.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6 import QtCore
from PySide6.QtTest import QTest

G2_TAB = 4


@pytest.fixture
def qapp():
    from PySide6 import QtWidgets

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


@pytest.fixture(autouse=True)
def no_fit_pool(monkeypatch):
    """Every viewer window warms up a fit pool of ~32 forked worker processes.

    Nothing here fits, and forking from the (multi-threaded) GUI process is what
    occasionally leaves a worker stuck and the test run hanging at exit -- so
    these tests go without the pool.
    """
    monkeypatch.setattr("pyxpcsviewer.gui.control.job_manager.create_fit_pool", lambda: None)


@pytest.fixture
def g2_window(qapp, tmp_path, monkeypatch):
    """A viewer on the G2 tab with three (fake) target files and a stubbed, counted G2 plot.

    The stub returns q and tau ranges that depend on which rows are plotted,
    like real files with different frame counts do, so ``init_g2()`` has
    something new to write into the range widgets after each plot.
    """
    from pyxpcsviewer.gui.view.xpcs_viewer import XpcsViewer, tab_mapping

    assert tab_mapping[G2_TAB] == "g2"
    window = XpcsViewer(path=str(tmp_path))
    window.tabWidget.setCurrentIndex(G2_TAB)

    plotted = []

    def fake_plot_g2(handler, q_range, t_range, y_range, rows=None, **kwargs):
        plotted.append(list(rows))
        n = len(rows) or len(window.model.target)
        qd = [np.array([0.01, 0.02 + 0.01 * n])]
        tel = [np.array([1e-4, 1.0 * n])]
        return qd, tel

    monkeypatch.setattr(window.plots, "plot_g2", fake_plot_g2)
    window.model.target.extend(["a.hdf", "b.hdf", "c.hdf"])
    window.update_box(window.model.target, mode="target")
    window.plotted = plotted
    yield window
    window.close()


def settle(window, timeout_ms=2000):
    """Let a replot requested by a selection change happen (it is debounced by a short timer)."""
    waited = 0
    while window._replot_timer.isActive() and waited < timeout_ms:
        QTest.qWait(10)
        waited += 10


def test_g2_plot_is_not_redrawn_when_nothing_changed(g2_window):
    window = g2_window
    window.update_plot()
    assert window.plotted == [[]]
    # init_g2() has now filled in the auto ranges from the plotted data ...
    assert float(window.g2_tmax.text()) == pytest.approx(3.0 * 1.1)

    # ... which must not count as the user changing the plot's inputs
    window.update_plot()
    window.update_plot()
    assert window.plotted == [[]], "an unchanged G2 plot was drawn again"


def test_g2_plot_is_redrawn_when_a_manual_range_changes(g2_window):
    """The auto ranges are only ignored while they are auto."""
    window = g2_window
    window.g2_tauto.setChecked(False)
    window.update_plot()
    assert len(window.plotted) == 1

    window.g2_tmax.setText("5.00e+01")
    window.update_plot()
    assert len(window.plotted) == 2


def test_selecting_a_file_draws_the_g2_plot_once(g2_window):
    window = g2_window
    window.update_plot()
    model = window.list_view_target.model()

    window.list_view_target.selectionModel().select(model.index(1, 0), QtCore.QItemSelectionModel.ClearAndSelect)
    settle(window)
    assert window.plotted == [[], [1]]


def test_removing_a_file_draws_the_g2_plot_once(g2_window):
    window = g2_window
    window.update_plot()
    model = window.list_view_target.model()
    window.list_view_target.selectionModel().select(model.index(0, 0), QtCore.QItemSelectionModel.ClearAndSelect)
    settle(window)
    assert window.plotted == [[], [0]]

    window.remove_target()
    settle(window)
    assert list(window.model.target) == ["b.hdf", "c.hdf"]
    assert window.plotted == [[], [0], []], "removing one file must redraw the remaining files exactly once"


def test_adding_a_plot_request_while_one_is_pending_does_not_double_draw(g2_window):
    """An explicit update_plot() makes a pending selection-driven request moot."""
    window = g2_window
    window.update_plot()
    window.request_plot()
    window.update_plot()
    settle(window)
    assert window.plotted == [[]]
