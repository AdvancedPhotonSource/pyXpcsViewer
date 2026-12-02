# Copyright © UChicago Argonne LLC
# See LICENSE file for details
"""Tests for pyxpcsviewer.core.process_pool.

The viewer starts its worker processes from a multi-threaded GUI process. A
worker forked from it inherits whatever locks other threads hold at that
instant (seen in practice: the buffer lock of stdout/stderr) and can then block
forever, which hung the interpreter at exit. These tests pin down that workers
are not forked from the caller, that their number follows the machine, and that
a pool with a stuck worker can be ended.
"""

import os
import signal
import subprocess
import sys
import threading
import time
import warnings

import psutil
import pytest

from pyxpcsviewer.core.process_pool import create_pool, pool_is_usable, terminate_pool, worker_context, worker_count


class _Context:
    """Just the part of a multiprocessing context that worker_count() looks at."""

    def __init__(self, start_method: str) -> None:
        self._start_method = start_method

    def get_start_method(self) -> str:
        return self._start_method


class _Memory:
    def __init__(self, available_gb: float) -> None:
        self.available = int(available_gb * 2**30)


@pytest.fixture
def machine(monkeypatch):
    """Return a function that makes this process see a machine of the given size."""

    def _machine(usable_cpus: int, physical_cores: int, available_gb: float = 64.0) -> None:
        monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: set(range(usable_cpus)), raising=False)
        monkeypatch.setattr(os, "cpu_count", lambda: usable_cpus)
        monkeypatch.setattr(psutil, "cpu_count", lambda logical=True: usable_cpus if logical else physical_cores)
        monkeypatch.setattr(psutil, "virtual_memory", lambda: _Memory(available_gb))

    return _machine


def test_starting_a_pool_does_not_fork_the_calling_process():
    """Python itself warns when a multi-threaded process forks; starting a pool must not make it."""
    stop = threading.Event()
    other_thread = threading.Thread(target=stop.wait)  # the viewer always runs more than one thread
    other_thread.start()
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            pool = create_pool(2)
            try:
                worker_parent = pool.submit(os.getppid).result(timeout=60)
            finally:
                terminate_pool(pool)
    finally:
        stop.set()
        other_thread.join()

    assert [str(w.message) for w in caught if "fork()" in str(w.message)] == []
    assert worker_context().get_start_method() != "fork"
    if sys.platform.startswith("linux"):
        # the worker is a child of the fork server, not of this process
        assert worker_parent != os.getpid()


@pytest.mark.parametrize(
    ("usable_cpus", "physical_cores", "available_gb", "start_method", "expected"),
    [
        (128, 64, 1400.0, "forkserver", 32),  # big workstation: the ceiling
        (8, 4, 16.0, "forkserver", 3),  # 4-core/8-thread laptop: physical cores, less one for the GUI
        (4, 64, 1400.0, "forkserver", 3),  # big machine, but this process is confined to 4 CPUs
        (16, 16, 1.0, "forkserver", 15),  # forked workers share their memory: no memory limit
        (8, 8, 3.0, "spawn", 7),  # 8-core laptop with 3 GB free: cores are the limit
        (8, 8, 1.0, "spawn", 3),  # the same with 1 GB free: memory is the limit
        (8, 8, 0.1, "spawn", 1),  # never fewer than one worker
        (1, 1, 16.0, "forkserver", 1),  # single core
    ],
)
def test_worker_count_follows_the_cpus_and_memory_available(
    machine, usable_cpus, physical_cores, available_gb, start_method, expected
):
    machine(usable_cpus, physical_cores, available_gb)

    assert worker_count(ceiling=32, context=_Context(start_method)) == expected


def test_worker_count_never_exceeds_the_ceiling(machine):
    machine(usable_cpus=128, physical_cores=64)

    assert worker_count(ceiling=5, context=_Context("forkserver")) == 5


def test_terminate_pool_ends_a_worker_that_never_finishes(process_ended):
    pool = create_pool(1)
    try:
        worker_pid = pool.submit(os.getpid).result(timeout=60)
        stuck = pool.submit(time.sleep, 3600)
        deadline = time.monotonic() + 10
        while not stuck.running() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pool_is_usable(pool)

        terminate_pool(pool)

        assert process_ended(worker_pid)
        assert not pool_is_usable(pool)
    finally:
        terminate_pool(pool)


_OWNER_SCRIPT = """
import os, time
from pyxpcsviewer.core.process_pool import create_pool

if __name__ == "__main__":
    pool = create_pool(2)
    print(pool.submit(os.getpid).result(timeout=60), flush=True)
    time.sleep(600)
"""


def test_workers_exit_when_the_process_that_owns_the_pool_is_killed(process_ended):
    """A viewer that crashes cannot shut its pools down; its workers must not stay behind."""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}
    owner = subprocess.Popen([sys.executable, "-c", _OWNER_SCRIPT], stdout=subprocess.PIPE, text=True, env=env)
    try:
        worker_pid = int(owner.stdout.readline())
        owner.send_signal(signal.SIGKILL)
        owner.wait(timeout=10)

        assert process_ended(worker_pid)
    finally:
        owner.kill()
        owner.wait()
