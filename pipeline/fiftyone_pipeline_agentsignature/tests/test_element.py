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
The agent signature flow element in a pipeline. It gives the agent
signature of each request under its own data key and, where the request
carries a Web Bot Auth signature, sets IsCrawler true in Device Detection's
data, whatever the outcome.
"""

import json
import threading
from datetime import datetime

import pytest
from flask import Flask, request

from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue
from fiftyone_pipeline_core.elementdata_dictionary import \
    ElementDataDictionary
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_core.web import webevidence

from fiftyone_pipeline_agentsignature import (
    AgentSignatureConfiguration,
    AgentSignatureElement,
)
from fiftyone_pipeline_agentsignature import constants as c

from .parity import PARITY_CASES, PARITY_WAIT_SECONDS, parity_http_client
from .signing import (
    AGENT_DIRECTORY_URL,
    CREATED_SECONDS,
    ED25519_TEST_KEY,
    NOW_SECONDS,
    corrupt,
    directory_json,
    sign,
)
from .stub_http import Clock, ManualTimer, Route, StubHttpClient

SLOW_AGENT = "https://slow-agent.test"
SLOW_DIRECTORY_URL = (
    SLOW_AGENT + "/.well-known/http-message-signatures-directory")
SHORT_WAIT_SECONDS = 0.1
LONG_WAIT_SECONDS = 5

# The name of each value in the parity cases, and the property it is.
PARITY_NAMES = {
    "status": "AgentSignature", "reason": "AgentSignatureReason",
    "agent": "AgentSignatureAgent", "keyid": "AgentSignatureKeyId",
    "algorithm": "AgentSignatureAlgorithm",
    "created": "AgentSignatureCreated", "expires": "AgentSignatureExpires",
    "nonce": "AgentSignatureNonce", "purpose": "AgentSignaturePurpose",
    "name": "AgentSignatureName",
    "producttoken": "AgentSignatureProductToken",
    "cardurl": "AgentSignatureCardUrl"}

PROPERTY_NAMES = [
    "AgentSignature", "AgentSignatureReason", "AgentSignatureAgent",
    "AgentSignatureKeyId", "AgentSignatureAlgorithm", "AgentSignatureCreated",
    "AgentSignatureExpires", "AgentSignatureNonce", "AgentSignaturePurpose",
    "AgentSignatureName", "AgentSignatureProductToken",
    "AgentSignatureCardUrl"]

HEADER_KEYS = [
    "header.signature", "header.signature-input", "header.signature-agent",
    "header.host", "header.protocol", "server.request-method",
    "server.request-path", "server.request-query"]
QUERY_KEYS = [
    "query.signature", "query.signature-input", "query.signature-agent",
    "query.host", "query.protocol", "query.request-method",
    "query.request-path", "query.request-query"]
SCHEME_KEYS = [
    "server.request-scheme", "header.forwarded", "header.x-origin-proto",
    "header.x-forwarded-proto"]


class DeviceData(ElementDataDictionary):
    """Device data that records every value set in it."""

    def __init__(self, flow_element, contents):
        super(DeviceData, self).__init__(flow_element, contents)
        self.set_names = []

    def set_value(self, name, value):
        self.set_names.append(name)
        return super(DeviceData, self).set_value(name, value)


class StandIn(FlowElement):
    """Adds data under a key with the values given, standing in for an
    engine."""

    def __init__(self, datakey, values, make=ElementDataDictionary):
        super(StandIn, self).__init__()
        self.datakey = datakey
        self.values = values
        self.make = make
        self.properties = {
            name.lower(): {"name": name, "type": "string"}
            for name in values}

    def process_internal(self, flowdata):
        flowdata.set_element_data(self.make(self, {
            name: AspectPropertyValue(value=value)
            for name, value in self.values.items()}))


def device_detection():
    """Device Detection's answer for a desktop Chrome, being no crawler."""
    return StandIn("device", {"IsCrawler": False, "IsMobile": False},
                   DeviceData)


class Recorder(Logger):

    def __init__(self):
        super(Recorder, self).__init__(min_level="warning")
        self.logged = []

    def log_internal(self, level, log):
        self.logged.append((level, log["message"]))

    def warnings(self):
        return [m for level, m in self.logged if level == "warning"]


def directories(timer=None):
    """The test key's directory, and the slow agent's, which is held, so a
    request waiting for it runs out its budget on the timer."""
    return StubHttpClient(timer) \
        .add_directory(AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY)) \
        .add(SLOW_DIRECTORY_URL,
             Route(directory_json(ED25519_TEST_KEY), held=True))


