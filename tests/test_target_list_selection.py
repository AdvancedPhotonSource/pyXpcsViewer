# Copyright © UChicago Argonne LLC
# See LICENSE file for details
"""Regression test: changing the target-list selection via the keyboard.

list_view_target used to only call update_plot() on the view's `clicked`
signal, which Qt emits solely for mouse clicks. Arrow-key navigation moves
the current index and updates the selection (in ExtendedSelection mode,
without modifier keys held) without ever emitting `clicked`, so the plot
silently went stale when a user reselected a row with the keyboard.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6 import QtCore, QtWidgets
from PySide6.QtTest import QTest

from pyxpcsviewer.gui.model.list_model import ListDataModel


@pytest.fixture
def qapp():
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


def settle(window, timeout_ms=2000):
    """Let a replot requested by a selection change happen.

    Selection changes do not replot directly: they (re)start a short
    single-shot timer, so a burst of them ends in one update_plot().
    """
    waited = 0
    while window._replot_timer.isActive() and waited < timeout_ms:
        QTest.qWait(10)
        waited += 10
    assert not window._replot_timer.isActive(), "the requested replot never ran"


def test_keyboard_reselection_triggers_update_plot(qapp, tmp_path, monkeypatch):
    from pyxpcsviewer.gui.view.xpcs_viewer import XpcsViewer

    window = XpcsViewer(path=str(tmp_path))
    try:
        calls = []
        monkeypatch.setattr(window, "update_plot", lambda: calls.append(1))

        target = ListDataModel(["a.hdf", "b.hdf", "c.hdf"])
        window.update_box(target, mode="target")

        selection_model = window.list_view_target.selectionModel()
        model = window.list_view_target.model()

        selection_model.select(
            model.index(0, 0), QtCore.QItemSelectionModel.ClearAndSelect
        )
        settle(window)
        assert len(calls) == 1, "mouse-like selection should trigger update_plot"

        # Arrow-key navigation moves the current index and (without a modifier
        # key) replaces the selection with just that row -- exercise the same
        # selectionModel path a real Down/Up key press would take.
        window.list_view_target.setCurrentIndex(model.index(1, 0))
        settle(window)
        assert len(calls) == 2, (
            "keyboard-driven reselection (arrow keys) must also trigger update_plot"
        )
    finally:
        window.close()


def test_rebinding_the_target_list_does_not_duplicate_the_connection(qapp, tmp_path, monkeypatch):
    """update_box() is called on every add_target()/reload with the *same*
    ListDataModel instance, which Qt's setModel() treats as a no-op -- so the
    selectionChanged wiring must attach exactly once, not once per rebind.
    """
    from pyxpcsviewer.gui.view.xpcs_viewer import XpcsViewer

    window = XpcsViewer(path=str(tmp_path))
    try:
        calls = []
        monkeypatch.setattr(window, "update_plot", lambda: calls.append(1))

        target = ListDataModel(["a.hdf", "b.hdf"])
        window.update_box(target, mode="target")
        window.update_box(target, mode="target")  # simulate a second add_target()
        window.update_box(target, mode="target")

        model = window.list_view_target.model()
        window.list_view_target.selectionModel().select(
            model.index(0, 0), QtCore.QItemSelectionModel.ClearAndSelect
        )
        settle(window)
        assert len(calls) == 1, "rebinding the same target model must not stack duplicate connections"
    finally:
        window.close()


def _row_center(view, row):
    return view.visualRect(view.model().index(row, 0)).center()


def test_drag_select_replots_once_when_the_drag_ends(qapp, tmp_path, monkeypatch):
    """Regression test: a replot is synchronous and can take seconds (G2 tab,
    many files). Replotting on every selectionChanged made a drag-select
    across N rows replot N times, each for a selection the user was only
    passing through -- 77 s of frozen GUI for 28 files. The plot has to
    follow the selection the drag ends on, once.
    """
    from pyxpcsviewer.gui.view.xpcs_viewer import XpcsViewer

    window = XpcsViewer(path=str(tmp_path))
    try:
        calls = []
        monkeypatch.setattr(window, "update_plot", lambda: calls.append(len(window.get_selected_rows())))

        n_rows = 8
        window.update_box(ListDataModel([f"file_{i}.hdf" for i in range(n_rows)]), mode="target")
        view = window.list_view_target
        viewport = view.viewport()
        qapp.processEvents()

        QTest.mousePress(viewport, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, _row_center(view, 0))
        for row in range(1, n_rows):
            QTest.mouseMove(viewport, _row_center(view, row))
            qapp.processEvents()
        assert len(view.selectedIndexes()) == n_rows, "the drag did not extend the selection"
        assert calls == [], "no replot while the drag is still in progress"

        QTest.mouseRelease(viewport, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, _row_center(view, n_rows - 1))
        settle(window)
        assert calls == [n_rows], "one replot, for the selection the drag ended on"
    finally:
        window.close()


def test_holding_the_mouse_still_during_a_drag_still_replots(qapp, tmp_path, monkeypatch):
    """The plot only waits for the mouse release while the selection keeps
    changing; a press that is held (or a release that never arrives) must not
    leave the plot stale.
    """
    from pyxpcsviewer.gui.view.xpcs_viewer import XpcsViewer

    window = XpcsViewer(path=str(tmp_path))
    try:
        calls = []
        monkeypatch.setattr(window, "update_plot", lambda: calls.append(1))
        window.update_box(ListDataModel(["a.hdf", "b.hdf", "c.hdf"]), mode="target")
        view = window.list_view_target
        qapp.processEvents()

        QTest.mousePress(view.viewport(), QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, _row_center(view, 1))
        settle(window)
        assert calls == [1]
    finally:
        window.close()


def test_a_burst_of_selection_changes_replots_once(qapp, tmp_path, monkeypatch):
    """Holding an arrow key, or code that changes the selection in several
    steps, produces selection changes faster than they can be plotted.
    """
    from pyxpcsviewer.gui.view.xpcs_viewer import XpcsViewer

    window = XpcsViewer(path=str(tmp_path))
    try:
        calls = []
        monkeypatch.setattr(window, "update_plot", lambda: calls.append(window.get_selected_rows()))
        window.update_box(ListDataModel([f"file_{i}.hdf" for i in range(5)]), mode="target")
        model = window.list_view_target.model()

        for row in range(5):
            window.list_view_target.setCurrentIndex(model.index(row, 0))
        settle(window)
        assert calls == [[4]]
    finally:
        window.close()
