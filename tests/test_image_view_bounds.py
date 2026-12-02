# Copyright © UChicago Argonne LLC
# See LICENSE file for details
"""The SAXS 2D image view must keep its image visible and no smaller than half its fit size.

pyqtgraph's ``ViewBox.setLimits(maxXRange=...)`` was the previous zoom-out
floor. A wheel or trackpad zoom is anchored at the cursor, so once the range
hit that limit every further scroll event slid the view away from the image
instead: 60 wheel notches at a corner left the image some 1e10 pixels off
screen. Nothing limited zooming in or dragging either.

``constrain_view_range`` is tested directly for the arithmetic, and
``ImageViewDev`` is driven through real wheel events and the real
``saxs_2d.plot`` so the pyqtgraph aspect-lock path is exercised too.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

pytest.importorskip("PySide6")

from pyxpcsviewer.gui.view.plothandler import constrain_view_range

IMAGE = ((0.0, 1000.0), (0.0, 800.0))


# ---------------------------------------------------------------------------
# constrain_view_range
# ---------------------------------------------------------------------------
def test_request_within_the_rules_is_returned_unchanged():
    requested = [[-100.0, 1100.0], [-80.0, 880.0]]
    assert constrain_view_range(requested, requested, IMAGE) == requested


def test_zoom_out_stops_at_half_the_fit_size():
    current = [[-100.0, 1100.0], [-80.0, 880.0]]
    requested = [[-4500.0, 5500.0], [-3600.0, 4400.0]]  # 10x the image
    (x0, x1), (y0, y1) = constrain_view_range(requested, current, IMAGE, min_zoom=0.5)
    assert x1 - x0 == pytest.approx(2000.0)
    assert y1 - y0 == pytest.approx(1600.0)


def test_zoom_out_floor_follows_the_tighter_axis():
    # A view twice as wide as the image is tall: the image fits by height, so
    # half the fit size means the image spans half the view's height.
    current = [[-300.0, 1300.0], [0.0, 800.0]]
    requested = [[-7500.0, 8500.0], [-3600.0, 4400.0]]
    (x0, x1), (y0, y1) = constrain_view_range(requested, current, IMAGE, min_zoom=0.5)
    assert y1 - y0 == pytest.approx(1600.0)
    assert x1 - x0 == pytest.approx(3200.0)


def test_scrolling_out_at_the_floor_does_not_move_the_view():
    at_floor = [[-200.0, 1800.0], [-100.0, 1500.0]]
    # one more wheel notch out, anchored at the view's top-left corner
    requested = [[-200.0, 2500.0], [-100.0, 2060.0]]
    fitted = constrain_view_range(requested, at_floor, IMAGE, min_zoom=0.5)
    assert np.allclose(fitted, at_floor)


def test_zoom_in_stops_at_the_minimum_span():
    current = [[500.0, 510.0], [400.0, 408.0]]
    requested = [[504.0, 504.01], [403.0, 403.008]]
    (x0, x1), (y0, y1) = constrain_view_range(requested, current, IMAGE, min_span=4.0)
    assert y1 - y0 == pytest.approx(4.0)
    assert (x1 - x0) / (y1 - y0) == pytest.approx(1.25)


def test_view_wider_than_the_image_keeps_the_whole_image_inside():
    requested = [[5000.0, 6200.0], [-2000.0, -1100.0]]  # same size as a fit, far away
    (x0, x1), (y0, y1) = constrain_view_range(requested, requested, IMAGE)
    assert x0 <= 0.0 and x1 >= 1000.0
    assert y0 <= 0.0 and y1 >= 800.0
    assert (x1 - x0, y1 - y0) == pytest.approx((1200.0, 900.0))


def test_view_narrower_than_the_image_stays_inside_it():
    requested = [[-3000.0, -2900.0], [5000.0, 5080.0]]
    fitted = constrain_view_range(requested, requested, IMAGE)
    assert fitted == [[0.0, 100.0], [720.0, 800.0]]


def test_image_not_at_the_origin():
    image = ((200.0, 300.0), (-50.0, 50.0))
    requested = [[1000.0, 1010.0], [1000.0, 1010.0]]
    fitted = constrain_view_range(requested, requested, image)
    assert fitted == [[290.0, 300.0], [40.0, 50.0]]


# ---------------------------------------------------------------------------
# ImageViewDev, driven through real events
# ---------------------------------------------------------------------------
class _FakeSaxsFile:
    """Minimal stand-in for XpcsFile carrying a 2D scattering image."""

    def __init__(self, shape):
        self.saxs_2d = np.random.default_rng(0).random(shape).astype(np.float32)
        self.saxs_2d_log = np.log10(self.saxs_2d + 1)
        self.bcx, self.bcy = shape[1] / 2, shape[0] / 2


@pytest.fixture
def qapp():
    from PySide6 import QtWidgets

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


@pytest.fixture
def saxs_view(qapp):
    from pyxpcsviewer.gui.control.plot import saxs_2d
    from pyxpcsviewer.gui.view.plothandler import ImageViewDev

    hdl = ImageViewDev()
    hdl.resize(1200, 700)
    hdl.show()
    qapp.processEvents()
    saxs_2d.plot(_FakeSaxsFile((800, 1000)), hdl, autorange=True)
    qapp.processEvents()
    try:
        yield hdl
    finally:
        hdl.close()


def _wheel(qapp, hdl, notches, frac=(0.5, 0.5)):
    """Send one wheel event per notch to the view, at a fractional position inside the ViewBox."""
    from PySide6 import QtCore, QtGui

    gv = hdl.ui.graphicsView
    scene_rect = hdl.view.sceneBoundingRect()
    scene_pos = QtCore.QPointF(
        scene_rect.left() + frac[0] * scene_rect.width(), scene_rect.top() + frac[1] * scene_rect.height()
    )
    pos = QtCore.QPointF(gv.mapFromScene(scene_pos))
    global_pos = QtCore.QPointF(gv.viewport().mapToGlobal(pos.toPoint()))
    step = 120 if notches > 0 else -120
    for _ in range(abs(notches)):
        event = QtGui.QWheelEvent(
            pos,
            global_pos,
            QtCore.QPoint(0, 0),
            QtCore.QPoint(0, step),
            QtCore.Qt.MouseButton.NoButton,
            QtCore.Qt.KeyboardModifier.NoModifier,
            QtCore.Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        qapp.sendEvent(gv.viewport(), event)
        qapp.processEvents()


def _ranges(hdl):
    (x0, x1), (y0, y1) = hdl.view.viewRange()
    return x0, x1, y0, y1


def _assert_image_in_view(hdl, shape=(800, 1000)):
    """The image is wholly visible along an axis it fits in, and fills the view along one it does not."""
    height, width = shape
    x0, x1, y0, y1 = _ranges(hdl)
    eps = 1e-6 * max(width, height)
    for lo, hi, size in ((x0, x1, width), (y0, y1, height)):
        if hi - lo >= size:
            assert lo <= eps and hi >= size - eps, f"image cut off: view [{lo}, {hi}] vs image [0, {size}]"
        else:
            assert lo >= -eps and hi <= size + eps, f"view left the image: [{lo}, {hi}] vs image [0, {size}]"


def _assert_aspect_kept(hdl):
    x0, x1, y0, y1 = _ranges(hdl)
    assert (x1 - x0) / (y1 - y0) == pytest.approx(hdl.view.width() / hdl.view.height(), rel=1e-6)


def test_saxs_view_uses_the_constrained_view_box(saxs_view):
    from pyxpcsviewer.gui.view.plothandler import ImageViewBox

    assert isinstance(saxs_view.view, ImageViewBox)
    assert saxs_view.view.min_zoom == 0.5


def test_wheel_event_reaches_the_view(qapp, saxs_view):
    """Guard for the helper: if the event missed the ViewBox, the tests below would pass vacuously."""
    before = _ranges(saxs_view)
    _wheel(qapp, saxs_view, 2)
    after = _ranges(saxs_view)
    assert after[1] - after[0] < before[1] - before[0]


@pytest.mark.parametrize("frac", [(0.5, 0.5), (0.03, 0.03), (0.97, 0.5), (0.5, 0.97)])
def test_zoom_out_stops_at_half_size_with_the_image_visible(qapp, saxs_view, frac):
    _wheel(qapp, saxs_view, -80, frac)
    _, _, y0, y1 = _ranges(saxs_view)
    # 1200 x 700 widget, 1000 x 800 image: the image fits by height.
    assert 800 / (y1 - y0) == pytest.approx(0.5, rel=1e-6)
    _assert_image_in_view(saxs_view)
    _assert_aspect_kept(saxs_view)


def test_scrolling_out_at_the_floor_leaves_the_view_alone(qapp, saxs_view):
    _wheel(qapp, saxs_view, -80, (0.03, 0.03))
    at_floor = _ranges(saxs_view)
    _wheel(qapp, saxs_view, -40, (0.03, 0.03))
    assert _ranges(saxs_view) == pytest.approx(at_floor)


def test_zoom_in_far_from_the_image_cannot_lose_it(qapp, saxs_view):
    _wheel(qapp, saxs_view, -80, (0.03, 0.03))
    # The cursor is now over empty space beside the image.
    _wheel(qapp, saxs_view, 30, (0.97, 0.97))
    _assert_image_in_view(saxs_view)
    _assert_aspect_kept(saxs_view)


def test_zoom_in_is_limited_to_a_few_pixels(qapp, saxs_view):
    _wheel(qapp, saxs_view, 400)
    x0, x1, y0, y1 = _ranges(saxs_view)
    assert min(x1 - x0, y1 - y0) == pytest.approx(4.0, rel=1e-6)
    _assert_image_in_view(saxs_view)
    _assert_aspect_kept(saxs_view)


@pytest.mark.parametrize("shift", [(5000, 0), (-5000, 0), (0, 5000), (-3000, -3000)])
def test_dragging_cannot_move_the_image_out_of_view(qapp, saxs_view, shift):
    saxs_view.view.translateBy(x=shift[0], y=shift[1])
    _assert_image_in_view(saxs_view)
    _wheel(qapp, saxs_view, 10)
    saxs_view.view.translateBy(x=shift[0], y=shift[1])
    _assert_image_in_view(saxs_view)
    _assert_aspect_kept(saxs_view)


def test_auto_range_still_shows_the_whole_image(qapp, saxs_view):
    _wheel(qapp, saxs_view, 20, (0.2, 0.8))
    saxs_view.autoRange()
    x0, x1, y0, y1 = _ranges(saxs_view)
    assert x0 <= 0 and x1 >= 1000 and y0 <= 0 and y1 >= 800
    # ... and at close to its fit size, not at the zoom-out floor
    assert 800 / (y1 - y0) > 0.85


def test_resizing_does_not_zoom_the_view(qapp, saxs_view):
    """A constrained target must not grow each time the widget changes shape."""
    saxs_view.view.translateBy(x=5000, y=0)  # held at the image's edge
    _wheel(qapp, saxs_view, 6)
    before = _ranges(saxs_view)
    for size in ((500, 900), (1200, 700), (700, 700), (1200, 700)):
        saxs_view.resize(*size)
        qapp.processEvents()
        _assert_image_in_view(saxs_view)
        _assert_aspect_kept(saxs_view)
    after = _ranges(saxs_view)
    assert (after[1] - after[0]) * (after[3] - after[2]) == pytest.approx(
        (before[1] - before[0]) * (before[3] - before[2]), rel=0.05
    )


def test_larger_image_auto_ranges_to_its_full_extent(qapp, saxs_view):
    from pyxpcsviewer.gui.control.plot import saxs_2d

    saxs_2d.plot(_FakeSaxsFile((2000, 3000)), saxs_view, autorange=True)
    qapp.processEvents()
    x0, x1, y0, y1 = _ranges(saxs_view)
    assert x0 <= 0 and x1 >= 3000 and y0 <= 0 and y1 >= 2000
    _wheel(qapp, saxs_view, -80)
    _assert_image_in_view(saxs_view, (2000, 3000))


def test_replot_without_autorange_keeps_the_view(qapp, saxs_view):
    from pyxpcsviewer.gui.control.plot import saxs_2d

    _wheel(qapp, saxs_view, 8, (0.3, 0.6))
    before = _ranges(saxs_view)
    saxs_2d.plot(_FakeSaxsFile((800, 1000)), saxs_view, autorange=False)
    qapp.processEvents()
    assert _ranges(saxs_view) == pytest.approx(before)