def element(**settings):
    timer = settings.setdefault("timer", ManualTimer())
    settings.setdefault("http_client", directories(timer))
    settings.setdefault("clock", Clock(NOW_SECONDS))
    settings.setdefault("wait_budget_seconds", LONG_WAIT_SECONDS)
    return AgentSignatureElement(**settings)


def build(*elements, logger=None):
    builder = PipelineBuilder({"add_javascript_builder": False,
                               "use_setheader_properties": False})
    if logger is not None:
        builder.add_logger(logger)
    for flow_element in elements:
        builder.add(flow_element)
    return builder.build()


def process(pipeline, evidence):
    flowdata = pipeline.create_flowdata()
    flowdata.evidence.add_from_dict(evidence)
    flowdata.process()
    return flowdata


def outcome(flowdata):
    data = flowdata.get(c.DEFAULT_ELEMENT_DATA_KEY)
    return (data.get("AgentSignature").value(),
            data.get("AgentSignatureReason").value())


def is_crawler(flowdata):
    return flowdata.get("device").get("IsCrawler").value()


def run(evidence, **settings):
    return process(build(device_detection(), element(**settings)), evidence)


# The element's shape.

def test_the_data_key_is_agent_signature():
    assert element().datakey == "agent-signature"


def test_the_element_shares_device_detections_data():
    assert "device" in element().shared_data_keys


class CachedDeviceDetection(StandIn):
    """Device Detection with a results cache that gives one instance of its
    data to more than one request."""

    def reuses_element_data(self):
        return True


def test_a_device_detection_that_reuses_its_data_refuses_the_pipeline():
    cached = CachedDeviceDetection("device", {"IsCrawler": False})
    with pytest.raises(ValueError) as raised:
        build(cached, element())
    message = str(raised.value)
    assert "CachedDeviceDetection" in message
    assert "AgentSignatureElement" in message


def test_each_property_has_its_name_and_type():
    properties = element().get_properties()
    assert [p["name"] for p in properties.values()] == PROPERTY_NAMES
    assert list(properties) == [name.lower() for name in PROPERTY_NAMES]
    for name, meta in properties.items():
        expected = "datetime" if name in (
            c.PROPERTY_CREATED, c.PROPERTY_EXPIRES) else "string"
        assert meta["type"] == expected, name
        assert meta["description"], name


def test_the_eight_keys_are_accepted_and_two_query_keys_by_default():
    flow_element = element()
    for key in HEADER_KEYS + QUERY_KEYS[:2] + SCHEME_KEYS:
        assert flow_element.filter_evidence_key(key) is True, key
        assert flow_element.filter_evidence_key(key.upper()) is True, key
    for key in QUERY_KEYS[2:] + [
            "query.request-scheme", "header.user-agent", "query.user-agent",
            "header.content-type", "server.http-request"]:
        assert flow_element.filter_evidence_key(key) is False, key


def test_a_fixed_scheme_accepts_no_key_that_settles_one():
    for trusted in (False, True):
        flow_element = element(
            fixed_scheme="https", trust_forwarded_evidence=trusted)
        for key in HEADER_KEYS + QUERY_KEYS[:2]:
            assert flow_element.filter_evidence_key(key) is True, key
        for key in SCHEME_KEYS:
            assert flow_element.filter_evidence_key(key) is False, key


def test_the_query_forms_are_accepted_only_when_forwarded_evidence_is_trusted(
        ):
    flow_element = element(trust_forwarded_evidence=True)
    for key in HEADER_KEYS + QUERY_KEYS:
        assert flow_element.filter_evidence_key(key) is True, key
    for key in ["query.user-agent", "query.content-type", "header.date"]:
        assert flow_element.filter_evidence_key(key) is False, key


def test_the_listed_keys_are_the_header_forms_whatever_the_trust():
    # What a caller is told to send never depends on how this deployment
    # reads what it receives.
    for trusted in (False, True):
        for scheme in (None, "https"):
            listed = element(
                trust_forwarded_evidence=trusted,
                fixed_scheme=scheme).get_evidence_key_filter().list
            assert listed == HEADER_KEYS


