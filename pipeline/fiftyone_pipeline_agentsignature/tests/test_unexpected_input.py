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
Everything in a request, and everything at the addresses it names, is
written by whoever sent it. Each request here carries something no agent
would send, in its headers, in a key directory or in an agent card, and
each gives an outcome, at the evaluator and in a pipeline the default
builder makes, with no exception and no error.
"""

import base64
import json

import pytest

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

from fiftyone_pipeline_agentsignature import (
    AgentSignatureConfiguration,
    AgentSignatureElement,
    AgentSignatureEvaluator,
)
from fiftyone_pipeline_agentsignature import constants as c

from .signing import (
    AGENT_DIRECTORY_URL,
    AGENT_ORIGIN,
    ED25519_TEST_KEY,
    ED25519_THUMBPRINT,
    NOW_SECONDS,
    public_part,
    sign,
)
from .stub_http import Clock, ManualTimer, Route, StubHttpClient
from .test_element import device_detection

STATUSES = (c.STATUS_ABSENT, c.STATUS_INVALID, c.STATUS_UNVERIFIED,
            c.STATUS_TIMEOUT, c.STATUS_VERIFIED)
CARD_URL = AGENT_ORIGIN + "/card"
JWKS_URL = AGENT_ORIGIN + "/jwks.json"
MEGABYTE = 1024 * 1024
PUBLIC_KEY = public_part(ED25519_TEST_KEY)
INLINE_PREFIX = "data:application/http-message-signatures-directory+json;"


def deep(depth):
    return "[" * depth + "]" * depth


def directory(**key_members):
    return json.dumps({"keys": [dict(PUBLIC_KEY, **key_members)]})


# Header values no agent would send, each under each of the three headers
# in place of a signed request's own.
GARBAGE = {
    "empty": "",
    "spaces": "   ",
    "nul": "sig1=\x00",
    "control": "\x01\x02\x7f",
    "latin-1": "sig1=\xe9\xff",
    "emoji": "sig1=\"\U0001f600\"",
    "surrogate": "sig1=\udcff",
    "surrogate-in-string": 'sig1="\ud800"',
    "unclosed-list": "sig1=(",
    "deep-lists": "sig1=" + "(" * 10000,
    "unclosed-string": 'sig1="abc',
    "bad-base64": "sig1=:abc!:",
    "base64-one-over": "sig1=:abcde:",
    "huge-integer": "sig1=();created=" + "9" * 1000,
    "huge-decimal": "sig1=();created=" + "9" * 20 + ".5",
    "many-members": ", ".join("m%d=1" % i for i in range(100000)),
    "many-parameters": "sig1=()" + "".join(
        ";p%d=1" % i for i in range(100000)),
    "many-inner-items": "sig1=(" + " ".join(
        '"h%d"' % i for i in range(100000)) + ")",
    "huge-byte-sequence": "sig1=:" + "A" * MEGABYTE + ":",
    "huge-string": 'sig1="' + "a" * MEGABYTE + '"',
    "repeated-key": "sig1=1, " * 50000 + "sig1=2",
}

HEADERS = ("header.signature", "header.signature-input",
           "header.signature-agent", "header.host", "header.protocol")


def garbage_cases():
    for header in HEADERS:
        for name, value in GARBAGE.items():
            yield pytest.param(
                dict(sign().evidence(), **{header: value}), {},
                id=header.split(".")[1] + "-" + name)


def other_cases():
    signed = sign().evidence()
    yield pytest.param({"header.signature": 123,
                        "header.signature-input": b"\xff\xfe"}, {},
                       id="values-that-are-not-text")
    yield pytest.param(dict(signed, **{"header.host": None}), {},
                       id="host-none")
    yield pytest.param(dict(signed, **{"header.host": "\udcff" * 1000}), {},
                       id="host-surrogates")
    yield pytest.param(dict(signed, **{"server.request-path": "\udcff"}), {},
                       id="path-surrogate")
    long_path = sign(extra_components=[('"@path"', "/" + "a" * MEGABYTE)])
    yield pytest.param(long_path.evidence(extra={
        "server.request-path": "/" + "a" * MEGABYTE}), {},
        id="base-over-the-limit")
    many_keys = sign(extra_components=[
        ('"signature-agent";key="k%d"' % i, '"x"') for i in range(2000)])
    yield pytest.param(many_keys.evidence(extra={
        "header.signature-agent": ", ".join(
            ['agent1="' + AGENT_ORIGIN + '"'] +
            ['k%d="x"' % i for i in range(2000)])}), {},
        id="many-covered-members")
    yield pytest.param(
        {k.replace("header.", "query."): v for k, v in signed.items()},
        {"trust_forwarded_evidence": True}, id="forwarded-and-trusted")


@pytest.mark.parametrize("evidence, settings",
                         list(garbage_cases()) + list(other_cases()))
def test_unexpected_headers_give_an_outcome(evidence, settings):
    check(evidence, settings)


# Key directories no agent would publish, fetched and carried inline.

DIRECTORIES = {
    "not-utf-8": b"\xff\xfe{\"keys\":[]}",
    "not-json": b"{\"keys\":",
    "json-null": b"null",
    "keys-not-a-list": b'{"keys": {"kty": "OKP"}}',
    "keys-of-numbers": b'{"keys": [1, 2, 3]}',
    "kty-a-number": b'{"keys": [{"kty": 1, "x": "a"}]}',
    "x-a-list": json.dumps({"keys": [dict(PUBLIC_KEY, x=["a"])]}).encode(),
    "x-surrogate": b'{"keys":[{"kty":"OKP","crv":"Ed25519","x":"\\ud800"}]}',
    "kid-surrogate": b'{"keys":[{"kty":"OKP","crv":"Ed25519","kid":"\\udfff",'
                     b'"x":"JrQLj5P_89iXES9-vFgrIy29clF9CC_oPPsw3c5D0bs"}]}',
    "purpose-surrogate": json.dumps(
        {"keys": [PUBLIC_KEY], "purpose": "x"}).replace(
            '"x"', '"\\udc00"').encode(),
    "nbf-overflows": directory().replace(
        '"kty"', '"nbf": 1e999, "kty"').encode(),
    "exp-overflows": directory().replace(
        '"kty"', '"exp": -1e999, "kty"').encode(),
    "nbf-many-digits": directory().replace(
        '"kty"', '"nbf": ' + "9" * 5000 + ', "kty"').encode(),
    "exp-text-many-digits": directory(exp="9" * 5000).encode(),
    "nbf-wrong-type": directory(nbf={"a": 1}).encode(),
    "nested-deeply": ('{"keys": ' + deep(100000) + "}").encode(),
    "x-not-base64": directory(x="!!!").encode(),
    "x-not-ascii": directory(x="éé").encode(),
    "rsa-huge-exponent": json.dumps({"keys": [{
        "kty": "RSA", "n": "AQAB" * 10, "e": "A" * 40000}]}).encode(),
    "ec-off-the-curve": json.dumps({"keys": [{
        "kty": "EC", "crv": "P-256", "x": "AA", "y": "AA"}]}).encode(),
    "many-keys": json.dumps({"keys": [dict(PUBLIC_KEY, x="k%d" % i)
                                      for i in range(5000)]}).encode(),
    "purpose-long": json.dumps(
        {"keys": [PUBLIC_KEY], "purpose": "p" * 100000}).encode(),
    "purpose-control": json.dumps(
        {"keys": [PUBLIC_KEY], "purpose": "a\x00b\x1b[31m"}).encode(),
}


def fetched_cases():
    for name, body in DIRECTORIES.items():
        yield pytest.param(body, id=name)


@pytest.mark.parametrize("body", list(fetched_cases()))
def test_unexpected_fetched_directories_give_an_outcome(body):
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, Route(body))
    check(sign().evidence(), {}, http)


@pytest.mark.parametrize("body", list(fetched_cases()))
def test_unexpected_inline_directories_give_an_outcome(body):
    member = '"' + INLINE_PREFIX + "base64," + \
        base64.b64encode(body).decode("ascii") + '"'
    signed = sign(agent=None, extra_components=[
        ('"signature-agent";key="agent1"', member)])
    evidence = signed.evidence(
        extra={"header.signature-agent": "agent1=" + member})
    check(evidence, {"allow_inline_directory": True})


@pytest.mark.parametrize("body", [
    pytest.param(b"\xff", id="not-utf-8"),
    pytest.param(b"%FF%FE%00", id="percent-escapes"),
    pytest.param(b"{", id="not-json"),
])
def test_unexpected_inline_directories_without_base64_give_an_outcome(body):
    member = '"' + INLINE_PREFIX[:-1] + "," + body.decode("latin-1") + '"'
    evidence = sign().evidence(
        extra={"header.signature-agent": "agent1=" + member})
    check(evidence, {"allow_inline_directory": True})


# Agent cards no agent would publish.

def card(**members):
    document = {"client_id": CARD_URL, "jwks_uri": JWKS_URL}
    document.update(members)
    return json.dumps(document)


CARDS = {
    "client-id-a-number": card(client_id=1),
    "jwks-text": card(jwks_uri=None, jwks="keys"),
    "jwks-keys-wrong": card(jwks_uri=None, jwks={"keys": "x"}),
    "jwks-uri-a-list": card(jwks_uri=[JWKS_URL]),
    "jwks-uri-private": card(jwks_uri="https://127.0.0.1/keys"),
    "web-bot-auth-a-list": card(web_bot_auth=["purpose"]),
    "name-long": card(client_name="n" * 100000),
    "name-control": card(client_name="agent\r\nSet-Cookie: x"),
    "token-a-number": card(web_bot_auth={"rfc9309-product-token": 7}),
    "purpose-surrogate": card(web_bot_auth={"purpose": "x"}).replace(
        '"x"', '"\\ud801"'),
    "contacts-mixed": card(contacts=[1, None, "a", {"b": 2}]),
    "nested-deeply": '{"client_id": ' + deep(100000) + "}",
}


@pytest.mark.parametrize("body", [
    pytest.param(body, id=name) for name, body in CARDS.items()])
def test_unexpected_agent_cards_give_an_outcome(body):
    http = StubHttpClient()
    http.add(CARD_URL, Route(body, media_type="application/json"))
    http.add(JWKS_URL, Route(directory(), media_type="application/json"))
    signed = sign(agent=CARD_URL, agent_header_parameters=';type="cimd"',
                  agent_signed_parameters=';type="cimd"')
    check(signed.evidence(), {}, http)


def test_a_card_with_a_name_too_long_or_with_controls_gives_no_name():
    for body in (CARDS["name-long"], CARDS["name-control"]):
        http = StubHttpClient()
        http.add(CARD_URL, Route(body, media_type="application/json"))
        http.add(JWKS_URL, Route(directory(), media_type="application/json"))
        signed = sign(agent=CARD_URL, agent_header_parameters=';type="cimd"',
                      agent_signed_parameters=';type="cimd"')
        result = evaluator({}, http).evaluate(signed.evidence())
        assert result.status == c.STATUS_VERIFIED
        assert result.name is None
        assert result.card_url == CARD_URL


def test_a_key_with_a_time_that_overflows_is_read_without_that_time():
    http = StubHttpClient().add(
        AGENT_DIRECTORY_URL, Route(DIRECTORIES["nbf-overflows"]))
    result = evaluator({}, http).evaluate(sign().evidence())
    assert result.status == c.STATUS_VERIFIED
    assert result.key_id == ED25519_THUMBPRINT


@pytest.mark.parametrize("depth, reason", [
    (63, c.REASON_VERIFIED), (64, c.REASON_DIRECTORY_UNAVAILABLE)])
def test_a_directory_is_read_to_64_levels(depth, reason):
    # The object that holds the arrays is a level of its own.
    body = '{"keys": [' + json.dumps(PUBLIC_KEY) + '], "x": ' + \
        deep(depth) + "}"
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, Route(body))
    result = evaluator({}, http).evaluate(sign().evidence())
    assert result.reason == reason


def test_a_directory_holding_half_a_surrogate_pair_is_not_read():
    http = StubHttpClient().add(
        AGENT_DIRECTORY_URL, Route(DIRECTORIES["kid-surrogate"]))
    result = evaluator({}, http).evaluate(sign().evidence())
    assert (result.status, result.reason) == (
        c.STATUS_UNVERIFIED, c.REASON_DIRECTORY_UNAVAILABLE)


def evaluator(settings, http=None):
    if http is None:
        http = StubHttpClient().add(AGENT_DIRECTORY_URL, Route(directory()))
    return AgentSignatureEvaluator(AgentSignatureConfiguration(
        http_client=http, clock=Clock(NOW_SECONDS), timer=ManualTimer(),
        **settings))


def check(evidence, settings, http=None):
    """The request gives an outcome at the evaluator, and in a pipeline the
    default builder makes, with no exception and no error."""
    result = evaluator(settings, http).evaluate(evidence)
    assert result.status in STATUSES
    if http is None:
        http = StubHttpClient().add(AGENT_DIRECTORY_URL, Route(directory()))
    pipeline = PipelineBuilder() \
        .add(device_detection()) \
        .add(AgentSignatureElement(
            http_client=http, clock=Clock(NOW_SECONDS), timer=ManualTimer(),
            **settings)) \
        .build()
    flowdata = pipeline.create_flowdata()
    flowdata.evidence.add_from_dict(evidence)
    flowdata.process()
    assert dict(flowdata.errors) == {}
    assert flowdata.get("agent-signature").get("AgentSignature").value() \
        == result.status
    json.dumps(flowdata.jsonbundler.json)
