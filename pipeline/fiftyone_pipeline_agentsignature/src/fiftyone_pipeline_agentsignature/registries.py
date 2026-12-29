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
Reads the agent cards the configured registries list, again after an hour, and
holds them for the requests that look them up. A card only describes an agent,
so nothing here changes the status of a signature.
"""

import logging
import threading
from concurrent.futures import Future, InvalidStateError

from . import constants as c
from .directory import (
    ADDRESS_REFUSED, TIMED_OUT, AddressRefused, FetchAttempt, _FetchRunner,
    _is_timeout, _loggable, _raised, _shown_address)
from .log import LOG_GUARD, trace_of
from .messages import Messages

LOGGER = logging.getLogger(__name__)

STILL_RUNNING = "an earlier fetch was still running"
READ_THREAD_NAME = "agent-signature-registries"


class RegistryCards:

    """!
    The agent cards the configured registries list. Each registry is read on
    its own, on a thread of its own, and is kept for an hour from the end of
    its fetch. A signature that a card could match starts the reads that are
    due, so nothing is fetched while none arrives. The registry and its cards
    are fetched one after another, and take none of the places of the key
    directory fetches.
    """

    def __init__(self, registries, fetcher, timer, fetch_timeout_seconds,
                 logger=LOGGER):
        """!
        @param fetcher: A DirectoryFetcher of its own, so that the cards and
        the documents requests name are warned of apart
        """
        self._registries = [_Registry(url) for url in registries]
        self._fetcher = fetcher
        self._timer = timer
        self._fetch_timeout = fetch_timeout_seconds
        self._logger = logger
        self._closed = False
        self._reset()

    def _reset(self):
        self._lock = threading.Lock()
        self._waiting = set()

    def after_fork(self):
        """!
        Go on in a child process, which has none of its parent's threads. A
        registry that the parent was reading is read by the child, and what
        the parent has read is used.
        """
        self._fetcher.after_fork()
        self._reset()
        for registry in self._registries:
            registry.after_fork()

    def start_due(self):
        """!
        Start a read of every registry that was never read, or whose last
        fetch ended an hour ago, unless one runs already or the cards are
        closed.
        """
        for registry in self._registries:
            with self._lock:
                now = self._timer.monotonic()
                if self._closed or not registry.is_due(now):
                    continue
                registry.starts(now, now + self._fetch_timeout)
            # The lock is let go first, because another request can run while
            # a thread is started.
            self._start(registry)

    def close(self):
        """!
        Start no more reads, and end each that runs before its next fetch.
        No request waits for a card from now on, and one that was read is
        still found in its hour. What could not be read is only logged at
        the debug level, and counts towards no limit.
        """
        with self._lock:
            self._closed = True
            waiting = list(self._waiting)
        for _, future in waiting:
            _settle(future, None)

    def find(self, key_url, budget, stop_event=None):
        """!
        The card whose keys are at an address, from the first registry that
        has one in its hour, waiting for it where none has and one may still
        be read. A request waits no longer than what is left of its budget,
        and only within the first fetch timeout of the read that started last.

        @type key_url: str
        @param key_url: The address the keys are at
        @type budget: WaitBudget
        @param budget: The wait budget of the request
        @type stop_event: threading.Event
        @param stop_event: Set when the request has been abandoned
        @rtype: AgentCard
        @return: The card, or None where there is none to use
        """
        while True:
            with self._lock:
                card = self._card(key_url)
                ends = [registry.wait_end for registry in self._registries
                        if registry.wait_end is not None]
                if card is not None or not ends or self._closed:
                    return card
                seconds = min(budget.remaining(),
                              max(ends) - self._timer.monotonic())
                if seconds <= 0:
                    return None
                waiter = (key_url, Future())
                self._waiting.add(waiter)
            try:
                settled = self._timer.wait_for(waiter[1], seconds, stop_event)
            finally:
                with self._lock:
                    self._waiting.discard(waiter)
            if not settled:
                with self._lock:
                    return self._card(key_url)

    def _card(self, key_url):
        # The caller holds the lock.
        now = self._timer.monotonic()
        for registry in self._registries:
            for cards in (registry.cards, registry.before):
                card, fetched = cards.get(key_url, (None, None))
                if card is not None and _in_its_hour(fetched, now):
                    return card
        return None

    def _start(self, registry):
        # Where no thread can be started this request, and any that waits by
        # now, goes on without a card, and the next one tries again.
        try:
            # A daemon thread, so a read never holds up the process from
            # exiting.
            threading.Thread(target=self._run, args=(registry,),
                             name=READ_THREAD_NAME, daemon=True).start()
        except BaseException as exception:  # noqa: B902
            with self._lock:
                registry.did_not_start()
                waiting = list(self._waiting)
            for _, future in waiting:
                _settle(future, None)
            if not isinstance(exception, Exception):
                # Such as KeyboardInterrupt, which is meant for the caller.
                raise

    def _run(self, registry):
        try:
            self._read(registry)
        except Exception as exception:  # noqa: B902
            # Such as from the caller's own timer.
            with LOG_GUARD:
                LOGGER.error("Reading the agent card registries raised.\n%s",
                             trace_of(exception))
        finally:
            with self._lock:
                registry.ended()
                waiting = list(self._waiting)
            for _, future in waiting:
                _settle(future, None)

    def _read(self, registry):
        # The read goes on to the end of the list, however long that takes,
        # and ends early only where the client does not end a fetch or the
        # cards are closed.
        url = registry.url
        if registry.is_fetching():
            self._registry_failed(url, STILL_RUNNING)
            return
        listed = self._fetch(
            registry, url, self._fetcher.fetch_registry,
            self._registry_failed) or []
        with self._lock:
            registry.fetched = self._timer.monotonic()
        # A card that is listed again is fetched once and counted once.
        addresses = list(dict.fromkeys(listed))
        unread = len(addresses)
        for address in addresses:
            if self._closed or registry.is_fetching():
                # The cards left are counted as unread.
                break
            card = self._fetch(
                registry, address, self._fetcher.fetch_card,
                self._card_failed)
            if card is not None:
                unread -= 1
                self._add(registry, card)
        if registry.is_fetching():
            self._log(self._warning(),
                      Messages.LOG_REGISTRY_READ_ENDED, _shown(url),
                      STILL_RUNNING)
        if unread > 0:
            self._log(self._warning(),
                      Messages.LOG_REGISTRY_CARDS_UNREAD, unread,
                      len(addresses), _shown(url))

    def _add(self, registry, card):
        # Where a card the registry lists before it names the same keys that
        # one stays, so every request is given the same card.
        if not card.jwks_uri:
            return
        with self._lock:
            first, _ = registry.cards.setdefault(
                card.jwks_uri, (card, self._timer.monotonic()))
            waiting = [future for key_url, future in self._waiting
                       if key_url == card.jwks_uri]
        for future in waiting:
            _settle(future, None)
        if first is not card:
            self._log(self._logger.debug, Messages.LOG_CARD_IGNORED,
                      _shown(card.client_id), _shown(first.client_id))

    def _fetch(self, registry, url, fetch, failed):
        # One registry or card, or None once the reason has been logged. The
        # next fetch starts only once this one has ended, so where the client
        # does not end it the read stops, and no more than one is ever left.
        now = self._timer.monotonic()
        limit = self._fetch_timeout
        attempt = FetchAttempt(logs=False)
        future = Future()

        def run():
            _settle(future, self._outcome(url, fetch, now + limit, attempt))

        try:
            registry.runner.submit(run)
        except RuntimeError as exception:
            # No thread could be started, so nothing was asked for.
            failed(url, _raised(exception), False)
            return None
        registry.fetch = future
        ended = self._timer.wait_for(future, limit)
        if ended and self._timer.monotonic() < now + limit:
            result, reason, tried = future.result()
            if reason is not None:
                failed(url, reason, tried)
            return result
        failed(url, TIMED_OUT)
        if not ended:
            self._abort(attempt)
            self._timer.wait_for(future, c.FETCH_END_SECONDS)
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
                _raised(exception), True

    @staticmethod
    def _abort(attempt):
        try:
            attempt.stop()
        except Exception as exception:  # noqa: B902
            # A client can raise when it is asked to abort.
            with LOG_GUARD:
                LOGGER.error("Stopping a fetch at its time limit raised.\n%s",
                             trace_of(exception))

    def _warning(self):
        return self._logger.debug if self._closed else self._logger.warning

    def _registry_failed(self, url, reason, _tried=True):
        self._log(self._warning(), Messages.LOG_REGISTRY_FETCH_FAILED,
                  _shown(url), _loggable(reason))

    def _card_failed(self, url, reason, tried=True):
        # The whole address counts, so two that differ only in what the entry
        # leaves out are warned of apart.
        warns = tried and not self._closed and self._fetcher.is_warned_of(
            c.AGENT_TYPE_CIMD, _loggable(url))
        self._log(self._logger.warning if warns else self._logger.debug,
                  Messages.LOG_CARD_FETCH_FAILED, _shown(url),
                  _loggable(reason))

    @staticmethod
    def _log(log, message, *arguments):
        with LOG_GUARD:
            log(message, *arguments)


class _Registry:

    """!
    One registry and the cards it gave, each with when its fetch ended, by the
    address their keys are at. The lock of RegistryCards guards all but the
    runner and the fetch, which only the thread of the read uses.
    """

    def __init__(self, url):
        self.url = url
        # When the last fetch of the registry ended, or when the last read
        # started where it made none. None before the first.
        self.fetched = None
        # Until when a request waits for a card of the read that runs, or None
        # where none runs.
        self.wait_end = None
        self.cards = {}
        # Those of the read before, while the newest one runs.
        self.before = {}
        self._new_runner()

    def _new_runner(self):
        self.runner = _FetchRunner(1, 1)
        # The last fetch that was started.
        self.fetch = None

    def is_due(self, now):
        return self.wait_end is None and (
            self.fetched is None or not _in_its_hour(self.fetched, now))

    def starts(self, now, wait_end):
        self.fetched = now
        self.wait_end = wait_end
        self.before, self.cards = self.cards, {}

    def did_not_start(self):
        self.fetched = self.wait_end = None
        self.before, self.cards = {}, self.before

    def ended(self):
        self.wait_end = None
        self.before = {}

    def is_fetching(self):
        """!
        Whether the client has not ended the last fetch, so the next one may
        not start, and no more than one is ever left with it.
        """
        return self.fetch is not None and not self.fetch.done()

    def after_fork(self):
        if self.wait_end is not None:
            # The cards the parent had read by now come first.
            self.before.update(self.cards)
            self.did_not_start()
        self._new_runner()


def _in_its_hour(fetched, now):
    return now - fetched < c.REGISTRY_LIFETIME_SECONDS


def _shown(address):
    # A registry's or card's address as a log entry gives it.
    return _loggable(_shown_address(address))


def _settle(future, result):
    # More than one card or the end of a read can settle a wait, and two reads
    # can do it at once.
    try:
        future.set_result(result)
    except InvalidStateError:
        pass