def test_settings_have_the_configuration_defaults():
    configuration = AgentSignatureElement().configuration
    defaults = AgentSignatureConfiguration()
    for name in ("cache_size", "cache_lifetime_seconds",
                 "negative_cache_lifetime_seconds", "wait_budget_seconds",
                 "fetch_timeout_seconds", "clock_skew_seconds",
                 "max_lifetime_seconds", "allow_legacy_signature_agent",
                 "allow_inline_directory", "trust_forwarded_evidence",
                 "max_response_bytes", "concurrency"):
        assert getattr(configuration, name) == getattr(defaults, name), name
    assert configuration.wait_budget_seconds == 0.35
    assert configuration.trust_forwarded_evidence is False


def test_settings_are_matched_without_regard_to_case_or_underscores():
    configuration = AgentSignatureElement(
        WaitBudgetSeconds=1, trust_forwarded_evidence=True,
        CACHE_SIZE=5).configuration
    assert configuration.wait_budget_seconds == 1
    assert configuration.trust_forwarded_evidence is True
    assert configuration.cache_size == 5


def test_an_unknown_setting_is_refused():
    with pytest.raises(ValueError, match="'directory'"):
        AgentSignatureElement(directory="https://example.com")


def test_a_period_out_of_range_is_refused_when_the_element_is_built():
    with pytest.raises(ValueError):
        AgentSignatureElement(wait_budget_seconds=-1)


def test_a_configuration_and_settings_together_are_refused():
    with pytest.raises(ValueError):
        AgentSignatureElement(AgentSignatureConfiguration(), cache_size=5)


def test_the_element_is_built_from_a_pipeline_configuration():
    pipeline = PipelineBuilder().build_from_configuration({
        "PipelineOptions": {"Elements": [{
            "elementPath": "fiftyone_pipeline_agentsignature",
            "elementName": "AgentSignatureElement",
            "elementParameters": {"wait_budget_seconds": 1,
                                  "trust_forwarded_evidence": True}}]}})
    flow_element = pipeline.get_element("agent-signature")
    assert flow_element.configuration.wait_budget_seconds == 1
    assert flow_element.filter_evidence_key("query.signature") is True


# Its own data.

def test_a_request_with_no_signature_is_absent_and_says_why():
    flowdata = run({"header.host": "example.com"})
    assert outcome(flowdata) == (c.STATUS_ABSENT, c.REASON_NO_SIGNATURE)
    data = flowdata.get("agent-signature")
    agent = data.get("AgentSignatureAgent")
    assert agent.has_value() is False
    assert agent.no_value_message() == \
        "No signature headers were present in the request"
    assert data.agentsignaturename.no_value_message() == \
        "No agent card available"


def test_requests_with_no_signature_each_have_their_own_data():
    pipeline = build(device_detection(), element())
    first = process(pipeline, {})
    second = process(pipeline, {})
    assert first.get("agent-signature") is not second.get("agent-signature")
    assert outcome(second) == (c.STATUS_ABSENT, c.REASON_NO_SIGNATURE)


def test_a_verified_signature_gives_its_values():
    flowdata = run(sign(nonce="a-nonce").evidence())
    assert outcome(flowdata) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)
    data = flowdata.get("agent-signature")
    assert data.agentsignatureagent.value() == "https://signature-agent.test"
    assert data.agentsignaturenonce.value() == "a-nonce"
    assert isinstance(data.agentsignaturecreated.value(), datetime)


# The request line of a web request.

METHOD, PATH, QUERY = (
    "server.request-method", "server.request-path", "server.request-query")
SIGNED_LINE = [
    ('"@method"', "GET"), ('"@path"', "/articles/r%C3%BCst"),
    ('"@query"', "?a=1&b=%20"),
    ('"@target-uri"',
     "https://example.com/articles/r%C3%BCst?a=1&b=%20")]
TARGET = "/articles/r%C3%BCst?a=1&b=%20"


def web_evidence(signed, target=TARGET, base="https://example.com",
                 **environ):
    """The evidence webevidence takes from a Flask request that carries a
    signature, whose server gives the target as it received it unless
    environ says otherwise."""
    with Flask(__name__).test_request_context(
            target, base_url=base,
            headers=[("Signature", signed.signature),
                     ("Signature-Input", signed.signature_input),
                     ("Signature-Agent", signed.signature_agent)],
            environ_overrides=dict({"RAW_URI": target}, **environ)):
        return webevidence(request)


@pytest.mark.parametrize(
    "component", [pytest.param(part, id=part[0].strip('"'))
                  for part in SIGNED_LINE])
