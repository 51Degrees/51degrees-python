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
The time the agent signature element waits by. A request waits for a key
directory fetch for no longer than its wait budget, and a fetch is stopped
at its time limit. Both go through a timer, which the tests replace with
one they move by hand.
"""

import heapq
import itertools
import logging
import os
import threading
import time

from .log import LOG_GUARD, trace_of

LOGGER = logging.getLogger(__name__)

# A request that is waiting checks this often whether it has been abandoned.
STOP_CHECK_SECONDS = 0.01


class TimerHandle:

    """!
    A callback a timer will run, which cancel stops if it has not run yet.
    """

    def __init__(self, callback):
        self._callback = callback
        self._lock = threading.Lock()

    def cancel(self):
        with self._lock:
            self._callback = None

    def run(self):
        with self._lock:
            callback, self._callback = self._callback, None
        if callback is not None:
            callback()


class SystemTimer:

    """!
    The timer used unless another is given, which waits in real time. It
    runs every callback on one thread, started when first needed, so a
    callback must return at once.
    """

    def __init__(self):
        # Holds the condition once one has been made, under its name.
        self._made = {}
        self._queue = []
        self._order = itertools.count()
        self._thread = None

    def _after_fork(self):
        # A child process has none of its parent's threads, and none of the
        # parent's fetches to stop, so it starts again with nothing queued.
        self._made = {}
        self._queue = []
        self._thread = None

    def _condition(self):
        # Made at the first use in this process, neither when the timer is
        # made nor straight after a fork. A server can replace the threading
        # module's locks after both, as gunicorn does with preload and gevent
        # workers, and the timer's thread needs a lock of the kind it runs
        # with. setdefault is one step, so threads that come first at once
        # are all given the same one, and none waits for another.
        condition = self._made.get("condition")
        if condition is None:
            condition = self._made.setdefault(
                "condition", threading.Condition())
        return condition

    @staticmethod
    def monotonic():
        """!
        The time in seconds from a fixed point, which only moves forward.
        """
        return time.monotonic()

    @staticmethod
    def wait_for(future, seconds, stop_event=None):
        """!
        Wait for a future for no longer than seconds, and no longer than
        stop_event is clear.

        @rtype: bool
        @return: True when the future finished
        """
        done = threading.Event()
        future.add_done_callback(lambda _: done.set())
        if stop_event is None:
            return done.wait(seconds)
        deadline = time.monotonic() + seconds
        while not done.is_set():
            if stop_event.is_set():
                return False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            done.wait(min(remaining, STOP_CHECK_SECONDS))
        return True

    def call_later(self, seconds, callback):
        """!
        Run callback once seconds have passed, on the timer's own thread.

        @rtype: TimerHandle
        """
        handle = TimerHandle(callback)
        condition = self._condition()
        with condition:
            heapq.heappush(self._queue, (
                time.monotonic() + seconds, next(self._order), handle))
            if self._thread is None:
                # A daemon thread, so a pending callback never holds up the
                # process from exiting. It is kept only once it has started,
                # so a start that fails is tried again by the next call.
                thread = threading.Thread(
                    target=self._run, name="agent-signature-timer",
                    daemon=True)
                thread.start()
                self._thread = thread
            condition.notify()
        return handle

    def _run(self):
        condition = self._condition()
        while True:
            with condition:
                while True:
                    if not self._queue:
                        condition.wait()
                        continue
                    delay = self._queue[0][0] - time.monotonic()
                    if delay <= 0:
                        handle = heapq.heappop(self._queue)[2]
                        break
                    condition.wait(delay)
            try:
                self._run_one(handle)
            except BaseException:  # noqa: B902
                # Such as SystemExit, from the callback or from a log handler.
                # The thread is the timer's own and serves every later
                # callback, so it carries on.
                pass

    @staticmethod
    def _run_one(handle):
        try:
            handle.run()
        except Exception as exception:  # noqa: B902
            with LOG_GUARD:
                LOGGER.error("A timed callback failed.\n%s",
                             trace_of(exception))


SYSTEM_TIMER = SystemTimer()

if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=SYSTEM_TIMER._after_fork)
