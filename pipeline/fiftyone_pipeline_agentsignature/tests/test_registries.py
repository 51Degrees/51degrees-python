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


# The clients of the test that runs.
_CLIENTS = []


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
        self._closed = False
        _CLIENTS.append(self)

    def get(self, url, headers, timeout_seconds):
        answer = self.answers.get(url)
        if answer is HELD:
            self._held[url] = threading.Event()
        self.asked.append(url)
        if answer is HELD:
            if not self._closed:
                self._held[url].wait(HOLD_LIMIT_SECONDS)
            answer = None if self._closed else self.answers[url]
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        body = (answer or "").encode("utf-8")
        return HttpResponse(
            200 if answer is not None else 404, url,
            {"content-type": DIRECTORY_MEDIA_TYPE}, len(body), iter([body]),
            lambda: None, lambda: None)

    def close(self):
        """End every fetch that is held, and hold none from here on."""
        self._closed = True
        for held in list(self._held.values()):
            held.set()

    def end(self, url, answer):
        """End a fetch that is held, once it has started."""
        assert wait_until(lambda: url in self._held)
        self.answers[url] = answer
        self._held[url].set()


@pytest.fixture(autouse=True)
def _reads_end():
    """End the reads a test leaves, so none logs into the test after it."""
    yield
    while _CLIENTS:
        _CLIENTS.pop().close()
    for thread in threading.enumerate():
        if thread.name == registries_module.READ_THREAD_NAME:
            thread.join(HOLD_LIMIT_SECONDS)
            assert not thread.is_alive()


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
        self.cards.start_due()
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
        self.cards.start_due()
        self.finish()
        return self.names()

    def finish(self):
        assert wait_until(lambda: _finished(self.cards))

    def names(self):
        return [card.client_name for registry in self.cards._registries
                for card, _ in registry.cards.values()]

    def minutes(self, minutes):
        self.timer.now += minutes * 60

    def lines(self):
        return [(record.levelname, record.getMessage())
                for record in self._caplog.records]


def _finished(cards):
    """Whether no registry is being read."""
    with cards._lock:
        return all(registry.wait_end is None
                   for registry in cards._registries)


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
    ("https://user:value@registry.test:8443/cards?key=value#value",
     "https://registry.test:8443/cards"),
    ("http://registry.test/@cards?mail=a@b", "http://registry.test/@cards"),
    ("https://a@corp.test:val?ue@registry.test/cards", "https://..."),
    ("https://user:val/ue?s@registry.test/cards", "https://..."),
    ("https://user:val#ue@registry.test/cards", "https://..."),
    ("user:value@registry.test/cards", "..."),
    ("a@b://registry.test/cards", "..."),
    ("a:b@c://registry.test/cards", "..."),
    ("registry.test/cards?key=value&back=https://a@b.test", "..."),
    ("ftp://user:12/3@registry.test/cards", "ftp://..."),
    ("//user:value@registry.test/cards", "..."),
    ("registry.test/cards?key=value", "registry.test/cards"), (5, "5")])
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
    # The registry is asked while the directory is, so either can come first.
    assert sorted(client.asked) == sorted([
        AGENT_DIRECTORY_URL, REGISTRY_URL, _card_url("bot")])


def test_no_registry_is_read_unless_one_is_set():
    client = _Client(_agent_answers())
    result = _evaluator(client).evaluate(sign().evidence())
    assert (result.status, result.name) == (c.STATUS_VERIFIED, None)
    assert client.asked == [AGENT_DIRECTORY_URL]


@pytest.mark.parametrize("starts, signed", [
    (True, {}),
    (True, {"agent_header_parameters": ';type="jwks_uri"'}),
    (False, {"agent_header_parameters": ';type="cimd"'}),
    (False, {"agent": "data:application/http-message-signatures-directory"
                      "+json,{}"}),
    (False, {"created": NOW_SECONDS - 7200, "expires": NOW_SECONDS - 3600})])
