# Copyright © UChicago Argonne LLC
# See LICENSE file for details
from collections.abc import Sequence
from typing import Any

import numpy as np
import pyqtgraph as pg
from pyqtgraph import GraphicsLayoutWidget, ImageView, QtCore, QtGui
from PySide6.QtCore import QSize

pg.setConfigOptions(imageAxisOrder="row-major")

Range2D = Sequence[Sequence[float]]


def constrain_view_range(
    requested: Range2D,
    current: Range2D,
    image: Range2D,
    min_zoom: float = 0.5,
    min_span: float = 4.0,
) -> list[list[float]]:
    """Fit a requested view range to the rules that keep an image on screen.

    All three ranges are ``((x0, x1), (y0, y1))`` in view coordinates with
    ``x0 < x1`` and ``y0 < y1``. Two rules apply, in this order:

    * Zoom. The image may not be drawn smaller than ``min_zoom`` times the
      size at which it exactly fits the view, and the view may not show less
      than ``min_span`` along its shorter side. A request beyond either bound
      is scaled back uniformly, so the aspect ratio of *requested* is kept.
    * Position. Along each axis, where the view is wider than the image the
      whole image stays inside the view; where the view is narrower it stays
      inside the image. Either way the image cannot leave the view.

    Args:
        requested: The range the caller wants to show.
        current: The range shown now. A zoom request that overshoots a bound
            stops on the way from here to *requested*, about the same fixed
            point (the mouse cursor for a wheel zoom), so that more scrolling
            at the bound leaves the view where it is.
        image: The extent of the image.
        min_zoom: Smallest size of the image relative to its fit size.
        min_span: Smallest extent of the view along its shorter side.

    Returns:
        The range to show, as ``[[x0, x1], [y0, y1]]``.
    """
    out = [[float(requested[0][0]), float(requested[0][1])], [float(requested[1][0]), float(requested[1][1])]]
    span = [out[0][1] - out[0][0], out[1][1] - out[1][0]]
    img_span = [image[0][1] - image[0][0], image[1][1] - image[1][0]]
    if min(span) <= 0 or min(img_span) <= 0:
        return out

    min_span = min(min_span, *img_span)
    zoom_out = min(span[0] / img_span[0], span[1] / img_span[1]) * min_zoom
    factor = 1.0
    if zoom_out > 1.0:
        factor = 1.0 / zoom_out
    elif min(span) < min_span:
        factor = min_span / min(span)

    if factor != 1.0:
        cur_span = [current[0][1] - current[0][0], current[1][1] - current[1][0]]
        step = -1.0
        if min(cur_span) > 0 and span[0] != cur_span[0]:
            same_shape = abs(span[0] * cur_span[1] - span[1] * cur_span[0]) <= 1e-6 * span[0] * cur_span[1]
            if same_shape:
                step = (span[0] * factor - cur_span[0]) / (span[0] - cur_span[0])
        for ax in (0, 1):
            if 0.0 <= step <= 1.0:
                out[ax] = [current[ax][i] + (out[ax][i] - current[ax][i]) * step for i in (0, 1)]
            else:
                # The current view is itself out of bounds, or has another
                # shape (the widget was resized): scale about the centre.
                center = 0.5 * (out[ax][0] + out[ax][1])
                half = 0.5 * span[ax] * factor
                out[ax] = [center - half, center + half]

    for ax in (0, 1):
        lo, hi = out[ax]
        width = hi - lo
        if width >= img_span[ax]:
            start = min(max(lo, image[ax][1] - width), image[ax][0])
        else:
            start = min(max(lo, image[ax][0]), image[ax][1] - width)
        out[ax] = [start, start + width]
    return out


