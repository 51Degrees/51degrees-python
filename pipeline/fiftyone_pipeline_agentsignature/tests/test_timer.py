# *********************************************************************
# This Original Work is copyright of 51 Degrees Mobile Experts Limited.
# Copyright 2026 51 Degrees Mobile Experts Limited, Davidson House,
# Forbury Square, Reading, Berkshire, United Kingdom RG1 3EU.
#
# This Original Work is licensed under the European Union Public Licence
# (EUPL) v.1.2 and is subject to its terms as set out below.
#
# If a copy of the EUPL was not distributed with this file, You can obtain
# one at https://opensource.org/licenses/EUPL-1.2.
#
# The 'Compatible Licences' set out in the Appendix to the EUPL (as may be
# amended by the European Commission) shall be deemed incompatible for
# the purposes of the Work and the provisions of the compatibility
# clause in Article 5 of the EUPL shall not apply.
#
# If using the Work as, or as part of, a network application, by
# including the attribution notice(s) required under Article 5 of the EUPL
# in the end user terms of the application under an appropriate heading,
# such notice(s) shall fulfill the requirements of that article.
# *********************************************************************

"""
The timer used unless another is given keeps running callbacks after a start
of its thread fails, and in a child process. Its lock is made when it is first
used, so it is of the kind the threading module gives by then.
"""

import os
import threading
import types
import warnings

import pytest

from fiftyone_pipeline_agentsignature import timer as timer_module
from fiftyone_pipeline_agentsignature.timer import SystemTimer

from .stub_http import HOLD_LIMIT_SECONDS

# Long enough that no callback falls due while a test runs.
FAR_OFF_SECONDS = 3600


def test_a_start_that_fails_is_tried_again(monkeypatch):
    timer = SystemTimer()
    real = threading.Thread
    refused = []

    class RefusedOnce(real):
        def start(self):
            if not refused:
                refused.append(True)
                raise RuntimeError("can't start new thread")
            super(RefusedOnce, self).start()

    monkeypatch.setattr(timer_module.threading, "Thread", RefusedOnce)
    with pytest.raises(RuntimeError):
        timer.call_later(0, lambda: None)
    ran = threading.Event()
    timer.call_later(0, ran.set)
    assert ran.wait(HOLD_LIMIT_SECONDS)


@pytest.mark.parametrize("callback_raises,log_raises", [
    (RuntimeError, RuntimeError),
    (RuntimeError, SystemExit),
    (SystemExit, RuntimeError),
])
def test_a_callback_and_its_log_line_stop_no_later_one_whatever_they_raise(
        monkeypatch, callback_raises, log_raises):
    def fail():
        raise callback_raises("the callback failed")

    def no_log(*args):
        raise log_raises("no log")

    monkeypatch.setattr(timer_module.LOGGER, "exception", no_log)
    timer = SystemTimer()
    timer.call_later(0, fail)
    ran = threading.Event()
    timer.call_later(0, ran.set)
    assert ran.wait(HOLD_LIMIT_SECONDS)


def test_a_child_process_starts_with_nothing_queued(monkeypatch):
    timer = SystemTimer()
    # A child process has none of its parent's threads, so the parent's
    # timer thread is never run here.
    with monkeypatch.context() as patch:
        patch.setattr(timer_module.threading.Thread, "start",
                      lambda self: None)
        timer.call_later(FAR_OFF_SECONDS, lambda: None)
    timer._after_fork()
    ran = threading.Event()
    timer.call_later(0, ran.set)
    assert ran.wait(HOLD_LIMIT_SECONDS)
    assert len(timer._queue) == 0


def _record_conditions(monkeypatch, wait=lambda: None):
    """Give the timer's module a condition of another kind, as a server can
    replace the locks once an application has been loaded, and give a list of
    the ones made and a list of the ones notified. No other module's
    conditions are in them."""
    made = []
    notified = []

    class Replaced(threading.Condition):

        def __init__(self, lock=None):
            super(Replaced, self).__init__(lock)
            made.append(self)
            wait()

        def notify(self, n=1):
            notified.append(self)
            super(Replaced, self).notify(n)

    names = dict(vars(threading), Condition=Replaced)
    monkeypatch.setattr(
        timer_module, "threading", types.SimpleNamespace(**names))
    return made, notified


@pytest.mark.parametrize("forked", [False, True])
def test_the_lock_is_made_when_the_timer_is_first_used(monkeypatch, forked):
    timer = SystemTimer()
    if forked:
        timer._after_fork()
    made, notified = _record_conditions(monkeypatch)
    for _ in range(2):
        ran = threading.Event()
        timer.call_later(0, ran.set)
        assert ran.wait(HOLD_LIMIT_SECONDS)
    assert len(made) == 1
    assert notified == made * 2


def test_threads_that_use_the_timer_first_at_once_share_its_lock(monkeypatch):
    timer = SystemTimer()
    # Each has made a condition before either uses one. The timer makes one
    # with no lock held, and a timer that held one here would end the wait.
    both = threading.Barrier(2)
    made, notified = _record_conditions(
        monkeypatch, lambda: both.wait(HOLD_LIMIT_SECONDS))
    ran = [threading.Event(), threading.Event()]
    threads = [threading.Thread(target=timer.call_later, args=(0, one.set))
               for one in ran]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(HOLD_LIMIT_SECONDS)
    assert all(one.wait(HOLD_LIMIT_SECONDS) for one in ran)
    assert len(made) == 2
    assert len(notified) == 2
    assert notified[0] is notified[1]


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs os.fork")
def test_a_child_process_forked_while_the_lock_is_held_runs_callbacks():
    timer = timer_module.SYSTEM_TIMER
    ran = threading.Event()
    timer.call_later(0, ran.set)
    assert ran.wait(HOLD_LIMIT_SECONDS)
    reader, writer = os.pipe()
    with timer._condition(), warnings.catch_warnings():
        # Forking while threads run is the case this test is about.
        warnings.simplefilter("ignore", DeprecationWarning)
        child = os.fork()
        if child == 0:
            # The child's own wait ends it where the callback is never run.
            started = threading.Event()
            threading.Thread(
                target=lambda: timer.call_later(0, started.set),
                daemon=True).start()
            os.write(writer, b"1" if started.wait(HOLD_LIMIT_SECONDS)
                     else b"0")
            os._exit(0)
    os.close(writer)
    try:
        answer = os.read(reader, 1)
        os.waitpid(child, 0)
    finally:
        os.close(reader)
    assert answer == b"1"