def test_only_a_signature_a_card_could_match_starts_a_read(starts, signed):
    # The keys are never read, which makes no difference to that.
    client = _Client({})
    evaluator = _evaluator(client, registry=REGISTRY_URL)
    evaluator.evaluate(sign(**signed).evidence())
    assert wait_until(lambda: _finished(evaluator._cards))
    assert (REGISTRY_URL in client.asked) is starts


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
    (OSError("the network is down"), "it raised OSError"),
    (_exits, "it raised SystemExit")])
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
    assert not _finished(reading.cards)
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
    assert not _finished(reading.cards)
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
    assert wait_until(lambda: _finished(reading.cards))
    assert reading.find("last") == "last"


def test_a_request_waits_no_longer_than_what_is_left_of_its_budget(caplog):
    reading = _Reading(caplog, {REGISTRY_URL: HELD})
    reading.cards.start_due()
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
    reading.cards.start_due()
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
    assert wait_until(lambda: _finished(reading.cards))
    assert reading.find("shared") == "first"
    assert reading.lines() == [(
        "DEBUG", "The agent card at '%s' is ignored, because the agent card "
        "at '%s' names the same keys and was read first." % (
            _card_url("second"), _card_url("first")))]


@pytest.mark.parametrize("listed, asked, unread", [
    (("a", "a", "b"), ["a", "b"], []),
    (("bad", "bad", "a"), ["bad", "a"], [(1, 2)])])
def test_a_card_is_fetched_and_counted_once_in_a_read(
        listed, asked, unread, caplog):
    answers = {_card_url(name): _card(name) for name in "ab"}
    answers[REGISTRY_URL] = _listing(*listed)
    reading = _Reading(caplog, answers)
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
    # The registry is read by now, and no request waits for it.
    assert wait_until(lambda: REGISTRY_URL in client.asked)
    assert not evaluator._cards._waiting
    client.end(directory, directory_json(ED25519_TEST_KEY))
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
        client, timer, registry=REGISTRY_URL, concurrency=1)
    evaluator._cards.start_due()
    assert wait_until(lambda: _card_url(names[0]) in client.asked)
    timer.advance(FETCH_TIMEOUT_SECONDS)
    # The client has a second more to end it.
    assert wait_until(lambda: c.FETCH_END_SECONDS in timer.waits)
    assert not _finished(evaluator._cards)
    timer.advance(c.FETCH_END_SECONDS)
    assert wait_until(lambda: _finished(evaluator._cards))
    result = evaluator.evaluate(sign().evidence())
    assert (result.status, result.name) == (c.STATUS_VERIFIED, None)
    assert client.asked == [
        REGISTRY_URL, _card_url(names[0]), AGENT_DIRECTORY_URL]
    assert [(record.levelname, record.getMessage())
            for record in caplog.records] == [
        _unread(names[0], TIMED_OUT),
        _ended_early(REGISTRY_URL, STILL_RUNNING),
        _closing(len(names), len(names))]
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
    reading = _Reading(caplog, {})

    def slow(answer):
        def get():
            reading.timer.now += FETCH_TIMEOUT_SECONDS - 0.1
            return answer
        return get

    reading.client.answers.update({
        REGISTRY_URL: slow(_listing("a", "b")),
        _card_url("a"): slow(_card("a")), _card_url("b"): slow(_card("b"))})
    assert reading.read_all() == ["a", "b"]
    assert reading.lines() == []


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
        _unread("failed", "it raised OSError"),
        _unread("refused", "the address may not be fetched", "DEBUG"),
        _closing(2, 4)]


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
    evaluator._cards.start_due()
    assert wait_until(lambda: _finished(evaluator._cards))
    levels = [record.levelname for record in caplog.records]
    assert levels == ["WARNING"] * 1000 + ["DEBUG", "WARNING"]
    assert named(names[1]) == ["WARNING"]


def test_a_log_handler_or_a_client_that_raises_does_not_end_the_read(
        caplog, monkeypatch):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("failed", "slow", "after"),
        _card_url("slow"): HELD, _card_url("after"): _card("after")})

    # A trace quotes the line that raises, so the text is not in it.
    text = "the handler failed"

    def raises(*arguments):
        raise ValueError(text)

    monkeypatch.setattr(registries_module.LOGGER, "warning", raises)
    monkeypatch.setattr(registries_module.FetchAttempt, "stop", raises)
    reading.find("none", 0)
    assert reading.asks_for("slow")
    reading.timer.advance(FETCH_TIMEOUT_SECONDS)
    assert wait_until(lambda: c.FETCH_END_SECONDS in reading.timer.waits)
    reading.client.end(_card_url("slow"), None)
    assert reading.read_all() == ["after"]
    (level, line), = reading.lines()
    assert level == "ERROR"
    assert line.startswith("Stopping a fetch at its time limit raised.\n")
    assert "in raises\n" in line and line.endswith("ValueError")
    assert text not in line