def test_a_flask_request_has_its_request_line_checked(component):
    signed = sign(extra_components=[component])
    assert outcome(run(web_evidence(signed))) == ("Verified", "Verified")


def test_a_flask_request_for_another_target_does_not_verify():
    signed = sign(extra_components=SIGNED_LINE)
    assert outcome(run(web_evidence(signed))) == ("Verified", "Verified")
    for target in ("/articles/other?a=1&b=%20", "/articles/r%C3%BCst?a=2"):
        assert outcome(run(web_evidence(signed, target))) == \
            ("Invalid", "SignatureMismatch")


@pytest.mark.parametrize("signed_path, target, base", [
    ("/a/b", "/a%2Fb", "https://example.com"),
    ("/a%2Fb", "/a%2Fb", "https://example.com"),
    ("/a%20b", "/a%20b", "https://example.com"),
    ("/plain", "/plain", "https://example.com"),
    ("/app/page", "/page", "https://example.com/app")])
def test_the_request_line_is_unavailable_where_the_server_does_not_give_it(
        signed_path, target, base):
    for component in (('"@path"', signed_path), ('"@method"', "GET"),
                      ('"@query"', "?"),
                      ('"@target-uri"', "https://example.com" + signed_path)):
        evidence = web_evidence(sign(extra_components=[component]),
                                target, base, RAW_URI="", REQUEST_URI="")
        assert outcome(run(evidence)) == (
            "Unverified", "ComponentUnavailable")
    # A signature that covers none of it is checked as ever.
    evidence = web_evidence(sign(), target, base, RAW_URI="", REQUEST_URI="")
    assert outcome(run(evidence)) == ("Verified", "Verified")


@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("name", ["example.com", "[::1]"])
def test_a_flask_request_with_an_empty_port_has_the_authority_without_it(
        name, scheme):
    address = scheme + "://" + name
    signed = sign(host=name, extra_components=[
        ('"@target-uri"', address + "/p")])
    evidence = web_evidence(signed, "/p", address, HTTP_HOST=name + ":")
    assert evidence["header.host"] == name + ":"
    assert outcome(run(evidence)) == ("Verified", "Verified")


@pytest.mark.parametrize("target, expected", [
    ("http:///p", ("Unverified", "ComponentUnavailable")),
    ("http:/p", ("Unverified", "ComponentUnavailable")),
    ("HTTPS:p", ("Unverified", "ComponentUnavailable")),
    ("https://user@/p", ("Unverified", "ComponentUnavailable")),
    ("file:///p", ("Verified", "Verified"))])
def test_an_http_target_with_no_host_has_no_authority(target, expected):
    for signed in (sign(), sign(cover_authority=False, extra_components=[
            ('"@target-uri"', "https://example.com/p")])):
        assert outcome(run(web_evidence(signed, "/p", RAW_URI=target))) == \
            expected


def test_the_request_line_is_read_from_one_place():
    signed = sign(extra_components=SIGNED_LINE)
    evidence = web_evidence(signed)
    whole = {METHOD: "GET", PATH: "/articles/r%C3%BCst",
             QUERY: "a=1&b=%20"}

    # The web request answers where the evidence lacks a part.
    assert outcome(run(dict(evidence, **{PATH: "/other"}))) == \
        ("Verified", "Verified")

    # The evidence answers where it has all three.
    other = web_evidence(signed, "/other")
    assert outcome(run(dict(other, **whole))) == ("Verified", "Verified")

    # Two places that each lack a part are not put together.
    view = dict(evidence["server.http-request"])
    del view[PATH]
    assert outcome(run(dict(
        evidence, **{"server.http-request": view,
                     PATH: whole[PATH]}))) == \
        ("Unverified", "ComponentUnavailable")


@pytest.mark.parametrize("missing, expected", [
    (("header.signature", "header.signature-input"),
     ("Absent", "NoSignature")),
    (("header.signature-agent",), ("Unverified", "NoAgent")),
    (("header.host",), ("Unverified", "ComponentUnavailable")),
])
def test_no_header_is_read_from_the_web_request(missing, expected):
    evidence = web_evidence(sign(extra_components=SIGNED_LINE[:1]))
    for key in missing:
        assert key in evidence["server.http-request"]
        del evidence[key]
    assert outcome(run(evidence)) == expected


# A signature header that is empty once trimmed, which is read as one that was
# not sent.

EMPTY = [pytest.param("", id="no text"), pytest.param(" \t ", id="spaces")]


