# *********************************************************************
# This Original Work is copyright of 51 Degrees Mobile Experts Limited.
# Copyright 2027 51 Degrees Mobile Experts Limited, Davidson House,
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
An HTTP client for the tests that answers from a table instead of the
network, and can hold a request until the test releases it, with a timer the
test moves by hand, so no test waits on the clock.
"""

import heapq
import itertools
import threading

from fiftyone_pipeline_agentsignature.directory import HttpResponse
from fiftyone_pipeline_agentsignature.timer import TimerHandle

from .signing import DIRECTORY_MEDIA_TYPE

# How long anything a test holds waits before it gives up, so a test that
# forgets to release it still ends. No test passes or fails by this time.
HOLD_LIMIT_SECONDS = 30
CHUNK_BYTES = 8192
# How often a waiting request looks again at what it waits for.
POLL_SECONDS = 0.001


class ManualTimer:

    """!
    A timer whose time moves only when the test calls advance, which runs
    the callbacks that are then due. A request waiting for a fetch waits
    until the fetch finishes or the request is abandoned, however long the
    budget, unless a held request tells the timer that the wait runs out,
    as a stub client given the timer does.
    """

    def __init__(self, now=0.0):
        self.now = now
        self._lock = threading.Lock()
        self._due = []
        self._order = itertools.count()
        self._expiries = 0
        self.waiting = 0

    def monotonic(self):
        return self.now

    def call_later(self, seconds, callback):
        handle = TimerHandle(callback)
        with self._lock:
            heapq.heappush(self._due, (
                self.now + seconds, next(self._order), handle))
        return handle

    def advance(self, seconds):
        """Move the time on, running each callback that falls due."""
        with self._lock:
            self.now += seconds
            due = []
            while self._due and self._due[0][0] <= self.now:
                due.append(heapq.heappop(self._due)[2])
        for handle in due:
            handle.run()

    def expire_next_wait(self):
        """The next wait for a fetch runs out its budget at once."""
        with self._lock:
            self._expiries += 1

    def wait_for(self, future, seconds, stop_event=None):
        if seconds <= 0:
            return future.done()
        done = threading.Event()
        future.add_done_callback(lambda _: done.set())
        with self._lock:
            self.waiting += 1
        try:
            for _ in range(int(HOLD_LIMIT_SECONDS / POLL_SECONDS)):
                if done.is_set():
                    return True
                if stop_event is not None and stop_event.is_set():
                    return False
                with self._lock:
                    expire = self._expiries > 0
                    if expire:
                        self._expiries -= 1
                if expire:
                    self.advance(seconds)
                    return future.done()
                done.wait(POLL_SECONDS)
            return False
        finally:
            with self._lock:
                self.waiting -= 1


def wait_until(condition, limit_seconds=HOLD_LIMIT_SECONDS):
    """Wait until condition() is true, for no longer than the limit, and give
    its last answer."""
    for _ in range(int(limit_seconds / POLL_SECONDS)):
        if condition():
            return True
        threading.Event().wait(POLL_SECONDS)
    return condition()


class Route:

    """!
    What the stub answers for one address. A held route answers only once
    released, and a trickling one sends the first byte of its body and then
    nothing more until the response is closed. The sent event is set once
    the client is asked for the address, which is after the cache has set
    the fetch's time limit.
    """

    def __init__(self, body=b"", status=200, media_type=DIRECTORY_MEDIA_TYPE,
                 headers=None, declare_length=True, final_url=None,
                 held=False, trickle=False, error=None):
        self.body = body.encode("utf-8") if isinstance(body, str) else body
        self.status = status
        self.media_type = media_type
        self.headers = dict(headers or {})
        self.declare_length = declare_length
        self.final_url = final_url
        self.released = threading.Event()
        if not held:
            self.released.set()
        self.sent = threading.Event()
        self.trickle = trickle
        self.error = error

    def release(self):
        self.released.set()


class StubHttpClient:

    """!
    Answers from a table of routes. Given a timer, a request that is held,
    by hold or by its route, or whose body trickles, makes the next wait
    for a fetch run out, so a test reads Timeout without waiting.
    """

    def __init__(self, timer=None):
        self.routes = {}
        self.requested = []
        self.accept_headers = []
        self.bytes_pulled = 0
        self.closed = 0
        self.running = 0
        self.most_running = 0
        self._timer = timer
        self._released = threading.Event()
        self._released.set()
        self._lock = threading.Lock()

    @property
    def call_count(self):
        return len(self.requested)

    def add(self, url, route):
        self.routes[url] = route
        return self

    def add_directory(self, url, body, **options):
        return self.add(url, Route(body, **options))

    def remove(self, url):
        self.routes.pop(url, None)

    def hold(self):
        self._released.clear()

    def release(self):
        self._released.set()

    def get(self, url, headers, timeout_seconds):
        with self._lock:
            self.requested.append(url)
            self.accept_headers.append(headers.get("Accept"))
            self.running += 1
            self.most_running = max(self.most_running, self.running)
        route = self.routes.get(url)
        if route is not None:
            route.sent.set()
        try:
            if not self._released.is_set() or (
                    route is not None and not route.released.is_set()):
                if self._timer is not None:
                    self._timer.expire_next_wait()
                self._released.wait(HOLD_LIMIT_SECONDS)
                if route is not None:
                    route.released.wait(HOLD_LIMIT_SECONDS)
        finally:
            if route is None or not route.trickle:
                self._finished()
        if route is None:
            return HttpResponse(404, url, {}, None, iter(()))
        if route.error is not None:
            raise route.error
        response_headers = {k.lower(): v for k, v in route.headers.items()}
        if route.media_type is not None:
            response_headers["content-type"] = route.media_type
        length = len(route.body) if route.declare_length else None
        closed = threading.Event()

        def close():
            # Counts the responses closed, not the calls, as the stop and
            # the fetch's own thread may both close one.
            with self._lock:
                if not closed.is_set():
                    self.closed += 1
                closed.set()

        chunks = self._trickle(route.body, closed) if route.trickle \
            else self._chunks(route.body)
        return HttpResponse(
            route.status,
            route.final_url or url,
            response_headers,
            length,
            chunks,
            close,
            close)

    def _finished(self):
        with self._lock:
            self.running -= 1

    def _chunks(self, body):
        for start in range(0, len(body), CHUNK_BYTES):
            chunk = body[start:start + CHUNK_BYTES]
            with self._lock:
                self.bytes_pulled += len(chunk)
            yield chunk

    def _trickle(self, body, closed):
        try:
            with self._lock:
                self.bytes_pulled += 1
            if self._timer is not None:
                self._timer.expire_next_wait()
            yield body[:1]
            closed.wait(HOLD_LIMIT_SECONDS)
            raise ConnectionError("the response was closed")
        finally:
            self._finished()


class Clock:

    """A clock the test moves, in seconds since the epoch."""

    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now