def test_a_timer_that_raises_ends_the_read_with_where_and_its_type(
        caplog, monkeypatch):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a"), _card_url("a"): _card("a")})

    # A trace quotes the line that raises, so the text is not in it.
    text = "the timer failed"

    def raises(*arguments):
        raise ValueError(text)

    monkeypatch.setattr(reading.timer, "wait_for", raises)
    assert reading.read_all() == []
    (level, line), = reading.lines()
    assert level == "ERROR"
    assert line.startswith("Reading the agent card registries raised.\n")
    assert "in raises\n" in line and line.endswith("ValueError")
    assert text not in line


def test_a_line_gives_an_address_without_its_query_and_fragment(caplog):
    listed = [_card_url("a?part=1"), _card_url("a?part=2"),
              _card_url("b?part=3"), _card_url("c?part=4")]
    registry = REGISTRY_URL + "?list=5#top"
    keys = _keys_url("shared")
    reading = _Reading(caplog, {
        registry: "\n".join(listed),
        listed[2]: _card("b?part=3", keys), listed[3]: _card("c?part=4", keys)
    }, (registry, NEXT_REGISTRY_URL + "?list=6"))
    assert reading.read_all() == ["b?part=3"]
    # The two that differ only in their query are warned of apart.
    assert sorted(reading.lines()) == sorted([
        _unread("a", "the response status was 404"),
        _unread("a", "the response status was 404"),
        ("DEBUG", "The agent card at '%s' is ignored, because the agent card "
         "at '%s' names the same keys and was read first." % (
             _card_url("c"), _card_url("b"))),
        _closing(2, 4),
        _registry_unread(NEXT_REGISTRY_URL, "the response status was 404")])


# An hour later.