def with_headers(prefix="header", **headers):
    """A request with the headers given and no other signature header."""
    evidence = {"header.host": "example.com", "header.protocol": "https"}
    evidence.update((prefix + "." + name.replace("_", "-"), value)
                    for name, value in headers.items())
    return evidence


@pytest.mark.parametrize("empty", EMPTY)
@pytest.mark.parametrize("names", [
    ("signature", "signature_input"), ("signature",), ("signature_input",)])
def test_empty_signature_headers_are_absent(names, empty):
    for prefix, settings in (
            ("header", {}), ("query", {"trust_forwarded_evidence": True})):
        flowdata = run(with_headers(prefix, **dict.fromkeys(names, empty)),
                       **settings)
        assert outcome(flowdata) == ("Absent", "NoSignature")
        # Every value and message, and IsCrawler, is that of no header.
        assert as_reference(flowdata) == as_reference(run(with_headers()))
        assert is_crawler(flowdata) is False


@pytest.mark.parametrize("text", ["\u00a0", "\x0b", "\x0c", "\u2003"])
@pytest.mark.parametrize("names", [
    ("signature", "signature_input"), ("signature",), ("signature_input",)])
def test_only_spaces_and_tabs_are_trimmed_from_a_signature_header(names, text):
    for prefix, settings in (
            ("header", {}), ("query", {"trust_forwarded_evidence": True})):
        flowdata = run(with_headers(prefix, **dict.fromkeys(names, text)),
                       **settings)
        assert outcome(flowdata) == ("Invalid", "Malformed")
        assert is_crawler(flowdata) is False


@pytest.mark.parametrize("empty", EMPTY)
@pytest.mark.parametrize("name", ["signature", "signature_input"])
def test_an_empty_signature_header_beside_a_good_one_is_malformed(
        name, empty):
    signed = sign()
    headers = {"signature": signed.signature,
               "signature_input": signed.signature_input,
               "signature_agent": signed.signature_agent}
    headers[name] = empty
    for prefix, settings in (
            ("header", {}), ("query", {"trust_forwarded_evidence": True})):
        flowdata = run(with_headers(prefix, **headers), **settings)
        assert outcome(flowdata) == ("Invalid", "Malformed")
        assert is_crawler(flowdata) is False


@pytest.mark.parametrize("signature_input", [
    None, "", ",", sign().signature_input])
def test_two_empty_lines_are_malformed(signature_input):
    # The two lines are joined with a comma, so the value is not empty.
    headers = {"signature": ","}
    if signature_input is not None:
        headers["signature_input"] = signature_input
    flowdata = run(with_headers(**headers))
    assert outcome(flowdata) == ("Invalid", "Malformed")
    assert is_crawler(flowdata) is False


@pytest.mark.parametrize("empty", EMPTY)
def test_an_empty_signature_agent_is_the_same_as_none(empty):
    for signed in (sign(agent=None), sign(),
                   sign(agent=None,
                        extra_components=[('"signature-agent"', "")])):
        headers = {"signature": signed.signature,
                   "signature_input": signed.signature_input}
        flowdata = run(with_headers(signature_agent=empty, **headers))
        assert outcome(flowdata) == ("Unverified", "NoAgent")
        assert as_reference(flowdata) == \
            as_reference(run(with_headers(**headers)))


@pytest.mark.parametrize("empty", EMPTY)
def test_empty_query_keys_leave_the_header_keys_read(empty):
    evidence = dict(sign().evidence(), **{
        "query.signature": empty, "query.signature-input": empty})
    assert outcome(run(evidence, trust_forwarded_evidence=True)) == \
        ("Verified", "Verified")


# Setting IsCrawler.

def timeout_request():
    return sign(agent=SLOW_AGENT).evidence()


def no_agent_request():
    evidence = sign(agent=None).evidence()
    evidence["header.signature-agent"] = \
        'agent1="https://signature-agent.test"'
    return evidence


