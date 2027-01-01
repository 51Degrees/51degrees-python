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
What the element's processing works out for a request, being its status,
reason and values, and whether the request carries a Web Bot Auth signature.
"""

import base64
import json
import logging
import re
import threading
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from fiftyone_pipeline_agentsignature import (
    AgentSignatureConfiguration,
    AgentSignatureEvaluator,
)
from fiftyone_pipeline_agentsignature import constants as c
from fiftyone_pipeline_agentsignature.directory import (
    WaitAllowance, WaitBudget)
from fiftyone_pipeline_agentsignature import evaluator as evaluator_module
from fiftyone_pipeline_agentsignature.messages import Messages
from fiftyone_pipeline_agentsignature.structured_field import (
    parse_dictionary)

from .signing import (
    AGENT_DIRECTORY_URL,
    AGENT_ORIGIN,
    CREATED_SECONDS,
    ED25519_TEST_KEY,
    ED25519_THUMBPRINT,
    EXPIRES_SECONDS,
    NOW_SECONDS,
    b64url_encode,
    corrupt,
    directory_json,
    merge,
    public_part,
    rsa_jwk,
    rsa_private_key,
    sign,
    sign_bytes,
)
from .parity import PARITY_CASES, PARITY_WAIT_SECONDS, parity_http_client
from .stub_http import Clock, ManualTimer, Route, StubHttpClient, wait_until

LONG_WAIT_SECONDS = 5
SHORT_WAIT_SECONDS = 0.2
PLAIN = {"header.host": "example.com", "header.protocol": "https"}


def _evaluator(http=None, now=NOW_SECONDS, **options):
    if http is None:
        http = StubHttpClient().add_directory(
            AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY))
    options.setdefault("wait_budget_seconds", LONG_WAIT_SECONDS)
    options.setdefault("timer", ManualTimer())
    return AgentSignatureEvaluator(AgentSignatureConfiguration(
        http_client=http, clock=Clock(now), **options))


def _outcome(result):
    return result.status, result.reason


# The configuration.

def test_defaults_are_the_reference_defaults():
    configuration = AgentSignatureConfiguration()
    assert configuration.cache_size == 1000
    assert configuration.cache_lifetime_seconds == 24 * 60 * 60
    assert configuration.negative_cache_lifetime_seconds == 5 * 60
    assert configuration.wait_budget_seconds == 0.35
    assert configuration.fetch_timeout_seconds == 5
    assert configuration.clock_skew_seconds == 60
    assert configuration.max_lifetime_seconds == 0
    assert configuration.allow_legacy_signature_agent is True
    assert configuration.allow_inline_directory is False
    assert configuration.trust_forwarded_evidence is False
    assert configuration.max_response_bytes == 256 * 1024
    assert c.DEFAULT_CONCURRENCY == 64
    assert configuration.concurrency == 64


@pytest.mark.parametrize("name", [
    "cache_lifetime_seconds",
    "negative_cache_lifetime_seconds",
    "wait_budget_seconds",
    "fetch_timeout_seconds",
    "clock_skew_seconds",
    "max_lifetime_seconds",
])
@pytest.mark.parametrize("value", [
    -1, 365 * 24 * 60 * 60 + 1, float("nan"), float("inf"), "60",
    None])
def test_a_period_out_of_range_is_refused(name, value):
    with pytest.raises(ValueError):
        AgentSignatureConfiguration(**{name: value})


@pytest.mark.parametrize(
    "name", ["cache_size", "max_response_bytes", "concurrency"])
def test_a_size_below_one_is_refused(name):
    with pytest.raises(ValueError):
        AgentSignatureConfiguration(**{name: 0})


# The time the requests of one evaluator share for waiting.

def test_the_shared_time_is_given_back_at_a_tenth_of_the_time_passing():
    timer = ManualTimer()
    allowance = WaitAllowance(timer, 2)
    for _ in range(3):
        budget = WaitBudget(timer, 2, allowance)
        assert budget.remaining() == 2
        timer.advance(2)
        budget.end()
    # Six seconds were taken, and 0.6 given back meanwhile.
    assert WaitBudget(timer, 2, allowance).remaining() == 2
    assert WaitBudget(timer, 2, allowance).remaining() == 0
    timer.advance(13)
    assert WaitBudget(timer, 2, allowance).remaining() == 0
    timer.advance(2)
    assert WaitBudget(timer, 2, allowance).remaining() == 2


def test_a_request_gives_back_the_time_it_did_not_wait():
    timer = ManualTimer()
    allowance = WaitAllowance(timer, 1)
    for _ in range(20):
        budget = WaitBudget(timer, 1, allowance)
        assert budget.remaining() == 1
        budget.end()
        budget.end()
    # One that waits for nothing takes nothing.
    WaitBudget(timer, 1, allowance).end()
    assert [WaitBudget(timer, 1, allowance).remaining()
            for _ in range(4)] == [1, 1, 1, 0]


# A request with no signature.

def test_request_with_no_signature_is_absent_and_says_why_for_each_value():
    http = StubHttpClient()
    result = _evaluator(http).evaluate(PLAIN)
    assert _outcome(result) == (c.STATUS_ABSENT, c.REASON_NO_SIGNATURE)
    assert result.web_bot_auth is False
    values = result.properties()
    assert len(values) == 12
    for name in (c.PROPERTY_AGENT, c.PROPERTY_KEY_ID, c.PROPERTY_ALGORITHM,
                 c.PROPERTY_CREATED, c.PROPERTY_EXPIRES, c.PROPERTY_NONCE):
        assert values[name] == (False, Messages.NO_VALUE_DETAIL_ABSENT)
    assert values[c.PROPERTY_PURPOSE] == (
        False, Messages.NO_VALUE_PURPOSE_NOT_READ)
    for name in (c.PROPERTY_NAME, c.PROPERTY_PRODUCT_TOKEN,
                 c.PROPERTY_CARD_URL):
        assert values[name] == (False, Messages.NO_VALUE_NO_CARD)
    assert http.call_count == 0


def test_requests_with_no_signature_share_one_answer():
    evaluator = _evaluator()
    assert evaluator.evaluate(PLAIN) is evaluator.evaluate({})


# Malformed headers.

GOOD = sign()


@pytest.mark.parametrize("signature,signature_input", [
    pytest.param(GOOD.signature,
                 'sig1=("@authority");created=1735689600;keyid="unclosed',
                 id="unbalanced quotes"),
    pytest.param(GOOD.signature, 'sig1=("@authority"',
                 id="missing closing parenthesis"),
    pytest.param(GOOD.signature.replace(":", ""), GOOD.signature_input,
                 id="signature without its colons"),
    pytest.param(GOOD.signature[:6] + GOOD.signature[8:],
                 GOOD.signature_input, id="signature two characters short"),
    pytest.param(GOOD.signature + ", sig9=:AQID:", GOOD.signature_input,
                 id="label only in Signature"),
    pytest.param(GOOD.signature,
                 GOOD.signature_input + ', sig9=("@authority")',
                 id="label only in Signature-Input"),
    pytest.param(GOOD.signature, None, id="Signature alone"),
    pytest.param(None, GOOD.signature_input, id="Signature-Input alone"),
])
def test_malformed_headers_read_malformed(signature, signature_input):
    evidence = dict(PLAIN)
    if signature is not None:
        evidence["header.signature"] = signature
    if signature_input is not None:
        evidence["header.signature-input"] = signature_input
    result = _evaluator().evaluate(evidence)
    assert _outcome(result) == (c.STATUS_INVALID, c.REASON_MALFORMED)


# Whether a request carries a Web Bot Auth signature, for each case of the
# specification's rule.

def _held_http(timer=None):
    http = StubHttpClient(timer).add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY))
    http.hold()
    return http


@pytest.mark.parametrize("outcome", [
    c.STATUS_INVALID, c.STATUS_UNVERIFIED, c.STATUS_TIMEOUT,
    c.STATUS_VERIFIED])
def test_every_outcome_of_a_tagged_signature_counts(outcome):
    timer = ManualTimer()
    http = StubHttpClient(timer).add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY))
    signed = GOOD
    if outcome == c.STATUS_INVALID:
        signed = sign(expires=CREATED_SECONDS + 10)
    elif outcome == c.STATUS_UNVERIFIED:
        http.add_directory(AGENT_DIRECTORY_URL, "", status=500)
    elif outcome == c.STATUS_TIMEOUT:
        http.hold()
    try:
        result = _evaluator(
            http, timer=timer, wait_budget_seconds=SHORT_WAIT_SECONDS) \
            .evaluate(signed.evidence())
    finally:
        http.release()
    assert result.status == outcome
    assert result.web_bot_auth is True


def _without(evidence, *keys):
    return {k: v for k, v in evidence.items() if k not in keys}


NOT_WEB_BOT_AUTH = {
    "Signature alone": _without(
        GOOD.evidence(), "header.signature-input", "header.signature-agent"),
    "Signature-Input alone": _without(
        GOOD.evidence(), "header.signature", "header.signature-agent"),
    "Signature-Agent alone": _without(
        GOOD.evidence(), "header.signature", "header.signature-input"),
    "another tag": sign(tag="other").evidence(),
    "no tag": sign(tag=None).evidence(),
    "unreadable Signature-Input": GOOD.evidence(extra={
        "header.signature-input": GOOD.signature_input + ",("}),
    "tagged label not in Signature": GOOD.evidence(extra={
        "header.signature": GOOD.signature.replace("sig1=", "sig2=")}),
    "tagged bare item": GOOD.evidence(extra={
        "header.signature-input": 'sig1=?1;tag="web-bot-auth"'}),
    "untagged inner list": GOOD.evidence(extra={
        "header.signature-input": 'sig1=("@authority");created=1'}),
    "boolean Signature": GOOD.evidence(extra={
        "header.signature": "sig1=?1"}),
    "token Signature": GOOD.evidence(extra={
        "header.signature": "sig1=abc"}),
    "no headers": dict(PLAIN),
}


@pytest.mark.parametrize("name", list(NOT_WEB_BOT_AUTH))
def test_a_request_without_a_tagged_signature_does_not_count(name):
    result = _evaluator().evaluate(NOT_WEB_BOT_AUTH[name])
    assert result.web_bot_auth is False


@pytest.mark.parametrize("name,evidence,outcome", [
    ("tagged inner list", GOOD.evidence(extra={
        "header.signature-input":
            'sig1=("@authority");created=1;tag="web-bot-auth"'}),
     (c.STATUS_INVALID, c.REASON_MISSING_PARAMETER)),
    ("unreadable Signature-Agent", GOOD.evidence(extra={
        "header.signature-agent": "("}),
     (c.STATUS_INVALID, c.REASON_MALFORMED)),
    ("no Signature-Agent", _without(GOOD.evidence(), "header.signature-agent"),
     (c.STATUS_UNVERIFIED, c.REASON_NO_AGENT)),
    ("a tagged pair and a Signature member with no input", GOOD.evidence(
        extra={"header.signature": GOOD.signature + ", sig9=:AQID:"}),
     (c.STATUS_INVALID, c.REASON_MALFORMED)),
    ("repeated component", sign(extra_components=[
        ('"@authority"', "example.com")]).evidence(),
     (c.STATUS_INVALID, c.REASON_MALFORMED)),
])
def test_a_tagged_signature_counts_whatever_else_is_wrong(
        name, evidence, outcome):
    result = _evaluator().evaluate(evidence)
    assert _outcome(result) == outcome
    assert result.web_bot_auth is True


@pytest.mark.parametrize("components,outcome", [
    (1000, (c.STATUS_VERIFIED, c.REASON_VERIFIED)),
    (3000, (c.STATUS_UNVERIFIED, c.REASON_BASE_TOO_LARGE)),
])
def test_a_base_over_the_limit_is_not_checked_and_counts(
        components, outcome):
    signed = sign(extra_components=[
        ('"host";x=' + str(i), "example.com") for i in range(components)])
    result = _evaluator().evaluate(signed.evidence())
    assert _outcome(result) == outcome
    assert result.web_bot_auth is True


def test_a_base_over_the_limit_says_the_signature_did_not_carry_a_value():
    signed = sign(extra_components=[
        ('"host";x=' + str(i), "example.com") for i in range(3000)])
    result = _evaluator().evaluate(signed.evidence())
    assert result.properties()[c.PROPERTY_NONCE] == (
        False, "The signature did not carry this information")


def test_a_repeated_component_says_the_headers_could_not_be_read():
    signed = sign(extra_components=[('"@authority"', "example.com")])
    result = _evaluator().evaluate(signed.evidence())
    assert result.properties()[c.PROPERTY_NONCE] == (
        False, "The signature headers could not be read")


def test_a_forwarded_signature_counts_when_forwarded_evidence_is_trusted():
    evidence = {k.replace("header.", "query."): v
                for k, v in GOOD.evidence().items()}
    result = _evaluator(trust_forwarded_evidence=True).evaluate(evidence)
    assert _outcome(result) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)
    assert result.web_bot_auth is True
    untrusted = _evaluator().evaluate(evidence)
    assert _outcome(untrusted) == (
        c.STATUS_UNVERIFIED, c.REASON_FORWARDED_NOT_TRUSTED)
    assert untrusted.web_bot_auth is False


# RFC 9421 section 2.3 makes the signature parameters keyid, alg, nonce and
# tag Strings, and section 2.1.2 gives a component's key as a String, so
# each written as a token is not read. Each is checked as a string too, which
# is read.

@pytest.mark.parametrize("tokens,outcome,web_bot_auth", [
    pytest.param((), (c.STATUS_VERIFIED, c.REASON_VERIFIED), True,
                 id="strings"),
    pytest.param(("keyid",), (c.STATUS_INVALID, c.REASON_MISSING_PARAMETER),
                 True, id="keyid"),
    # A token is not the string web-bot-auth, so the signature is not
    # tagged, and the request does not count as Web Bot Auth.
    pytest.param(("tag",), (c.STATUS_INVALID, c.REASON_TAG_MISMATCH), False,
                 id="tag"),
    # A key that is not a string names no Signature-Agent member.
    pytest.param(("key",), (c.STATUS_UNVERIFIED, c.REASON_NO_AGENT), True,
                 id="key"),
])
def test_a_parameter_written_as_a_token_is_not_read(
        tokens, outcome, web_bot_auth):
    result = _evaluator().evaluate(sign(tokens=tokens).evidence())
    assert _outcome(result) == outcome
    assert result.web_bot_auth is web_bot_auth


@pytest.mark.parametrize("tokens", [
    pytest.param((), id="string"),
    pytest.param(("agent",), id="token"),
])
def test_a_signature_agent_member_written_as_a_token_is_read(tokens):
    # The Web Bot Auth examples write a member's value as a token, and its
    # signature covers the member as written.
    signed = sign(tokens=tokens)
    assert ('agent1="' in signed.signature_agent) is (tokens == ())
    result = _evaluator().evaluate(signed.evidence())
    assert _outcome(result) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)
    assert result.agent == AGENT_ORIGIN


def test_a_signature_agent_member_written_as_a_token_is_checked():
    # A token that is not an HTTPS address is refused, as the string is.
    for tokens in ((), ("agent",)):
        result = _evaluator().evaluate(sign(
            agent="http://signature-agent.test", tokens=tokens).evidence())
        assert _outcome(result) == (c.STATUS_INVALID, c.REASON_MALFORMED)


def test_a_nonce_written_as_a_token_is_not_read():
    as_string = _evaluator().evaluate(sign(nonce="a-nonce").evidence())
    assert as_string.nonce == "a-nonce"
    result = _evaluator().evaluate(
        sign(nonce="a-nonce", tokens=("nonce",)).evidence())
    assert _outcome(result) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)
    assert result.nonce is None


def test_an_algorithm_written_as_a_token_is_not_read():
    # An algorithm the key cannot use, which is refused as a string. As a
    # token it is absent, so the key's own algorithm is used.
    as_string = _evaluator().evaluate(
        sign(algorithm="rsa-pss-sha512").evidence())
    assert _outcome(as_string) == (
        c.STATUS_UNVERIFIED, c.REASON_UNSUPPORTED_ALGORITHM)
    result = _evaluator().evaluate(
        sign(algorithm="rsa-pss-sha512", tokens=("alg",)).evidence())
    assert _outcome(result) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)


@pytest.mark.parametrize("key", [
    pytest.param(";key=1", id="integer"),
    pytest.param(";key=?0", id="boolean"),
    pytest.param(";key", id="bare"),
    pytest.param(";key=:YWdlbnQx:", id="byte-sequence"),
])
def test_a_component_key_of_another_type_names_no_agent(key):
    # Only a String names a member, so a key of any other type names none.
    result = _evaluator().evaluate(sign(agent_key=key).evidence())
    assert _outcome(result) == (c.STATUS_UNVERIFIED, c.REASON_NO_AGENT)


@pytest.mark.parametrize("key,rebuilt", [
    pytest.param('"agent1"', '"https://agent.test"', id="string"),
    pytest.param("agent1", None, id="token"),
])
def test_a_component_key_written_as_a_token_cannot_be_rebuilt(key, rebuilt):
    component = parse_dictionary(
        'sig1=("signature-agent";key=' + key + ')')["sig1"].items[0]
    resolver = evaluator_module._ComponentResolver(
        lambda name: {"header.signature-agent":
                      'agent1="https://agent.test"'}.get(name), "header",
        None, False)
    assert resolver.resolve("signature-agent", component) == rebuilt


def test_several_directories_are_fetched_at_the_same_time():
    origins = ["https://agent-%d.test" % number for number in range(10)]
    routes = [Route(directory_json(ED25519_TEST_KEY), held=True)
              for _ in origins]
    http = StubHttpClient()
    for origin, route in zip(origins, routes):
        http.add(origin + "/.well-known/http-message-signatures-directory",
                 route)
    evaluator = _evaluator(http, wait_budget_seconds=0)
    try:
        for origin in origins:
            evaluator.evaluate(sign(agent=origin).evidence())
        assert wait_until(lambda: http.running == len(origins))
    finally:
        for route in routes:
            route.release()


def test_a_fetch_that_finds_the_queue_full_reads_directory_unavailable(
        caplog):
    # One thread and a cache of one, so one fetch runs, one waits, and the
    # queue is full.
    http = StubHttpClient()
    routes = [Route(directory_json(ED25519_TEST_KEY), held=True)
              for _ in range(3)]
    origins = ["https://%s.test" % name for name in ("one", "two", "three")]
    for origin, route in zip(origins, routes):
        http.add(origin + "/.well-known/http-message-signatures-directory",
                 route)
    evaluator = _evaluator(http, wait_budget_seconds=0, concurrency=1,
                           cache_size=1)
    caplog.set_level("DEBUG", logger=evaluator_module.LOGGER.name)
    try:
        outcomes = [_outcome(evaluator.evaluate(sign(agent=o).evidence()))
                    for o in origins]
        assert outcomes == [
            (c.STATUS_TIMEOUT, c.REASON_DIRECTORY_PENDING),
            (c.STATUS_TIMEOUT, c.REASON_DIRECTORY_PENDING),
            (c.STATUS_UNVERIFIED, c.REASON_DIRECTORY_UNAVAILABLE)]
        # The one that found no place was not tried, so it is no warning.
        assert [(record.levelname, origins[2] in record.getMessage())
                for record in caplog.records
                if "could not be read because" in record.getMessage()] == [
                    ("DEBUG", True)]
    finally:
        for route in routes:
            route.release()


def test_a_request_signed_with_an_rsa_key_shorter_than_2048_bits_is_invalid():
    # A key the element cannot read counts as a signature that did not
    # check out.
    private = rsa.generate_private_key(public_exponent=65537, key_size=1536)
    numbers = private.public_key().public_numbers()

    def encode(value):
        return base64.urlsafe_b64encode(value.to_bytes(
            (value.bit_length() + 7) // 8, "big")).decode().rstrip("=")

    http = StubHttpClient().add_directory(AGENT_DIRECTORY_URL, json.dumps(
        {"keys": [{"kty": "RSA", "kid": "rsa-1536", "n": encode(numbers.n),
                   "e": encode(numbers.e)}]}))
    signed = sign(key=private, key_id="rsa-1536", algorithm="rsa-pss-sha512")
    result = _evaluator(http).evaluate(signed.evidence())
    assert _outcome(result) == (c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH)


def test_an_rsa_key_with_an_exponent_outside_the_limits_is_not_used():
    # Both keys are in one directory, and each signature is good for its key.
    good = rsa_private_key(65537)
    other = rsa_private_key(2 ** 31 + 1)
    http = StubHttpClient().add_directory(AGENT_DIRECTORY_URL, json.dumps(
        {"keys": [rsa_jwk(other, "other"), rsa_jwk(good, "good")]}))
    evaluator = _evaluator(http)
    outcomes = [_outcome(evaluator.evaluate(sign(
        key=private, key_id=key_id, algorithm="rsa-pss-sha512").evidence()))
        for private, key_id in ((other, "other"), (good, "good"))]
    assert outcomes == [
        (c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH),
        (c.STATUS_VERIFIED, c.REASON_VERIFIED)]


class _WaitRecordingTimer(ManualTimer):

    """A timer whose every wait for a fetch runs out, moving the time on by
    the wait, and which records how long each wait was."""

    def __init__(self):
        super(_WaitRecordingTimer, self).__init__()
        self.waits = []

    def wait_for(self, future, seconds, stop_event=None):
        self.waits.append(seconds)
        self.now += seconds
        return future.done()


def _slow_agents_request(origins):
    signed = [sign(label="sig%d" % i, agent=origin, agent_label="agent%d" % i)
              for i, origin in enumerate(origins, 1)]
    evidence = merge(*signed).evidence()
    evidence["header.signature-agent"] = ", ".join(
        s.signature_agent for s in signed)
    return evidence


def test_a_request_waits_one_budget_in_all_for_its_signatures(caplog):
    origins = ["https://slow%d.test" % i for i in range(1, 4)]
    http = StubHttpClient()
    routes = [Route(directory_json(ED25519_TEST_KEY), held=True)
              for _ in origins]
    for origin, route in zip(origins, routes):
        http.add(origin + "/.well-known/http-message-signatures-directory",
                 route)
    timer = _WaitRecordingTimer()
    caplog.set_level("DEBUG", logger=evaluator_module.LOGGER.name)
    try:
        result = _evaluator(http, timer=timer, wait_budget_seconds=1.0) \
            .evaluate(_slow_agents_request(origins))
        assert _outcome(result) == (c.STATUS_TIMEOUT,
                                    c.REASON_DIRECTORY_PENDING)
        # Each signature named a slow agent, and the three waits share one
        # budget.
        assert len(timer.waits) == 3
        assert sum(timer.waits) == 1.0
        # The debug line gives the time this request waited for each.
        waited = [re.search(r"waited (\d+)ms", record.getMessage())
                  for record in caplog.records
                  if "had not been fetched" in record.getMessage()]
        assert [found and found.group(1) for found in waited] == [
            "1000", "0", "0"]
    finally:
        for route in routes:
            route.release()


# Verification.

def test_verified_signature_reports_its_values():
    result = _evaluator().evaluate(sign(nonce="a-nonce").evidence())
    assert _outcome(result) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)
    assert result.agent == AGENT_ORIGIN
    assert result.key_id == ED25519_THUMBPRINT
    assert result.algorithm == "ed25519"
    assert result.nonce == "a-nonce"
    assert result.created == datetime.fromtimestamp(
        CREATED_SECONDS, timezone.utc)
    assert result.expires == datetime.fromtimestamp(
        EXPIRES_SECONDS, timezone.utc)
    values = result.properties()
    assert values[c.PROPERTY_PURPOSE] == (
        False, Messages.NO_VALUE_PURPOSE_NOT_STATED)
    assert values[c.PROPERTY_STATUS] == (True, c.STATUS_VERIFIED)


def test_purpose_comes_from_the_directory():
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY,
                                            purpose="testing"))
    result = _evaluator(http).evaluate(GOOD.evidence())
    assert result.purpose == "testing"


@pytest.mark.parametrize("signed,host,outcome", [
    pytest.param(corrupt(GOOD), "example.com",
                 (c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH),
                 id="changed signature byte"),
    pytest.param(GOOD, "examp1e.com",
                 (c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH),
                 id="changed host"),
    pytest.param(sign(tag="some-other-purpose"), "example.com",
                 (c.STATUS_INVALID, c.REASON_TAG_MISMATCH),
                 id="other tag"),
    pytest.param(sign(key_id=None), "example.com",
                 (c.STATUS_INVALID, c.REASON_MISSING_PARAMETER),
                 id="missing key id"),
    pytest.param(sign(created=NOW_SECONDS + 600,
                      expires=NOW_SECONDS + 4200), "example.com",
                 (c.STATUS_INVALID, c.REASON_NOT_YET_VALID),
                 id="created beyond the skew"),
    pytest.param(sign(created=NOW_SECONDS + 59,
                      expires=NOW_SECONDS + 3600), "example.com",
                 (c.STATUS_VERIFIED, c.REASON_VERIFIED),
                 id="created within the skew"),
    pytest.param(sign(created=1700000000, expires=1700000600),
                 "example.com", (c.STATUS_INVALID, c.REASON_EXPIRED),
                 id="expired"),
    pytest.param(sign(created="999999999999999"), "example.com",
                 (c.STATUS_INVALID, c.REASON_MALFORMED),
                 id="created no time holds"),
    pytest.param(sign(created="-999999999999999"), "example.com",
                 (c.STATUS_INVALID, c.REASON_MALFORMED),
                 id="created before any time"),
    pytest.param(sign(expires="999999999999999"), "example.com",
                 (c.STATUS_INVALID, c.REASON_MALFORMED),
                 id="expires no time holds"),
    pytest.param(sign(cover_authority=False), "example.com",
                 (c.STATUS_INVALID, c.REASON_UNBOUND_SIGNATURE),
                 id="covers only the agent"),
    pytest.param(sign(extra_components=[
        ('"@target-uri"', "https://example.com/path/to/resource")]),
        "example.com",
        (c.STATUS_UNVERIFIED, c.REASON_COMPONENT_UNAVAILABLE),
        id="target URI with no request line"),
    pytest.param(sign(algorithm="rsa-pss-sha512"), "example.com",
                 (c.STATUS_UNVERIFIED, c.REASON_UNSUPPORTED_ALGORITHM),
                 id="algorithm the key does not have"),
    pytest.param(sign(algorithm=None), "example.com",
                 (c.STATUS_VERIFIED, c.REASON_VERIFIED),
                 id="algorithm from the key"),
    pytest.param(sign(key_id="test-key-ed25519"), "example.com",
                 (c.STATUS_VERIFIED, c.REASON_VERIFIED),
                 id="key id that is the kid"),
])
def test_outcome_of_a_signature(signed, host, outcome):
    result = _evaluator().evaluate(signed.evidence(host=host))
    assert _outcome(result) == outcome


def test_maximum_lifetime_is_kept_to():
    result = _evaluator(max_lifetime_seconds=3600).evaluate(GOOD.evidence())
    assert _outcome(result) == (c.STATUS_INVALID, c.REASON_EXPIRED)
    short = sign(expires=CREATED_SECONDS + 3600)
    assert _outcome(_evaluator(max_lifetime_seconds=3600).evaluate(
        short.evidence())) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)


@pytest.mark.parametrize("key,outcome", [
    ({"kty": "OKP", "crv": "Ed25519",
      "x": "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo"},
     (c.STATUS_INVALID, c.REASON_UNKNOWN_KEY)),
    (dict(public_part(ED25519_TEST_KEY), exp=CREATED_SECONDS - 3600),
     (c.STATUS_INVALID, c.REASON_KEY_EXPIRED)),
    (dict(public_part(ED25519_TEST_KEY), nbf=CREATED_SECONDS + 1),
     (c.STATUS_INVALID, c.REASON_KEY_EXPIRED)),
    ({"kty": "oct", "kid": ED25519_THUMBPRINT, "k": "c2hhcmVkLXNlY3JldA"},
     (c.STATUS_UNVERIFIED, c.REASON_UNSUPPORTED_ALGORITHM)),
    (dict(public_part(ED25519_TEST_KEY), alg="HS256"),
     (c.STATUS_UNVERIFIED, c.REASON_UNSUPPORTED_ALGORITHM)),
])
def test_outcome_of_the_key_the_directory_holds(key, outcome):
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, json.dumps({"keys": [key]}))
    result = _evaluator(http).evaluate(sign(algorithm=None).evidence())
    assert _outcome(result) == outcome
    assert result.web_bot_auth is True


@pytest.mark.parametrize("change", [
    {"crv": None}, {"crv": "ed25519"}, {"kty": "okp"}])
def test_a_key_not_named_as_its_rfc_does_reads_signature_mismatch(change):
    key = {name: value for name, value in dict(
        public_part(ED25519_TEST_KEY), **change).items() if value is not None}
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, json.dumps({"keys": [key]}))
    result = _evaluator(http).evaluate(
        sign(key_id="test-key-ed25519").evidence())
    assert _outcome(result) == (
        c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH)
    assert result.algorithm == "ed25519"


@pytest.mark.parametrize("zeros,outcome", [
    (0, (c.STATUS_VERIFIED, c.REASON_VERIFIED)),
    (1, (c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH)),
])
def test_a_p_256_coordinate_over_32_bytes_reads_signature_mismatch(
        zeros, outcome):
    private = ec.generate_private_key(ec.SECP256R1())
    numbers = private.public_key().public_numbers()
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, json.dumps({"keys": [{
            "kty": "EC", "crv": "P-256", "kid": "ec",
            "x": b64url_encode(
                bytes(zeros) + numbers.x.to_bytes(32, "big")),
            "y": b64url_encode(numbers.y.to_bytes(32, "big"))}]}))
    result = _evaluator(http).evaluate(sign(
        key=private, key_id="ec", algorithm="ecdsa-p256-sha256").evidence())
    assert _outcome(result) == outcome


@pytest.mark.parametrize("algorithm", [None, "ecdsa-p256-sha256"])
@pytest.mark.parametrize("curve,outcome", [
    ("P-256", (c.STATUS_VERIFIED, c.REASON_VERIFIED)),
    ("p-256", (c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH)),
    ("P-384", (c.STATUS_UNVERIFIED, c.REASON_UNSUPPORTED_ALGORITHM)),
])
def test_an_ec_curve_in_another_case_reads_signature_mismatch(
        curve, outcome, algorithm):
    private = ec.generate_private_key(ec.SECP256R1())
    numbers = private.public_key().public_numbers()
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, json.dumps({"keys": [{
            "kty": "EC", "crv": curve, "kid": "ec",
            "x": b64url_encode(numbers.x.to_bytes(32, "big")),
            "y": b64url_encode(numbers.y.to_bytes(32, "big"))}]}))
    result = _evaluator(http).evaluate(sign(
        key=private, key_id="ec", algorithm=algorithm).evidence())
    assert _outcome(result) == outcome


def test_key_times_in_milliseconds_are_read_as_seconds():
    now = 1767225600
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, json.dumps({"keys": [dict(
            public_part(ED25519_TEST_KEY), nbf=1743465600000)]}))
    result = _evaluator(http, now=now).evaluate(
        sign(created=now - 10).evidence())
    assert _outcome(result) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)


def test_signature_naming_no_agent_is_unverified_without_a_fetch():
    http = StubHttpClient()
    result = _evaluator(http).evaluate(sign(agent=None).evidence())
    assert _outcome(result) == (c.STATUS_UNVERIFIED, c.REASON_NO_AGENT)
    assert result.properties()[c.PROPERTY_AGENT] == (
        False, Messages.NO_VALUE_DETAIL_NO_AGENT)
    assert http.call_count == 0


@pytest.mark.parametrize("status", [203, 206, 500])
def test_directory_that_cannot_be_had_is_directory_unavailable(status):
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY), status=status)
    result = _evaluator(http).evaluate(GOOD.evidence())
    assert _outcome(result) == (
        c.STATUS_UNVERIFIED, c.REASON_DIRECTORY_UNAVAILABLE)


@pytest.mark.parametrize("length,outcome", [
    (1024, (c.STATUS_VERIFIED, c.REASON_VERIFIED)),
    (c.MAX_SIGNATURE_BASE_BYTES + 1,
     (c.STATUS_UNVERIFIED, c.REASON_DIRECTORY_UNAVAILABLE)),
])
def test_a_directory_signed_over_no_component_is_used_within_the_limit(
        length, outcome):
    # The "@signature-params" line is the whole base, and has the length
    # given.
    start = ('"@signature-params": ();keyid="' + ED25519_THUMBPRINT +
             '";tag="http-message-signatures-directory";nonce="')
    base = start + "a" * (length - len(start) - 1) + '"'
    signature = base64.b64encode(
        sign_bytes(ED25519_TEST_KEY, base.encode("ascii"))).decode()
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY), headers={
            "Signature-Input": "sig1=" + base.split(": ", 1)[1],
            "Signature": "sig1=:" + signature + ":"})
    assert _outcome(_evaluator(http).evaluate(GOOD.evidence())) == outcome


def _shared_secret_lines(caplog, key_ids, algorithm=None):
    """The level and key id of each line logged, in order, where a request
    names each of these and the directory holds a shared secret for it."""
    http = StubHttpClient().add_directory(AGENT_DIRECTORY_URL, json.dumps(
        {"keys": [{"kty": "oct", "kid": key_id}
                  for key_id in dict.fromkeys(key_ids)]}))
    evaluator = _evaluator(http)
    caplog.set_level("DEBUG", logger=evaluator_module.LOGGER.name)
    for key_id in key_ids:
        written = key_id.replace("\\", "\\\\")
        result = evaluator.evaluate(
            sign(key_id=written, algorithm=algorithm).evidence())
        assert _outcome(result) == (
            c.STATUS_UNVERIFIED, c.REASON_UNSUPPORTED_ALGORITHM)
    return [(record.levelname, re.search(
        "using key id '(.*?)'", record.getMessage()).group(1))
        for record in caplog.records
        if "shared secret algorithm 'hmac-sha256'" in record.getMessage()]


@pytest.mark.parametrize("algorithm", [None, "hmac-sha256"])
def test_a_shared_secret_is_warned_of_once_for_each_key_id(
        caplog, algorithm):
    assert _shared_secret_lines(
        caplog, ["one", "one", "two", "one"], algorithm) == [
            ("WARNING", "one"), ("DEBUG", "one"),
            ("WARNING", "two"), ("DEBUG", "one")]


@pytest.mark.parametrize("signed,answer,logged", [
    # The second signature verifies, and answers the request.
    ([sign(key_id="one", algorithm=None), sign(label="sig2")],
     (c.STATUS_VERIFIED, c.REASON_VERIFIED), [("WARNING", "one")]),
    # The first signature's outcome is reported.
    ([corrupt(sign()), sign(label="sig2", key_id="one", algorithm=None)],
     (c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH), [("WARNING", "one")]),
    ([sign(key_id="one", algorithm=None),
      sign(label="sig2", key_id="two", algorithm=None)],
     (c.STATUS_UNVERIFIED, c.REASON_UNSUPPORTED_ALGORITHM),
     [("WARNING", "one"), ("WARNING", "two")]),
    # Both name the same key id.
    ([sign(key_id="one", algorithm=None),
      sign(label="sig2", key_id="one", algorithm=None)],
     (c.STATUS_UNVERIFIED, c.REASON_UNSUPPORTED_ALGORITHM),
     [("WARNING", "one"), ("DEBUG", "one")]),
    # The fourth signature is not checked.
    ([corrupt(sign()), corrupt(sign(label="sig2")),
      corrupt(sign(label="sig3")),
      sign(label="sig4", key_id="one", algorithm=None)],
     (c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH), []),
])
def test_a_shared_secret_is_logged_for_each_signature_checked(
        caplog, signed, answer, logged):
    keys = json.loads(directory_json(ED25519_TEST_KEY))
    keys["keys"] += [{"kty": "oct", "kid": key_id}
                     for key_id in ("one", "two")]
    evaluator = _evaluator(StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, json.dumps(keys)))
    caplog.set_level("DEBUG", logger=evaluator_module.LOGGER.name)
    assert _outcome(evaluator.evaluate(merge(*signed).evidence())) == answer
    assert [(record.levelname, re.search(
        "using key id '(.*?)'", record.getMessage()).group(1))
        for record in caplog.records] == logged


def test_another_algorithm_not_supported_gives_no_shared_secret_warning(
        caplog):
    assert _shared_secret_lines(caplog, ["one"], "rsa-v1_5-sha256") == []


def test_requests_naming_many_key_ids_write_a_limited_number_of_warnings(
        caplog):
    key_ids = ["k%d" % i for i in range(1500)]
    # The first is held still, so it is not warned of again.
    assert _shared_secret_lines(caplog, key_ids + ["k0"]) == [
        ("WARNING" if i < 1000 else "DEBUG", key_id)
        for i, key_id in enumerate(key_ids + ["k0"])]


def test_a_key_id_warned_of_is_held_cut_however_long_it_is():
    evaluator = _evaluator(StubHttpClient())
    evaluator._report_shared_secret("hmac-sha256", "a" * 5000)
    key_id, = evaluator._warned_key_ids
    assert len(key_id) < 250


def test_the_key_ids_warned_of_are_forgotten_after_an_hour(caplog):
    hour = 60 * 60
    key_ids = ["k%d" % i for i in range(1000)]
    http = StubHttpClient().add_directory(AGENT_DIRECTORY_URL, json.dumps(
        {"keys": [{"kty": "oct", "kid": key_id}
                  for key_id in key_ids + ["new"]]}))
    timer = ManualTimer()
    evaluator = _evaluator(http, timer=timer)
    clock = evaluator._configuration.clock
    caplog.set_level("DEBUG", logger=evaluator_module.LOGGER.name)

    def level_of(key_id):
        caplog.clear()
        assert evaluator.evaluate(sign(
            key_id=key_id, algorithm=None).evidence()).reason == \
            c.REASON_UNSUPPORTED_ALGORITHM
        return [record.levelname for record in caplog.records
                if "shared secret" in record.getMessage()]

    assert all(level_of(key_id) == ["WARNING"] for key_id in key_ids)
    timer.now = hour - 1
    assert level_of("k0") == ["DEBUG"]
    assert level_of("new") == ["DEBUG"]
    timer.now = hour
    assert level_of("k0") == ["WARNING"]
    assert level_of("new") == ["WARNING"]
    assert level_of("k0") == ["DEBUG"]
    # The system clock set back does not move the hour.
    clock.now = NOW_SECONDS - 60
    timer.now = 2 * hour - 1
    assert level_of("k0") == ["DEBUG"]
    timer.now = 2 * hour
    assert level_of("k0") == ["WARNING"]


def test_a_shared_secret_warning_has_its_key_id_escaped_and_cut(caplog):
    assert _shared_secret_lines(caplog, ["k" * 300, "a\\b'c"]) == [
        ("WARNING", "k" * 200 + "..."),
        ("WARNING", "a\\\\b\\x27c")]


def test_requests_naming_many_addresses_write_a_limited_number_of_warnings(
        caplog):
    limit = 1000
    over = 25
    caplog.set_level("DEBUG", logger=evaluator_module.LOGGER.name)
    evaluator = _evaluator(StubHttpClient())
    for i in range(limit + over):
        result = evaluator.evaluate(
            sign(agent="https://a%d.test" % i).evidence())
        assert _outcome(result) == (
            c.STATUS_UNVERIFIED, c.REASON_DIRECTORY_UNAVAILABLE)
    # Each fetch's thread logs after it answers its request.
    assert wait_until(lambda: evaluator._cache._runner._running == 0)
    levels = [record.levelname for record in caplog.records
              if "could not be read because" in record.getMessage()]
    assert levels.count("WARNING") == limit
    assert levels.count("DEBUG") == over


def test_addresses_that_may_not_be_fetched_use_up_no_warnings(caplog):
    caplog.set_level("DEBUG", logger=evaluator_module.LOGGER.name)
    evaluator = _evaluator(StubHttpClient())
    refused = ["https://10.0.%d.%d" % divmod(i, 256) for i in range(1500)]
    for agent in refused + [AGENT_ORIGIN]:
        result = evaluator.evaluate(sign(agent=agent).evidence())
        assert _outcome(result) == (
            c.STATUS_UNVERIFIED, c.REASON_DIRECTORY_UNAVAILABLE)
    # Each fetch's thread logs after it answers its request.
    assert wait_until(lambda: evaluator._cache._runner._running == 0)
    lines = [(record.levelname, AGENT_ORIGIN in record.getMessage())
             for record in caplog.records
             if "could not be read because" in record.getMessage()]
    assert lines.count(("DEBUG", False)) == len(refused)
    assert lines.count(("WARNING", True)) == 1
    assert len(lines) == len(refused) + 1


def test_directory_still_being_fetched_is_timeout_and_found_later():
    timer = ManualTimer()
    http = _held_http(timer)
    evaluator = _evaluator(http, wait_budget_seconds=SHORT_WAIT_SECONDS,
                           timer=timer)
    result = evaluator.evaluate(GOOD.evidence())
    assert _outcome(result) == (c.STATUS_TIMEOUT, c.REASON_DIRECTORY_PENDING)
    # The request waited out its budget and no longer.
    assert timer.now == SHORT_WAIT_SECONDS
    http.release()
    result = evaluator.evaluate(GOOD.evidence())
    assert _outcome(result) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)


def test_the_address_of_a_directory_still_being_fetched_is_logged_escaped(
        caplog):
    # The address is escaped and cut as the fetch warnings write it.
    address = "https://signature-agent.test/a'b"
    long_address = "https://signature-agent.test/" + "a" * 300
    http = StubHttpClient()
    routes = [Route(directory_json(ED25519_TEST_KEY), held=True)
              for _ in range(2)]
    http.add(address, routes[0]).add(long_address, routes[1])
    caplog.set_level("DEBUG", logger=evaluator_module.LOGGER.name)
    evaluator = _evaluator(http, wait_budget_seconds=0)
    try:
        for url in (address, long_address):
            result = evaluator.evaluate(sign(
                agent=url, agent_header_parameters=";type=jwks_uri",
                agent_signed_parameters=";type=jwks_uri").evidence())
            assert _outcome(result) == (
                c.STATUS_TIMEOUT, c.REASON_DIRECTORY_PENDING)
        logged = [re.search("at '(.*?)' had not", record.getMessage())
                  for record in caplog.records
                  if "had not been fetched" in record.getMessage()]
        assert [found.group(1) for found in logged] == [
            "https://signature-agent.test/a\\x27b",
            long_address[:200] + "..."]
    finally:
        for route in routes:
            route.release()


def test_abandoned_request_waits_for_no_fetch():
    http = _held_http()
    stop = threading.Event()
    stop.set()
    result = _evaluator(http).evaluate(GOOD.evidence(), stop)
    http.release()
    assert result.status == c.STATUS_TIMEOUT
    assert http.call_count == 0


# Trust in the agent's keys.

INLINE_AGENT = (
    'agent1="data:application/http-message-signatures-directory+json;'
    'base64,' + base64.b64encode(
        directory_json(ED25519_TEST_KEY).encode("utf-8")).decode("ascii") +
    '"')


def _inline_request(agent=INLINE_AGENT):
    signed = sign(agent=None, extra_components=[(
        '"signature-agent";key="agent1"', agent[len("agent1="):])])
    return signed.evidence(extra={"header.signature-agent": agent})


def test_inline_key_set_is_refused_by_default():
    http = StubHttpClient()
    result = _evaluator(http).evaluate(_inline_request())
    assert _outcome(result) == (c.STATUS_UNVERIFIED,
                                c.REASON_INLINE_DIRECTORY)
    assert http.call_count == 0


def test_inline_key_set_verifies_when_accepted():
    result = _evaluator(allow_inline_directory=True).evaluate(
        _inline_request())
    assert _outcome(result) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)


def test_agent_header_the_signature_does_not_cover_is_no_agent():
    result = _evaluator().evaluate(sign(agent=None).evidence(extra={
        "header.signature-agent": 'agent1="' + AGENT_ORIGIN + '"'}))
    assert _outcome(result) == (c.STATUS_UNVERIFIED, c.REASON_NO_AGENT)


def test_whole_agent_header_covered_with_two_members_is_no_agent():
    result = _evaluator().evaluate(sign(agent_label=None).evidence(extra={
        "header.signature-agent": 'agent1="' + AGENT_ORIGIN +
        '", agent2="https://other.example.com"'}))
    assert _outcome(result) == (c.STATUS_UNVERIFIED, c.REASON_NO_AGENT)


def test_bare_quoted_agent_is_refused_when_not_allowed():
    signed = sign(agent_label=None)
    assert _outcome(_evaluator().evaluate(signed.evidence())) == (
        c.STATUS_VERIFIED, c.REASON_VERIFIED)
    assert _outcome(_evaluator(allow_legacy_signature_agent=False).evaluate(
        signed.evidence())) == (c.STATUS_INVALID, c.REASON_MALFORMED)


# Several signatures.

def test_second_tagged_signature_verifies_when_the_first_does_not():
    result = _evaluator().evaluate(
        merge(corrupt(GOOD), sign(label="sig2")).evidence())
    assert result.status == c.STATUS_VERIFIED


def test_first_tagged_signatures_outcome_is_reported_when_none_verifies():
    result = _evaluator().evaluate(merge(
        corrupt(GOOD), sign(label="sig2", cover_authority=False)).evidence())
    assert result.reason == c.REASON_SIGNATURE_MISMATCH
    result = _evaluator().evaluate(merge(
        sign(cover_authority=False), corrupt(sign(label="sig2"))).evidence())
    assert result.reason == c.REASON_UNBOUND_SIGNATURE


def test_signature_with_another_tag_does_not_stop_the_tagged_one():
    result = _evaluator().evaluate(
        merge(sign(tag="other"), sign(label="sig2")).evidence())
    assert result.status == c.STATUS_VERIFIED


def test_only_the_first_three_tagged_signatures_are_checked():
    third = merge(corrupt(GOOD), corrupt(sign(label="sig2")),
                  sign(label="sig3"))
    assert _evaluator().evaluate(third.evidence()).status == \
        c.STATUS_VERIFIED
    fourth = merge(corrupt(GOOD), corrupt(sign(label="sig2")),
                   corrupt(sign(label="sig3")), sign(label="sig4"))
    assert _outcome(_evaluator().evaluate(fourth.evidence())) == (
        c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH)


# The lines of a repeated header are joined with commas, so an empty line
# leaves a comma with nothing beside it (RFC 9110 section 5.2). That is not a
# dictionary (RFC 9651 section 4.2.2).

@pytest.mark.parametrize("key", ["header.signature", "header.signature-input"])
@pytest.mark.parametrize("joined", [
    pytest.param(",{0},{1}", id="first"),
    pytest.param("{0},,{1}", id="middle"),
    pytest.param("{0},{1},", id="last")])
def test_a_repeated_header_with_an_empty_line_is_malformed(key, joined):
    signed = [sign(label=label).evidence() for label in ("sig1", "sig2")]
    evidence = dict(signed[0])
    for name in ("header.signature", "header.signature-input"):
        evidence[name] = "{0},{1}".format(*(each[name] for each in signed))
    assert _outcome(_evaluator().evaluate(evidence)) == (
        c.STATUS_VERIFIED, c.REASON_VERIFIED)
    evidence[key] = joined.format(*(each[key] for each in signed))
    assert _outcome(_evaluator().evaluate(evidence)) == (
        c.STATUS_INVALID, c.REASON_MALFORMED)


# The request line and the components rebuilt from the evidence.

REQUEST_LINE = {"server.request-method": "GET",
                "server.request-path": "/path/to/resource",
                "server.request-query": "a=1"}


@pytest.mark.parametrize("components,extra,outcome", [
    pytest.param([('"@method"', "GET"), ('"@path"', "/path/to/resource"),
                  ('"@query"', "?a=1")], REQUEST_LINE,
                 c.REASON_VERIFIED, id="request line"),
    pytest.param([('"@target-uri"',
                   "https://example.com/path/to/resource?a=1")],
                 REQUEST_LINE, c.REASON_VERIFIED, id="target URI"),
    pytest.param([('"@target-uri"', "https://example.com/path/to/resource"),
                  ('"@query"', "?")],
                 dict(REQUEST_LINE, **{"server.request-query": ""}),
                 c.REASON_VERIFIED, id="no query"),
    pytest.param([('"@method"', "get")],
                 dict(REQUEST_LINE, **{"server.request-method": "get"}),
                 c.REASON_VERIFIED, id="method keeps its case"),
    pytest.param([('"@path"', "/path/to/resource")],
                 dict(REQUEST_LINE, **{"server.request-path": "/other"}),
                 c.REASON_SIGNATURE_MISMATCH, id="different path"),
    pytest.param([('"@query"', "?a=1")],
                 dict(REQUEST_LINE, **{"server.request-query": "a=2"}),
                 c.REASON_SIGNATURE_MISMATCH, id="different query"),
    pytest.param([('"@path"', "/path/to/resource")], {},
                 c.REASON_COMPONENT_UNAVAILABLE, id="no request line"),
    pytest.param([('"@scheme"', "https")], {"header.protocol": "HTTPS"},
                 c.REASON_VERIFIED, id="scheme in lower case"),
    pytest.param([('"@path"', "/")],
                 dict(REQUEST_LINE, **{"server.request-path": ""}),
                 c.REASON_VERIFIED, id="empty path"),
    pytest.param([('"@status"', "200")], {},
                 c.REASON_COMPONENT_UNAVAILABLE, id="response component"),
    pytest.param([('"@method";req', "GET")], REQUEST_LINE,
                 c.REASON_COMPONENT_UNAVAILABLE, id="related request"),
    pytest.param([('"host";req', "example.com")], {},
                 c.REASON_COMPONENT_UNAVAILABLE, id="related request header"),
    pytest.param([('"user-agent"', "bot")], {"header.user-agent": "bot"},
                 c.REASON_COMPONENT_UNAVAILABLE, id="header not read"),
    pytest.param([('"host";sf', "example.com")], {},
                 c.REASON_COMPONENT_UNAVAILABLE, id="strict form asked for"),
    pytest.param([('"host";bs', "example.com")], {},
                 c.REASON_COMPONENT_UNAVAILABLE, id="byte form asked for"),
    pytest.param([('"Host"', "example.com")], {},
                 c.REASON_VERIFIED, id="header name in any case"),
])
def test_components_are_rebuilt_from_the_evidence(components, extra, outcome):
    signed = sign(extra_components=components)
    result = _evaluator().evaluate(signed.evidence(extra=extra))
    assert result.reason == outcome


@pytest.mark.parametrize("parameter", [
    "sf", "bs", "tr", "sf=?0", 'bs="a"', "tr=?0"])
@pytest.mark.parametrize("identifier,value", [
    pytest.param('"@authority"', "example.com", id="authority"),
    pytest.param('"@scheme"', "https", id="scheme"),
    pytest.param('"@method"', "GET", id="method"),
    pytest.param('"@path"', "/path/to/resource", id="path"),
    pytest.param('"@query"', "?a=1", id="query"),
    pytest.param('"@target-uri"', "https://example.com/path/to/resource?a=1",
                 id="target URI"),
    pytest.param('"host"', "example.com", id="header"),
    pytest.param('"signature-agent";key="agent1"', '"' + AGENT_ORIGIN + '"',
                 id="member of a header"),
])
def test_a_component_in_a_rewritten_form_cannot_be_rebuilt(
        identifier, value, parameter):
    # The signature is good over the value as it was sent.
    signed = sign(extra_components=[(identifier + ";" + parameter, value)])
    result = _evaluator().evaluate(signed.evidence(extra=REQUEST_LINE))
    assert _outcome(result) == (
        c.STATUS_UNVERIFIED, c.REASON_COMPONENT_UNAVAILABLE)


@pytest.mark.parametrize("host,components,extra", [
    pytest.param("example.com", [('"@scheme"', "https")],
                 {"header.protocol": "https\u00a0"},
                 id="no-break space after the scheme"),
    pytest.param("example.com", [
        ('"@target-uri"', "https://example.com/path/to/resource?a=1")],
        dict(REQUEST_LINE, **{"header.protocol": "https\u2003"}),
        id="em space after the scheme of the target URI"),
    pytest.param("example.com", [('"host"', "example.com")],
                 {"header.host": "example.com\u00a0"},
                 id="no-break space after a header"),
    pytest.param("example.com", [('"@path"', "/?")],
                 dict(REQUEST_LINE, **{"server.request-path": "/\u00e9"}),
                 id="path"),
    pytest.param("example.com", [('"@query"', "??")],
                 dict(REQUEST_LINE, **{"server.request-query": "\u20ac"}),
                 id="query"),
    pytest.param("example.com", [('"@method"', "?")],
                 dict(REQUEST_LINE, **{"server.request-method": "\u00e9"}),
                 id="method"),
    pytest.param("ex?mple.com", [], {"header.host": "ex\u00e4mple.com"},
                 id="host"),
    # The Kelvin sign, whose lower case is the ASCII letter k.
    pytest.param("k.test", [], {"header.host": "\u212a.test"},
                 id="host whose lower case is ASCII"),
    pytest.param("example.com", [('"@scheme"', "k")],
                 {"header.protocol": "\u212a"},
                 id="scheme whose lower case is ASCII"),
])
def test_a_value_that_is_not_ascii_cannot_be_rebuilt(
        host, components, extra):
    # The signature is good over the value with its white space trimmed, its
    # case lowered, or '?' in place of the character.
    signed = sign(host=host, extra_components=components)
    result = _evaluator().evaluate(signed.evidence(extra=extra))
    assert _outcome(result) == (
        c.STATUS_UNVERIFIED, c.REASON_COMPONENT_UNAVAILABLE)


def test_spaces_and_tabs_around_a_value_are_trimmed():
    signed = sign(extra_components=[
        ('"@scheme"', "https"), ('"host"', "example.com")])
    result = _evaluator().evaluate(signed.evidence(
        host="\t example.com \t", scheme=" https\t"))
    assert _outcome(result) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)


@pytest.mark.parametrize("host", [" ", "\t", "  \t "])
def test_a_host_of_only_white_space_gives_no_authority(host):
    result = _evaluator().evaluate(sign(host="").evidence(host=host))
    assert _outcome(result) == (
        c.STATUS_UNVERIFIED, c.REASON_COMPONENT_UNAVAILABLE)


@pytest.mark.parametrize("host,value", [
    (":443", ""), (" :443", ""), (":", ""), (":8443", ":8443"),
    ("::1", "::1")])
@pytest.mark.parametrize("target_uri", [False, True])
def test_a_host_with_no_name_before_the_port_gives_no_authority(
        host, value, target_uri):
    # The signature is good over what is left of the host without its
    # default or empty port.
    signed = sign(host=value, cover_authority=not target_uri,
                  extra_components=[(
                      '"@target-uri"',
                      "https://" + value + "/path/to/resource?a=1")]
                  if target_uri else ())
    result = _evaluator().evaluate(
        signed.evidence(host=host, extra=REQUEST_LINE))
    assert _outcome(result) == (
        c.STATUS_UNVERIFIED, c.REASON_COMPONENT_UNAVAILABLE)


def test_legal_spacing_in_the_headers_still_verifies():
    signed = sign(agent_header_parameters="; type=directory",
                  agent_signed_parameters=";type=directory")
    spaced = signed.signature_input.replace('" "', '"  "').replace(
        ";created=", "; created=").replace(";keyid=", "; keyid=")
    assert spaced != signed.signature_input
    result = _evaluator().evaluate(signed.evidence(extra={
        "header.signature-input": spaced}))
    assert _outcome(result) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)


def test_forwarded_request_uses_the_forwarded_host_and_request_line():
    signed = sign(host="caller.example", extra_components=[
        ('"@path"', "/forwarded")])
    evidence = {k.replace("header.", "query."): v
                for k, v in signed.evidence(host="caller.example").items()}
    evidence.update({"header.host": "service.example",
                     "server.request-path": "/service",
                     "query.request-path": "/forwarded"})
    result = _evaluator(trust_forwarded_evidence=True).evaluate(evidence)
    assert _outcome(result) == (c.STATUS_VERIFIED, c.REASON_VERIFIED)


def test_partly_forwarded_request_is_not_blamed_on_the_agent():
    evidence = {k.replace("header.", "query."): v
                for k, v in sign(extra_components=[
                    ('"@path"', "/forwarded")]).evidence().items()}
    evidence["server.request-path"] = "/forwarded"
    result = _evaluator(trust_forwarded_evidence=True).evaluate(evidence)
    assert _outcome(result) == (
        c.STATUS_UNVERIFIED, c.REASON_COMPONENT_UNAVAILABLE)


def test_evidence_is_read_without_regard_to_the_case_of_its_keys():
    evidence = {k.upper(): v for k, v in GOOD.evidence().items()}
    assert _evaluator().evaluate(evidence).status == c.STATUS_VERIFIED


def test_a_header_whose_members_are_covered_one_by_one_is_read_once(
        monkeypatch):
    labels = ["k%d" % i for i in range(50)]
    signed = sign(agent=None, extra_components=[
        ('"signature-agent";key="' + label + '"', '"https://x.test"')
        for label in labels])
    evidence = signed.evidence(extra={"header.signature-agent": ", ".join(
        label + '="https://x.test"' for label in labels)})
    read = []
    original = evaluator_module.parse_dictionary

    def counting(text):
        read.append(text)
        return original(text)

    monkeypatch.setattr(evaluator_module, "parse_dictionary", counting)
    _evaluator().evaluate(evidence)
    assert read.count(evidence["header.signature-agent"]) == 1


def test_evidence_can_be_read_through_a_function():
    evidence = GOOD.evidence()
    assert _evaluator().evaluate(evidence.get).status == c.STATUS_VERIFIED


# The answers of the .NET element for the parity corpus and the extra cases.

@pytest.fixture(scope="module")
def parity_evaluators():
    # The slow agent's directory is held for as long as the tests run, as
    # the .NET program's answers after ten seconds. One evaluator reads the
    # cases with no settings, and one each case with its own.
    slow = threading.Event()
    made = {}

    def evaluator(settings):
        key = json.dumps(settings, sort_keys=True)
        if key not in made:
            timer = ManualTimer()
            made[key] = AgentSignatureEvaluator(AgentSignatureConfiguration(
                http_client=parity_http_client(slow, timer),
                wait_budget_seconds=PARITY_WAIT_SECONDS,
                clock=Clock(NOW_SECONDS), timer=timer, **settings))
        return made[key]

    yield evaluator
    slow.set()


def _as_reference(result):
    values = result.properties()

    def text(name):
        has_value, value = values[name]
        return {"value": value} if has_value else {"noValue": value}

    def when(name):
        has_value, value = values[name]
        return {"value": int(value.timestamp())} if has_value \
            else {"noValue": value}

    return {
        "status": result.status,
        "reason": result.reason,
        "agent": text(c.PROPERTY_AGENT),
        "keyid": text(c.PROPERTY_KEY_ID),
        "algorithm": text(c.PROPERTY_ALGORITHM),
        "created": when(c.PROPERTY_CREATED),
        "expires": when(c.PROPERTY_EXPIRES),
        "nonce": text(c.PROPERTY_NONCE),
        "purpose": text(c.PROPERTY_PURPOSE),
        "name": text(c.PROPERTY_NAME),
        "producttoken": text(c.PROPERTY_PRODUCT_TOKEN),
        "cardurl": text(c.PROPERTY_CARD_URL),
        "iscrawler": result.web_bot_auth,
    }


def test_the_parity_cases_are_the_corpus_the_extras_and_the_trusted():
    ids = [case["id"] for case in PARITY_CASES]
    assert len(ids) == len(set(ids)) == 83
    untrusted = [case for case in PARITY_CASES if "settings" not in case]
    assert len(untrusted) == 79
    assert len([i for i in ids if i.startswith("agent-signature-")]) == 13
    assert [case["settings"] for case in PARITY_CASES
            if "settings" in case] == [{"trust_forwarded_evidence": True}] * 4


@pytest.mark.parametrize(
    "case", [pytest.param(case, id=case["id"]) for case in PARITY_CASES])
def test_parity_with_the_reference_element(parity_evaluators, case):
    evaluator = parity_evaluators(case.get("settings", {}))
    result = evaluator.evaluate(case["evidence"])
    assert _as_reference(result) == case["expected"]


# A log handler that raises.

@pytest.fixture
def raising_handler():
    """A handler of the element's log that raises for every line, and holds
    the lines it was given."""
    class Raising(logging.Handler):

        lines = []

        def emit(self, record):
            self.lines.append((record.levelname, record.getMessage()))
            raise RuntimeError("the handler failed")

    logger = evaluator_module.LOGGER
    handler, level = Raising(), logger.level
    handler.lines = []
    logger.addHandler(handler)
    logger.setLevel("DEBUG")
    yield handler
    logger.removeHandler(handler)
    logger.setLevel(level)


def _evaluated(evaluator, evidence):
    # What a handler raises fails the test here rather than as an error.
    try:
        return _outcome(evaluator.evaluate(evidence))
    except RuntimeError as exception:
        return str(exception)


def test_a_shared_secret_keeps_its_answer_where_the_log_raises(
        raising_handler):
    evaluator = _evaluator(StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, json.dumps(
            {"keys": [{"kty": "oct", "kid": "k1"}]})))
    for level in ("WARNING", "DEBUG"):
        assert _evaluated(evaluator, sign(
            key_id="k1", algorithm=None).evidence()) == (
                c.STATUS_UNVERIFIED, c.REASON_UNSUPPORTED_ALGORITHM)
        assert [line[0] for line in raising_handler.lines] == [level]
        assert "shared secret" in raising_handler.lines.pop()[1]


def test_a_timeout_keeps_its_answer_where_the_log_raises(raising_handler):
    http = StubHttpClient()
    http.hold()
    try:
        assert _evaluated(
            _evaluator(http, wait_budget_seconds=0), GOOD.evidence()) == (
                c.STATUS_TIMEOUT, c.REASON_DIRECTORY_PENDING)
        assert "had not been fetched" in raising_handler.lines[0][1]
    finally:
        http.release()
    # The fetch ends with a line of its own, which is this test's to wait for.
    assert wait_until(lambda: len(raising_handler.lines) == 2)


def test_an_inline_directory_keeps_its_answer_where_the_log_raises(
        raising_handler):
    unreadable = INLINE_AGENT[:INLINE_AGENT.index(",") + 1] + 'e30="'
    assert _evaluated(
        _evaluator(allow_inline_directory=True),
        _inline_request(unreadable)) == (
            c.STATUS_UNVERIFIED, c.REASON_DIRECTORY_UNAVAILABLE)
    assert len(raising_handler.lines) == 1


def test_a_fetch_with_no_place_keeps_its_answer_where_the_log_raises(
        monkeypatch, raising_handler):
    evaluator = _evaluator()
    monkeypatch.setattr(evaluator._cache._runner, "submit", lambda job: False)
    assert _evaluated(evaluator, GOOD.evidence()) == (
        c.STATUS_UNVERIFIED, c.REASON_DIRECTORY_UNAVAILABLE)
    assert raising_handler.lines


# The query of '@target-uri'.

ADDRESS = "https://example.com"
VERIFIED = (c.STATUS_VERIFIED, c.REASON_VERIFIED)
UNAVAILABLE = (c.STATUS_UNVERIFIED, c.REASON_COMPONENT_UNAVAILABLE)
MISMATCH = (c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH)


def _request(query, path, *signed):
    return merge(*signed).evidence(extra={
        "server.request-method": "GET",
        "server.request-path": path,
        "server.request-query": query})


@pytest.mark.parametrize("component, signed, query, expected", [
    ("@target-uri", ADDRESS + "/search", "", VERIFIED),
    ("@target-uri", ADDRESS + "/search?", "", UNAVAILABLE),
    ("@target-uri", ADDRESS + "/other", "", MISMATCH),
    ("@target-uri", ADDRESS + "/other?", "", MISMATCH),
    ("@target-uri", ADDRESS + "/search??", "", MISMATCH),
    ("@target-uri", ADDRESS + "/search??", "?", VERIFIED),
    ("@target-uri", ADDRESS + "/search?", "?", MISMATCH),
    ("@target-uri", ADDRESS + "/search?a=1", "a=1", VERIFIED),
    ("@target-uri", ADDRESS + "/search", "a=1", MISMATCH),
    ("@target-uri", ADDRESS + "/search?", "a=1", MISMATCH),
    ("@target-uri", ADDRESS + "/search?a=1?", "a=1", MISMATCH),
    ("@query", "?", "", VERIFIED),
    ("@query", "??", "", MISMATCH),
    ("@path", "/search?", "", MISMATCH),
])
def test_the_question_mark_is_tried_only_for_an_empty_query(
        component, signed, query, expected):
    result = _evaluator().evaluate(_request(query, "/search", sign(
        extra_components=[('"' + component + '"', signed)])))
    assert _outcome(result) == expected


@pytest.mark.parametrize("paths, expected", [
    (("/search?", "/search"), VERIFIED),
    (("/search", "/search?"), VERIFIED),
    (("/search?", "/other"), UNAVAILABLE),
    (("/other", "/search?"), MISMATCH),
])
def test_several_signatures_keep_their_order(paths, expected):
    signed = [sign(label="s" + str(i), extra_components=[
        ('"@target-uri"', ADDRESS + path)]) for i, path in enumerate(paths)]
    result = _evaluator().evaluate(_request("", "/search", *signed))
    assert _outcome(result) == expected


@pytest.mark.parametrize("query, ending, over, expected", [
    ("", "?", 0, UNAVAILABLE),
    ("", "?", 1, UNAVAILABLE),
    ("", "!", 0, MISMATCH),
    ("", "!", 1, UNAVAILABLE),
    ("a=1", "?a=2", 0, MISMATCH),
])
def test_a_base_over_the_limit_with_the_question_mark_is_not_built(
        query, ending, over, expected):
    def signed(path):
        return sign(extra_components=[
            ('"@target-uri"', ADDRESS + path + ending)])

    path = "/" + "p" * (
        c.MAX_SIGNATURE_BASE_BYTES - len(signed("/").base) + over)
    request = signed(path)
    assert len(request.base) == c.MAX_SIGNATURE_BASE_BYTES + over
    result = _evaluator().evaluate(_request(query, path, request))
    assert _outcome(result) == expected


def test_key_times_in_milliseconds_are_logged(caplog):
    caplog.set_level("DEBUG")
    key = dict(public_part(ED25519_TEST_KEY),
               nbf=(CREATED_SECONDS - 1) * 1000)
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, json.dumps({"keys": [key]}))
    assert _outcome(_evaluator(http).evaluate(sign().evidence())) == VERIFIED
    # The fetch's thread logs once it has settled the fetch.
    assert wait_until(lambda: [
        record.levelname for record in caplog.records
        if "milliseconds" in record.getMessage()] == ["DEBUG"])