class ImageViewBox(pg.ViewBox):
    """A ``ViewBox`` that cannot lose sight of the image it shows.

    Mouse-wheel and trackpad zooming is anchored at the cursor, so with
    pyqtgraph's own ``setLimits`` a zoom-out that reaches ``maxXRange`` goes on
    sliding the view away from the image, and nothing stops a drag or a zoom-in
    from leaving it behind. ``setLimits`` also clips one axis at a time, which
    breaks a locked aspect ratio. This class leaves those limits unset and
    applies :func:`constrain_view_range` to every range change instead.
    """

    def __init__(self, *args: Any, min_zoom: float = 0.5, min_visible_pixels: float = 4.0, **kwargs: Any) -> None:
        """Initialize the view box.

        Args:
            *args: Passed to :class:`pyqtgraph.ViewBox`.
            min_zoom: Smallest size the image may be zoomed out to, relative
                to the size at which it exactly fits the view.
            min_visible_pixels: Fewest image pixels the shorter side of the
                view may be zoomed in to.
            **kwargs: Passed to :class:`pyqtgraph.ViewBox`.
        """
        super().__init__(*args, **kwargs)
        self.min_zoom = min_zoom
        self.min_visible_pixels = min_visible_pixels
        self._kept_item: Any = None

    def keep_in_view(self, item: Any) -> None:
        """Keep *item*, an ``ImageItem`` shown in this view box, in view."""
        self._kept_item = item
        self.updateViewRange()

    def updateViewRange(self, forceX: bool = False, forceY: bool = False) -> None:
        """Constrain the target range, then let pyqtgraph apply it.

        Every range change (wheel, drag, auto-range, the context menu, a
        resize) ends here, so this is the one place the rules need applying.
        """
        self._constrain_target(forceX, forceY)
        super().updateViewRange(forceX, forceY)

    def _constrain_target(self, force_x: bool, force_y: bool) -> None:
        # getattr: ViewBox.__init__ updates the range before our own
        # attributes exist.
        item = getattr(self, "_kept_item", None)
        if item is None or item.image is None:
            return
        rect = item.mapRectToParent(item.boundingRect())
        if rect.width() <= 0 or rect.height() <= 0:
            return
        image = ((rect.left(), rect.right()), (rect.top(), rect.bottom()))
        pixel = min(rect.width() / item.width(), rect.height() / item.height())

        target = self.state["targetRange"]
        requested = self._view_range_for(target, force_x, force_y)
        fitted = constrain_view_range(
            requested, self.state["viewRange"], image, self.min_zoom, self.min_visible_pixels * pixel
        )
        tolerance = 1e-9 * max(requested[0][1] - requested[0][0], requested[1][1] - requested[1][0])
        if all(abs(fitted[ax][i] - requested[ax][i]) <= tolerance for ax in (0, 1) for i in (0, 1)):
            return
        # Move the target by the same scale and shift that took the requested
        # view to the fitted one. Storing the fitted view itself would replace
        # the target by one already padded to the widget's shape, which then
        # grows again on every resize.
        scale = (fitted[0][1] - fitted[0][0]) / (requested[0][1] - requested[0][0])
        self.state["targetRange"] = [
            [fitted[ax][0] + (value - requested[ax][0]) * scale for value in target[ax]] for ax in (0, 1)
        ]

    def _view_range_for(self, target: Range2D, force_x: bool, force_y: bool) -> list[list[float]]:
        """Return the range ``ViewBox.updateViewRange`` shows for *target* under the aspect lock."""
        out = [list(target[0]), list(target[1])]
        aspect = self.state["aspectLocked"]
        bounds = self.rect()
        width, height = out[0][1] - out[0][0], out[1][1] - out[1][0]
        if aspect is False or 0 in (aspect, width, height, bounds.width(), bounds.height()):
            return out
        view_ratio = bounds.width() / bounds.height() / aspect
        if force_x:
            keep_x = True
        elif force_y:
            keep_x = False
        else:
            keep_x = width / height > view_ratio
        if keep_x:
            pad = 0.5 * (width / view_ratio - height)
            out[1] = [out[1][0] - pad, out[1][1] + pad]
        else:
            pad = 0.5 * (height * view_ratio - width)
            out[0] = [out[0][0] - pad, out[0][1] + pad]
        return out


