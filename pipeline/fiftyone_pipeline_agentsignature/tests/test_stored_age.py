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
How long a key directory, an agent card, and a failed fetch are kept, which is
measured by a clock that setting the system time does not move.
"""

import base64
import json
import time
from operator import attrgetter

import pytest

from fiftyone_pipeline_agentsignature.constants import (
    DEFAULT_CACHE_LIFETIME_SECONDS as LIFETIME_SECONDS,
    DEFAULT_FETCH_TIMEOUT_SECONDS as FETCH_TIMEOUT_SECONDS,
    DEFAULT_NEGATIVE_CACHE_LIFETIME_SECONDS as NEGATIVE_LIFETIME_SECONDS)
from fiftyone_pipeline_agentsignature.evaluator import (
    AgentSignatureConfiguration, AgentSignatureEvaluator)
from fiftyone_pipeline_agentsignature.signature_agent import (
    parse_signature_agent)

from .signing import (
    AGENT_DIRECTORY_URL, AGENT_ORIGIN, ED25519_TEST_KEY, NOW_SECONDS,
    directory_json)
from .stub_http import (
    HOLD_LIMIT_SECONDS, Clock, ManualTimer, Route, StubHttpClient, wait_until)

HOUR = 60 * 60
CARD_URL = "https://card.example/card"
POINTING_CARD_URL = "https://card.example/other"
KEYS_URL = "https://keys.example/jwks"
AGENTS = {
    "directory": 'a="' + AGENT_ORIGIN + '"',
    "card with its own keys": 'a="' + CARD_URL + '";type="cimd"',
    "card that names a directory":
        'a="' + POINTING_CARD_URL + '";type="cimd"',
}


class _Lookups:

    """The key store of an evaluator whose clocks the test moves."""

    def __init__(self, kind="directory", wait=5, **settings):
        self.http = StubHttpClient()
        self.settings = settings
        self.agent = parse_signature_agent(AGENTS[kind], False)[0]
        self.system = Clock(NOW_SECONDS)
        self.timer = ManualTimer()
        self.cache = AgentSignatureEvaluator(AgentSignatureConfiguration(
            http_client=self.http, clock=self.system, timer=self.timer,
            wait_budget_seconds=wait))._cache

    def answer(self):
        """Have the client answer the agent's address from now on."""
        keys = directory_json(ED25519_TEST_KEY)
        self.http.add_directory(AGENT_DIRECTORY_URL, keys, **self.settings)
        self.http.add(CARD_URL, Route(json.dumps({
            "client_id": CARD_URL, "client_name": "Bot",
            "jwks": json.loads(keys)}), media_type="application/json"))
        self.http.add(POINTING_CARD_URL, Route(json.dumps({
            "client_id": POINTING_CARD_URL, "client_name": "Bot",
            "jwks_uri": KEYS_URL}), media_type="application/json"))
        self.http.add(KEYS_URL, Route(keys, media_type="application/json"))
        return self

    def fail(self):
        """Have the client answer the agent's address with an error."""
        self.http.remove(AGENT_DIRECTORY_URL)
        self.http.remove(CARD_URL)

    def look_up(self):
        """The entry for the agent, once a refresh this starts has ended."""
        pending, entry = self.cache.lookup(self.agent)
        assert not pending
        slot = self.cache._slot(self.agent.key_url, self.agent.type)
        assert wait_until(lambda: slot._current_future(False).done())
        return entry


@pytest.mark.parametrize("kind", AGENTS)
def test_a_failed_fetch_is_made_again_on_time_with_the_system_time_set_back(
        kind):
    lookups = _Lookups(kind)
    assert not lookups.look_up().success
    lookups.answer()
    lookups.system.now -= HOUR

    lookups.timer.now += NEGATIVE_LIFETIME_SECONDS - 1
    assert not lookups.look_up().success
    assert lookups.cache.fetch_count == 1

    lookups.timer.now += 1
    assert lookups.look_up().success
    assert lookups.cache.fetch_count == 2


