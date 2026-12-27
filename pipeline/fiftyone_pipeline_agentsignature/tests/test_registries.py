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
The registries of agent cards: how the settings name them, how they are read,
when a request is given a card, and what is logged of those not read.
"""

import json
import os
import threading
import warnings

import pytest

from fiftyone_pipeline_agentsignature import (
    AgentSignatureConfiguration,
    AgentSignatureElement,
    AgentSignatureEvaluator,
)
from fiftyone_pipeline_agentsignature import constants as c
from fiftyone_pipeline_agentsignature import registries as registries_module
from fiftyone_pipeline_agentsignature.directory import (
    AddressRefused,
    DirectoryFetcher,
    HttpResponse,
    WaitBudget,
    parse_registry,
)
from fiftyone_pipeline_agentsignature.registries import RegistryCards
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

from .signing import (
    AGENT_DIRECTORY_URL,
    DIRECTORY_MEDIA_TYPE,
    ED25519_TEST_KEY,
    NOW_SECONDS,
    directory_json,
    merge,
    sign,
)
from .stub_http import (
    HOLD_LIMIT_SECONDS, POLL_SECONDS, Clock, ManualTimer, wait_until)

LOGGER_NAME = "fiftyone_pipeline_agentsignature"
REGISTRY_URL = "https://registry.test/cards"
NEXT_REGISTRY_URL = "https://registry.test/next"
FETCH_TIMEOUT_SECONDS = 5
BUDGET_SECONDS = 10
LATER = ["later-%d" % number for number in range(10)]
# An answer the client gives only once the test ends the fetch.
HELD = object()


class _Timer(ManualTimer):

    """
    A timer whose waits run out as the test moves its time on. A wait is
    counted from when its thread last read the time, so it ends the same
    whether the test moves the time before or after the wait begins.
    """

    def __init__(self):
        super(_Timer, self).__init__(now=1000.0)
        self.waits = []
        self._read = threading.local()

    def monotonic(self):
        self._read.at = super(_Timer, self).monotonic()
        return self._read.at

    def wait_for(self, future, seconds, stop_event=None):
        end = getattr(self._read, "at", self.now) + seconds
        self.waits.append(seconds)
        for _ in range(int(HOLD_LIMIT_SECONDS / POLL_SECONDS)):
            if future.done() or self.now >= end:
                self.monotonic()
                return future.done()
            if stop_event is not None and stop_event.is_set():
                return False
            threading.Event().wait(POLL_SECONDS)
        raise AssertionError("the test never ended a wait")


class _Client:

    """
    Answers each address with its body, by raising its exception, or with
    what its function gives. An address with no answer reads 404. The client
    never ends a fetch it holds, whatever its time limit, until the test does.
    """

    def __init__(self, answers):
        self.answers = answers
        self.asked = []
        self._held = {}

    def get(self, url, headers, timeout_seconds):
        answer = self.answers.get(url)
        if answer is HELD:
            self._held[url] = threading.Event()
        self.asked.append(url)
        if answer is HELD:
            self._held[url].wait(HOLD_LIMIT_SECONDS)
            answer = self.answers[url]
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        body = (answer or "").encode("utf-8")
        return HttpResponse(
            200 if answer is not None else 404, url,
            {"content-type": DIRECTORY_MEDIA_TYPE}, len(body), iter([body]),
            lambda: None, lambda: None)

    def end(self, url, answer):
        """End a fetch that is held, once it has started."""
        assert wait_until(lambda: url in self._held)
        self.answers[url] = answer
        self._held[url].set()


def _card_url(name):
    return "https://cards.test/" + name


def _keys_url(name):
    return _card_url(name) + "/keys"


def _card(name, keys=None, **members):
    card = {"client_id": _card_url(name), "client_name": name,
            "jwks_uri": keys or _keys_url(name)}
    card.update(members)
    return json.dumps(card)


def _listing(*names):
    return "\n".join(_card_url(name) for name in names)


class _Reading:

    """The cards of the registries, with the client and timer they use."""

    def __init__(self, caplog, answers, registries=(REGISTRY_URL,)):
        caplog.set_level("DEBUG", logger=LOGGER_NAME)
        self._caplog = caplog
        self.timer = _Timer()
        self.client = _Client(answers)
        self.fetcher = DirectoryFetcher(
            self.client, Clock(NOW_SECONDS), c.DEFAULT_MAX_RESPONSE_BYTES,
            timer=self.timer)
        self.cards = RegistryCards(
            registries, self.fetcher, self.timer, FETCH_TIMEOUT_SECONDS)

    def find(self, name, seconds=BUDGET_SECONDS):
        card = self.cards.find(
            _keys_url(name), WaitBudget(self.timer, seconds))
        return card and card.client_name

    def find_later(self, name):
        """Look a card up on a thread, and give what it found, in a list."""
        found = []
        threading.Thread(
            target=lambda: found.append(self.find(name)), daemon=True).start()
        return found

    def asks_for(self, name):
        """Whether the read comes to a card."""
        return wait_until(lambda: _card_url(name) in self.client.asked)

    def asked(self):
        return [url.rsplit("/", 1)[1] for url in self.client.asked
                if url.startswith("https://cards.test/")]

    def read_all(self):
        """Read every registry, and give the names of the cards held."""
        self.find("none", 0)
        assert wait_until(lambda: self.cards._finished)
        return [card.client_name for card in self.cards._cards.values()]

    def lines(self):
        return [(record.levelname, record.getMessage())
                for record in self._caplog.records]


def _unread(name, reason, level="WARNING"):
    return level, ("The agent card at '%s' could not be read because %s. The "
                   "signature status is unaffected." % (
                       _card_url(name), reason))


def _registry_unread(url, reason):
    return "WARNING", ("The agent card registry at '%s' could not be read "
                       "because %s. The signature status is unaffected." % (
                           url, reason))


def _ended_early(url, reason):
    return "WARNING", "The read of the registry at '%s' ended early because " \
        "%s." % (url, reason)


def _closing(count, listed, url=REGISTRY_URL):
    return "WARNING", "%d of the %d agent cards in the registry at '%s' " \
        "could not be read." % (count, listed, url)


TIMED_OUT = "the fetch took longer than its limit"
STILL_RUNNING = "an earlier fetch was still running"
OUT_OF_TIME = "the time to read the registries ran out"


# The settings.

def _evaluator(client, timer=None, **options):
    return AgentSignatureEvaluator(AgentSignatureConfiguration(
        http_client=client, clock=Clock(NOW_SECONDS),
        timer=timer or _Timer(), wait_budget_seconds=BUDGET_SECONDS,
        **options))


def _agent_answers():
    return {
        AGENT_DIRECTORY_URL: directory_json(ED25519_TEST_KEY),
        REGISTRY_URL: "# the agent cards\n" + _card_url("bot") + "\n\n",
        _card_url("bot"): _card("bot", AGENT_DIRECTORY_URL, web_bot_auth={
            "rfc9309-product-token": "Bot/1.0", "purpose": "search"})}


@pytest.mark.parametrize("registry", [REGISTRY_URL, [REGISTRY_URL]])
def test_an_agent_is_described_by_the_card_that_names_its_keys(registry):
    evaluator = _evaluator(_Client(_agent_answers()), registry=registry)
    result = evaluator.evaluate(sign().evidence())
    assert (result.status, result.name, result.product_token,
            result.card_url, result.purpose) == (
        c.STATUS_VERIFIED, "bot", "Bot/1.0", _card_url("bot"), "search")


def test_the_purpose_a_directory_gives_is_kept():
    answers = _agent_answers()
    answers[AGENT_DIRECTORY_URL] = directory_json(
        ED25519_TEST_KEY, purpose="training")
    result = _evaluator(_Client(answers), registry=REGISTRY_URL).evaluate(
        sign().evidence())
    assert (result.name, result.purpose) == ("bot", "training")


@pytest.mark.parametrize("change", ["key", "signature"])
def test_an_agent_that_does_not_verify_is_described_as_well(change):
    answers = _agent_answers()
    signed = sign()
    if change == "key":
        answers[AGENT_DIRECTORY_URL] = directory_json(
            dict(ED25519_TEST_KEY, x="A" * 43))
    evidence = signed.evidence()
    if change == "signature":
        evidence["header.host"] = "other.test"
    result = _evaluator(
        _Client(answers), registry=REGISTRY_URL).evaluate(evidence)
    assert (result.status, result.name) == (c.STATUS_INVALID, "bot")


@pytest.mark.parametrize("name", ["registry", "Registry"])
@pytest.mark.parametrize("value, expected", [
    (REGISTRY_URL, (REGISTRY_URL,)),
    ([REGISTRY_URL, NEXT_REGISTRY_URL], (REGISTRY_URL, NEXT_REGISTRY_URL)),
    ("", ()), (None, ()), ([], ())])
def test_the_element_takes_one_address_or_a_list(name, value, expected):
    assert AgentSignatureElement(
        **{name: value}).configuration.registry == expected


@pytest.mark.parametrize("registry, expected", [
    (REGISTRY_URL, (REGISTRY_URL,)),
    ([REGISTRY_URL, NEXT_REGISTRY_URL], (REGISTRY_URL, NEXT_REGISTRY_URL))])
def test_the_element_takes_the_registries_of_a_pipeline_configuration(
        registry, expected):
    pipeline = PipelineBuilder().build_from_configuration({
        "PipelineOptions": {"Elements": [{
            "elementPath": "fiftyone_pipeline_agentsignature",
            "elementName": "AgentSignatureElement",
            "elementParameters": {"registry": registry}}]}})
    flow_element = pipeline.get_element("agent-signature")
    assert flow_element.configuration.registry == expected


@pytest.mark.parametrize("value", [5, {"a": 1}, True])
def test_a_registry_that_is_no_address_or_list_is_refused(value):
    with pytest.raises(ValueError, match="registry must be"):
        AgentSignatureElement(registry=value)


@pytest.mark.parametrize("address, shown", [
    ("http://registry.test/cards", "http://registry.test/cards"),
    ("https://10.0.0.1/cards", "https://10.0.0.1/cards"),
    ("https://user:value@registry.test/cards", "https://registry.test/cards"),
    ("http://registry.test/cards?key=value", "http://registry.test/cards"),
    ("http://registry.test/cards#value", "http://registry.test/cards"),
    ("user:value@registry.test/cards", "registry.test/cards"), (5, "5")])
def test_a_registry_that_may_not_be_fetched_is_left_out_with_a_warning(
        address, shown, caplog):
    client = _Client(_agent_answers())
    evaluator = _evaluator(client, registry=[address, REGISTRY_URL])
    assert [record.getMessage() for record in caplog.records] == [
        "The agent card registry at '%s' is ignored. The element reads a "
        "registry only at an HTTPS address that carries no user information "
        "and is globally reachable. The signature status is unaffected."
        % shown]
    assert evaluator.evaluate(sign().evidence()).name == "bot"
    assert client.asked == [
        AGENT_DIRECTORY_URL, REGISTRY_URL, _card_url("bot")]


def test_no_registry_is_read_unless_one_is_set():
    client = _Client(_agent_answers())
    result = _evaluator(client).evaluate(sign().evidence())
    assert (result.status, result.name) == (c.STATUS_VERIFIED, None)
    assert client.asked == [AGENT_DIRECTORY_URL]


def test_a_request_with_no_keys_read_starts_no_read():
    client = _Client({})
    result = _evaluator(client, registry=REGISTRY_URL).evaluate(
        sign().evidence())
    assert result.status == c.STATUS_UNVERIFIED
    assert client.asked == [AGENT_DIRECTORY_URL]


# What a registry lists.

def test_a_registry_is_read_one_address_to_a_line():
    assert parse_registry(
        "# a comment\n"
        "https://cards.test/one  # a comment after it\r\n"
        "\n"
        "   https://cards.test/two\n"
        "http://cards.test/insecure\n"
        "https://10.0.0.1/internal\n") == [
            "https://cards.test/one", "https://cards.test/two"]


def test_a_byte_order_mark_is_no_part_of_the_first_address(caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: "\ufeff" + _listing("a"), _card_url("a"): _card("a")})
    assert reading.read_all() == ["a"]


def test_a_registry_longer_than_the_limit_is_not_read(caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: "#" * (c.DEFAULT_MAX_RESPONSE_BYTES + 1)})
    assert reading.read_all() == []
    assert reading.lines() == [_registry_unread(
        REGISTRY_URL, "the document was too long to read")]


def test_a_registry_reached_through_a_redirect_is_not_read(caplog):
    reading = _Reading(caplog, {REGISTRY_URL: _listing("a")})
    get = reading.client.get

    def redirected(url, headers, timeout_seconds):
        response = get(url, headers, timeout_seconds)
        response.url = "https://elsewhere.test/cards"
        return response

    reading.client.get = redirected
    assert reading.read_all() == []
    assert reading.lines() == [_registry_unread(
        REGISTRY_URL, "the request was redirected")]


def _exits():
    raise SystemExit(1)


@pytest.mark.parametrize("answer, reason", [
    (None, "the response status was 404"),
    (OSError("the network is down"), "the network is down"),
    (_exits, "1")])
def test_a_registry_that_fails_costs_only_itself(answer, reason, caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: answer, NEXT_REGISTRY_URL: _listing("a"),
        _card_url("a"): _card("a")}, (REGISTRY_URL, NEXT_REGISTRY_URL))
    assert reading.read_all() == ["a"]
    assert reading.lines() == [_registry_unread(REGISTRY_URL, reason)]


# When a request is given a card.

def test_a_card_is_used_as_soon_as_it_is_read(caplog):
    reading = _Reading(caplog, dict(
        {REGISTRY_URL: _listing("good", *LATER), _card_url("good"):
            _card("good")}, **{_card_url(name): HELD for name in LATER}))
    assert reading.find("good") == "good"
    assert reading.asks_for(LATER[0])
    # A later request has it at once, with no time left to wait.
    waits = len(reading.timer.waits)
    assert reading.find("good", 0) == "good"
    assert len(reading.timer.waits) == waits
    assert reading.asked() == ["good", LATER[0]]
    assert not reading.cards._finished
    reading.client.end(_card_url(LATER[0]), OSError("ended"))


def test_a_request_that_waits_goes_on_when_its_own_card_is_read(caplog):
    reading = _Reading(caplog, dict(
        {REGISTRY_URL: _listing("first", "good", *LATER),
         _card_url("first"): HELD, _card_url("good"): _card("good")},
        **{_card_url(name): HELD for name in LATER}))
    found = reading.find_later("good")
    assert reading.asks_for("first")
    assert wait_until(lambda: reading.cards._waiting) and found == []
    reading.client.end(_card_url("first"), _card("first"))
    assert wait_until(lambda: found) and found == ["good"]
    assert not reading.cards._finished
    assert reading.asks_for(LATER[0])
    reading.client.end(_card_url(LATER[0]), OSError("ended"))


def test_no_request_waits_past_the_first_fetch_timeout_of_the_read(caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a", "b", "last"), _card_url("a"): HELD,
        _card_url("b"): HELD, _card_url("last"): _card("last")})
    found = reading.find_later("last")
    assert reading.asks_for("a")
    assert wait_until(lambda: reading.cards._waiting)
    reading.timer.advance(3)
    reading.client.end(_card_url("a"), _card("a"))
    assert reading.asks_for("b")
    assert found == []
    reading.timer.advance(2)
    assert wait_until(lambda: found) and found == [None]
    # The second card has the rest of its own time, and a request that comes
    # now takes what has been read.
    waits = len(reading.timer.waits)
    assert (reading.find("last"), reading.find("a")) == (None, "a")
    assert len(reading.timer.waits) == waits
    reading.client.end(_card_url("b"), _card("b"))
    assert wait_until(lambda: reading.cards._finished)
    assert reading.find("last") == "last"


def test_a_request_waits_no_longer_than_what_is_left_of_its_budget(caplog):
    reading = _Reading(caplog, {REGISTRY_URL: HELD})
    budget = WaitBudget(reading.timer, 3)
    budget.remaining()
    reading.timer.advance(1)
    found = []
    threading.Thread(target=lambda: found.append(
        reading.cards.find(_keys_url("a"), budget)), daemon=True).start()
    assert wait_until(lambda: 2 in reading.timer.waits)
    reading.timer.advance(2)
    assert wait_until(lambda: found) and found == [None]
    reading.client.end(REGISTRY_URL, None)


def test_a_request_that_waits_for_no_card_goes_on_when_the_read_ends(caplog):
    reading = _Reading(caplog, {REGISTRY_URL: HELD})
    found = reading.find_later("a")
    assert wait_until(lambda: reading.cards._waiting)
    reading.client.end(REGISTRY_URL, "")
    assert wait_until(lambda: found) and found == [None]
    assert reading.cards._waiting == set()


def test_an_abandoned_request_does_not_wait(caplog):
    reading = _Reading(caplog, {REGISTRY_URL: HELD})
    abandoned = threading.Event()
    abandoned.set()
    assert reading.cards.find(
        _keys_url("a"), WaitBudget(reading.timer, BUDGET_SECONDS),
        abandoned) is None
    assert wait_until(lambda: reading.client.asked)
    reading.client.end(REGISTRY_URL, "")


def test_the_first_of_two_cards_with_the_same_keys_is_used(caplog):
    keys = _keys_url("shared")
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("first", "second", "last"),
        _card_url("first"): _card("first", keys),
        _card_url("second"): HELD, _card_url("last"): HELD})
    assert reading.find("shared") == "first"
    assert reading.asks_for("second")
    reading.client.end(_card_url("second"), _card("second", keys))
    assert reading.asks_for("last")
    assert reading.find("shared") == "first"
    reading.client.end(_card_url("last"), _card("last"))
    assert wait_until(lambda: reading.cards._finished)
    assert reading.find("shared") == "first"
    assert reading.lines() == [(
        "DEBUG", "The agent card at '%s' is ignored, because the agent card "
        "at '%s' names the same keys and was read first." % (
            _card_url("second"), _card_url("first")))]


@pytest.mark.parametrize("listed, listed_next, asked, unread", [
    (("a", "a", "b"), (), ["a", "b"], []),
    (("a", "b"), ("b", "a", "d"), ["a", "b", "d"], []),
    (("bad", "bad", "a"), (), ["bad", "a"], [(1, 2, REGISTRY_URL)]),
    (("bad", "a"), ("bad", "b"), ["bad", "a", "b"], [(1, 2, REGISTRY_URL)]),
    (("a",), ("a", "bad", "bad"), ["a", "bad"], [(1, 1, NEXT_REGISTRY_URL)])])
def test_a_card_is_fetched_and_counted_once_in_a_read(
        listed, listed_next, asked, unread, caplog):
    answers = {_card_url(name): _card(name) for name in "abd"}
    answers[REGISTRY_URL] = _listing(*listed)
    answers[NEXT_REGISTRY_URL] = _listing(*listed_next)
    reading = _Reading(caplog, answers, (REGISTRY_URL, NEXT_REGISTRY_URL))
    assert reading.read_all() == [name for name in asked if name != "bad"]
    assert reading.asked() == asked
    failed = [_unread("bad", "the response status was 404")]
    assert reading.lines() == (failed if unread else []) + [
        _closing(*counts) for counts in unread]


def test_the_wait_for_a_card_comes_after_every_directory():
    # The first agent's directory lacks its key, and the second's has it. The
    # registry does not answer, so the wait for a card takes what is left.
    other = "https://other-agent.test"
    answers = _agent_answers()
    answers[AGENT_DIRECTORY_URL] = directory_json(
        dict(ED25519_TEST_KEY, x="A" * 43))
    answers[other + "/.well-known/http-message-signatures-directory"] = HELD
    answers[REGISTRY_URL] = HELD
    client = _Client(answers)
    timer = _Timer()
    evaluator = _evaluator(client, timer, registry=REGISTRY_URL)
    signed = [sign(), sign(label="sig2", agent=other, agent_label="agent2")]
    evidence = merge(*signed).evidence()
    evidence["header.signature-agent"] = ", ".join(
        each.signature_agent for each in signed)
    results = []
    threading.Thread(
        target=lambda: results.append(evaluator.evaluate(evidence)),
        daemon=True).start()
    directory = other + "/.well-known/http-message-signatures-directory"
    assert wait_until(lambda: directory in client.asked)
    assert REGISTRY_URL not in client.asked
    client.end(directory, directory_json(ED25519_TEST_KEY))
    assert wait_until(lambda: REGISTRY_URL in client.asked)
    assert wait_until(lambda: evaluator._cards._waiting)
    timer.advance(BUDGET_SECONDS)
    assert wait_until(lambda: results)
    assert (results[0].status, results[0].name) == (c.STATUS_VERIFIED, None)
    client.end(REGISTRY_URL, None)


# The time limits.

def test_a_fetch_that_does_not_end_is_the_last_of_the_read(caplog):
    caplog.set_level("DEBUG", logger=LOGGER_NAME)
    names = ["card-%d" % number for number in range(3)]
    answers = dict(_agent_answers(), **{REGISTRY_URL: _listing(*names)})
    answers.update((_card_url(name), HELD) for name in names)
    client = _Client(answers)
    timer = _Timer()
    evaluator = _evaluator(
        client, timer, registry=[REGISTRY_URL, NEXT_REGISTRY_URL],
        concurrency=1)
    evaluator._cards.find(_keys_url("none"), WaitBudget(timer, 0))
    assert wait_until(lambda: _card_url(names[0]) in client.asked)
    timer.advance(FETCH_TIMEOUT_SECONDS)
    # The client has a second more to end it.
    assert wait_until(lambda: c.FETCH_END_SECONDS in timer.waits)
    assert not evaluator._cards._finished
    timer.advance(c.FETCH_END_SECONDS)
    assert wait_until(lambda: evaluator._cards._finished)
    result = evaluator.evaluate(sign().evidence())
    assert (result.status, result.name) == (c.STATUS_VERIFIED, None)
    assert client.asked == [
        REGISTRY_URL, _card_url(names[0]), AGENT_DIRECTORY_URL]
    assert [(record.levelname, record.getMessage())
            for record in caplog.records] == [
        _unread(names[0], TIMED_OUT),
        _ended_early(REGISTRY_URL, STILL_RUNNING),
        _closing(len(names), len(names)),
        _registry_unread(NEXT_REGISTRY_URL, STILL_RUNNING)]
    client.end(_card_url(names[0]), None)


@pytest.mark.parametrize("answer", [
    _card("slow"), OSError("the connection was lost")])
def test_a_card_that_answers_after_its_limit_is_left_out(answer, caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("slow", "after"), _card_url("slow"): HELD,
        _card_url("after"): _card("after")})
    reading.find("none", 0)
    assert reading.asks_for("slow")
    reading.timer.advance(FETCH_TIMEOUT_SECONDS)
    assert wait_until(lambda: c.FETCH_END_SECONDS in reading.timer.waits)
    assert reading.asked() == ["slow"]
    reading.client.end(_card_url("slow"), answer)
    assert reading.read_all() == ["after"]
    assert reading.lines() == [_unread("slow", TIMED_OUT), _closing(1, 2)]


def test_a_registry_that_answers_after_its_limit_has_no_card_asked_for(
        caplog):
    reading = _Reading(caplog, {REGISTRY_URL: HELD})
    reading.find("none", 0)
    assert wait_until(lambda: reading.client.asked)
    reading.timer.advance(FETCH_TIMEOUT_SECONDS)
    assert wait_until(lambda: c.FETCH_END_SECONDS in reading.timer.waits)
    reading.client.end(REGISTRY_URL, _listing("a"))
    assert reading.read_all() == []
    assert reading.client.asked == [REGISTRY_URL]
    assert reading.lines() == [_registry_unread(REGISTRY_URL, TIMED_OUT)]


@pytest.mark.parametrize("taken, answer, reason", [
    (4.9, _card("a"), None), (4.9, None, "the response status was 404"),
    (5, _card("a"), TIMED_OUT), (5, None, TIMED_OUT)])
def test_an_answer_at_the_time_limit_is_too_late(
        taken, answer, reason, caplog):
    reading = _Reading(caplog, {REGISTRY_URL: _listing("a")})

    def slow():
        reading.timer.now += taken
        return answer

    reading.client.answers[_card_url("a")] = slow
    assert reading.read_all() == ([] if reason else ["a"])
    assert reading.lines() == ([
        _unread("a", reason), _closing(1, 1)] if reason else [])


def test_each_registry_and_card_has_a_time_limit_of_its_own(caplog):
    reading = _Reading(caplog, {}, (REGISTRY_URL, NEXT_REGISTRY_URL))

    def slow(answer):
        def get():
            reading.timer.now += FETCH_TIMEOUT_SECONDS - 0.1
            return answer
        return get

    reading.client.answers.update({
        REGISTRY_URL: slow(_listing("a", "b")),
        NEXT_REGISTRY_URL: slow(_listing("d")),
        _card_url("a"): slow(_card("a")), _card_url("b"): slow(_card("b")),
        _card_url("d"): slow(_card("d"))})
    assert reading.read_all() == ["a", "b", "d"]
    assert reading.lines() == []


def test_nothing_is_read_after_the_time_for_the_whole_read(
        caplog, monkeypatch):
    assert c.MAXIMUM_REGISTRY_READ_SECONDS == 60 * 60
    monkeypatch.setattr(c, "MAXIMUM_REGISTRY_READ_SECONDS", 7)
    reading = _Reading(caplog, {REGISTRY_URL: _listing("a", "b", "d")},
                       (REGISTRY_URL, NEXT_REGISTRY_URL))

    def slow(name):
        def get():
            reading.timer.now += 4
            return _card(name)
        return get

    reading.client.answers.update(
        (_card_url(name), slow(name)) for name in "abd")
    assert reading.read_all() == ["a"]
    # The second has only the time that is left, and the third none.
    assert reading.asked() == ["a", "b"]
    assert reading.lines() == [
        _unread("b", TIMED_OUT),
        _ended_early(REGISTRY_URL, OUT_OF_TIME),
        _closing(2, 3),
        _registry_unread(NEXT_REGISTRY_URL, OUT_OF_TIME)]


# What is logged of the cards that cannot be read.

@pytest.mark.parametrize("names, held, lines", [
    (["slow", "after"], "slow", [_unread("slow", TIMED_OUT),
                                 _ended_early(REGISTRY_URL, STILL_RUNNING),
                                 _closing(2, 2)]),
    (["slow"], "slow", [_unread("slow", TIMED_OUT),
                        _ended_early(REGISTRY_URL, STILL_RUNNING),
                        _closing(1, 1)]),
    ([], None, [_registry_unread(REGISTRY_URL, TIMED_OUT),
                _ended_early(REGISTRY_URL, STILL_RUNNING)])])
def test_the_only_registry_says_that_a_fetch_did_not_end(
        names, held, lines, caplog):
    url = _card_url(held) if held else REGISTRY_URL
    answers = {REGISTRY_URL: _listing(*names)}
    answers[url] = HELD
    reading = _Reading(caplog, answers)
    reading.find("none", 0)
    assert wait_until(lambda: url in reading.client.asked)
    reading.timer.advance(FETCH_TIMEOUT_SECONDS)
    assert wait_until(lambda: c.FETCH_END_SECONDS in reading.timer.waits)
    reading.timer.advance(c.FETCH_END_SECONDS)
    reading.read_all()
    assert reading.lines() == lines
    reading.client.end(url, None)


def test_the_only_registry_says_that_the_time_ran_out(caplog, monkeypatch):
    monkeypatch.setattr(c, "MAXIMUM_REGISTRY_READ_SECONDS", 3)
    reading = _Reading(caplog, {REGISTRY_URL: _listing("a", "b")})

    def slow():
        reading.timer.now += 3
        return _card("a")

    reading.client.answers[_card_url("a")] = slow
    assert reading.read_all() == []
    assert reading.lines() == [
        _unread("a", TIMED_OUT), _ended_early(REGISTRY_URL, OUT_OF_TIME),
        _closing(2, 2)]


def test_the_closing_warning_counts_the_lines_that_name_a_card(caplog):
    # A line of each kind but a fetch that could not start, which another test
    # covers.
    reading = _Reading(caplog, {
        REGISTRY_URL: "\n".join([
            "# a comment", "", _listing("read", "failed", "refused", "late"),
            "https://10.0.0.1/card"]),
        _card_url("read"): _card("read"),
        _card_url("failed"): OSError("the network is down"),
        _card_url("refused"): AddressRefused("refused"),
        _card_url("late"): _card("late")})
    assert reading.read_all() == ["read", "late"]
    assert reading.lines() == [
        _unread("failed", "the network is down"),
        _unread("refused", "the address may not be fetched", "DEBUG"),
        _closing(2, 4)]


def test_each_registry_is_closed_before_the_next_is_read(caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a"), NEXT_REGISTRY_URL: _listing("b")},
        (REGISTRY_URL, NEXT_REGISTRY_URL))
    assert reading.read_all() == []
    assert reading.lines() == [
        _unread("a", "the response status was 404"), _closing(1, 1),
        _unread("b", "the response status was 404"),
        _closing(1, 1, NEXT_REGISTRY_URL)]


def test_the_cards_are_warned_of_apart_from_those_requests_name(caplog):
    caplog.set_level("DEBUG", logger=LOGGER_NAME)
    names = ["card-%d" % number for number in range(1001)]
    client = _Client(dict(
        _agent_answers(), **{REGISTRY_URL: _listing(*names)}))
    evaluator = _evaluator(client, registry=REGISTRY_URL)

    def named(name):
        # A request that names the card, and what is logged of it.
        caplog.clear()
        evaluator.evaluate(sign(
            agent=_card_url(name), agent_header_parameters=';type="cimd"')
            .evidence())
        # The line is written after the request has its answer.
        assert wait_until(lambda: caplog.records)
        return [record.levelname for record in caplog.records]

    assert named(names[0]) == ["WARNING"]
    caplog.clear()
    evaluator._cards.find(_keys_url("none"), WaitBudget(_Timer(), 0))
    assert wait_until(lambda: evaluator._cards._finished)
    levels = [record.levelname for record in caplog.records]
    assert levels == ["WARNING"] * 1000 + ["DEBUG", "WARNING"]
    assert named(names[1]) == ["WARNING"]


def test_a_log_handler_or_a_client_that_raises_does_not_end_the_read(
        caplog, monkeypatch):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("failed", "slow", "after"),
        _card_url("slow"): HELD, _card_url("after"): _card("after")})

    def raises(*arguments):
        raise ValueError("the handler failed")

    monkeypatch.setattr(registries_module.LOGGER, "warning", raises)
    monkeypatch.setattr(registries_module.FetchAttempt, "stop", raises)
    reading.find("none", 0)
    assert reading.asks_for("slow")
    reading.timer.advance(FETCH_TIMEOUT_SECONDS)
    assert wait_until(lambda: c.FETCH_END_SECONDS in reading.timer.waits)
    reading.client.end(_card_url("slow"), None)
    assert reading.read_all() == ["after"]
    assert [level for level, _ in reading.lines()] == ["ERROR"]


# Threads and processes.

def test_a_request_goes_on_where_no_thread_can_be_started(
        caplog, monkeypatch):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a"), _card_url("a"): _card("a")})
    start = threading.Thread.start

    def refuse(thread):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", refuse)
    assert reading.find("a") is None
    monkeypatch.setattr(threading.Thread, "start", start)
    assert reading.find("a") == "a"


def test_the_lock_is_not_held_while_the_read_is_started(caplog, monkeypatch):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a"), _card_url("a"): _card("a")})
    start = threading.Thread.start
    held = []

    def record(thread):
        if thread.name == registries_module.READ_THREAD_NAME:
            held.append(reading.cards._lock.locked())
        start(thread)

    monkeypatch.setattr(threading.Thread, "start", record)
    assert reading.find("a") == "a"
    assert held == [False]


def test_a_request_that_waits_goes_on_where_the_read_cannot_be_started(
        caplog, monkeypatch):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a"), _card_url("a"): _card("a")})
    start = threading.Thread.start
    found = []

    def refuse(thread):
        if thread.name != registries_module.READ_THREAD_NAME:
            return start(thread)
        # Another request comes to wait before the start fails.
        found.append(reading.find_later("a"))
        assert wait_until(lambda: len(reading.cards._waiting) == 2)
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", refuse)
    assert reading.find("a") is None
    assert wait_until(lambda: found == [[None]])
    monkeypatch.setattr(threading.Thread, "start", start)
    assert reading.find("a") == "a"


def test_a_fetch_that_cannot_be_started_is_no_warning(caplog, monkeypatch):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a", "b"), _card_url("b"): _card("b")})
    submit = reading.cards._runner.submit
    calls = []

    def refuse_second(job):
        calls.append(job)
        if len(calls) == 2:
            raise RuntimeError("no thread is left")
        return submit(job)

    monkeypatch.setattr(reading.cards._runner, "submit", refuse_second)
    assert reading.read_all() == ["b"]
    assert reading.lines() == [
        _unread("a", "no thread is left", "DEBUG"), _closing(1, 2)]


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs os.fork")
@pytest.mark.parametrize("ended", [False, True])
def test_a_child_process_reads_again_unless_the_read_had_ended(ended):
    answers = _agent_answers()
    if not ended:
        answers[_card_url("bot")] = HELD
    client = _Client(answers)
    evaluator = _evaluator(client, registry=REGISTRY_URL)
    evaluator._cards.find(_keys_url("none"), WaitBudget(_Timer(), 0))
    assert wait_until(lambda: evaluator._cards._finished if ended
                      else _card_url("bot") in client.asked)
    reader, writer = os.pipe()
    with warnings.catch_warnings():
        # Forking while threads run is the case this test is about.
        warnings.simplefilter("ignore", DeprecationWarning)
        child = os.fork()
    if child == 0:
        # The child has none of the parent's threads, so a read the parent
        # was in would never end there.
        try:
            os.close(reader)
            answers[_card_url("bot")] = _card("bot", AGENT_DIRECTORY_URL)
            del client.asked[:]
            found = evaluator.evaluate(sign().evidence()).name == "bot" and \
                (REGISTRY_URL in client.asked) is not ended
            os.write(writer, b"1" if found else b"0")
        finally:
            # Whatever is raised, the child runs none of the other tests.
            os._exit(0)
    os.close(writer)
    try:
        answer = os.read(reader, 1)
        os.waitpid(child, 0)
    finally:
        os.close(reader)
        if not ended:
            client.end(_card_url("bot"), None)
    assert answer == b"1"
