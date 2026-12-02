# Copyright © UChicago Argonne LLC
# See LICENSE file for details
"""Tests for pyxpcsviewer.gui.control.plot.g2_mod._setup_subplots.

Focus: show_label must actually gate whether a legend is added, not just
which legend *style* is used. Before the fix, pg_plot's call site
(_setup_subplots(hdl, num_figs, num_col, y_auto, show_label)) positionally
bound show_label to the stability_legend parameter -- so unchecking the g2
tab's "show label" checkbox only swapped legend styles instead of removing
the legend. pg_plot_stability's call site additionally passed
stability_legend=True as a keyword on top of that same positional slot,
which raised "got multiple values for argument 'stability_legend'" any time
the g2_stability tab tried to plot.
"""

import os
import warnings

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

pytest.importorskip("PySide6")

from pyxpcsviewer.gui.control.plot.g2_mod import G2CurveItem, _setup_subplots, pg_plot, pg_plot_one_g2


@pytest.fixture(autouse=True)
def qapp():
    """pg_plot() creates real pyqtgraph items, which need a QApplication."""
    from PySide6 import QtWidgets

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


class _FakeLegend:
    def anchor(self, **kwargs):
        pass


class _FakeAxis:
    def __init__(self):
        self.legend_calls = []

    def addLegend(self, **kwargs):
        self.legend_calls.append(kwargs)
        return _FakeLegend()

    def setMouseEnabled(self, **kwargs):
        pass


class _FakeHandler:
    def __init__(self):
        self.axes = []

    def addPlot(self, row, col):
        ax = _FakeAxis()
        self.axes.append(ax)
        return ax

    def adjust_canvas_size(self, **kwargs):
        pass

    def clear(self):
        pass


def test_show_label_false_skips_legend_g2_tab_call_pattern():
    hdl = _FakeHandler()
    axes = _setup_subplots(hdl, 1, 4, False, False)
    assert axes[0].legend_calls == []


def test_show_label_true_adds_legend_g2_tab_call_pattern():
    hdl = _FakeHandler()
    axes = _setup_subplots(hdl, 1, 4, False, True)
    assert len(axes[0].legend_calls) == 1


def test_stability_call_pattern_does_not_raise_and_respects_show_label():
    hdl = _FakeHandler()
    axes = _setup_subplots(hdl, 1, 4, False, True, stability_legend=True)
    assert len(axes[0].legend_calls) == 1

    hdl = _FakeHandler()
    axes = _setup_subplots(hdl, 1, 4, False, False, stability_legend=True)
    assert axes[0].legend_calls == []


class _FakePlotAxis(_FakeAxis):
    """Adds the remaining axis methods pg_plot() calls, so pg_plot can run end to end."""

    def __init__(self):
        super().__init__()
        self.items = []

    def setTitle(self, *args, **kwargs):
        pass

    def setLabel(self, *args, **kwargs):
        pass

    def setRange(self, **kwargs):
        pass

    def setLogMode(self, **kwargs):
        pass

    def disableAutoRange(self, *args, **kwargs):
        pass

    def enableAutoRange(self, *args, **kwargs):
        pass

    def addItem(self, item, *args, **kwargs):
        self.items.append(item)

    @property
    def curves(self):
        """The g2 curves drawn on this axis (their error bars are separate items)."""
        return [item for item in self.items if isinstance(item, G2CurveItem)]


class _FakePlotHandler(_FakeHandler):
    def addPlot(self, row, col):
        ax = _FakePlotAxis()
        self.axes.append(ax)
        return ax


class _FakeXpcsFile:
    """Minimal stand-in for XpcsFile, covering only what pg_plot()/get_g2_data() touch."""

    def __init__(self, label, num_qval=2):
        self.atype = ["Multitau"]
        self.label = label
        self.fit_summary = None
        num_tau = 3
        self._tel = np.logspace(-5, 0, num_tau)
        self._g2 = np.ones((num_tau, num_qval))
        self._g2_err = np.full((num_tau, num_qval), 0.01)
        self._q = np.linspace(0.01, 0.02, num_qval)
        self._labels = [f"q={q:.4f}" for q in self._q]

    def get_g2_data(self, qrange=None, trange=None):
        return self._q, self._tel, self._g2, self._g2_err, self._labels


def test_pg_plot_single_layout_does_not_raise_and_uses_qvalue_labels():
    """Regression test: plot_type="single" left `label` unbound in the per-curve
    plot call, raising UnboundLocalError as soon as a user picked the "single"
    G2 layout (one subplot per file, one curve per Q-value).
    """
    hdl = _FakePlotHandler()
    xf_list = [_FakeXpcsFile("fileA"), _FakeXpcsFile("fileB")]

    pg_plot(hdl, xf_list, q_range=None, t_range=None, y_range=None, rows=[], plot_type="single")

    assert len(hdl.axes) == len(xf_list)
    for ax, xf in zip(hdl.axes, xf_list):
        names = [curve.name() for curve in ax.curves]
        assert names == xf._labels