@pytest.mark.parametrize("make, settings, status", [
    pytest.param(lambda: sign().evidence(), {}, c.STATUS_VERIFIED,
                 id="verified"),
    pytest.param(lambda: corrupt(sign()).evidence(), {}, c.STATUS_INVALID,
                 id="invalid"),
    pytest.param(no_agent_request, {}, c.STATUS_UNVERIFIED, id="unverified"),
    pytest.param(timeout_request,
                 {"wait_budget_seconds": SHORT_WAIT_SECONDS},
                 c.STATUS_TIMEOUT, id="timeout"),
])
def test_every_outcome_of_a_web_bot_auth_signature_sets_is_crawler(
        make, settings, status):
    flowdata = run(make(), **settings)
    assert outcome(flowdata)[0] == status
    device = flowdata.get("device")
    value = device.get("IsCrawler")
    assert value.has_value() is True
    assert value.value() is True
    # Every way of reading the device data gives the value set.
    assert device.iscrawler.value() is True
    assert device["IsCrawler"].value() is True
    assert device.set_names == ["IsCrawler"]
    assert device.get("IsMobile").value() is False
    assert dict(flowdata.errors) == {}


def signature_alone():
    return {"header.signature": sign().signature, "header.host": "example.com"}


def input_alone():
    return {"header.signature-input": sign().signature_input,
            "header.host": "example.com"}


@pytest.mark.parametrize("make, reason", [
    pytest.param(lambda: {"header.host": "example.com"},
                 c.REASON_NO_SIGNATURE, id="no-signature"),
    pytest.param(lambda: sign(tag="other").evidence(),
                 c.REASON_TAG_MISMATCH, id="another-tag"),
    pytest.param(lambda: sign(tag=None).evidence(),
                 c.REASON_TAG_MISMATCH, id="no-tag"),
    pytest.param(signature_alone, c.REASON_MALFORMED, id="signature-alone"),
    pytest.param(input_alone, c.REASON_MALFORMED, id="input-alone"),
    pytest.param(lambda: dict(sign().evidence(),
                              **{"header.signature-input": "sig1=((("}),
                 c.REASON_MALFORMED, id="unreadable-header"),
    pytest.param(lambda: {"header.signature-agent":
                          'agent1="https://signature-agent.test"'},
                 c.REASON_NO_SIGNATURE, id="signature-agent-alone"),
])
def test_a_request_without_a_web_bot_auth_signature_leaves_device_data(
        make, reason):
    flowdata = run(make())
    assert outcome(flowdata)[1] == reason
    device = flowdata.get("device")
    assert device.set_names == []
    assert device.get("IsCrawler").value() is False
    assert dict(flowdata.errors) == {}


def test_an_unreadable_signature_agent_with_a_tagged_signature_sets_it():
    evidence = sign().evidence()
    evidence["header.signature-agent"] = "agent1=((("
    flowdata = run(evidence)
    assert outcome(flowdata) == (c.STATUS_INVALID, c.REASON_MALFORMED)
    assert is_crawler(flowdata) is True


def forwarded(evidence):
    return {key.replace("header.", "query."): value
            for key, value in evidence.items()}


def test_a_signature_under_the_trusted_query_keys_sets_it():
    flowdata = run(forwarded(sign().evidence()),
                   trust_forwarded_evidence=True)
    assert outcome(flowdata) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)
    assert is_crawler(flowdata) is True


ABSENT = (c.STATUS_ABSENT, c.REASON_NO_SIGNATURE)
PASSED_ON = (c.STATUS_UNVERIFIED, c.REASON_FORWARDED_NOT_TRUSTED)
TAGGED = 'sig1=("@authority");tag="web-bot-auth"'
OTHER_TAG = 'sig1=("@authority");tag="Web-Bot-Auth"'


@pytest.mark.parametrize("evidence,expected", [
    pytest.param({"query.signature": "s"}, ABSENT, id="signature-alone"),
    pytest.param({"query.signature-input": TAGGED}, ABSENT, id="input-alone"),
    pytest.param({"query.signature": "s", "query.signature-input": "i"},
                 ABSENT, id="no-tag"),
    pytest.param({"query.signature": "", "query.signature-input": TAGGED},
                 ABSENT, id="empty-signature"),
    pytest.param({"query.signature": "s", "query.signature-input": " \t "},
                 ABSENT, id="input-of-spaces"),
    pytest.param({"query.signature": "s", "query.signature-input": TAGGED},
                 PASSED_ON, id="both"),
    pytest.param({"header.signature": "", "header.signature-input": " ",
                  "query.signature": "s", "query.signature-input": TAGGED},
                 PASSED_ON, id="empty-headers"),
    pytest.param({"query.signature": "s",
                  "query.signature-input": "((web-bot-auth"},
                 PASSED_ON, id="not-readable"),
    pytest.param({"query.signature": "s", "query.signature-input": OTHER_TAG},
                 ABSENT, id="tag-in-another-case"),
    pytest.param({"query.signature": "s, s",
                  "query.signature-input": "i, " + TAGGED},
                 PASSED_ON, id="sent-twice"),
    pytest.param({"QUERY.Signature": "s", "QUERY.Signature-Input": TAGGED},
                 PASSED_ON, id="keys-in-another-case"),
    pytest.param({"header.signature": "sig1=:YQ==:", "query.signature": "s",
                  "query.signature-input": TAGGED},
                 (c.STATUS_INVALID, c.REASON_MALFORMED), id="one-header"),
])
def test_a_signature_passed_on_is_reported_and_not_read(evidence, expected):
    http = directories()
    flowdata = run(evidence, http_client=http)
    assert outcome(flowdata) == expected
    assert is_crawler(flowdata) is False
    assert flowdata.get("device").set_names == []
    assert http.requested == []


