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
What the element's log entries about a request leave out. They go through
the error_log_text of each element of the pipeline, as the text of an error
does, which is where a Cloud Request Engine leaves out the License Key, the
sealed result, and the transaction. An element of the test's own stands in
for it here.
"""

import json
import logging
import re
import threading
from urllib.parse import urlsplit

import pytest

from fiftyone_pipeline_core.elementdata_dictionary import \
    ElementDataDictionary
from fiftyone_pipeline_core.flowelement import FlowElement

from fiftyone_pipeline_agentsignature import constants as c
from fiftyone_pipeline_agentsignature import directory
from fiftyone_pipeline_agentsignature import timer as timer_module
from fiftyone_pipeline_agentsignature.constants import JSON_MEDIA_TYPE

from .signing import ED25519_TEST_KEY, directory_json, sign
from .stub_http import ManualTimer, Route, StubHttpClient, wait_until
from .test_element import build, element, outcome, process

# Made up, and each may be written in an address and in a host name.
LICENSE_KEY = "MADEUPKEY0123456789"
SEALED_RESULT = "sealed-result-9876543210"
TRANSACTION = "transaction-5555"
VALUES = (LICENSE_KEY, SEALED_RESULT, TRANSACTION)
HIDDEN = "(hidden)"
PACKAGE = "fiftyone_pipeline_agentsignature"
HOUR = 60 * 60

each_value = pytest.mark.parametrize("value", VALUES)
each_place = pytest.mark.parametrize(
    "hides_first", [True, False], ids=["before", "after"])


class Hides(FlowElement):

    """Leaves the values out of a text, and notes the thread it is on."""

    def __init__(self, known=VALUES):
        super(Hides, self).__init__()
        self.known = known
        self.datakey = "hides"
        self.threads = set()
        self.errors = []
        self.texts = set()

    def process_internal(self, flowdata):
        flowdata.set_element_data(ElementDataDictionary(self, {}))

    def error_log_text(self, text, flowdata, error):
        self.threads.add(threading.current_thread())
        self.errors.append(error)
        self.texts.add(text)
        for value in self.known:
            text = re.sub(re.escape(value), HIDDEN, text, flags=re.I)
        return text


class Site:

    """A pipeline with the element and one that leaves the values out."""

    def __init__(self, caplog, hides_first=True, http=None, known=VALUES,
                 **settings):
        caplog.set_level("DEBUG", logger=PACKAGE)
        self._caplog = caplog
        self.timer = settings.setdefault("timer", ManualTimer())
        self.http = http or StubHttpClient(self.timer)
        self.hides = Hides(known)
        self.element = element(http_client=self.http, **settings)
        self.pipeline = build(*(
            (self.hides, self.element) if hides_first
            else (self.element, self.hides)))

    def ask(self, agent, agent_type="jwks_uri", **options):
        """The reason a request that names the address reads."""
        parameters = "" if agent_type is None else ';type="%s"' % agent_type
        return outcome(process(self.pipeline, sign(
            agent=agent, agent_header_parameters=parameters,
            agent_signed_parameters=parameters, **options).evidence()))[1]

    def entries(self):
        """The level and the text of each entry, once every thread that may
        write one is done. Each entry has the values left out."""
        assert wait_until(
            lambda: self.element._evaluator._cache._runner._running == 0)
        assert wait_until(lambda: not any(
            thread.name == directory.REPORT_THREAD_NAME
            for thread in threading.enumerate()))
        formatter = logging.Formatter()
        records = [record for record in self._caplog.records
                   if record.name.startswith(PACKAGE)]
        for record in records:
            text = formatter.format(record) + repr(record.args)
            assert not [value for value in VALUES
                        if value.lower() in text.lower()]
        # The text was worked out on the request's own thread.
        assert self.hides.threads <= {threading.current_thread()}
        assert set(self.hides.errors) <= {None}
        return [(record.levelname, record.getMessage())
                for record in records]


def address_of(value):
    return "https://agent.test/%s/keys" % value


def shown_address(text):
    return re.search("'(.*?)'", text).group(1)


@each_place
@each_value
def test_a_failed_fetch_leaves_a_value_out_of_the_address(
        caplog, value, hides_first):
    site = Site(caplog, hides_first)
    assert site.ask(address_of(value)) == c.REASON_DIRECTORY_UNAVAILABLE
    # The address asked for is the one the request named.
    assert site.http.requested == [address_of(value)]
    (level, text), = site.entries()
    assert level == "WARNING"
    assert shown_address(text) == address_of(HIDDEN)
    assert "the response status was 404" in text


@each_place
@each_value
def test_a_directory_whose_host_holds_a_value_is_logged_without_it(
        caplog, value, hides_first):
    site = Site(caplog, hides_first)
    assert site.ask("https://%s.test" % value, None) == \
        c.REASON_DIRECTORY_UNAVAILABLE
    assert urlsplit(site.http.requested[0]).hostname == \
        value.lower() + ".test"
    (level, text), = site.entries()
    assert level == "WARNING"
    assert shown_address(text).startswith("https://(hidden).test/")


@each_place
@each_value
def test_a_shared_secret_leaves_a_value_out_of_the_key_id(
        caplog, value, hides_first):
    key_id = "id-%s-end" % value
    site = Site(caplog, hides_first)
    site.http.add_directory("https://agent.test/keys", json.dumps(
        {"keys": [{"kty": "oct", "kid": key_id}]}))
    assert site.ask("https://agent.test/keys", key_id=key_id,
                    algorithm=None) == c.REASON_UNSUPPORTED_ALGORITHM
    (level, text), = site.entries()
    assert level == "WARNING"
    assert "using key id 'id-(hidden)-end'" in text


@each_place
@each_value
def test_a_wait_and_a_stopped_fetch_leave_a_value_out_of_the_address(
        caplog, value, hides_first):
    site = Site(caplog, hides_first, wait_budget_seconds=0)
    route = Route(directory_json(ED25519_TEST_KEY), held=True)
    site.http.add(address_of(value), route)
    try:
        assert site.ask(address_of(value)) == c.REASON_DIRECTORY_PENDING
        assert route.sent.wait(30)
        # The request has ended by the time the fetch is stopped.
        site.timer.advance(HOUR)
    finally:
        route.release()
    (waited, waited_text), (stopped, stopped_text) = site.entries()
    assert (waited, stopped) == ("DEBUG", "WARNING")
    assert "reports the Timeout status" in waited_text
    assert directory.TIMED_OUT in stopped_text
    assert shown_address(waited_text) == shown_address(stopped_text) == \
        address_of(HIDDEN)


@each_place
@each_value
def test_a_fetch_with_no_place_leaves_a_value_out_of_the_address(
        caplog, monkeypatch, value, hides_first):
    site = Site(caplog, hides_first)
    monkeypatch.setattr(site.element._evaluator._cache._runner, "submit",
                        lambda job: False)
    assert site.ask(address_of(value)) == c.REASON_DIRECTORY_UNAVAILABLE
    # The first fetch, and the one asked for again as none was remembered.
    entries = site.entries()
    assert [level for level, _ in entries] == ["DEBUG"] * 2
    assert all(shown_address(text) == address_of(HIDDEN) and
               directory.QUEUE_FULL in text for _, text in entries)


@each_place
@each_value
def test_an_address_that_may_not_be_fetched_is_logged_without_a_value(
        caplog, value, hides_first):
    site = Site(caplog, hides_first)
    assert site.ask("https://10.0.0.1/" + value) == \
        c.REASON_DIRECTORY_UNAVAILABLE
    (level, text), = site.entries()
    assert level == "DEBUG"
    assert shown_address(text) == "https://10.0.0.1/(hidden)"


@each_place
@each_value
def test_a_key_set_in_the_header_is_logged_without_a_value(
        caplog, value, hides_first):
    site = Site(caplog, hides_first, allow_inline_directory=True)
    prefix = "data:%s," % c.DIRECTORY_MEDIA_TYPE
    assert site.ask(prefix + value, None) == \
        c.REASON_DIRECTORY_UNAVAILABLE
    (level, text), = site.entries()
    assert level == "DEBUG"
    assert shown_address(text) == prefix + HIDDEN


@each_place
@each_value
def test_a_refresh_that_fails_leaves_a_value_out_of_the_address(
        caplog, value, hides_first):
    site = Site(caplog, hides_first, cache_lifetime_seconds=10)
    site.http.add_directory(address_of(value),
                            directory_json(ED25519_TEST_KEY))
    assert site.ask(address_of(value)) == c.REASON_VERIFIED
    assert site.entries() == []
    site.http.remove(address_of(value))
    # The timer measures how long a directory is kept.
    site.timer.now += 11
    assert site.ask(address_of(value)) == c.REASON_VERIFIED
    (level, text), = site.entries()
    assert level == "WARNING"
    assert shown_address(text) == address_of(HIDDEN)


def card_naming(address):
    return json.dumps({"client_id": "https://agent.test/card",
                       "client_name": "Test Agent", "jwks_uri": address})


@each_value
def test_keys_a_card_names_are_logged_with_the_address_of_the_card(
        caplog, value):
    site = Site(caplog)
    site.http.add_directory("https://agent.test/card", card_naming(
        address_of(value)), media_type=JSON_MEDIA_TYPE)
    assert site.ask("https://agent.test/card", "cimd") == \
        c.REASON_DIRECTORY_UNAVAILABLE
    assert site.http.requested[-1] == address_of(value)
    (level, text), = site.entries()
    assert level == "WARNING"
    assert shown_address(text) == "https://agent.test/card"
    assert "at the address its agent card names, the response status was " \
        "404" in text


@each_value
def test_a_stopped_fetch_of_keys_a_card_names_gives_the_address_of_the_card(
        caplog, value):
    site = Site(caplog, wait_budget_seconds=0)
    route = Route(directory_json(ED25519_TEST_KEY), held=True)
    site.http.add_directory("https://agent.test/card", card_naming(
        address_of(value)), media_type=JSON_MEDIA_TYPE)
    site.http.add(address_of(value), route)
    try:
        site.ask("https://agent.test/card", "cimd")
        assert route.sent.wait(30)
        site.timer.advance(HOUR)
    finally:
        route.release()
    level, text = site.entries()[-1]
    assert level == "WARNING"
    assert shown_address(text) == "https://agent.test/card"
    assert "at the address its agent card names, " + \
        directory.TIMED_OUT in text


@each_value
def test_another_media_type_is_logged_as_one(caplog, value):
    site = Site(caplog)
    site.http.add("https://agent.test/keys", Route(
        "{}", media_type="text/" + value))
    site.ask("https://agent.test/keys")
    (level, text), = site.entries()
    assert level == "WARNING"
    assert directory.OTHER_MEDIA_TYPE in text


@each_value
def test_an_exception_of_the_client_is_logged_by_its_type(caplog, value):
    site = Site(caplog)
    site.http.add(address_of(value), Route(
        error=ConnectionError("no route to " + address_of(value))))
    site.ask(address_of(value))
    (level, text), = site.entries()
    assert level == "WARNING"
    assert shown_address(text) == address_of(HIDDEN)
    assert "because it raised ConnectionError." in text


def test_a_body_cut_short_is_logged_as_one(caplog):
    site = Site(caplog)
    site.http.add("https://agent.test/keys", Route("{}"))
    get = site.http.get

    def cut_short(*args):
        response = get(*args)
        response.content_length += 1
        return response

    site.http.get = cut_short
    site.ask("https://agent.test/keys")
    (_, text), = site.entries()
    assert "because " + directory.SHORT_BODY in text


def test_a_fetch_that_raises_is_logged_by_its_type(caplog, monkeypatch):
    site = Site(caplog)

    def raising(*args):
        raise ValueError("about " + SEALED_RESULT)

    monkeypatch.setattr(
        site.element._evaluator._cache._fetcher, "fetch", raising)
    site.ask(address_of(TRANSACTION))
    (_, text), = site.entries()
    assert shown_address(text) == address_of(HIDDEN)
    assert "because it raised ValueError." in text


@each_value
def test_a_value_across_the_cut_of_an_address_is_hidden(caplog, value):
    # The address is cut part of the way through the value.
    before = "https://agent.test/"
    before += "a" * (directory.MAX_LOGGED_CHARACTERS - len(before) - 6)
    site = Site(caplog)
    site.ask(before + value + "b" * 50)
    (_, text), = site.entries()
    assert value[:4].lower() not in text.lower()
    # The placeholder is what is cut, as any other text is.
    assert shown_address(text) == before + HIDDEN[:6] + "..."


@each_value
def test_a_value_across_the_cut_of_a_key_id_is_hidden(caplog, value):
    before = "a" * (directory.MAX_LOGGED_CHARACTERS - 6)
    key_id = before + value
    site = Site(caplog)
    site.http.add_directory("https://agent.test/keys", json.dumps(
        {"keys": [{"kty": "oct", "kid": key_id}]}))
    site.ask("https://agent.test/keys", key_id=key_id, algorithm=None)
    (_, text), = site.entries()
    assert "using key id '%s...'" % (before + HIDDEN[:6]) in text


def test_addresses_and_key_ids_are_warned_of_as_they_came(caplog):
    # They read the same in the log and differ in what is left out.
    site = Site(caplog)
    for value in VALUES + VALUES[:1]:
        site.ask(address_of(value))
        site.entries()
    assert [level for level, _ in site.entries()] == ["WARNING"] * 3
    caplog.clear()
    site.http.add_directory("https://agent.test/keys", json.dumps(
        {"keys": [{"kty": "oct", "kid": value} for value in VALUES]}))
    for value in VALUES + VALUES[:1]:
        site.ask("https://agent.test/keys", key_id=value, algorithm=None)
    assert [level for level, _ in site.entries()] == \
        ["WARNING"] * 3 + ["DEBUG"]


def test_a_directory_that_is_read_gives_the_step_nothing_but_the_address(
        caplog):
    site = Site(caplog)
    site.http.add_directory("https://agent.test/keys",
                            directory_json(ED25519_TEST_KEY))
    for _ in range(3):
        assert site.ask("https://agent.test/keys") == c.REASON_VERIFIED
    assert site.entries() == []
    assert site.hides.texts == {"https://agent.test/keys"}


@each_place
@pytest.mark.parametrize("case", ["media-type", "error", "card", "stopped"])
def test_an_answer_after_the_request_is_logged_in_the_packages_words(
        caplog, case, hides_first):
    # The other element is given no values. The entry has the address asked
    # for.
    site = Site(caplog, hides_first, known=(), wait_budget_seconds=0)
    url = "https://agent.test/asked"
    held = Route(held=True, **{
        "media-type": {"media_type": "text/" + TRANSACTION},
        "error": {"error": ConnectionError("about " + TRANSACTION)},
    }.get(case, {"body": card_naming(address_of(TRANSACTION)).replace(
        "https://agent.test/card", url), "media_type": JSON_MEDIA_TYPE}))
    keys = Route(status=404, held=case == "stopped")
    site.http.add(url, held).add(address_of(TRANSACTION), keys)
    is_card = case in ("card", "stopped")
    try:
        # The request ends before the answer comes.
        assert site.ask(url, "cimd" if is_card else "jwks_uri") == \
            c.REASON_DIRECTORY_PENDING
        assert held.sent.wait(30)
        held.release()
        if is_card:
            assert keys.sent.wait(30)
        if case == "stopped":
            site.timer.advance(HOUR)
    finally:
        held.release()
        keys.release()
    (waited, _), (level, text) = site.entries()
    assert (waited, level) == ("DEBUG", "WARNING")
    assert shown_address(text) == url
    assert {
        "media-type": directory.OTHER_MEDIA_TYPE,
        "error": "it raised ConnectionError",
        "card": "names, the response status was 404",
        "stopped": "names, " + directory.TIMED_OUT}[case] in text


def failing():
    """Raises an error that follows another."""
    try:
        raise ConnectionError("no route to " + address_of(SEALED_RESULT))
    except ConnectionError:
        raise ValueError("about " + LICENSE_KEY)


@pytest.mark.parametrize("run,name", [
    (directory._FetchRunner._run_one, "A key directory fetch raised."),
    (lambda job: timer_module.SystemTimer._run_one(
        timer_module.TimerHandle(job)), "A timed callback failed."),
], ids=["fetch", "timer"])
def test_a_trace_gives_the_types_and_places_without_the_messages(
        caplog, run, name):
    run(failing)
    record, = caplog.records
    text = logging.Formatter().format(record)
    assert record.levelname == "ERROR"
    assert text.startswith(name)
    assert text.index("ValueError") < text.rindex("ConnectionError")
    assert "in failing" in text
    assert "no route to https" not in text
    assert not [value for value in VALUES if value in text]
