# Copyright © UChicago Argonne LLC
# See LICENSE file for details
"""Tests for how JobManager owns the g2 fit pool: no pool left behind, no stuck worker left alive."""

import os
import threading
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6 import QtCore, QtWidgets

from pyxpcsviewer.core.process_pool import pool_is_usable, terminate_pool
from pyxpcsviewer.gui.control import g2_fit_worker, job_manager
from pyxpcsviewer.gui.control.g2_fit_worker import G2FitWorker
from pyxpcsviewer.gui.control.job_manager import JobManager


@pytest.fixture
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


@pytest.fixture
def thread_pool(qapp):
    pool = QtCore.QThreadPool()
    yield pool
    pool.waitForDone(10000)


def test_a_fit_pool_that_comes_up_after_shutdown_is_ended(monkeypatch, thread_pool):
    """Closing the window while the pool is still starting must not leave that pool behind."""
    release = threading.Event()
    created, ended = [], []

    def slow_create_fit_pool():
        release.wait(10)
        created.append(object())
        return created[-1]

    monkeypatch.setattr(job_manager, "create_fit_pool", slow_create_fit_pool)
    monkeypatch.setattr(job_manager, "terminate_pool", ended.append)

    jobs = JobManager(model=None, thread_pool=thread_pool)
    jobs.shutdown()  # the window closes first ...
    release.set()  # ... and only then is the pool ready
    assert thread_pool.waitForDone(10000)

    assert len(created) == 1
    assert ended == created
    assert jobs._fit_pool is None


def test_shutdown_ends_a_worker_that_is_stuck(thread_pool, process_ended):
    jobs = JobManager(model=None, thread_pool=thread_pool)
    assert thread_pool.waitForDone(60000)
    pool = jobs._fit_pool
    assert pool is not None
    worker_pid = pool.submit(os.getpid).result(timeout=60)
    pool.submit(time.sleep, 3600)  # this worker never comes back

    jobs.shutdown()

    # left alive, it is what the interpreter would wait for at exit
    assert process_ended(worker_pid)


def test_a_fit_pool_that_was_terminated_is_replaced(thread_pool):
    jobs = JobManager(model=None, thread_pool=thread_pool)
    try:
        assert thread_pool.waitForDone(60000)
        first = jobs._fit_pool
        assert first is not None
        terminate_pool(first)  # what fit_g2_batch does to the pool when a fit stalls

        assert jobs._usable_fit_pool() is None  # the next fit starts its own workers ...
        assert thread_pool.waitForDone(60000)
        second = jobs._usable_fit_pool()  # ... and the ones after it get a new warm pool
        assert second is not None
        assert second is not first
        assert pool_is_usable(second)
    finally:
        jobs.shutdown()


def test_fit_worker_reports_finished_when_the_fit_raises(monkeypatch, qapp):
    """Otherwise the G2 tab waits for the fit forever."""

    def broken_fit(*_args, **_kwargs):
        raise RuntimeError("cannot schedule new futures after shutdown")

    monkeypatch.setattr(g2_fit_worker, "fit_g2_batch", broken_fit)
    xf = types.SimpleNamespace(get_g2_data=lambda **_kwargs: None, fit_summary="stale")
    worker = G2FitWorker([xf], None, None, ([0, 0, 0, 0], [1, 1, 1, 1]), None, "single")
    finished = []
    worker.signals.finished.connect(lambda: finished.append(True))

    worker.run()

    assert finished == [True]
    assert xf.fit_summary is None