@pytest.mark.parametrize("evidence", [
    pytest.param({}, id="absent"),
    pytest.param({"query.signature": "s", "query.signature-input": TAGGED},
                 id="passed-on")])
def test_an_answer_with_no_details_has_the_same_values_each_time(evidence):
    pipeline = build(device_detection(), element())
    first, second = [
        process(pipeline, evidence).get(c.DEFAULT_ELEMENT_DATA_KEY)
        for _ in range(2)]
    for name in PROPERTY_NAMES:
        assert first.get(name) is second.get(name), name


def test_the_request_headers_answer_beside_a_signature_passed_on():
    evidence = sign().evidence(extra={
        "query.signature": "s", "query.signature-input": TAGGED})
    flowdata = run(evidence)
    assert outcome(flowdata) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)


def test_a_posted_form_can_pass_a_signature_on():
    with Flask(__name__).test_request_context(
            "/", method="POST", data={
                "signature": "s", "signature-input": TAGGED}):
        evidence = webevidence(request)
    assert outcome(run(evidence)) == PASSED_ON


def test_only_the_status_of_a_signature_passed_on_has_a_value():
    data = run(forwarded(sign().evidence())).get(c.DEFAULT_ELEMENT_DATA_KEY)
    detail = ("The signature was not in the request headers, so this element "
              "did not check it.")
    unread = "The signature was not verified so the directory was not read"
    for name in PROPERTY_NAMES[2:]:
        value = data.get(name)
        assert value.has_value() is False, name
        assert value.no_value_message() == (
            unread if name == "AgentSignaturePurpose"
            else "No agent card available" if name in PROPERTY_NAMES[9:]
            else detail), name


def test_a_pipeline_with_no_device_detection_runs_the_element():
    logger = Recorder()
    pipeline = build(element(), logger=logger)
    flowdata = process(pipeline, sign().evidence())
    assert outcome(flowdata) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)
    assert "device" not in flowdata.data
    assert dict(flowdata.errors) == {}
    assert logger.warnings() == []


def test_device_detection_after_the_element_writes_one_warning():
    logger = Recorder()
    pipeline = build(element(), device_detection(), logger=logger)
    assert len(logger.warnings()) == 1
    assert "after" in logger.warnings()[0]
    # The element still gives its own properties, and Device Detection's
    # value stands.
    flowdata = process(pipeline, sign().evidence())
    assert outcome(flowdata) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)
    assert is_crawler(flowdata) is False


def test_a_logger_that_raises_leaves_the_pipeline_built():
    class Raising(Recorder):

        def log_internal(self, level, log):
            super().log_internal(level, log)
            raise RuntimeError("the logger failed")

    logger = Raising()
    pipeline = build(element(), device_detection(), logger=logger)
    assert len(logger.warnings()) == 1
    assert outcome(process(pipeline, sign().evidence())) == (
        c.STATUS_VERIFIED, c.REASON_VERIFIED)


def test_device_detection_before_the_element_writes_no_warning():
    logger = Recorder()
    build(device_detection(), element(), logger=logger)
    assert logger.warnings() == []


def test_a_value_set_in_one_request_does_not_reach_the_next():
    pipeline = build(device_detection(), element())
    assert is_crawler(process(pipeline, sign().evidence())) is True
    assert is_crawler(process(pipeline, {})) is False


# A pipeline the default builder makes, as the readme shows, which adds the
# JSON bundler and the JavaScript builder that write every value as JSON.

def default_pipeline(**settings):
    return PipelineBuilder() \
        .add(device_detection()) \
        .add(element(**settings)) \
        .build()


def expired_request():
    return sign(created=CREATED_SECONDS - 100,
                expires=CREATED_SECONDS - 90).evidence()


