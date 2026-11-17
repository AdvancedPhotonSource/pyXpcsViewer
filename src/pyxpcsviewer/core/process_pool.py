# Copyright © UChicago Argonne LLC
# See LICENSE file for details
"""Worker processes for CPU-bound work started from the (multi-threaded) viewer.

How worker processes are started, how many of them a machine can carry, and
how to get rid of a pool whose workers no longer answer.
"""

import logging
import multiprocessing
import os
import sys
import threading
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import connection
from multiprocessing.context import BaseContext

import psutil

logger = logging.getLogger(__name__)

# How workers are started (see worker_context()).
_START_METHOD = "forkserver" if sys.platform.startswith("linux") else "spawn"

# Imported once in the fork server, so every worker forked from it starts with
# them loaded: a few ms and a few MB per worker, not ~1 s and ~100 MB.
_PRELOAD_MODULES = ["pyxpcsviewer.core.fitting"]

# A spawned worker imports numpy/scipy/sklearn for itself: about 100 MB of
# private memory (measured), plus headroom for the data it works on.
_SPAWNED_WORKER_BYTES = 150 * 2**20
# share of the memory available right now that spawned workers may take up
_SPAWNED_MEMORY_SHARE = 0.5


def worker_context() -> BaseContext:
    """Return the multiprocessing context every worker pool has to be created with.

    Never a plain ``fork`` of the caller. The viewer is multi-threaded, and a
    forked child inherits every lock in the state it had at that instant,
    including locks held by threads that do not exist in the child -- for
    example the buffer lock of ``sys.stdout``/``sys.stderr`` while another
    thread is writing to it. Such a worker runs its tasks, then blocks for
    good when it flushes those streams on its way out, and the interpreter
    waits for it at exit.

    On Linux workers are forked from the fork server instead, a helper process
    that runs no Python thread but its own and has the heavy modules imported
    already. Elsewhere they are spawned, which is the platform default there.
    """
    context = multiprocessing.get_context(_START_METHOD)
    if _START_METHOD == "forkserver":
        context.set_forkserver_preload(_PRELOAD_MODULES)
    return context


def exit_with_parent() -> None:
    """Pool initializer: make this worker exit once the process that owns the pool is gone.

    A pool worker waits for its next task indefinitely. When the owner dies
    without shutting its pools down -- it is killed, or it crashes -- the
    workers, and the fork server that waits for them, would stay behind.
    """
    parent = multiprocessing.parent_process()
    if parent is None:
        return

    def watch() -> None:
        connection.wait([parent.sentinel])  # becomes ready when the parent process ends
        os._exit(1)

    threading.Thread(target=watch, name="exit-with-parent", daemon=True).start()


def create_pool(max_workers: int | None) -> ProcessPoolExecutor:
    """Create a process pool whose workers are safe to start from the viewer and do not outlive it.

    Args:
        max_workers: Upper bound on worker processes (``None``: the CPU count).
            The pool starts a worker only when a task needs one.
    """
    return ProcessPoolExecutor(max_workers=max_workers, mp_context=worker_context(), initializer=exit_with_parent)


def worker_count(ceiling: int, context: BaseContext | None = None) -> int:
    """Return how many CPU-bound workers this machine can carry right now.

    - CPUs: the cores this process may run on (a batch system, a container or
      ``taskset`` can make that fewer than the machine has), counted as
      physical cores, less one that stays with the GUI.
    - Memory: only a limit where workers are spawned, because each one then
      loads its own copy of the numerical libraries.

    Args:
        ceiling: Never return more than this.
        context: The context the workers will be started with; defaults to
            :func:`worker_context`.

    Returns:
        A worker count between 1 and *ceiling*.
    """
    try:
        usable = len(os.sched_getaffinity(0))
    except AttributeError:  # not available on macOS and Windows
        usable = os.cpu_count() or 1
    physical = psutil.cpu_count(logical=False) or usable
    count = min(usable, physical) - 1
    if (context or worker_context()).get_start_method() == "spawn":
        budget = psutil.virtual_memory().available * _SPAWNED_MEMORY_SHARE
        count = min(count, int(budget // _SPAWNED_WORKER_BYTES))
    return max(1, min(count, ceiling))


def do_nothing() -> None:
    """Trivial picklable task: makes a pool start a worker, or shows that it still takes work."""
    return None


def pool_is_usable(pool: ProcessPoolExecutor) -> bool:
    """Tell whether *pool* still takes work -- it does not once it was shut down or lost a worker."""
    try:
        pool.submit(do_nothing)
    except RuntimeError:  # shut down, or broken (BrokenProcessPool is a RuntimeError)
        return False
    return True


def terminate_pool(pool: ProcessPoolExecutor) -> None:
    """Shut *pool* down without waiting and end its worker processes.

    ``shutdown()`` only asks the workers to leave. One that is stuck never
    does, and Python then waits for it when the interpreter exits. Tasks that
    are queued or running are lost: their futures fail.
    """
    terminate_workers = getattr(pool, "terminate_workers", None)  # Python >= 3.14
    if terminate_workers is not None:
        terminate_workers()
        return
    # shutdown() drops the executor's process table, so take the processes first
    processes = list((getattr(pool, "_processes", None) or {}).values())
    pool.shutdown(wait=False, cancel_futures=True)
    for process in processes:
        try:
            if process.is_alive():
                process.terminate()
        except (ValueError, ProcessLookupError):  # already closed, or gone since the check
            continue
