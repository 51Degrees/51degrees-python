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
Reads the agent cards the configured registries list, once, and holds them
for the requests that look them up. A card only describes an agent, so
nothing here changes the status of a signature.
"""

import logging
import threading
from concurrent.futures import Future

from . import constants as c
from .directory import (
    ADDRESS_REFUSED, TIMED_OUT, AddressRefused, FetchAttempt, _FetchRunner,
    _is_timeout, _loggable)
from .log import LOG_GUARD
from .messages import Messages

LOGGER = logging.getLogger(__name__)

STILL_RUNNING = "an earlier fetch was still running"
OUT_OF_TIME = "the time to read the registries ran out"
READ_THREAD_NAME = "agent-signature-registries"


class RegistryCards:

    """!
    The agent cards the configured registries list. The first request that
    needs a card starts the read, on a thread of its own, and each card can be
    found as soon as it has been read. The registries and cards are fetched
    one after another, and take none of the places of the key directory
    fetches.
    """

    def __init__(self, registries, fetcher, timer, fetch_timeout_seconds,
                 logger=LOGGER):
        """!
        @param fetcher: A DirectoryFetcher of its own, so that the cards and
        the documents requests name are warned of apart
        """
        self._registries = registries
        self._fetcher = fetcher
        self._timer = timer
        self._fetch_timeout = fetch_timeout_seconds
        self._logger = logger
        self._reset()

    def _reset(self):
        self._lock = threading.Lock()
        # The cards read, by the address their keys are at.
        self._cards = {}
        self._waiting = set()
        self._wait_end = None
        self._finished = not self._registries
        self._runner = _FetchRunner(1, 1)

    def after_fork(self):
        """!
        Start again in a child process, which has none of its parent's
        threads, unless the parent had read them all.
        """
        self._fetcher.after_fork()
        if self._finished:
            self._lock = threading.Lock()
        else:
            self._reset()

    def find(self, key_url, budget, stop_event=None):
        """!
        The card whose keys are at an address, waiting for it where it may
        still be read. A request waits no longer than what is left of its
        budget, and only within the first fetch timeout of the read.

        @type key_url: str
        @param key_url: The address the keys are at
        @type budget: WaitBudget
        @param budget: The wait budget of the request
        @type stop_event: threading.Event
        @param stop_event: Set when the request has been abandoned
        @rtype: AgentCard
        @return: The card, or None where it has not been read
        """
        with self._lock:
            if key_url in self._cards or self._finished:
                return self._cards.get(key_url)
            first = self._wait_end is None
            if first:
                self._wait_end = \
                    self._timer.monotonic() + self._fetch_timeout
            seconds = min(budget.remaining(),
                          self._wait_end - self._timer.monotonic())
            waiter = (key_url, Future())
            self._waiting.add(waiter)
        try:
            # The lock is let go first, because another request can run while
            # a thread is started.
            if (not first or self._start()) and seconds > 0:
                self._timer.wait_for(waiter[1], seconds, stop_event)
        finally:
            with self._lock:
                self._waiting.discard(waiter)
                card = self._cards.get(key_url)
        return card

    def _start(self):
        # Where no thread can be started this request, and any that waits by
        # now, goes on without a card, and the next one tries again.
        try:
            # A daemon thread, so a read never holds up the process from
            # exiting.
            threading.Thread(target=self._run, name=READ_THREAD_NAME,
                             daemon=True).start()
        except RuntimeError:
            with self._lock:
                self._wait_end = None
                waiting = list(self._waiting)
            for _, future in waiting:
                _settle(future, None)
            return False
        return True

    def _run(self):
        try:
            self._read()
        except Exception:  # noqa: B902
            # Such as from the caller's own timer.
            with LOG_GUARD:
                LOGGER.exception("Reading the agent card registries raised.")
        finally:
            with self._lock:
                self._finished = True
                waiting = list(self._waiting)
            for _, future in waiting:
                _settle(future, None)

    def _read(self):
        read = _Read(
            self._timer.monotonic() + c.MAXIMUM_REGISTRY_READ_SECONDS)
        for url in self._registries:
            if self._stopped(read):
                self._registry_failed(url, read.stopped)
                continue
            listed = self._fetch(
                read, url, self._fetcher.fetch_registry,
                self._registry_failed) or []
            # Each card is fetched once in a read, so one that is listed again,
            # here or in a later registry, is passed over and not counted.
            addresses = [address for address in dict.fromkeys(listed)
                         if address not in read.tried]
            read.tried.update(addresses)
            unread = len(addresses)
            for address in addresses:
                if self._stopped(read):
                    # The cards left are counted as unread.
                    break
                card = self._fetch(
                    read, address, self._fetcher.fetch_card,
                    self._card_failed)
                if card is not None:
                    unread -= 1
                    self._add(card)
            if read.stopped is not None:
                self._log(self._logger.warning,
                          Messages.LOG_REGISTRY_READ_ENDED, _loggable(url),
                          read.stopped)
            if unread > 0:
                self._log(self._logger.warning,
                          Messages.LOG_REGISTRY_CARDS_UNREAD, unread,
                          len(addresses), _loggable(url))

    def _stopped(self, read):
        if read.stopped is None and self._timer.monotonic() >= read.end:
            read.stopped = OUT_OF_TIME
        return read.stopped is not None

    def _add(self, card):
        # Where a card read before names the same keys that one stays, so
        # every request is given the same card.
        if not card.jwks_uri:
            return
        with self._lock:
            first = self._cards.setdefault(card.jwks_uri, card)
            waiting = [future for key_url, future in self._waiting
                       if key_url == card.jwks_uri]
        for future in waiting:
            _settle(future, None)
        if first is not card:
            self._log(self._logger.debug, Messages.LOG_CARD_IGNORED,
                      _loggable(card.client_id), _loggable(first.client_id))

    def _fetch(self, read, url, fetch, failed):
        # One registry or card, or None once the reason has been logged. The
        # next fetch starts only once this one has ended, so where the client
        # does not end it the read stops, and no more than one is ever left.
        now = self._timer.monotonic()
        limit = min(self._fetch_timeout, read.end - now)
        attempt = FetchAttempt(logs=False)
        future = Future()

        def run():
            _settle(future, self._outcome(url, fetch, now + limit, attempt))

        try:
            self._runner.submit(run)
        except RuntimeError as exception:
            # No thread could be started, so nothing was asked for.
            failed(url, str(exception), False)
            return None
        ended = self._timer.wait_for(future, limit)
        if ended and self._timer.monotonic() < now + limit:
            result, reason, tried = future.result()
            if reason is not None:
                failed(url, reason, tried)
            return result
        failed(url, TIMED_OUT)
        if not ended:
            self._abort(attempt)
            if not self._timer.wait_for(future, c.FETCH_END_SECONDS):
                read.stopped = STILL_RUNNING
        return None

    @staticmethod
    def _outcome(url, fetch, deadline, attempt):
        # What was read, or why it was not, and whether it was asked for.
        try:
            result, reason = fetch(url, deadline, attempt)
            return result, reason, True
        except AddressRefused:
            return None, ADDRESS_REFUSED, False
        except BaseException as exception:  # noqa: B902
            # The read waits for this result, so anything the client raises
            # is a failure of this fetch alone.
            return None, TIMED_OUT if _is_timeout(exception) else \
                str(exception) or type(exception).__name__, True

    @staticmethod
    def _abort(attempt):
        try:
            attempt.stop()
        except Exception:  # noqa: B902
            # A client can raise when it is asked to abort.
            with LOG_GUARD:
                LOGGER.exception("Stopping a fetch at its time limit raised.")

    def _registry_failed(self, url, reason, _tried=True):
        self._log(self._logger.warning, Messages.LOG_REGISTRY_FETCH_FAILED,
                  _loggable(url), _loggable(reason))

    def _card_failed(self, url, reason, tried=True):
        address = _loggable(url)
        warns = tried and self._fetcher.is_warned_of(
            c.AGENT_TYPE_CIMD, address)
        self._log(self._logger.warning if warns else self._logger.debug,
                  Messages.LOG_CARD_FETCH_FAILED, address, _loggable(reason))

    @staticmethod
    def _log(log, message, *arguments):
        with LOG_GUARD:
            log(message, *arguments)


class _Read:

    """!
    One read of the registries: when it ends, in the timer's monotonic
    seconds, why it ended before all of them were read, or None, and the
    addresses of the cards it has come to.
    """

    def __init__(self, end):
        self.end = end
        self.stopped = None
        self.tried = set()


def _settle(future, result):
    # More than one card or the end of the read can settle a wait.
    if not future.done():
        future.set_result(result)