@pytest.mark.parametrize("kind", AGENTS)
def test_keys_are_used_with_no_second_fetch_with_the_system_time_set_forward(
        kind):
    lookups = _Lookups(kind).answer()
    first = lookups.look_up()
    assert first.success
    lookups.system.now += 3 * LIFETIME_SECONDS

    lookups.timer.now += LIFETIME_SECONDS - 1
    assert lookups.look_up() is first
    assert lookups.cache.fetch_count == 1

    lookups.timer.now += 1
    assert lookups.look_up() is first
    assert lookups.cache.fetch_count == 2


def test_max_age_is_counted_from_the_fetch():
    lookups = _Lookups(headers={"Cache-Control": "max-age=60"}).answer()
    lookups.look_up()
    lookups.system.now += HOUR

    lookups.timer.now += 59
    lookups.look_up()
    assert lookups.cache.fetch_count == 1

    lookups.timer.now += 1
    lookups.look_up()
    assert lookups.cache.fetch_count == 2


@pytest.mark.parametrize("lifetimes", [3, -3])
def test_keys_answer_for_two_lifetimes_with_the_system_time_moved(lifetimes):
    lookups = _Lookups().answer()
    first = lookups.look_up()
    lookups.fail()
    lookups.system.now += lifetimes * LIFETIME_SECONDS

    lookups.timer.now += 2 * LIFETIME_SECONDS - 1
    assert lookups.look_up() is first

    lookups.timer.now += 1
    assert not lookups.look_up().success


def test_a_fetch_stopped_at_its_time_limit_is_dated_by_the_timer():
    lookups = _Lookups(wait=0)
    route = Route(held=True)
    lookups.http.add(AGENT_DIRECTORY_URL, route)
    try:
        assert lookups.cache.lookup(lookups.agent) == (True, None)
        assert route.sent.wait(HOLD_LIMIT_SECONDS)
        lookups.timer.advance(FETCH_TIMEOUT_SECONDS)
        entry = lookups.look_up()
    finally:
        route.release()
    assert not entry.success
    assert entry.fetched_at == FETCH_TIMEOUT_SECONDS


def test_a_fetch_whose_client_raises_is_dated_by_the_timer():
    lookups = _Lookups()
    lookups.http.add(AGENT_DIRECTORY_URL, Route(error=SystemExit("ended")))
    assert _failed_at(lookups, 7) == ("ended", 7)


@pytest.mark.parametrize("owner, name", [
    ("timer", "call_later"), ("cache._runner", "submit")])
def test_a_fetch_that_cannot_start_is_dated_by_the_timer(
        monkeypatch, owner, name):
    lookups = _Lookups()

    def cannot_start(*_):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(attrgetter(owner)(lookups), name, cannot_start)
    assert _failed_at(lookups, 7) == ("can't start new thread", 7)


def _failed_at(lookups, now):
    lookups.timer.now = now
    entry = lookups.look_up()
    assert not entry.success
    return entry.failure_reason, entry.fetched_at


def test_a_directory_the_request_carries_is_dated_by_the_timer():
    lookups = _Lookups()
    lookups.timer.now = 7
    carried = "data:application/http-message-signatures-directory+json;" \
        "base64," + base64.b64encode(
            directory_json(ED25519_TEST_KEY).encode()).decode()
    agent = parse_signature_agent('a="' + carried + '"', True)[0]
    pending, entry = lookups.cache.lookup(agent)
    assert not pending
    assert entry.success
    assert entry.fetched_at == 7


def test_the_timer_used_by_default_dates_a_fetch_by_the_monotonic_clock():
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY))
    cache = AgentSignatureEvaluator(AgentSignatureConfiguration(
        http_client=http, wait_budget_seconds=5))._cache
    agent = parse_signature_agent(AGENTS["directory"], False)[0]

    before = time.monotonic()
    pending, entry = cache.lookup(agent)

    assert not pending
    assert before <= entry.fetched_at <= time.monotonic()