class ImageViewPlotItem(ImageView):
    """Custom :class:`ImageView` with a ``PlotItem`` view for x/y tick support."""

    def __init__(self, *args, **kwargs) -> None:
        """Initialize with a :class:`~pyqtgraph.PlotItem` as the internal view."""
        plot_item = pg.PlotItem()
        super().__init__(*args, view=plot_item, **kwargs)


class ImageViewDev(ImageView):
    """Extended ``ImageView`` with ROI management (Pie, Circle, Line, Center, Ring types).

    Unless the caller supplies a view, the image is shown in an
    :class:`ImageViewBox`, which stops it being zoomed out below half its fit
    size or moved out of the view.
    """

    def __init__(self, *args, **kwargs) -> None:
        """Initialize and set up empty ROI tracking dicts."""
        if len(args) < 3:  # ImageView(parent, name, view, ...)
            kwargs.setdefault("view", ImageViewBox())
        super().__init__(*args, **kwargs)
        if isinstance(self.view, ImageViewBox):
            self.view.keep_in_view(self.imageItem)
        self.roi_record = {}
        self.roi_idx = 0

    def reset_limits(self):
        """
        reset the viewbox's limits so updating image won't break the layout;
        """
        self.view.state["limits"] = {
            "xLimits": [None, None],
            "yLimits": [None, None],
            "xRange": [None, None],
            "yRange": [None, None],
        }

    def set_colormap(self, cmap: str) -> None:
        """Set the colour map for image display from a matplotlib colormap name.

        Args:
            cmap: Matplotlib colormap name (e.g. ``"jet"``, ``"viridis"``).
        """
        pg_cmap = pg.colormap.getFromMatplotlib(cmap)
        self.setColorMap(pg_cmap)

    def clear(self) -> None:
        """Clear all images, remove ROIs, and reset viewbox limits."""
        super().clear()
        self.remove_rois()
        self.reset_limits()

    def add_roi(
        self,
        cen=None,
        radius=60,
        color: str = "r",
        sl_type: str = "Pie",
        width=3,
        sl_mode: str = "exclusive",
        second_point=None,
        label=None,
        center=None,
    ):
        """Add a Region of Interest (Circle, Line, Pie, Center) and track it.

        Args:
            cen: Centroid pixel coordinates for the ROI.
            radius: Radius in pixels.
            color: PySide colour string.
            sl_type: ROI shape — ``"Circle"``, ``"Line"``, ``"Pie"``, or ``"Center"``.
            width: Border width for the ROI outline.
            sl_mode: Either ``"exclusive"`` or ``"inclusive"`` pen style.
            second_point: Second point defining a line (for ``"Line"`` type) or corner (for ``"Circle"``).
            label: Optional identifier; auto-generated if ``None``.
            center: Extra centre offset (used by ``"Center"`` type).

        Returns:
            The string label assigned to this ROI.
        """
        # label: label of roi; default is None, which is for roi-draw

        if label is not None and label in self.roi_record:
            self.remove_roi(label)

        if sl_mode == "inclusive":
            pen = pg.mkPen(color=color, width=width, style=QtCore.Qt.DotLine)
        else:
            pen = pg.mkPen(color=color, width=width)

        kwargs = {"pen": pen, "removable": True, "hoverPen": pen, "handlePen": pen}

        if sl_type == "Circle":
            if second_point is not None:
                radius = np.sqrt((second_point[1] - cen[1]) ** 2 + (second_point[0] - cen[0]) ** 2)
            new_roi = pg.CircleROI(
                pos=[cen[0] - radius, cen[1] - radius],
                radius=radius,
                movable=False,
                **kwargs,
            )

        elif sl_type == "Line":
            if second_point is None:
                return
            width = kwargs.pop("width", 1)
            new_roi = pg.LineROI(cen, second_point, width, **kwargs)
        elif sl_type == "Pie":
            width = kwargs.pop("width", 1)
            new_roi = PieROI(cen, radius, movable=False, **kwargs)
        elif sl_type == "Center":
            if center is None:
                return
            new_roi = pg.ScatterPlotItem()
            new_roi.addPoints(x=[center[0]], y=[center[1]], symbol="+", size=15)
        else:
            raise TypeError(f"type not implemented. {sl_type}")

        new_roi.sl_mode = sl_mode

        if label is None:
            label = f"roi_{self.roi_idx:06d}"
            self.roi_idx += 1
        self.roi_record[label] = new_roi
        self.addItem(new_roi)
        if sl_type != "Center":
            new_roi.sigRemoveRequested.connect(lambda lb=label: self.remove_roi(lb))
        return label

    def remove_rois(self, filter_str: str | None = None) -> None:
        """Remove tracked ROIs matching an optional prefix.

        Args:
            filter_str: If provided, only ROIs whose labels start with this string are removed.
        """
        # if filter_str is None; then remove all rois
        keys = list(self.roi_record.keys()).copy()
        if filter_str is not None:
            keys = list(filter(lambda x: x.startswith(filter_str), keys))
        for key in keys:
            self.remove_roi(key)

    def remove_roi(self, roi_key) -> None:
        """Remove a single tracked ROI by label.

        Args:
            roi_key: The label string of the ROI to remove.
        """
        t = self.roi_record.pop(roi_key, None)
        if t is not None:
            self.removeItem(t)

    def get_roi_list(self) -> list[dict]:
        """Extract ROI parameters from all tracked (non-Center) ROIs.

        Returns:
            List of parameter dicts with keys ``sl_type``, and optionally ``radius``,
            ``angle_range``, ``dist``, and ``pos`` depending on the ROI type.
        """
        parameter = []
        for key, roi in self.roi_record.items():
            if key == "Center":
                continue
            elif key.startswith("RingB"):
                temp = {
                    "sl_type": "Ring",
                    "radius": (
                        roi.getState()["size"][1] / 2.0,
                        self.roi_record["RingA"].getState()["size"][1] / 2.0,
                    ),
                }
                parameter.append(temp)
            elif key.startswith("roi"):
                temp = roi.get_parameter()
                parameter.append(temp)
        return parameter