def test_a_registry_and_its_cards_are_read_again_after_an_hour(caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a"), _card_url("a"): _card("a")})
    assert reading.find("a") == "a"
    reading.finish()
    reading.client.answers[_card_url("a")] = _card("a", client_name="new")
    asked = [REGISTRY_URL, _card_url("a")]
    reading.minutes(59)
    assert reading.find("a") == "a"
    assert reading.client.asked == asked
    reading.minutes(1)
    # Nothing is fetched while no signature arrives.
    assert _finished(reading.cards)
    assert reading.client.asked == asked
    assert reading.find("a") == "new"
    reading.finish()
    assert reading.client.asked == asked * 2


def test_ten_signatures_at_once_start_one_read(caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a"), _card_url("a"): _card("a")})
    for reads in (1, 2):
        found = [reading.find_later("a") for _ in range(10)]
        assert wait_until(lambda: found == [["a"]] * 10)
        reading.finish()
        assert reading.client.asked.count(REGISTRY_URL) == reads
        reading.minutes(60)


def test_only_the_registry_whose_hour_is_over_is_read_again(caplog):
    # The fetch of the second ends half an hour after the first's.
    reading = _Reading(caplog, {REGISTRY_URL: "", NEXT_REGISTRY_URL: ""},
                       (REGISTRY_URL, NEXT_REGISTRY_URL))
    reading.read_all()
    reading.cards._registries[1].fetched += 30 * 60
    reading.minutes(60)
    reading.read_all()
    assert reading.client.asked.count(REGISTRY_URL) == 2
    assert reading.client.asked.count(NEXT_REGISTRY_URL) == 1


def test_the_hour_of_a_registry_is_from_the_end_of_its_fetch(caplog):
    reading = _Reading(caplog, {REGISTRY_URL: lambda: reading.minutes(0.05)})
    started = reading.timer.now
    reading.read_all()
    assert reading.cards._registries[0].fetched == started + 3


def _read_again(reading):
    # Have the registry read again though its cards are in their hour.
    reading.finish()
    reading.cards._registries[0].fetched = None


def test_the_card_of_the_read_before_is_used_until_the_new_one_is_there(
        caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a"), _card_url("a"): _card("a")})
    assert reading.find("a") == "a"
    _read_again(reading)
    reading.client.answers[_card_url("a")] = HELD
    assert reading.find("a", 0) == "a"
    assert wait_until(lambda: _card_url("a") in reading.client._held)
    reading.minutes(59)
    assert reading.find("a", 0) == "a"
    reading.minutes(1)
    # The cards alone are asked from here on, as start_due could start a read
    # that gets the new card.
    assert reading.cards.find(
        _keys_url("a"), WaitBudget(reading.timer, 0)) is None
    reading.client.end(_card_url("a"), _card("a", client_name="new"))
    # The fetch took longer than its limit, so its answer is not used.
    reading.finish()
    assert reading.names() == []


def test_a_new_card_is_used_while_its_read_goes_on(caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a", "b"), _card_url("a"): _card("a")})
    assert reading.find("a") == "a"
    _read_again(reading)
    reading.client.answers.update({
        _card_url("a"): HELD, _card_url("b"): HELD})
    assert reading.find("a", 0) == "a"
    reading.client.end(_card_url("a"), _card("a", client_name="new"))
    assert wait_until(lambda: _card_url("b") in reading.client._held)
    assert reading.find("a", 0) == "new"
    assert not _finished(reading.cards)
    reading.client.end(_card_url("b"), None)


def test_the_first_card_listed_stands_once_it_was_read(caplog):
    keys = _keys_url("shared")
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a", "b"), _card_url("b"): _card("b", keys)})
    assert reading.find("shared") == "b"
    _read_again(reading)
    reading.client.answers[_card_url("a")] = _card("a", keys)
    reading.read_all()
    assert reading.find("shared") == "a"


@pytest.mark.parametrize("change, held", [
    ({REGISTRY_URL: _listing("b")}, _card_url("b")),
    ({_card_url("a"): None}, _card_url("b")),
    ({}, REGISTRY_URL)])
def test_a_card_the_second_read_does_not_give_is_used_until_it_ends(
        change, held, caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a", "b"), _card_url("a"): _card("a")})
    assert reading.find("a") == "a"
    _read_again(reading)
    reading.client.answers.update(change)
    reading.client.answers[held] = HELD
    assert reading.find("a", 0) == "a"
    assert wait_until(lambda: held in reading.client._held)
    assert reading.find("a", 0) == "a"
    reading.client.end(held, None)
    reading.finish()
    asked = len(reading.client.asked)
    reading.minutes(59)
    assert reading.find("a") is None
    assert len(reading.client.asked) == asked
    reading.client.answers.update({
        REGISTRY_URL: _listing("a"), _card_url("a"): _card("a")})
    reading.minutes(1)
    assert reading.find("a") == "a"


def test_the_first_registry_with_a_card_in_its_hour_gives_it(caplog):
    keys = _keys_url("shared")
    reading = _Reading(caplog, {
        REGISTRY_URL: HELD, NEXT_REGISTRY_URL: _listing("b"),
        _card_url("a"): _card("a", keys), _card_url("b"): _card("b", keys)},
        (REGISTRY_URL, NEXT_REGISTRY_URL))
    # The later registry's card is used until the first has its own.
    assert reading.find("shared") == "b"
    reading.client.end(REGISTRY_URL, _listing("a"))
    reading.finish()
    assert reading.find("shared") == "a"
    reading.client.answers[_card_url("a")] = None
    reading.minutes(60)
    reading.read_all()
    assert reading.find("shared") == "b"


def test_a_request_waits_on_though_another_registry_ends(caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: HELD, NEXT_REGISTRY_URL: HELD,
        _card_url("a"): _card("a")}, (REGISTRY_URL, NEXT_REGISTRY_URL))
    found = reading.find_later("a")
    assert wait_until(lambda: reading.cards._waiting)
    reading.client.end(NEXT_REGISTRY_URL, None)
    first, second = reading.cards._registries
    assert wait_until(lambda: second.wait_end is None)
    assert first.wait_end is not None
    reading.client.end(REGISTRY_URL, _listing("a"))
    assert wait_until(lambda: found == ["a"])


def test_a_request_waits_in_the_first_fetch_timeout_of_the_newest_read(
        caplog):
    reading = _Reading(caplog, {REGISTRY_URL: HELD, NEXT_REGISTRY_URL: HELD},
                       (REGISTRY_URL, NEXT_REGISTRY_URL))
    reading.cards.start_due()
    first, second = reading.cards._registries
    first.wait_end = reading.timer.now
    second.wait_end = reading.timer.now + 3
    found = reading.find_later("a")
    assert wait_until(lambda: 3 in reading.timer.waits)
    assert found == []
    reading.timer.advance(3)
    assert wait_until(lambda: found == [None])
    reading.client.end(REGISTRY_URL, None)
    reading.client.end(NEXT_REGISTRY_URL, None)


def test_a_read_of_more_than_an_hour_goes_on_and_no_other_starts(caplog):
    reading = _Reading(caplog, {REGISTRY_URL: _listing("a", "slow", "b")})

    def slow():
        # The clock moves on by more than an hour while the read runs.
        reading.minutes(61)
        found.append((reading.find("a", 0), list(reading.client.asked)))
        return _card("slow")

    found = []
    reading.client.answers.update({
        _card_url("a"): _card("a"), _card_url("slow"): slow,
        _card_url("b"): _card("b")})
    reading.read_all()
    asked = [REGISTRY_URL, _card_url("a"), _card_url("slow")]
    # The hour of the card is over, though the read that fetched it goes on.
    assert found == [(None, asked)]
    # The read asked for b, and the find starts the next read.
    assert reading.client.asked == asked + [_card_url("b")]
    # That read must not move the clock, or b is past its hour too.
    reading.client.answers[_card_url("slow")] = _card("slow")
    assert reading.find("b", 0) == "b"
    assert wait_until(
        lambda: reading.client.asked.count(REGISTRY_URL) == 2)


def test_no_fetch_is_made_while_the_client_has_one_from_the_read_before(
        caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: HELD, NEXT_REGISTRY_URL: ""},
        (REGISTRY_URL, NEXT_REGISTRY_URL))
    reading.cards.start_due()
    assert wait_until(lambda: REGISTRY_URL in reading.client.asked)
    # The other registry is read before the time moves on.
    assert wait_until(
        lambda: reading.cards._registries[1].wait_end is None)
    reading.timer.advance(FETCH_TIMEOUT_SECONDS)
    assert wait_until(lambda: c.FETCH_END_SECONDS in reading.timer.waits)
    reading.timer.advance(c.FETCH_END_SECONDS)
    reading.finish()
    for minutes in (60, 60):
        reading.minutes(minutes)
        reading.read_all()
        assert reading.client.asked.count(REGISTRY_URL) == 1
    # The other registry is read as before.
    assert reading.client.asked.count(NEXT_REGISTRY_URL) == 3
    assert reading.lines()[-1] == _registry_unread(
        REGISTRY_URL, STILL_RUNNING)
    fetch = reading.cards._registries[0].fetch
    reading.client.end(REGISTRY_URL, "")
    assert wait_until(fetch.done)
    # The read that made no fetch counts for an hour too.
    reading.minutes(59)
    reading.read_all()
    assert reading.client.asked.count(REGISTRY_URL) == 1
    reading.minutes(1)
    reading.read_all()
    assert reading.client.asked.count(REGISTRY_URL) == 2


def test_a_registry_that_is_given_twice_is_read_once():
    evaluator = _evaluator(
        _Client({}), registry=[REGISTRY_URL, NEXT_REGISTRY_URL, REGISTRY_URL])
    assert [registry.url for registry in evaluator._cards._registries] == [
        REGISTRY_URL, NEXT_REGISTRY_URL]


# Threads and processes.

def test_two_reads_can_end_the_same_wait():
    class Late(registries_module.Future):

        def done(self):
            # What a thread sees just before another one sets the result.
            return False

    future = Late()
    registries_module._settle(future, None)
    registries_module._settle(future, None)
    assert future.result() is None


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
        assert wait_until(lambda: len(reading.cards._waiting) == 1)
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", refuse)
    assert reading.find("a") is None
    assert wait_until(lambda: found == [[None]])
    monkeypatch.setattr(threading.Thread, "start", start)
    assert reading.find("a") == "a"


def test_a_fetch_that_cannot_be_started_is_no_warning(caplog, monkeypatch):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a", "b"), _card_url("b"): _card("b")})
    runner = reading.cards._registries[0].runner
    submit = runner.submit
    calls = []

    def refuse_second(job):
        calls.append(job)
        if len(calls) == 2:
            raise RuntimeError("no thread is left")
        return submit(job)

    monkeypatch.setattr(runner, "submit", refuse_second)
    assert reading.read_all() == ["b"]
    assert reading.lines() == [
        _unread("a", "it raised RuntimeError", "DEBUG"), _closing(1, 2)]


@pytest.mark.parametrize("error", [MemoryError, KeyboardInterrupt])
def test_every_registry_is_still_read_after_a_thread_start_raised(
        error, caplog, monkeypatch):
    reading = _Reading(
        caplog, {REGISTRY_URL: "", NEXT_REGISTRY_URL: ""},
        (REGISTRY_URL, NEXT_REGISTRY_URL))
    start = threading.Thread.start

    def refuse(thread):
        raise error()

    monkeypatch.setattr(threading.Thread, "start", refuse)
    if error is MemoryError:
        # The request goes on without a card.
        reading.cards.start_due()
    else:
        with pytest.raises(error):
            reading.cards.start_due()
    monkeypatch.setattr(threading.Thread, "start", start)
    reading.read_all()
    assert sorted(reading.client.asked) == [REGISTRY_URL, NEXT_REGISTRY_URL]


def test_a_closed_pipeline_ends_the_read_before_its_next_fetch(caplog):
    caplog.set_level("DEBUG", logger=LOGGER_NAME)
    client = _Client({
        REGISTRY_URL: _listing("a", "slow", "b"), _card_url("a"): _card("a"),
        _card_url("slow"): HELD, _card_url("b"): _card("b")})
    timer = _Timer()
    element = AgentSignatureElement(
        http_client=client, clock=Clock(NOW_SECONDS), timer=timer,
        registry=REGISTRY_URL)
    cards = element._evaluator._cards
    pipeline = PipelineBuilder().add(element).build()
    cards.start_due()
    assert wait_until(lambda: _card_url("slow") in client.asked)
    found = []
    threading.Thread(target=lambda: found.append(cards.find(
        _keys_url("b"), WaitBudget(timer, BUDGET_SECONDS))),
        daemon=True).start()
    assert wait_until(lambda: len(cards._waiting) == 1)
    pipeline.close()
    # A request that waits goes on, and so does the next one.
    assert wait_until(lambda: found == [None])
    assert cards.find(_keys_url("b"), WaitBudget(timer, 10)) is None
    client.end(_card_url("slow"), None)
    assert wait_until(lambda: _finished(cards))
    timer.now += 61 * 60
    cards.start_due()
    assert _finished(cards)
    assert client.asked == [REGISTRY_URL, _card_url("a"), _card_url("slow")]
    # Nothing is a warning, and nothing counts towards the warnings.
    lines = [(record.levelname, record.getMessage())
             for record in caplog.records if record.name.startswith(
                 LOGGER_NAME)]
    assert lines == [
        _unread("slow", "the response status was 404", "DEBUG"),
        ("DEBUG", _closing(2, 3)[1])]
    assert cards._fetcher.is_warned_of(c.AGENT_TYPE_CIMD, _card_url("slow"))


def test_a_card_is_still_found_after_the_close(caplog):
    reading = _Reading(caplog, {
        REGISTRY_URL: _listing("a"), _card_url("a"): _card("a")})
    assert reading.read_all() == ["a"]
    reading.cards.close()
    assert reading.find("a") == "a"
    reading.minutes(60)
    assert reading.find("a") is None


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs os.fork")
@pytest.mark.parametrize("ended", [False, True])
def test_a_child_process_reads_again_unless_the_read_had_ended(ended):
    answers = _agent_answers()
    if not ended:
        answers[_card_url("bot")] = HELD
    client = _Client(answers)
    evaluator = _evaluator(client, registry=REGISTRY_URL)
    evaluator._cards.start_due()
    assert wait_until(lambda: _finished(evaluator._cards) if ended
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