def test_pg_plot_one_g2_drops_zero_tau_instead_of_warning():
    """Regression test: some result files' delay_list starts at tau=0 (zero-lag).
    Feeding that straight into np.log10 raised "divide by zero encountered in
    log10" and produced a -inf point instead of just being excluded from the
    log-scale time axis.
    """
    ax = _FakePlotAxis()
    x = np.array([0.0, 1e-5, 1e-4, 1e-3])
    y = np.array([2.0, 1.8, 1.5, 1.1])
    dy = np.array([0.1, 0.1, 0.1, 0.1])

    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        pg_plot_one_g2(ax, x, y, dy, color=(0, 0, 0), label="q=0.01", symbol="o")

    plotted_x, plotted_y = ax.curves[0].getOriginalDataset()
    assert list(plotted_x) == [1e-5, 1e-4, 1e-3]
    assert list(plotted_y) == [1.8, 1.5, 1.1]


def test_g2_curve_item_follows_the_log_mode_and_exports_unmapped_data():
    """G2CurveItem replaces the PlotDataItem that PlotItem.plot() used to create
    (it was rebuilt 5-6 times per curve while being added, which is what made
    G2 replots slow), so it has to do what PlotDataItem did: sit at log10(tau)
    on the log time axis, re-map when the axis mode is toggled from the plot's
    context menu, and give the CSV exporter tau itself rather than log10(tau).
    """
    tau = np.array([1e-3, 1e-2, 1e-1])
    g2 = np.array([1.3, 1.2, 1.1])
    err = np.array([0.02, 0.02, 0.02])
    curve = G2CurveItem(tau, g2, err, color=(0, 0, 0), symbol="o", name="q=0.01")

    x, y = curve.getData()
    np.testing.assert_allclose(x, [-3, -2, -1])
    np.testing.assert_allclose(y, g2)
    np.testing.assert_allclose(curve.error_bars.opts["x"], [-3, -2, -1])

    curve.setLogMode(False, False)
    x, y = curve.getData()
    np.testing.assert_allclose(x, tau)
    np.testing.assert_allclose(curve.error_bars.opts["x"], tau)

    curve.setLogMode(True, True)
    x, y = curve.getData()
    np.testing.assert_allclose(y, np.log10(g2))
    # the bars still span g2 - err .. g2 + err, now on the log axis
    np.testing.assert_allclose(y + curve.error_bars.opts["top"], np.log10(g2 + err))
    np.testing.assert_allclose(y - curve.error_bars.opts["bottom"], np.log10(g2 - err))

    raw_x, raw_y = curve.getOriginalDataset()
    np.testing.assert_allclose(raw_x, tau)
    np.testing.assert_allclose(raw_y, g2)


@pytest.fixture
def plot_widget():
    """A real PlotWidgetDev, nested the way the G2 tab nests it (adjust_canvas_size walks up three parents)."""
    from PySide6 import QtWidgets

    from pyxpcsviewer.gui.view.plothandler import PlotWidgetDev

    top = QtWidgets.QWidget()
    inner = QtWidgets.QWidget(QtWidgets.QWidget(top))
    hdl = PlotWidgetDev(inner)
    top.resize(800, 600)
    yield hdl
    top.close()


def _plot(hdl, xf_list, **kwargs):
    pg_plot(hdl, xf_list, q_range=None, t_range=None, y_range=None, rows=[], **kwargs)


def test_pg_plot_reuses_the_subplots_when_the_layout_is_unchanged(plot_widget):
    """Regression test: every G2 replot used to tear down and rebuild all
    subplots (one per q-bin; 27 for the data set in the bug report), several
    hundred ms before a single curve was drawn. Changing which files are shown
    keeps the grid, so the same subplots must be drawn on again -- emptied
    first, not accumulating curves.
    """
    xf_a, xf_b = _FakeXpcsFile("fileA", num_qval=3), _FakeXpcsFile("fileB", num_qval=3)

    _plot(plot_widget, [xf_a])
    first = list(plot_widget.ci.items)
    assert len(first) == 3

    _plot(plot_widget, [xf_a, xf_b])
    second = list(plot_widget.ci.items)
    assert all(a is b for a, b in zip(first, second, strict=True)), "same layout must reuse the subplots"
    assert [len([i for i in ax.items if isinstance(i, G2CurveItem)]) for ax in second] == [2, 2, 2]

    _plot(plot_widget, [xf_b])
    assert [len([i for i in ax.items if isinstance(i, G2CurveItem)]) for ax in plot_widget.ci.items] == [1, 1, 1]


def test_pg_plot_builds_a_new_grid_when_the_layout_changes_or_the_widget_was_cleared(plot_widget):
    """The reuse above must not outlive its conditions: a different number of
    subplots needs a new grid, and so does a widget that something else cleared
    (removing the last target file clears every plot widget).
    """
    _plot(plot_widget, [_FakeXpcsFile("fileA", num_qval=3)])
    first = list(plot_widget.ci.items)

    _plot(plot_widget, [_FakeXpcsFile("fileA", num_qval=2)])
    second = list(plot_widget.ci.items)
    assert len(second) == 2
    assert not any(ax in first for ax in second)

    plot_widget.clear()
    assert len(plot_widget.ci.items) == 0
    _plot(plot_widget, [_FakeXpcsFile("fileA", num_qval=2)])
    third = list(plot_widget.ci.items)
    assert len(third) == 2
    assert not any(ax in second for ax in third)
    assert [len([i for i in ax.items if isinstance(i, G2CurveItem)]) for ax in third] == [1, 1]