def _adjust_canvas_size(widget, num_col: int, num_row: int) -> None:
    """Resize a widget's minimum height to fit a ``num_col`` x ``num_row`` plot grid.

    The target aspect ratio is the golden-ratio conjugate (1 / φ ≈ 0.618).
    """
    t = widget.parent().parent().parent()
    if t is not None:
        aspect = t.height() / widget.width()
        min_size = t.height() - 20
    else:
        aspect = 1 / 1.618
        min_size = widget.height() - 20

    width = widget.width()
    canvas_size = max(min_size, int(width / num_col * aspect * num_row))
    widget.setMinimumSize(QSize(0, canvas_size))


class PlotWidgetDev(GraphicsLayoutWidget):
    """Extended ``GraphicsLayoutWidget`` with dynamic canvas resizing."""

    def __init__(self, *args, **kwargs) -> None:
        """Initialize with a white background."""
        super().__init__(*args, **kwargs)
        self.setBackground("w")

    def adjust_canvas_size(self, num_col: int, num_row: int) -> None:
        """Resize the widget's minimum height for a *num_col* x *num_row* plot grid."""
        _adjust_canvas_size(self, num_col, num_row)


class PieROI(pg.ROI):
    r"""
    Equilateral triangle ROI subclass with one scale handle and one rotation handle.
    Arguments
    pos            (length-2 sequence) The position of the ROI's origin.
    size           (float) The length of an edge of the triangle.
    \**args        All extra keyword arguments are passed to ROI()
    ============== =============================================================
    """

    def __init__(self, pos, size, **args):
        """Initialize the equilateral-triangle ROI with scale and rotation handles.

        Args:
            pos: Origin coordinates ``[x, y]`` in pixel space.
            size: Edge length of the triangle.
            **args: Extra keyword arguments forwarded to :class:`pg.ROI`.
        """
        cen = (pos[0], pos[1] - size / 2.0)
        super().__init__(cen, [size, size], aspectLocked=False, **args)
        # _updateView is a rendering method inherited; used here to force
        # update the view
        self.sigRegionChanged.connect(self._updateView)
        self.poly = None
        self.half_angle = None
        self.create_poly()
        self.addScaleRotateHandle([1.0, 0], [0, 0.5])
        self.addScaleHandle([1.0, 1.0], [0, 0.5])

    def create_poly(self, width: float = 1.0, height: float = 1.0) -> None:
        """Create the equilateral-triangle polygon for display.

        Args:
            width: Triangle base width in normalised units.
            height: Triangle height in normalised units.
        """
        radius = np.hypot(width, height / 2.0)
        max_angle = np.arcsin(height / 2.0 / radius)
        angle = np.linspace(-max_angle, max_angle, 16)
        self.half_angle = np.rad2deg(max_angle)

        x = radius * np.cos(angle)
        y = radius * np.sin(angle)
        # make the x[0] and x[-1] two vertices at x = width after scaling
        x = x / np.abs(x[0])
        # make the y range to be height after scaling
        y = y / (np.max(y) - np.min(y)) + 0.5
        poly = QtGui.QPolygonF()
        poly.append(QtCore.QPointF(0.0, 0.5))
        for pt in zip(x, y, strict=False):
            poly.append(QtCore.QPointF(*pt))
        self.poly = None
        self.poly = poly

    def get_parameter(self) -> dict:
        """Extract the Pie ROI's geometry parameters (angle range, distance, position).

        Returns:
            Dict with keys ``sl_type``, ``dist``, ``angle_range``, and ``pos``.
        """
        state = self.getState()
        angle_range = np.array([-1, 1]) * self.half_angle + state["angle"]
        # shift angle_range's origin to 6 clock
        angle_range = angle_range - 90
        angle_range = angle_range - np.floor(angle_range / 360.0) * 360.0
        size = state["size"]
        dist = np.hypot(size[0], size[1] / 2.0)
        ret = {
            "sl_type": "Pie",
            "dist": dist,
            "angle_range": angle_range,
            "pos": tuple(self.pos()),
        }
        return ret

    def paint(self, p, *args) -> None:
        """Draw the triangular ROI with anti-aliasing.

        Args:
            p: QPainter instance.
            *args: Additional positional arguments passed from ``pg.ROI.paint``.
        """
        r = self.boundingRect()
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.scale(r.width(), r.height())
        p.setPen(self.currentPen)
        p.drawPolygon(self.poly)

    def shape(self):
        """Return the painter path that defines the ROI's clickable area.

        Returns:
            A :class:`~PySide6.QtGui.QPainterPath` transformed to screen coordinates.
        """
        self.path = QtGui.QPainterPath()
        r = self.boundingRect()
        # scale the path to match whats on the screen
        t = QtGui.QTransform()
        t.scale(r.width(), r.height())

        width = r.width()
        height = r.height()
        self.create_poly(width, height)
        self.path.addPolygon(self.poly)
        return t.map(self.path)

    def getArrayRegion(self, *args, **kwds):
        """Delegate to the parent ROI's arbitrary-shape array-region method.

        Args:
            *args: Passed through to ``pg.ROI._getArrayRegionForArbitraryShape``.
            **kwds: Passed through to ``pg.ROI._getArrayRegionForArbitraryShape``.

        Returns:
            The array region masked by this ROI's shape.
        """
        return self._getArrayRegionForArbitraryShape(*args, **kwds)