@pytest.mark.parametrize("make, settings, status, reason", [
    pytest.param(lambda: {"header.host": "example.com"}, {},
                 c.STATUS_ABSENT, c.REASON_NO_SIGNATURE, id="absent"),
    pytest.param(lambda: sign().evidence(), {}, c.STATUS_VERIFIED,
                 c.REASON_VERIFIED, id="verified"),
    pytest.param(lambda: corrupt(sign()).evidence(), {}, c.STATUS_INVALID,
                 c.REASON_SIGNATURE_MISMATCH, id="invalid"),
    pytest.param(expired_request, {}, c.STATUS_INVALID, c.REASON_EXPIRED,
                 id="expired"),
    pytest.param(lambda: sign(tag="other").evidence(), {}, c.STATUS_INVALID,
                 c.REASON_TAG_MISMATCH, id="another-tag"),
    pytest.param(no_agent_request, {}, c.STATUS_UNVERIFIED,
                 c.REASON_NO_AGENT, id="unverified"),
    pytest.param(timeout_request,
                 {"wait_budget_seconds": SHORT_WAIT_SECONDS},
                 c.STATUS_TIMEOUT, c.REASON_DIRECTORY_PENDING, id="timeout"),
])
def test_every_outcome_runs_in_a_pipeline_the_default_builder_makes(
        make, settings, status, reason):
    flowdata = process(default_pipeline(**settings), make())
    assert outcome(flowdata) == (status, reason)
    assert dict(flowdata.errors) == {}
    written = flowdata.jsonbundler.json["agent-signature"]
    assert written["agentsignature"] == status
    assert json.loads(json.dumps(flowdata.jsonbundler.json)) == \
        flowdata.jsonbundler.json
    assert flowdata.javascriptbuilder.javascript


def test_the_default_builder_writes_the_times_as_dotnet_does():
    flowdata = process(default_pipeline(), sign().evidence())
    written = flowdata.jsonbundler.json["agent-signature"]
    # The .NET JSON builder writes a point in time in ISO 8601 form.
    assert written["agentsignaturecreated"] == "2025-01-01T00:00:00+00:00"
    assert written["agentsignatureexpires"] == "2124-12-08T00:00:00+00:00"
    # The property itself keeps its type.
    data = flowdata.get("agent-signature")
    assert isinstance(data.agentsignaturecreated.value(), datetime)


# Parity with the .NET element, run in a pipeline.

@pytest.fixture(scope="module")
def parity_pipelines():
    slow = threading.Event()
    made = {}

    def pipeline(settings):
        key = json.dumps(settings, sort_keys=True)
        if key not in made:
            timer = ManualTimer()
            made[key] = build(device_detection(), AgentSignatureElement(
                http_client=parity_http_client(slow, timer),
                wait_budget_seconds=PARITY_WAIT_SECONDS,
                clock=Clock(NOW_SECONDS), timer=timer, **settings))
        return made[key]

    yield pipeline
    slow.set()


def as_reference(flowdata):
    """Every value the element gives, in the form of the parity cases."""
    data = flowdata.get(c.DEFAULT_ELEMENT_DATA_KEY)
    written = {}
    for name in PARITY_NAMES:
        value = data.get(PARITY_NAMES[name])
        if name in ("status", "reason"):
            written[name] = value.value()
        elif not value.has_value():
            written[name] = {"noValue": value.no_value_message()}
        elif name in ("created", "expires"):
            written[name] = {"value": int(value.value().timestamp())}
        else:
            written[name] = {"value": value.value()}
    written["iscrawler"] = is_crawler(flowdata)
    return written


@pytest.mark.parametrize(
    "case", [pytest.param(case, id=case["id"]) for case in PARITY_CASES])
def test_every_value_matches_the_reference_element(parity_pipelines, case):
    flowdata = process(parity_pipelines(case.get("settings", {})),
                       case["evidence"])
    assert as_reference(flowdata) == case["expected"]
    assert dict(flowdata.errors) == {}


def test_the_parity_cases_hold_the_corpus_and_both_answers():
    ids = [case["id"] for case in PARITY_CASES]
    assert len(ids) == 83
    assert len([case for case in PARITY_CASES
                if "settings" not in case]) == 79
    assert len([i for i in ids if i.startswith("agent-signature-")]) == 13
    answers = {case["expected"]["iscrawler"] for case in PARITY_CASES}
    assert answers == {True, False}
