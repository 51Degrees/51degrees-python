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
Fetching key directories and agent cards, and the cache that holds them
between requests.
"""

import base64
import datetime
import errno
import hashlib
import ipaddress
import json
import os
import selectors
import socket
import ssl
import sys
import threading
import urllib.error
import urllib.request
import warnings

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from fiftyone_pipeline_agentsignature.constants import (
    AGENT_TYPE_CIMD,
    AGENT_TYPE_DIRECTORY,
    AGENT_TYPE_JWKS_URI,
    DEFAULT_MAX_RESPONSE_BYTES,
    DIRECTORY_MEDIA_TYPE,
    JSON_MEDIA_TYPE,
)
from fiftyone_pipeline_agentsignature.directory import (
    REPORT_THREAD_NAME,
    TIMED_OUT,
    DirectoryCache,
    DirectoryFetcher,
    FetchAttempt,
    HttpResponse,
    UrllibHttpClient,
    is_safe_url,
)
from fiftyone_pipeline_agentsignature import directory
from fiftyone_pipeline_agentsignature.evaluator import (
    AgentSignatureConfiguration, AgentSignatureEvaluator)
from fiftyone_pipeline_agentsignature.signature_agent import (
    SignatureAgentEntry, parse_signature_agent)
from fiftyone_pipeline_agentsignature.timer import SystemTimer, TimerHandle

from .signing import (
    AGENT_DIRECTORY_URL,
    ED25519_TEST_KEY,
    ED25519_THUMBPRINT,
    NOW_SECONDS,
    directory_json,
    sign_bytes,
)
from .stub_http import (
    HOLD_LIMIT_SECONDS, Clock, ManualTimer, Route, StubHttpClient,
    wait_until)

FETCH_TIMEOUT_SECONDS = 5
LIFETIME_SECONDS = 3600
NEGATIVE_LIFETIME_SECONDS = 300
WAIT_SECONDS = 5
SHORT_WAIT_SECONDS = 0.2
# A wait a binary fraction holds exactly, so the time limit is met to the
# last bit of the time.
TRICKLE_WAIT_SECONDS = 0.25
# The time limit given to the default client, which only the test's timer
# reaches.
CLIENT_TIMEOUT_SECONDS = 3600
OTHER_KEY_X = "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo"


# The check the default client makes of each address it connects to.
CONNECTABLE = directory._connectable
LOOPBACK = "127.0.0.1"


@pytest.fixture(autouse=True)
def loopback_connectable(monkeypatch):
    """The tests' servers listen on the loopback address, which the default
    client refuses in use. It is allowed here so they can be reached, and
    the tests of refused addresses put the check back."""
    monkeypatch.setattr(directory, "_connectable",
                        lambda host: host == LOOPBACK or CONNECTABLE(host))


def _fetcher(http, clock=None, limit=DEFAULT_MAX_RESPONSE_BYTES,
             timer=None):
    return DirectoryFetcher(http, clock or Clock(NOW_SECONDS), limit,
                            timer=timer or ManualTimer())


def _fetch(http, url=AGENT_DIRECTORY_URL, agent_type=AGENT_TYPE_DIRECTORY,
           **options):
    return _fetcher(http, **options).fetch(
        url, agent_type, FETCH_TIMEOUT_SECONDS)


@pytest.mark.parametrize("logs", [True, False])
def test_a_fetch_logs_its_key_times_only_where_the_cache_does_not(
        logs, caplog):
    # The cache makes its fetches with logs False, and writes the line itself.
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    key = dict(ED25519_TEST_KEY, nbf=(NOW_SECONDS - 1) * 1000)
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, json.dumps({"keys": [key]}))
    entry = _fetcher(http).fetch(
        AGENT_DIRECTORY_URL, AGENT_TYPE_DIRECTORY, FETCH_TIMEOUT_SECONDS,
        directory.FetchAttempt(logs=logs))
    assert entry.success
    assert len([record for record in caplog.records
                if "milliseconds" in record.getMessage()]) == logs


def test_directory_is_fetched_and_read():
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY,
                                            purpose="testing"))
    entry = _fetch(http)
    assert entry.success
    assert entry.directory.purpose == "testing"
    assert entry.directory.find_key(ED25519_THUMBPRINT) is not None
    assert http.accept_headers == [
        "application/http-message-signatures-directory+json"]


@pytest.mark.parametrize("status", [203, 206, 301, 404, 500])
def test_directory_whose_status_is_not_200_is_not_read(status):
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY), status=status)
    assert not _fetch(http).success


@pytest.mark.parametrize("agent_type,media_type,read", [
    (AGENT_TYPE_DIRECTORY, JSON_MEDIA_TYPE, False),
    (AGENT_TYPE_DIRECTORY,
     "Application/HTTP-Message-Signatures-Directory+JSON; charset=utf-8",
     True),
    (AGENT_TYPE_DIRECTORY, None, False),
    (AGENT_TYPE_JWKS_URI, JSON_MEDIA_TYPE, True),
    (AGENT_TYPE_JWKS_URI, "text/plain", False),
])
def test_the_media_type_decides_whether_a_directory_is_read(
        agent_type, media_type, read):
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY),
        media_type=media_type)
    assert _fetch(http, agent_type=agent_type).success is read


def test_a_warning_carries_remote_text_on_one_line_and_bounded(caplog):
    # The address and the media type are what the sender and its server
    # chose, so each is kept to one line and a bounded length.
    url = AGENT_DIRECTORY_URL + "?" + "a" * 1000
    http = StubHttpClient().add_directory(
        url, directory_json(ED25519_TEST_KEY),
        media_type="text/plain\r\nX-Injected: 1" + "b" * 1000)
    caplog.set_level("WARNING", logger=directory.LOGGER.name)
    assert not _fetch(http, url=url).success
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 1
    assert "\n" not in messages[0] and "\r" not in messages[0]
    assert "\\x0d\\x0a" in messages[0]
    assert len(messages[0]) < 2 * directory.MAX_LOGGED_CHARACTERS + 200


def test_a_warning_tells_an_escape_from_the_same_characters_sent(caplog):
    # One address holds a carriage return, and the other the four
    # characters a carriage return is written as.
    escaped = AGENT_DIRECTORY_URL + "?a=\r"
    literal = AGENT_DIRECTORY_URL + "?a=\\x0d"
    http = StubHttpClient()
    for url in (escaped, literal):
        http.add_directory(url, directory_json(ED25519_TEST_KEY),
                           media_type="text/plain")
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    for url in (escaped, literal):
        assert not _fetch(http, url=url).success
    first, second = [record.getMessage() for record in caplog.records]
    assert first != second
    assert "?a=\\x0d'" in first
    assert "?a=\\\\x0d'" in second


def test_an_address_is_logged_with_its_quote_marks_and_controls_escaped(
        caplog):
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    assert not _fetch(
        StubHttpClient(),
        url="https://10.0.0.1/x' could not be read. FAKE\n\\").success
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 1
    assert "'https://10.0.0.1/x\\x27 could not be read. FAKE\\x0a\\\\' " \
        in messages[0]


@pytest.mark.parametrize("last", ["\n", "\\", "'", "\u200b", "\U000e0001"])
def test_logged_text_is_cut_before_an_escape_that_would_pass_the_limit(
        caplog, last):
    kept = "https://agent.test/".ljust(199, "a")
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    assert not _fetch(StubHttpClient(), url=kept + last).success
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 1
    assert "'" + kept + "...' could not be read" in messages[0]


def test_an_address_that_fails_again_is_warned_of_once(caplog):
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY), status=404)
    fetcher = _fetcher(http)
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    for _ in range(3):
        assert not fetcher.fetch(AGENT_DIRECTORY_URL, AGENT_TYPE_DIRECTORY,
                                 FETCH_TIMEOUT_SECONDS).success
    assert [record.levelname for record in caplog.records] == [
        "WARNING", "DEBUG", "DEBUG"]
    # A repeat says the same as the warning, at its lower level.
    assert len({record.getMessage() for record in caplog.records}) == 1


def test_the_addresses_warned_of_are_forgotten_after_an_hour(caplog):
    hour = 60 * 60
    timer = ManualTimer()
    fetcher = _fetcher(StubHttpClient(), timer=timer)
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)

    def level_of(name):
        caplog.clear()
        assert not fetcher.fetch(
            "https://%s.test/keys" % name, AGENT_TYPE_DIRECTORY,
            FETCH_TIMEOUT_SECONDS).success
        return [record.levelname for record in caplog.records]

    assert all(level_of("a%d" % i) == ["WARNING"] for i in range(1000))
    timer.now = hour - 1
    assert level_of("a0") == ["DEBUG"]
    assert level_of("new") == ["DEBUG"]
    timer.now = hour
    assert level_of("a0") == ["WARNING"]
    assert level_of("new") == ["WARNING"]
    assert level_of("a0") == ["DEBUG"]
    # The next hour runs from the first warning after the last one.
    timer.now = 2 * hour - 1
    assert level_of("new") == ["DEBUG"]
    timer.now = 2 * hour
    assert level_of("new") == ["WARNING"]


def test_the_system_clock_does_not_move_the_hour_of_the_addresses(caplog):
    hour = 60 * 60
    clock = Clock(NOW_SECONDS)
    timer = ManualTimer()
    fetcher = _fetcher(StubHttpClient(), clock, timer=timer)
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)

    def level():
        caplog.clear()
        assert not fetcher.fetch(
            "https://agent.test/keys", AGENT_TYPE_DIRECTORY,
            FETCH_TIMEOUT_SECONDS).success
        return [record.levelname for record in caplog.records]

    assert level() == ["WARNING"]
    clock.now = NOW_SECONDS - 24 * hour
    timer.now = hour - 1
    assert level() == ["DEBUG"]
    timer.now = hour
    assert level() == ["WARNING"]


@pytest.mark.parametrize("agent_type", [
    AGENT_TYPE_DIRECTORY, AGENT_TYPE_JWKS_URI, AGENT_TYPE_CIMD])
@pytest.mark.parametrize("url", [
    "https://10.0.0.1/keys", "http://agent.test/keys",
    "https://user@agent.test/keys"])
def test_an_address_that_may_not_be_fetched_is_no_warning(
        caplog, url, agent_type):
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    assert not _fetch(StubHttpClient(), url=url,
                      agent_type=agent_type).success
    assert [record.levelname for record in caplog.records] == ["DEBUG"]
    assert directory.ADDRESS_REFUSED in caplog.records[0].getMessage()


def test_an_inline_directory_that_cannot_be_read_is_no_warning(caplog):
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    assert not _fetcher(StubHttpClient()).read_inline(
        "data:,", b"{}").success
    assert [record.levelname for record in caplog.records] == ["DEBUG"]


def test_redirected_directory_is_thrown_away():
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY),
        final_url="https://elsewhere.test/keys")
    assert not _fetch(http).success


def test_directory_stating_a_length_over_the_limit_is_not_read():
    body = directory_json(ED25519_TEST_KEY, padding="x" * 1000)
    http = StubHttpClient().add_directory(AGENT_DIRECTORY_URL, body)
    assert not _fetch(http, limit=len(body) - 1).success
    assert http.bytes_pulled == 0


def test_directory_stating_no_length_over_the_limit_is_not_read():
    body = directory_json(ED25519_TEST_KEY, padding="x" * 100000)
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, body, declare_length=False)
    assert not _fetch(http, limit=20000).success
    # No more than the limit and one chunk is pulled from the network.
    assert http.bytes_pulled <= 20000 + 8192


@pytest.mark.parametrize("declare_length", [True, False])
def test_directory_as_long_as_the_limit_allows_is_read(declare_length):
    body = directory_json(ED25519_TEST_KEY, padding="x" * 30000)
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, body, declare_length=declare_length)
    assert _fetch(http, limit=len(body)).success


# Each address, and whether a fetch may connect to it, from the IANA IPv4
# and IPv6 Special-Purpose Address Registries, multicast, and the IPv4
# address an IPv6 address carries.
REFUSED_ADDRESSES = [
    ("8.8.8.8", False),
    ("0.1.2.3", True),
    ("10.1.2.3", True),
    ("100.64.0.1", True),
    ("127.0.0.1", True),
    ("169.254.169.254", True),
    ("172.16.0.1", True),
    ("192.0.0.8", True),
    ("192.0.0.9", False),
    ("192.0.2.1", True),
    ("192.31.196.1", False),
    ("192.88.99.1", False),
    ("192.88.99.2", True),
    ("192.168.1.1", True),
    ("198.18.0.1", True),
    ("198.51.100.1", True),
    ("203.0.113.1", True),
    ("224.0.0.1", True),
    ("239.255.255.250", True),
    ("240.0.0.1", True),
    ("255.255.255.255", True),
    ("2606:4700::1111", False),
    ("::1", True),
    ("::", True),
    ("::ffff:8.8.8.8", True),
    ("::127.0.0.1", True),
    ("::8.8.8.8", False),
    ("64:ff9b::808:808", False),
    ("64:ff9b::7f00:1", True),
    ("64:ff9b::a9fe:a9fe", True),
    ("64:ff9b:1::808:808", True),
    ("2002:808:808::1", False),
    ("2002:7f00:1::1", True),
    ("2002:a00:1::1", True),
    ("2001::1", True),
    ("2001:1::1", False),
    ("2001:2::1", True),
    ("2001:3::1", False),
    ("2001:db8::1", True),
    ("3fff::1", True),
    ("5f00::1", True),
    ("fc00::1", True),
    ("fd00::1", True),
    ("fe80::1", True),
    ("fec0::1", True),
    ("ff02::1", True),
    ("ff0e::1", True),
]


@pytest.mark.parametrize("address,refused", REFUSED_ADDRESSES)
def test_an_address_is_refused_unless_globally_reachable(address, refused):
    assert directory.is_refused_address(
        ipaddress.ip_address(address)) is refused


@pytest.mark.parametrize("url,safe", [
    ("https://agent.example/keys", True),
    ("https://8.8.8.8/keys", True),
    ("https://[2001:4860:4860::8888]/keys", True),
    ("http://agent.example/keys", False),
    ("ftp://agent.example/keys", False),
    ("https://user@agent.example/keys", False),
    ("https://127.0.0.1/keys", False),
    ("https://127.1/keys", False),
    ("https://2130706433/keys", False),
    ("https://0.0.0.0/keys", False),
    ("https://10.1.2.3/keys", False),
    ("https://172.16.0.1/keys", False),
    ("https://172.31.255.255/keys", False),
    ("https://172.32.0.1/keys", True),
    ("https://192.168.1.1/keys", False),
    ("https://169.254.169.254/keys", False),
    ("https://100.64.0.1/keys", False),
    ("https://100.128.0.1/keys", True),
    ("https://[::1]/keys", False),
    ("https://[::]/keys", False),
    ("https://[fe80::1]/keys", False),
    ("https://[fec0::1]/keys", False),
    ("https://[fd00::1]/keys", False),
    ("https://[::ffff:127.0.0.1]/keys", False),
    # The registry marks every IPv4-mapped address as not globally
    # reachable, whatever it carries.
    ("https://[::ffff:8.8.8.8]/keys", False),
    ("https://198.18.0.1/keys", False),
    ("https://[64:ff9b::7f00:1]/keys", False),
    ("https://[2002:7f00:1::]/keys", False),
    ("https://[ff02::1]/keys", False),
    ("not a url", False),
    (None, False),
])
def test_address_is_fetched_only_when_public_and_over_https(url, safe):
    assert is_safe_url(url) is safe
    http = StubHttpClient()
    if url is not None:
        http.add_directory(url, directory_json(ED25519_TEST_KEY),
                           media_type=JSON_MEDIA_TYPE)
        entry = _fetch(http, url=url, agent_type=AGENT_TYPE_JWKS_URI)
        assert entry.success is safe
        assert (http.call_count == 1) is safe


def test_max_age_is_read_from_cache_control():
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY),
        headers={"Cache-Control": "public, max-age=600"})
    assert _fetch(http).max_age == 600


def test_network_failure_is_a_failed_entry():
    http = StubHttpClient().add(
        AGENT_DIRECTORY_URL, Route(error=OSError("connection refused")))
    entry = _fetch(http)
    assert not entry.success
    assert "connection refused" in entry.failure_reason


def _signed_directory_route(body, tag="http-message-signatures-directory",
                            digest_body=None, drop_signature=False,
                            tag_as_token=False, content_digest=None,
                            authority_parameters="", digest_parameters=""):
    if content_digest is None:
        digest = base64.b64encode(hashlib.sha256(
            (digest_body or body).encode("utf-8")).digest()).decode()
        content_digest = "sha-256=:" + digest + ":"
    authority_name = '"@authority";req' + authority_parameters
    digest_name = '"content-digest"' + digest_parameters
    params = ("(" + authority_name + " " + digest_name + ")"
              ";created=1735689600"
              ';keyid="' + ED25519_THUMBPRINT + '";alg="ed25519"'
              ';tag=' + (tag if tag_as_token else '"' + tag + '"'))
    base = (authority_name + ": signature-agent.test\n" +
            digest_name + ": " + content_digest + "\n"
            '"@signature-params": ' + params)
    signature = base64.b64encode(
        sign_bytes(ED25519_TEST_KEY, base.encode("ascii"))).decode()
    headers = {"Content-Digest": content_digest,
               "Signature-Input": "sig1=" + params}
    if not drop_signature:
        headers["Signature"] = "sig1=:" + signature + ":"
    return Route(body, headers=headers)


def test_signed_directory_response_is_accepted():
    body = directory_json(ED25519_TEST_KEY)
    http = StubHttpClient().add(
        AGENT_DIRECTORY_URL, _signed_directory_route(body))
    assert _fetch(http).success


def test_directory_body_that_does_not_match_its_digest_is_refused():
    body = directory_json(ED25519_TEST_KEY)
    http = StubHttpClient().add(
        AGENT_DIRECTORY_URL,
        _signed_directory_route(body.replace('{"keys"', '{ "keys"'),
                                digest_body=body))
    assert not _fetch(http).success


def test_directory_response_signature_that_does_not_check_out_is_refused():
    body = directory_json(ED25519_TEST_KEY)
    route = _signed_directory_route(body)
    route.headers["Signature"] = "sig1=:" + base64.b64encode(
        bytes(64)).decode() + ":"
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, route)
    assert not _fetch(http).success


def test_directory_response_covering_a_value_not_ascii_is_refused():
    # The signature is good over the digest with '?' in place of the
    # character, and the digest cannot be read, so it decides nothing.
    body = directory_json(ED25519_TEST_KEY)
    route = _signed_directory_route(body, content_digest="?")
    route.headers["Content-Digest"] = "\u00e9"
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, route)
    entry = _fetch(http)
    assert not entry.success
    assert "could not be rebuilt" in entry.failure_reason


@pytest.mark.parametrize("parameter", [
    ";sf", ";bs", ";tr", ";sf=?0", ';key="sha-256"'])
@pytest.mark.parametrize("component", [
    "authority_parameters", "digest_parameters"])
def test_directory_response_covering_a_form_not_rebuilt_is_refused(
        component, parameter):
    # The signature is good over each value as it was sent.
    route = _signed_directory_route(directory_json(ED25519_TEST_KEY),
                                    **{component: parameter})
    entry = _fetch(StubHttpClient().add(AGENT_DIRECTORY_URL, route))
    assert not entry.success
    assert "could not be rebuilt" in entry.failure_reason


def test_directory_response_with_half_its_signature_is_refused():
    body = directory_json(ED25519_TEST_KEY)
    http = StubHttpClient().add(
        AGENT_DIRECTORY_URL,
        _signed_directory_route(body, drop_signature=True))
    assert not _fetch(http).success


def test_directory_response_signed_for_another_purpose_is_read():
    body = directory_json(ED25519_TEST_KEY)
    route = _signed_directory_route(body, tag="other")
    route.headers["Signature"] = "sig1=:" + base64.b64encode(
        bytes(64)).decode() + ":"
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, route)
    assert _fetch(http).success


# How the signature and digest headers of a key directory response decide
# whether it is used, one case for each rule of the specification.
BAD_SIGNATURE = "sig1=:" + base64.b64encode(bytes(64)).decode() + ":"


def _directory_route(change):
    body = directory_json(ED25519_TEST_KEY)
    if change in SIGNED_DIGESTS:
        # Signed over the digest as it is sent, so the signature is good.
        return _signed_directory_route(
            body, content_digest=SIGNED_DIGESTS[change])
    route = _signed_directory_route(body)
    change(route.headers, body)
    return route


# A digest the response is signed over as it is sent.
SIGNED_DIGESTS = {
    "digest-unreadable": "sha-256=:AQ",
    "digest-other-algorithm-only": "sha-512=:" + base64.b64encode(
        bytes(64)).decode() + ":",
}
# A member under another tag, put ahead of the directory member.
OTHER_MEMBER = 'sig1=("@authority";req);tag="other"'


def _second_member(signature_good):
    def change(held, body):
        held["Signature-Input"] = OTHER_MEMBER + ", " + \
            held["Signature-Input"].replace("sig1=", "sig2=")
        signature = held["Signature"].replace("sig1=", "sig2=")
        held["Signature"] = "sig1=:AQ==:, " + (
            signature if signature_good
            else BAD_SIGNATURE.replace("sig1=", "sig2="))
    return change


def _set(**headers):
    def change(held, body):
        for name, value in headers.items():
            name = name.replace("_", "-")
            if value is None:
                held.pop(name, None)
            else:
                held[name] = value
    return change


def _unsigned_with_digest(digest_body):
    def change(held, body):
        held.pop("Signature", None)
        held.pop("Signature-Input", None)
        held["Content-Digest"] = "sha-256=:" + base64.b64encode(
            hashlib.sha256(digest_body(body).encode("utf-8")).digest()
        ).decode() + ":"
    return change


@pytest.mark.parametrize("change,used", [
    # A Signature-Input that cannot be read carries no signature.
    pytest.param(_set(Signature_Input="sig1=(", Signature=BAD_SIGNATURE),
                 True, id="signature-input-unreadable"),
    # A Signature with no Signature-Input carries no signature either.
    pytest.param(_set(Signature_Input=None, Signature=BAD_SIGNATURE), True,
                 id="signature-alone"),
    # Under the directory tag, a Signature that cannot be read, or one with
    # no member for the label, is a check that does not pass.
    pytest.param(_set(Signature="sig1=:AQ"), False,
                 id="directory-tag-signature-unreadable"),
    pytest.param(_set(Signature=BAD_SIGNATURE.replace("sig1=", "sig2=")),
                 False, id="directory-tag-no-member-for-the-label"),
    # Under another tag the headers say nothing about the directory.
    pytest.param(_set(Signature_Input='sig1=("@authority";req);tag="other"',
                      Signature="sig1=:AQ"), True,
                 id="other-tag-signature-unreadable"),
    # A Content-Digest that cannot be read is not evidence against the
    # response, and the signature is still checked.
    pytest.param("digest-unreadable", True,
                 id="digest-unreadable-signature-good"),
    pytest.param(_set(Content_Digest="sha-256=:AQ", Signature=BAD_SIGNATURE),
                 False, id="digest-unreadable-signature-bad"),
    # A sha-256 digest is checked whether or not the response is signed.
    pytest.param(_unsigned_with_digest(lambda body: body), True,
                 id="unsigned-digest-matches"),
    pytest.param(_unsigned_with_digest(lambda body: body + " "), False,
                 id="unsigned-digest-does-not-match"),
    # Of two members, the one under the directory tag is checked.
    pytest.param(_second_member(True), True,
                 id="second-member-under-directory-tag-good"),
    pytest.param(_second_member(False), False,
                 id="second-member-under-directory-tag-bad"),
    # A digest of another algorithm alone is not checked, signed or not.
    pytest.param("digest-other-algorithm-only", True,
                 id="signed-digest-other-algorithm-only"),
    pytest.param(_set(Signature_Input=None, Signature=None,
                      Content_Digest="sha-512=:AQID:"), True,
                 id="unsigned-digest-other-algorithm-only"),
])
def test_a_directory_response_is_used_as_its_signature_headers_say(
        change, used):
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, _directory_route(change))
    assert _fetch(http).success is used


def test_directory_response_whose_tag_is_a_token_is_read_as_another_purpose():
    # RFC 9421 section 2.3 makes the tag a String, so the directory tag
    # written as a token is another tag, and its signature is not checked.
    body = directory_json(ED25519_TEST_KEY)
    route = _signed_directory_route(body, tag_as_token=True)
    route.headers["Signature"] = "sig1=:" + base64.b64encode(
        bytes(64)).decode() + ":"
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, route)
    assert _fetch(http).success


CARD_URL = "https://signature-agent.test/card"
JWKS_URL = "https://signature-agent.test/jwks.json"


def _card(**members):
    card = {"client_id": CARD_URL, "client_name": "Test Agent",
            "web_bot_auth": {"rfc9309-product-token": "TestBot",
                             "purpose": "testing"}}
    card.update(members)
    return json.dumps(card)


def _cimd_agent():
    return parse_signature_agent('a="' + CARD_URL + '";type="cimd"',
                                 False)[0]


def _warnings(caplog):
    return [record.getMessage() for record in caplog.records
            if record.levelname == "WARNING"]


def test_a_jwks_an_agent_card_names_is_warned_of_with_its_own_address(
        caplog):
    http = StubHttpClient()
    http.add_directory(CARD_URL, _card(jwks_uri=JWKS_URL),
                       media_type=JSON_MEDIA_TYPE)
    http.add_directory(JWKS_URL, directory_json(ED25519_TEST_KEY),
                       status=404)
    cache = _cache(http, Clock(NOW_SECONDS))
    caplog.set_level("WARNING", logger=directory.LOGGER.name)
    assert not cache.lookup(_cimd_agent())[1].success
    assert wait_until(lambda: cache._runner._running == 0)
    assert len(_warnings(caplog)) == 1
    assert "'%s'" % JWKS_URL in _warnings(caplog)[0]
    assert "the response status was 404" in _warnings(caplog)[0]


def test_an_agent_card_naming_an_address_that_may_not_be_fetched_is_no_warning(
        caplog):
    http = StubHttpClient().add_directory(
        CARD_URL, _card(jwks_uri="https://10.0.0.1/keys"),
        media_type=JSON_MEDIA_TYPE)
    cache = _cache(http, Clock(NOW_SECONDS))
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    assert not cache.lookup(_cimd_agent())[1].success
    assert wait_until(lambda: cache._runner._running == 0)
    assert [record.levelname for record in caplog.records] == ["DEBUG"]
    assert "names an address that may not be fetched" in \
        caplog.records[0].getMessage()


def test_an_agent_card_that_cannot_be_read_is_warned_of_once(caplog):
    http = StubHttpClient().add_directory(CARD_URL, _card(), status=404)
    cache = _cache(http, Clock(NOW_SECONDS))
    caplog.set_level("WARNING", logger=directory.LOGGER.name)
    assert not cache.lookup(_cimd_agent())[1].success
    assert wait_until(lambda: cache._runner._running == 0)
    assert len(_warnings(caplog)) == 1
    assert "the agent card could not be read because the response status " \
        "was 404" in _warnings(caplog)[0]


class _CardStoppedAsItIsClosed:

    """A client whose agent card is not found, and the cache's timer stops
    the fetch as the card's response is closed."""

    def __init__(self, timer):
        self._timer = timer

    def get(self, url, headers, timeout_seconds):
        return HttpResponse(
            404, url, {}, 0, iter([]),
            lambda: self._timer.advance(FETCH_TIMEOUT_SECONDS))


def test_a_stop_after_an_agent_card_fails_is_warned_of_once(caplog):
    timer = ManualTimer()
    cache = _cache(_CardStoppedAsItIsClosed(timer), Clock(NOW_SECONDS),
                   wait=0, timer=timer)
    caplog.set_level("WARNING", logger=directory.LOGGER.name)
    cache.lookup(_cimd_agent())
    assert wait_until(lambda: cache.lookup(_cimd_agent())[1] is not None)
    assert cache.lookup(_cimd_agent())[1].failure_reason == TIMED_OUT
    assert wait_until(lambda: cache._runner._running == 0)
    _join_reports()
    assert len(_warnings(caplog)) == 1
    assert TIMED_OUT in _warnings(caplog)[0]


class _RaisingLogger:

    """A logger whose every warning raises, as a broken handler may."""

    def warning(self, *args, **kwargs):
        raise RuntimeError("the logger failed")


def test_a_stalled_jwks_an_agent_card_names_is_warned_of_with_its_address(
        caplog):
    timer = ManualTimer()
    http = StubHttpClient()
    http.add_directory(CARD_URL, _card(jwks_uri=JWKS_URL),
                       media_type=JSON_MEDIA_TYPE)
    stalled = Route(directory_json(ED25519_TEST_KEY), held=True)
    http.add(JWKS_URL, stalled)
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, timer=timer)
    caplog.set_level("WARNING", logger=directory.LOGGER.name)
    try:
        cache.lookup(_cimd_agent())
        assert wait_until(lambda: http.requested == [CARD_URL, JWKS_URL])
        timer.advance(FETCH_TIMEOUT_SECONDS)
        assert cache.lookup(_cimd_agent())[1].failure_reason == TIMED_OUT
    finally:
        stalled.release()
    assert wait_until(lambda: cache._runner._running == 0)
    _join_reports()
    assert len(_warnings(caplog)) == 1
    assert "'%s'" % JWKS_URL in _warnings(caplog)[0]
    assert TIMED_OUT in _warnings(caplog)[0]


def test_a_fetch_thread_carries_on_after_a_logger_that_raises(caplog):
    timer = ManualTimer()
    http = StubHttpClient()
    for name in "ab":
        http.add_directory(_url(name), directory_json(ED25519_TEST_KEY),
                           status=404)
    clock = Clock(NOW_SECONDS)
    cache = DirectoryCache(
        DirectoryFetcher(http, clock, DEFAULT_MAX_RESPONSE_BYTES,
                         logger=_RaisingLogger(), timer=timer),
        clock, 10, LIFETIME_SECONDS, NEGATIVE_LIFETIME_SECONDS, 0,
        FETCH_TIMEOUT_SECONDS, 1, timer)
    for name in "ab":
        cache.lookup(_agent(name))
        assert wait_until(lambda: cache.lookup(_agent(name))[1] is not None)
    assert http.requested == [_url("a"), _url("b")]
    assert wait_until(lambda: cache._runner._running == 0)
    # What the logger raised never reached the thread, so there is no trace.
    assert [record.getMessage() for record in caplog.records
            if record.levelname == "ERROR"] == []


@pytest.mark.parametrize("options", [
    {"status": 404}, {"headers": {"Cache-Control": "max-age=0"}}])
def test_the_request_that_starts_a_fetch_answers_from_it(
        monkeypatch, options):
    # Each fetch finishes before the request asks for its result, and gives
    # nothing to keep.
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY), **options)
    cache = _cache(http, Clock(NOW_SECONDS))
    monkeypatch.setattr(cache, "_negative_lifetime", 0)

    def run_now(job):
        job()
        return True

    monkeypatch.setattr(cache._runner, "submit", run_now)
    for requests in (1, 2):
        assert cache.lookup(AGENT)[1].success == ("status" not in options)
        assert cache.fetch_count == requests


def test_a_fetch_with_no_place_is_logged_with_the_agents_lock_free(
        monkeypatch):
    cache = _cache(StubHttpClient(), Clock(NOW_SECONDS))
    held = []

    class Logger:

        @staticmethod
        def debug(*args):
            held.extend(slot._lock.locked() for slot in cache._slots.values())

    monkeypatch.setattr(cache._fetcher, "_logger", Logger())
    monkeypatch.setattr(cache._runner, "submit", lambda job: False)
    assert cache.lookup(AGENT)[1].failure_reason == directory.QUEUE_FULL
    assert held == [False]


@pytest.mark.parametrize("job_raises,log_raises", [
    (RuntimeError, RuntimeError),
    (RuntimeError, SystemExit),
    (SystemExit, RuntimeError),
])
def test_a_fetch_thread_carries_on_whatever_its_job_and_the_log_raise(
        monkeypatch, job_raises, log_raises):
    def raising(*args, **kwargs):
        raise log_raises("the logger failed")

    monkeypatch.setattr(directory.LOGGER, "error", raising)
    runner = directory._FetchRunner(1, 1)
    held = threading.Event()
    done = threading.Event()

    def failing():
        held.wait(HOLD_LIMIT_SECONDS)
        raise job_raises("the job failed")

    assert runner.submit(failing)
    assert runner.submit(done.set)
    held.set()
    assert done.wait(HOLD_LIMIT_SECONDS)
    assert wait_until(lambda: runner._running == 0)


def test_a_fetch_the_cache_runs_that_fails_is_warned_once_with_why(caplog):
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY), status=404)
    cache = _cache(http, Clock(NOW_SECONDS))
    caplog.set_level("WARNING", logger=directory.LOGGER.name)
    assert not cache.lookup(AGENT)[1].success
    assert wait_until(lambda: cache._runner._running == 0)
    assert len(_warnings(caplog)) == 1
    assert "'%s'" % AGENT_DIRECTORY_URL in _warnings(caplog)[0]
    assert "the response status was 404" in _warnings(caplog)[0]


def test_card_carrying_its_keys_is_read():
    http = StubHttpClient().add_directory(
        CARD_URL,
        _card(jwks=json.loads(directory_json(ED25519_TEST_KEY))),
        media_type=JSON_MEDIA_TYPE)
    entry = _fetch(http, url=CARD_URL, agent_type=AGENT_TYPE_CIMD)
    assert entry.success
    assert entry.card.client_name == "Test Agent"
    assert entry.card.product_token == "TestBot"
    assert entry.card.purpose == "testing"
    assert entry.directory.find_key(ED25519_THUMBPRINT) is not None


def test_card_naming_its_keys_is_followed():
    http = StubHttpClient()
    http.add_directory(CARD_URL, _card(jwks_uri=JWKS_URL),
                       media_type=JSON_MEDIA_TYPE)
    http.add_directory(JWKS_URL, directory_json(ED25519_TEST_KEY),
                       media_type=JSON_MEDIA_TYPE)
    entry = _fetch(http, url=CARD_URL, agent_type=AGENT_TYPE_CIMD)
    assert entry.success
    assert entry.card.client_id == CARD_URL
    assert http.requested == [CARD_URL, JWKS_URL]


@pytest.mark.parametrize("card", [
    _card(client_id="https://other.test/card", jwks_uri=JWKS_URL),
    _card(jwks_uri=JWKS_URL,
          jwks=json.loads(directory_json(ED25519_TEST_KEY))),
    _card(jwks_uri="https://127.0.0.1/jwks.json"),
    _card(),
    "[]",
])
def test_card_that_cannot_be_used_gives_a_failed_entry(card):
    http = StubHttpClient()
    http.add_directory(CARD_URL, card, media_type=JSON_MEDIA_TYPE)
    http.add_directory(JWKS_URL, directory_json(ED25519_TEST_KEY),
                       media_type=JSON_MEDIA_TYPE)
    http.add_directory("https://127.0.0.1/jwks.json",
                       directory_json(ED25519_TEST_KEY),
                       media_type=JSON_MEDIA_TYPE)
    assert not _fetch(http, url=CARD_URL, agent_type=AGENT_TYPE_CIMD).success


def test_inline_directory_is_read_without_a_fetch():
    entries = parse_signature_agent(
        'a="data:application/http-message-signatures-directory+json;base64,'
        + base64.b64encode(directory_json(ED25519_TEST_KEY).encode()).decode()
        + '"', False)
    http = StubHttpClient()
    entry = _fetcher(http).read_inline(entries[0].value,
                                       entries[0].inline_directory)
    assert entry.success
    assert http.call_count == 0
    assert not _fetcher(http).read_inline("x", b"\xff{").success


# The cache.

AGENT = parse_signature_agent('a="https://signature-agent.test"', False)[0]


def _join_reports(limit_seconds=HOLD_LIMIT_SECONDS):
    """Wait for each line that a stopped fetch is still writing."""
    # A thread is listed from before it has started, when it cannot be
    # joined, until it ends.
    assert wait_until(
        lambda: all(thread.name != REPORT_THREAD_NAME
                    for thread in threading.enumerate()), limit_seconds), \
        "the thread that writes the line of a stopped fetch was still " \
        "running after %s seconds" % limit_seconds


@pytest.fixture(autouse=True)
def _reports_written():
    # A line still being written when a test ends is not the next one's.
    yield
    _join_reports()


def test_a_line_is_waited_for_though_its_thread_is_still_starting():
    release = threading.Event()
    written = threading.Event()

    class Starting(threading.Thread):

        # The first thing the new thread runs, before it counts as started.
        def _bootstrap(self):
            release.wait(HOLD_LIMIT_SECONDS)
            super(Starting, self)._bootstrap()

    report = Starting(
        target=written.set, name=REPORT_THREAD_NAME, daemon=True)
    starter = threading.Thread(target=report.start, daemon=True)
    starter.start()
    releasing = threading.Timer(SHORT_WAIT_SECONDS, release.set)
    try:
        assert wait_until(lambda: report in threading.enumerate())
        assert not report.is_alive()
        releasing.start()
        _join_reports()
        assert written.is_set()
    finally:
        releasing.cancel()
        release.set()
        starter.join(HOLD_LIMIT_SECONDS)


def test_a_line_whose_thread_does_not_end_is_reported():
    release = threading.Event()
    report = threading.Thread(
        target=release.wait, name=REPORT_THREAD_NAME, daemon=True)
    report.start()
    try:
        with pytest.raises(AssertionError, match="was still running after"):
            _join_reports(SHORT_WAIT_SECONDS)
    finally:
        release.set()
        report.join(HOLD_LIMIT_SECONDS)


def _cache(http, clock, wait=WAIT_SECONDS, size=10, concurrency=4,
           timer=None):
    timer = timer or ManualTimer()
    return DirectoryCache(
        _fetcher(http, clock, timer=timer), clock, size, LIFETIME_SECONDS,
        NEGATIVE_LIFETIME_SECONDS, wait, FETCH_TIMEOUT_SECONDS, concurrency,
        timer)


def _directory_http(*keys, timer=None):
    return StubHttpClient(timer).add_directory(
        AGENT_DIRECTORY_URL, directory_json(*(keys or (ED25519_TEST_KEY,))))


def _agent(name):
    return parse_signature_agent('a="https://' + name + '.test"', False)[0]


def _url(name):
    return "https://" + name + ".test/.well-known/" \
        "http-message-signatures-directory"


def test_held_fetch_reads_timeout_after_the_budget_and_is_finished_later():
    timer = ManualTimer()
    http = _directory_http(timer=timer)
    http.hold()
    cache = _cache(http, Clock(NOW_SECONDS), wait=SHORT_WAIT_SECONDS,
                   timer=timer)
    pending, entry = cache.lookup(AGENT)
    assert pending and entry is None
    # The request waited out its budget and no longer.
    assert timer.now == SHORT_WAIT_SECONDS
    http.release()
    pending, entry = cache.lookup(AGENT)
    assert not pending and entry.success
    assert cache.fetch_count == 1


def test_many_requests_at_once_for_one_origin_cause_one_fetch():
    http = _directory_http()
    http.hold()
    timer = ManualTimer()
    cache = _cache(http, Clock(NOW_SECONDS), timer=timer)
    results = []
    threads = [threading.Thread(target=lambda: results.append(
        cache.lookup(AGENT))) for _ in range(20)]
    for thread in threads:
        thread.start()
    assert wait_until(lambda: timer.waiting == 20)
    http.release()
    for thread in threads:
        thread.join()
    assert all(entry.success for _, entry in results)
    assert cache.fetch_count == 1
    assert http.call_count == 1


def test_failed_fetch_is_remembered_for_the_negative_lifetime():
    clock = Clock(NOW_SECONDS)
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, "", status=500)
    cache = _cache(http, clock)
    assert not cache.lookup(AGENT)[1].success
    clock.now += NEGATIVE_LIFETIME_SECONDS - 1
    assert not cache.lookup(AGENT)[1].success
    assert http.call_count == 1
    http.add_directory(AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY))
    clock.now += 2
    assert cache.lookup(AGENT)[1].success
    assert http.call_count == 2


def test_stale_directory_is_refreshed_and_answered_from_the_copy_held():
    clock = Clock(NOW_SECONDS)
    http = _directory_http()
    cache = _cache(http, clock)
    first = cache.lookup(AGENT)[1]
    clock.now += LIFETIME_SECONDS + 1
    http.hold()
    pending, entry = cache.lookup(AGENT)
    assert not pending and entry is first
    assert cache.fetch_count == 2
    http.release()
    assert wait_until(lambda: cache.lookup(AGENT)[1] is not first)
    assert cache.lookup(AGENT)[1].success


@pytest.mark.parametrize("lifetimes, held", [(1, True), (2, False)])
def test_copy_held_answers_a_first_request_for_two_lifetimes(lifetimes, held):
    clock = Clock(NOW_SECONDS)
    http = _directory_http()
    cache = _cache(http, clock)
    first = cache.lookup(AGENT)[1]
    # No request comes in between, so nothing has been refreshed.
    clock.now += lifetimes * LIFETIME_SECONDS + 1
    pending, entry = cache.lookup(AGENT)
    assert not pending and entry.success
    assert (entry is first) is held


def test_refresh_that_fails_keeps_the_keys_already_held():
    clock = Clock(NOW_SECONDS)
    http = _directory_http()
    cache = _cache(http, clock)
    first = cache.lookup(AGENT)[1]
    http.add_directory(AGENT_DIRECTORY_URL, "", status=500)
    clock.now += LIFETIME_SECONDS + 1
    http.hold()
    assert cache.lookup(AGENT)[1] is first
    http.release()
    # The failed refresh has landed once a lookup starts no other fetch.
    assert wait_until(lambda: cache.lookup(AGENT)[1] is first and
                      http.call_count == 2 and http.running == 0)
    assert cache.lookup(AGENT)[1] is first
    assert http.call_count == 2
    # Twice the lifetime after it was fetched, the copy held is too old.
    clock.now = NOW_SECONDS + 2 * LIFETIME_SECONDS + 1
    entry = cache.lookup(AGENT)[1]
    assert entry is not first


def test_refresh_that_drops_the_key_is_what_is_answered():
    clock = Clock(NOW_SECONDS)
    http = _directory_http()
    cache = _cache(http, clock)
    cache.lookup(AGENT)
    http.add_directory(AGENT_DIRECTORY_URL, json.dumps({"keys": [
        {"kty": "OKP", "crv": "Ed25519", "x": OTHER_KEY_X}]}))
    clock.now += LIFETIME_SECONDS + 1
    cache.lookup(AGENT)
    assert wait_until(lambda: cache.lookup(AGENT)[1].directory.find_key(
        ED25519_THUMBPRINT) is None)


def test_max_age_shorter_than_the_lifetime_is_kept_to():
    clock = Clock(NOW_SECONDS)
    http = StubHttpClient().add_directory(
        AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY),
        headers={"Cache-Control": "max-age=60"})
    cache = _cache(http, clock)
    cache.lookup(AGENT)
    clock.now += 59
    cache.lookup(AGENT)
    assert http.call_count == 1
    clock.now += 2
    cache.lookup(AGENT)
    assert cache.fetch_count == 2
    assert wait_until(lambda: http.call_count == 2)


def test_least_recently_used_origin_is_fetched_again():
    http = StubHttpClient()
    agents = []
    for name in ("a", "b", "c"):
        http.add_directory(_url(name), directory_json(ED25519_TEST_KEY))
        agents.append(_agent(name))
    cache = _cache(http, Clock(NOW_SECONDS), size=2)
    cache.lookup(agents[0])
    cache.lookup(agents[1])
    cache.lookup(agents[0])
    cache.lookup(agents[2])
    assert cache.fetch_count == 3
    cache.lookup(agents[0])
    assert cache.fetch_count == 3
    cache.lookup(agents[1])
    assert cache.fetch_count == 4


def test_request_already_abandoned_starts_no_fetch():
    http = _directory_http()
    cache = _cache(http, Clock(NOW_SECONDS))
    stop = threading.Event()
    stop.set()
    pending, entry = cache.lookup(AGENT, stop)
    assert pending and entry is None
    assert cache.fetch_count == 0
    assert http.call_count == 0


def test_request_abandoned_while_waiting_comes_back_before_its_budget():
    http = _directory_http()
    http.hold()
    timer = ManualTimer()
    cache = _cache(http, Clock(NOW_SECONDS), wait=WAIT_SECONDS, timer=timer)
    stop = threading.Event()
    answers = []
    waiter = threading.Thread(
        target=lambda: answers.append(cache.lookup(AGENT, stop)))
    waiter.start()
    assert wait_until(lambda: timer.waiting == 1)
    stop.set()
    waiter.join()
    http.release()
    assert answers[0] == (True, None)
    # No time passed, so the request did not sit out its budget.
    assert timer.now == 0


def test_failure_under_one_type_does_not_answer_another():
    http = StubHttpClient().add_directory(
        JWKS_URL, directory_json(ED25519_TEST_KEY),
        media_type=JSON_MEDIA_TYPE)
    as_directory = parse_signature_agent(
        'a="' + JWKS_URL + '";type="jwks_uri"', False)[0]
    as_card = parse_signature_agent(
        'a="' + JWKS_URL + '";type="cimd"', False)[0]
    cache = _cache(http, Clock(NOW_SECONDS))
    assert not cache.lookup(as_card)[1].success
    assert cache.lookup(as_directory)[1].success


def test_fetch_that_raises_answers_as_a_failure():
    http = StubHttpClient().add(
        AGENT_DIRECTORY_URL, Route(error=RuntimeError("unexpected")))
    cache = _cache(http, Clock(NOW_SECONDS))
    pending, entry = cache.lookup(AGENT)
    assert not pending
    assert not entry.success


# The time limit on a fetch, and the number run at once.

def test_a_fetch_that_trickles_is_stopped_at_its_time_limit():
    timer = ManualTimer()
    http = StubHttpClient(timer).add(
        AGENT_DIRECTORY_URL,
        Route(directory_json(ED25519_TEST_KEY), declare_length=False,
              trickle=True))
    cache = _cache(http, Clock(NOW_SECONDS), wait=TRICKLE_WAIT_SECONDS,
                   timer=timer)
    # The wait runs out once the first byte is read, as the time limit has
    # to be set before the time moves.
    assert cache.lookup(AGENT) == (True, None)
    assert timer.now == TRICKLE_WAIT_SECONDS
    assert http.bytes_pulled == 1
    timer.advance(FETCH_TIMEOUT_SECONDS - 2 * TRICKLE_WAIT_SECONDS)
    assert http.closed == 0
    timer.advance(TRICKLE_WAIT_SECONDS)
    pending, entry = cache.lookup(AGENT)
    assert not pending
    assert not entry.success
    assert entry.failure_reason == TIMED_OUT
    # The response it was reading is closed, and the fetch ends.
    assert http.closed == 1
    assert wait_until(lambda: cache._runner._running == 0)
    assert cache.fetch_count == 1


def test_a_stopped_fetch_is_remembered_for_the_negative_lifetime():
    timer = ManualTimer()
    clock = Clock(NOW_SECONDS)
    route = Route(directory_json(ED25519_TEST_KEY), held=True)
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, route)
    cache = _cache(http, clock, wait=0, timer=timer)
    cache.lookup(AGENT)
    # The fetch's thread sets its time limit, so the time moves after that.
    assert route.sent.wait(HOLD_LIMIT_SECONDS)
    timer.advance(FETCH_TIMEOUT_SECONDS)
    assert cache.lookup(AGENT)[1].failure_reason == TIMED_OUT
    route.release()
    assert wait_until(lambda: cache._runner._running == 0)
    # The fetch finished after its limit, which changes nothing.
    assert cache.lookup(AGENT)[1].failure_reason == TIMED_OUT
    clock.now += NEGATIVE_LIFETIME_SECONDS
    cache.lookup(AGENT)
    assert cache.fetch_count == 2


def test_a_fetch_stopped_at_its_limit_is_not_logged_by_the_timer(caplog):
    # The timer's callbacks only signal, as a logging handler can wait.
    timer = ManualTimer()
    route = Route(directory_json(ED25519_TEST_KEY), held=True)
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, route)
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, timer=timer)
    caplog.set_level("WARNING", logger=directory.LOGGER.name)
    cache.lookup(AGENT)
    assert wait_until(lambda: http.running == 1)
    advancing = threading.Thread(
        target=timer.advance, args=(FETCH_TIMEOUT_SECONDS,),
        name="advancing")
    advancing.start()
    advancing.join(HOLD_LIMIT_SECONDS)
    assert cache.lookup(AGENT)[1].failure_reason == TIMED_OUT
    route.release()
    assert wait_until(lambda: http.running == 0)
    assert wait_until(lambda: any(
        TIMED_OUT in record.getMessage() for record in caplog.records))
    timed_out = [record for record in caplog.records
                 if TIMED_OUT in record.getMessage()]
    assert len(timed_out) == 1
    assert timed_out[0].threadName != "advancing"


def test_a_fetch_whose_client_never_returns_is_logged_at_its_limit(caplog):
    timer = ManualTimer()
    route = Route(directory_json(ED25519_TEST_KEY), held=True)
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, route)
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, timer=timer)
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)

    def lines():
        return [record.levelname for record in caplog.records
                if TIMED_OUT in record.getMessage()]

    try:
        cache.lookup(AGENT)
        assert route.sent.wait(HOLD_LIMIT_SECONDS)
        timer.advance(FETCH_TIMEOUT_SECONDS)
        # The client still has the request, and the line is written.
        assert wait_until(lambda: lines() == ["WARNING"])
        assert http.running == 1
    finally:
        route.release()
    # The fetch adds no line of its own when the client does return.
    assert wait_until(lambda: cache._runner._running == 0)
    _join_reports()
    assert lines() == ["WARNING"]


def test_a_fetch_whose_client_raises_in_its_abort_is_logged_at_its_limit(
        monkeypatch, caplog):
    timer = ManualTimer()
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, Route(
        directory_json(ED25519_TEST_KEY), trickle=True))
    aborts, get = [], http.get

    def raising(*args):
        response = get(*args)
        aborts.append(response.abort)

        def abort():
            raise RuntimeError("the client could not abort")

        response.abort = abort
        return response

    monkeypatch.setattr(http, "get", raising)
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, timer=timer)
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)

    def lines():
        return [record.levelname for record in caplog.records
                if TIMED_OUT in record.getMessage()]

    try:
        cache.lookup(AGENT)
        assert wait_until(lambda: http.bytes_pulled > 0)
        try:
            timer.advance(FETCH_TIMEOUT_SECONDS)
        except RuntimeError:
            # The timer that calls this drops what it raises.
            pass
        _join_reports()
        assert lines() == ["WARNING"]
        assert cache.lookup(AGENT)[1].failure_reason == TIMED_OUT
    finally:
        for abort in aborts:
            abort()
    assert wait_until(lambda: cache._runner._running == 0)


class _TimerTheTestEnds(SystemTimer):

    """The real timer, whose latest time limit runs out when the test says
    so, on the timer's own thread."""

    def call_later(self, seconds, callback):
        self._latest = TimerHandle(callback)
        return self._latest

    def end_latest(self):
        ended = threading.Event()
        super().call_later(0, self._latest.run)
        super().call_later(0, ended.set)
        assert ended.wait(HOLD_LIMIT_SECONDS)


@pytest.mark.parametrize("raised", [
    RuntimeError, SystemExit, KeyboardInterrupt])
def test_each_response_of_a_fetch_is_aborted_whatever_the_first_abort_raises(
        monkeypatch, caplog, raised):
    timer = _TimerTheTestEnds()
    card = _card(jwks_uri=JWKS_URL)
    http = StubHttpClient().add_directory(
        CARD_URL, card, media_type=JSON_MEDIA_TYPE)
    for url in (JWKS_URL, AGENT_DIRECTORY_URL):
        http.add(url, Route(directory_json(ED25519_TEST_KEY), trickle=True))
    closes, aborted, get = [], [], http.get

    def raising_for_the_card(url, *args):
        response = get(url, *args)
        closes.append(response.close)

        def abort():
            aborted.append(url)
            if url == CARD_URL:
                raise raised("the client could not abort")
            response.close()

        response.abort = abort
        return response

    monkeypatch.setattr(http, "get", raising_for_the_card)
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, timer=timer)
    caplog.set_level("WARNING", logger=directory.LOGGER.name)
    try:
        # The card is read and the keys it names are being read, and then,
        # on the same timer, the keys of another agent.
        for agent, pulled in ((_cimd_agent(), len(card) + 1),
                              (AGENT, len(card) + 2)):
            cache.lookup(agent)
            assert wait_until(lambda: http.bytes_pulled == pulled)
            timer.end_latest()
            assert aborted[-1] == http.requested[-1]
            assert wait_until(lambda: cache._runner._running == 0)
            assert cache.lookup(agent)[1].failure_reason == TIMED_OUT
        assert aborted == [CARD_URL, JWKS_URL, AGENT_DIRECTORY_URL]
        _join_reports()
        assert [record.args[0] for record in caplog.records
                if TIMED_OUT in record.getMessage()] == [
                    JWKS_URL, AGENT_DIRECTORY_URL]
    finally:
        for close in closes:
            close()


def test_a_stop_ends_where_its_log_line_has_no_thread_and_raises(monkeypatch):
    timer = ManualTimer()
    route = Route(directory_json(ED25519_TEST_KEY), held=True)
    http = StubHttpClient().add(AGENT_DIRECTORY_URL, route)
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, timer=timer)
    reported = []

    class Logger(_RaisingLogger):

        def warning(self, message, url, reason):
            reported.append((url, reason))
            super().warning()

    start = threading.Thread.start

    def refuse(thread):
        if thread.name == REPORT_THREAD_NAME:
            raise RuntimeError("can't start new thread")
        start(thread)

    monkeypatch.setattr(cache._fetcher, "_logger", Logger())
    monkeypatch.setattr(directory.threading.Thread, "start", refuse)
    try:
        cache.lookup(AGENT)
        assert route.sent.wait(HOLD_LIMIT_SECONDS)
        timer.advance(FETCH_TIMEOUT_SECONDS)
        assert reported == [(AGENT_DIRECTORY_URL, TIMED_OUT)]
        assert cache.lookup(AGENT)[1].failure_reason == TIMED_OUT
    finally:
        route.release()
    assert wait_until(lambda: cache._runner._running == 0)


class _ClientStoppedAtItsLimit:

    """A client whose request is stopped by the cache's timer as it runs,
    and fails on its own deadline at the same moment."""

    def __init__(self, timer):
        self._timer = timer

    def get(self, url, headers, timeout_seconds):
        self._timer.advance(FETCH_TIMEOUT_SECONDS)
        raise TimeoutError(TIMED_OUT)


@pytest.mark.parametrize("stopped", [False, True])
def test_an_address_is_warned_of_once_for_each_kind_of_document(
        caplog, stopped):
    # Fetched through the cache, which writes the line for a fetch that
    # failed and for one stopped at its time limit.
    timer = ManualTimer()
    clock = Clock(NOW_SECONDS)
    cache = _cache(_ClientStoppedAtItsLimit(timer) if stopped
                   else StubHttpClient(), clock, timer=timer)
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    kinds = (AGENT_TYPE_DIRECTORY, AGENT_TYPE_JWKS_URI, AGENT_TYPE_CIMD)
    url = "https://agent.test/keys"

    def look(kind):
        before = len(caplog.records)
        cache.lookup(SignatureAgentEntry("a", url, kind, url, None))
        # The fetch's thread writes the line after it gives the result.
        assert wait_until(lambda: len(caplog.records) == before + 1)

    for _ in range(2):
        for kind in kinds:
            look(kind)
        clock.now += NEGATIVE_LIFETIME_SECONDS + 1
    assert [record.levelname for record in caplog.records] == \
        ["WARNING"] * 3 + ["DEBUG"] * 3


def test_an_address_warned_of_is_held_cut_however_long_it_is():
    fetcher = _fetcher(StubHttpClient())
    url = AGENT_DIRECTORY_URL + "?" + "a" * 5000
    assert not fetcher.fetch(
        url, AGENT_TYPE_DIRECTORY, FETCH_TIMEOUT_SECONDS).success
    (_, address), = fetcher._warned
    assert len(address) < 250


def test_the_keys_a_card_names_are_warned_of_as_a_jwks(caplog):
    card_url = "https://agent.test/card"
    keys_url = "https://agent.test/keys"
    http = StubHttpClient().add_directory(card_url, json.dumps({
        "client_id": card_url, "client_name": "Bot", "jwks_uri": keys_url}),
        media_type=JSON_MEDIA_TYPE)
    fetcher = _fetcher(http)
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    for url, kind in ((card_url, AGENT_TYPE_CIMD),
                      (keys_url, AGENT_TYPE_JWKS_URI),
                      (keys_url, AGENT_TYPE_CIMD)):
        assert not fetcher.fetch(url, kind, FETCH_TIMEOUT_SECONDS).success
    assert all("'" + keys_url + "'" in record.getMessage()
               for record in caplog.records)
    assert [record.levelname for record in caplog.records] == [
        "WARNING", "DEBUG", "WARNING"]


def test_a_fetch_that_fails_at_its_limit_as_it_is_stopped_warns_once(
        monkeypatch, caplog):
    timer = ManualTimer()
    cache = _cache(_ClientStoppedAtItsLimit(timer), Clock(NOW_SECONDS),
                   wait=0, timer=timer)
    stop = directory.FetchAttempt.stop

    def failing_first(attempt):
        # The fetch fails on its own deadline after the stop has settled
        # the result and before the attempt is marked stopped.
        cache._fetcher._failed(AGENT.key_url, TIMED_OUT, attempt)
        stop(attempt)

    monkeypatch.setattr(directory.FetchAttempt, "stop", failing_first)
    caplog.set_level("WARNING", logger=directory.LOGGER.name)
    cache.lookup(AGENT)
    assert wait_until(lambda: cache.lookup(AGENT)[1] is not None)
    assert wait_until(lambda: cache._runner._running == 0)
    _join_reports()
    assert len([record for record in caplog.records
                if TIMED_OUT in record.getMessage()]) == 1


def test_no_more_fetches_run_at_once_than_the_concurrency():
    timer = ManualTimer()
    http = StubHttpClient()
    routes = {}
    for name in "abc":
        routes[name] = Route(directory_json(ED25519_TEST_KEY), held=True)
        http.add(_url(name), routes[name])
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, concurrency=2,
                   timer=timer)
    for name in "abc":
        assert cache.lookup(_agent(name)) == (True, None)
    assert wait_until(lambda: http.call_count == 2)
    assert sorted(http.requested) == [_url("a"), _url("b")]
    # The third waits for a thread, and runs once one is free.
    routes["a"].release()
    assert wait_until(lambda: http.call_count == 3)
    assert http.most_running == 2
    routes["b"].release()
    routes["c"].release()
    # A result is recorded a little after the client has answered.
    for name in "abc":
        assert wait_until(
            lambda: cache.lookup(_agent(name))[1] is not None)
        assert cache.lookup(_agent(name))[1].success


def test_a_fetch_waiting_for_a_thread_is_not_failed_by_the_wait(monkeypatch):
    # The fetch that runs keeps its thread until its time limit here.
    monkeypatch.setattr(
        directory, "MIN_FETCH_SECONDS", FETCH_TIMEOUT_SECONDS + 1)
    timer = ManualTimer()
    http = StubHttpClient()
    held = Route(directory_json(ED25519_TEST_KEY), held=True)
    http.add(_url("a"), held)
    http.add_directory(_url("b"), directory_json(ED25519_TEST_KEY))
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, concurrency=1,
                   timer=timer)
    cache.lookup(_agent("a"))
    assert wait_until(lambda: http.running == 1)
    assert cache.lookup(_agent("b")) == (True, None)
    # The time limit runs out for the fetch that was sent, and not for the
    # one waiting for its thread, which is still to come and remembers no
    # failure.
    timer.advance(FETCH_TIMEOUT_SECONDS)
    assert cache.lookup(_agent("a"))[1].failure_reason == TIMED_OUT
    assert cache.lookup(_agent("b")) == (True, None)
    held.release()
    assert wait_until(lambda: http.requested == [_url("a"), _url("b")])
    assert wait_until(lambda: cache.lookup(_agent("b"))[1] is not None)
    assert cache.lookup(_agent("b"))[1].success
    assert cache.fetch_count == 2


def test_a_waiting_fetch_takes_the_thread_of_one_that_has_run_long_enough():
    timer = ManualTimer()
    http = StubHttpClient()
    held = Route(directory_json(ED25519_TEST_KEY), held=True)
    http.add(_url("a"), held)
    http.add_directory(_url("b"), directory_json(ED25519_TEST_KEY))
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, concurrency=1,
                   timer=timer)
    cache.lookup(_agent("a"))
    assert wait_until(lambda: http.running == 1)
    assert cache.lookup(_agent("b")) == (True, None)
    timer.advance(directory.MIN_FETCH_SECONDS)
    assert wait_until(lambda: cache.lookup(_agent("b"))[1] is not None)
    assert cache.lookup(_agent("b"))[1].success
    held.release()
    assert wait_until(lambda: cache._runner._running == 0)
    # The one that made room is not remembered as a failure, so it is asked
    # for again.
    assert wait_until(lambda: cache.lookup(_agent("a"))[1] is not None)
    assert cache.lookup(_agent("a"))[1].success


@pytest.mark.parametrize("host, site", [
    ("example.com", "example.com"), ("a.b.example.com", "example.com"),
    ("A.Example.COM.", "example.com"), ("a.example.co.uk", "example.co.uk"),
    ("co.uk", "co.uk"), ("a.abc.io", "abc.io"), ("a.t.co", "t.co"),
    ("a.xyz.de", "xyz.de"), ("localhost", "localhost"),
    ("192.0.2.1", directory.IP_ADDRESSES),
    ("[2001:db8::1]", directory.IP_ADDRESSES)])
def test_the_site_of_an_address_is_the_end_of_its_host(host, site):
    assert directory.site_of("https://" + host + "/keys") == site


def test_the_default_client_makes_its_tls_settings_once():
    client = UrllibHttpClient()
    settings = client._shared_context()
    assert client._shared_context() is settings
    assert settings.verify_mode == ssl.CERT_REQUIRED
    assert settings.check_hostname
    assert UrllibHttpClient()._shared_context() is not settings


def test_the_default_client_looks_up_four_names_for_each_fetch():
    assert UrllibHttpClient()._lookups._limit == 256
    assert UrllibHttpClient(concurrency=100)._lookups._limit == 400
    evaluator = AgentSignatureEvaluator(
        AgentSignatureConfiguration(concurrency=2))
    client = evaluator._cache._fetcher._http
    assert client._lookups._limit == 8
    client._after_fork()
    assert client._lookups._limit == 8


def test_the_lookups_of_a_site_are_counted_until_they_end():
    lookups = directory._Lookups(16)
    for _ in range(8):
        lookups.start("a.test")
    with pytest.raises(directory.LookupsFull):
        lookups.start("a.test")
    lookups.start("b.test")
    for _ in range(7):
        lookups.end("a.test")
    lookups.start("b.test")
    assert lookups._total == 3


def _runner(limit, max_waiting):
    # A runner whose threads each run one job until it is released, and what
    # the test reads: the jobs that ran, were ended, and were refused.
    timer = ManualTimer()
    runner = directory._FetchRunner(limit, max_waiting, timer)
    ran, ended, refused, released = [], [], [], {}

    def job(name, site):
        released[name] = threading.Event()

        def run():
            ran.append(name)
            released[name].wait(HOLD_LIMIT_SECONDS)

        def end():
            ended.append(name)
            released[name].set()

        return directory._FetchJob(
            run, site, end, lambda: refused.append(name))

    return runner, timer, job, ran, ended, refused, released


def test_the_sites_that_wait_take_turns():
    runner, _, job, ran, ended, _, released = _runner(1, 10)
    for name, site in (("a1", "a"), ("a2", "a"), ("a3", "a"), ("b1", "b")):
        assert runner.submit(job(name, site))
    for count, name in enumerate(("a1", "a2", "b1", "a3"), 1):
        assert wait_until(lambda: len(ran) == count)
        assert ran[-1] == name
        released[name].set()
    assert wait_until(lambda: runner._running == 0)
    assert ended == []


def test_a_thread_counts_as_running_as_it_takes_the_next_fetch(monkeypatch):
    runner, _, job, ran, _, _, released = _runner(1, 10)
    counts = []
    following = runner._next

    def count():
        counts.append(runner._running)
        return following()

    monkeypatch.setattr(runner, "_next", count)
    for name in ("a1", "a2", "a3"):
        runner.submit(job(name, "a"))
    for event in released.values():
        event.set()
    assert wait_until(lambda: runner._running == 0)
    assert ran == ["a1", "a2", "a3"]
    assert counts == [1, 1, 1]


def test_the_oldest_fetch_of_a_site_over_its_share_makes_room_first():
    runner, timer, job, ran, ended, _, released = _runner(8, 10)
    names = ["b1", "a1", "a2", "c1", "d1", "e1", "f1", "g1"]
    for name in names:
        runner.submit(job(name, name[0]))
    assert wait_until(lambda: len(ran) == 8)
    runner.submit(job("h1", "h"))
    assert ended == []
    timer.advance(directory.MIN_FETCH_SECONDS)
    assert wait_until(lambda: "h1" in ran)
    assert ended == ["a1"]
    # No site has more than its share now, so the oldest makes room.
    runner.submit(job("i1", "i"))
    assert wait_until(lambda: "i1" in ran)
    assert ended == ["a1", "b1"]
    for event in released.values():
        event.set()
    assert wait_until(lambda: runner._running == 0 and runner._ending == 0)


def test_a_full_queue_takes_a_fetch_of_a_site_with_fewer_waiting():
    runner, _, job, ran, _, refused, released = _runner(1, 3)
    for name in ("a1", "a2", "a3", "a4"):
        assert runner.submit(job(name, "a"))
    assert not runner.submit(job("a5", "a"))
    assert runner.submit(job("b1", "b"))
    assert refused == ["a2"]
    assert runner.waiting == 3
    for event in released.values():
        event.set()
    assert wait_until(lambda: runner._running == 0)
    assert sorted(ran) == ["a1", "a3", "a4", "b1"]


def _cache_with_keys(names, size):
    http = StubHttpClient()
    for name in names:
        http.add_directory(_url(name), directory_json(ED25519_TEST_KEY))
    cache = _cache(http, Clock(NOW_SECONDS), size=size)
    return cache


def _held(cache):
    return [key.split("//")[1].split(".test")[0] for key in cache._slots]


def test_a_full_cache_drops_an_address_that_gave_no_keys_first():
    cache = _cache_with_keys("abc", 4)
    for name in "axybz":
        cache.lookup(_agent(name))
        assert wait_until(lambda: cache._runner._running == 0)
    assert _held(cache) == ["a", "y", "b", "z"]
    cache.lookup(_agent("c"))
    assert _held(cache) == ["a", "b", "z", "c"]


def test_a_full_cache_drops_a_directory_of_a_site_over_its_share_next():
    names = ["one", "a.big", "b.big", "c.big", "two", "three"]
    cache = _cache_with_keys(names, 5)
    for name in names:
        cache.lookup(_agent(name))
        assert wait_until(lambda: cache._runner._running == 0)
    assert _held(cache) == ["one", "b.big", "c.big", "two", "three"]


def test_a_directory_fetched_after_the_cache_dropped_it_is_not_counted():
    timer = ManualTimer()
    http = StubHttpClient()
    first = Route(directory_json(ED25519_TEST_KEY), held=True)
    http.add(_url("a"), first)
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, size=1, timer=timer)
    slot = cache._slot(_agent("a").key_url, _agent("a").type)
    cache._drop(slot)
    again = cache._slot(_agent("a").key_url, _agent("a").type)
    assert again is not slot
    cache._keep(slot)
    assert not slot.has_keys
    assert cache._slot(_agent("a").key_url, _agent("a").type) is again


def test_a_child_process_makes_its_own_tls_settings():
    client = UrllibHttpClient()
    settings = client._shared_context()
    DirectoryFetcher(client, Clock(NOW_SECONDS),
                     DEFAULT_MAX_RESPONSE_BYTES).after_fork()
    assert client._shared_context() is not settings


# Fetches that stall, each at an address of its own, as a sender may name.
FLOOD = 20


def test_the_queue_of_waiting_fetches_is_bounded():
    timer = ManualTimer()
    http = StubHttpClient()
    http.add_directory(_url("held"), directory_json(ED25519_TEST_KEY))
    routes = []
    for i in range(FLOOD):
        routes.append(Route(directory_json(ED25519_TEST_KEY), held=True))
        http.add(_url("s%d" % i), routes[-1])
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, size=10, concurrency=1,
                   timer=timer)
    bound = min(10, directory.WAITING_FETCHES_PER_THREAD)
    try:
        cache.lookup(_agent("held"))
        assert wait_until(lambda: cache.lookup(_agent("held"))[1] is not None)
        assert cache.lookup(_agent("held"))[1].success
        refused = []
        for i in range(FLOOD):
            pending, entry = cache.lookup(_agent("s%d" % i))
            assert cache._runner.waiting <= bound
            if not pending:
                refused.append((i, entry))
            # An agent held, and asked for meanwhile, answers throughout.
            assert cache.lookup(_agent("held"))[1].success
        assert cache._runner.waiting == bound
        # The first takes the thread, the bound wait, and the rest are
        # refused, as directories that could not be had.
        assert len(refused) == FLOOD - 1 - bound
        assert all(not entry.success and
                   entry.failure_reason == directory.QUEUE_FULL
                   for _, entry in refused)
        # A refused fetch is not remembered, so an agent the cache still
        # holds is asked for again.
        count = cache.fetch_count
        cache.lookup(_agent("s%d" % refused[-1][0]))
        assert cache.fetch_count > count
    finally:
        for route in routes:
            route.release()


def test_a_waiting_fetch_whose_agent_the_cache_dropped_is_not_sent():
    timer = ManualTimer()
    http = StubHttpClient()
    held = Route(directory_json(ED25519_TEST_KEY), held=True)
    http.add(_url("a"), held)
    for name in "bc":
        http.add_directory(_url(name), directory_json(ED25519_TEST_KEY))
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, size=2, concurrency=1,
                   timer=timer)
    cache.lookup(_agent("a"))
    assert wait_until(lambda: http.running == 1)
    cache.lookup(_agent("b"))
    # Agent a is asked for again, so b is the least recently used, and c
    # takes its place in the cache while b's fetch waits.
    cache.lookup(_agent("a"))
    cache.lookup(_agent("c"))
    held.release()
    assert wait_until(lambda: cache.lookup(_agent("c"))[1] is not None)
    assert wait_until(lambda: http.running == 0)
    assert http.requested == [_url("a"), _url("c")]


# The default client stops a request at its time limit, wherever it is.

class _Server:

    """A server on the loopback address that sends what a test gives it,
    then holds the connection open."""

    def __init__(self, response):
        self._listener = socket.socket()
        self._listener.bind(("127.0.0.1", 0))
        self._listener.listen(1)
        self.url = "http://127.0.0.1:%d/keys" % \
            self._listener.getsockname()[1]
        self._response = response
        self.sent = threading.Event()
        self._connection = None
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        try:
            self._connection, _ = self._listener.accept()
        except OSError:
            # The test closed the listener before anything connected.
            return
        self._connection.recv(65536)
        self._connection.sendall(self._response)
        self.sent.set()

    def close(self):
        if self._connection is not None:
            self._connection.close()
        self._listener.close()


def _close_only(sock):
    sock.close()


@pytest.fixture
def woken_only(monkeypatch):
    """Shutting a connection down does not wake a read waiting on it on
    every system, so a test given this leaves the shutdown out, and only
    the request's wake can end the read."""
    monkeypatch.setattr(directory, "_shut_down", _close_only)


@pytest.mark.parametrize("response, reading", [
    pytest.param(b"", "headers", id="no-headers"),
    pytest.param(b"HTTP/1.1 200 OK\r\nContent-Type: text", "headers",
                 id="part-of-the-headers"),
    pytest.param(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{",
                 "body", id="part-of-the-body"),
])
def test_the_default_client_stops_a_request_at_its_time_limit(
        response, reading, woken_only):
    server = _Server(response)
    timer = ManualTimer()
    outcome = []
    headers_read = threading.Event()

    def fetch():
        answer = None
        try:
            answer = UrllibHttpClient(timer).get(
                server.url, {}, CLIENT_TIMEOUT_SECONDS)
            headers_read.set()
            outcome.append(("headers read", b"".join(answer.chunks)))
        except Exception as error:  # noqa: B902
            outcome.append(("raised", type(error).__name__))
        finally:
            if answer is not None:
                answer.close()

    reader = threading.Thread(target=fetch, daemon=True)
    reader.start()
    try:
        assert server.sent.wait(30)
        if reading == "body":
            # Sent is not read. Some systems throw away what a connection
            # has not yet read when it is shut down, so the limit falls due
            # only once the client has the headers.
            assert headers_read.wait(HOLD_LIMIT_SECONDS)
        assert not outcome
        timer.advance(CLIENT_TIMEOUT_SECONDS)
        reader.join(30)
        assert not reader.is_alive()
        # The request ended at the limit, which reads as the limit and not
        # as the end of the response.
        assert outcome == [("raised", "TimeoutError")]
    finally:
        server.close()


def test_the_default_client_stops_a_tls_handshake_at_its_time_limit(
        woken_only):
    # The server reads the start of the handshake and answers nothing. The
    # handshake waits only where the client can wake it, so this also fails
    # if http.client no longer takes the client's TLS context.
    server = _Server(b"")
    timer = ManualTimer()
    outcome = []

    def fetch():
        try:
            UrllibHttpClient(timer).get(
                server.url.replace("http:", "https:"), {},
                CLIENT_TIMEOUT_SECONDS)
            outcome.append("answered")
        except Exception as error:  # noqa: B902
            outcome.append(error)

    reader = threading.Thread(target=fetch, daemon=True)
    reader.start()
    try:
        assert server.sent.wait(HOLD_LIMIT_SECONDS)
        assert not outcome
        timer.advance(CLIENT_TIMEOUT_SECONDS)
        reader.join(HOLD_LIMIT_SECONDS)
        assert not reader.is_alive()
        # urllib gives a failure to connect as a URLError, and its reason
        # gives the time limit as the fetch's reason.
        assert len(outcome) == 1
        assert isinstance(outcome[0], urllib.error.URLError)
        assert isinstance(outcome[0].reason, TimeoutError)
    finally:
        server.close()


# A body that, with the headers, fills one TLS record longer than one read
# of the response, so the rest of the record is decrypted and held while
# the socket has nothing more to read.
TLS_BODY = b"{" + b" " * 12000 + b"}"


def _certificate():
    """A key and a certificate for the loopback address, made for the
    test, as PEM text."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "loopback")])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = x509.CertificateBuilder().subject_name(name).issuer_name(
        name).public_key(key.public_key()).serial_number(
        x509.random_serial_number()).not_valid_before(
        now - datetime.timedelta(days=1)).not_valid_after(
        now + datetime.timedelta(days=1)).add_extension(
        x509.SubjectAlternativeName([
            x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
            x509.DNSName(TUNNELED_HOST)]), critical=False).add_extension(
        x509.BasicConstraints(ca=True, path_length=None),
        critical=True).sign(key, hashes.SHA256())
    return (key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()),
        certificate.public_bytes(serialization.Encoding.PEM))


class _TlsServer(_Server):

    """A server on the loopback address that answers over TLS."""

    def __init__(self, response, tmp_path):
        key, certificate = _certificate()
        (tmp_path / "key.pem").write_bytes(key)
        (tmp_path / "certificate.pem").write_bytes(certificate)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(
            str(tmp_path / "certificate.pem"), str(tmp_path / "key.pem"))
        self.certificate = certificate.decode("ascii")
        super(_TlsServer, self).__init__(response)
        self.url = self.url.replace("http:", "https:")

    def _serve(self):
        try:
            connection, _ = self._listener.accept()
            self._connection = self.context.wrap_socket(
                connection, server_side=True)
        except OSError:
            return
        self._connection.recv(65536)
        self._connection.sendall(self._response)
        self.sent.set()


TLS_RESPONSE = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % \
    len(TLS_BODY) + TLS_BODY


def _trust(monkeypatch, server):
    trusting = ssl.create_default_context(cadata=server.certificate)
    monkeypatch.setattr(ssl, "_create_default_https_context",
                        lambda: trusting)


def test_the_default_client_reads_a_response_over_tls(monkeypatch, tmp_path):
    server = _TlsServer(TLS_RESPONSE, tmp_path)
    _trust(monkeypatch, server)
    try:
        # The real timer, so a read that waits for data already held ends
        # at the hold limit rather than never.
        answer = UrllibHttpClient(SystemTimer()).get(
            server.url, {}, HOLD_LIMIT_SECONDS)
        assert answer.status == 200
        assert b"".join(answer.chunks) == TLS_BODY
        answer.close()
    finally:
        server.close()


# The host a proxy is asked to open a tunnel to.
TUNNELED_HOST = "agent.test"


class _TunnelProxy(_TlsServer):

    """A proxy on the loopback address that opens a tunnel, and answers
    over TLS through it as the host the tunnel was opened to. requested is
    the request line it was sent, or None."""

    requested = None

    def _serve(self):
        try:
            connection, _ = self._listener.accept()
        except OSError:
            return
        request = b""
        while b"\r\n\r\n" not in request:
            part = connection.recv(65536)
            if not part:
                return
            request += part
        self.requested = request.split(b"\r\n", 1)[0]
        connection.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        self._connection = self.context.wrap_socket(
            connection, server_side=True)
        self._connection.recv(65536)
        self._connection.sendall(self._response)
        self.sent.set()


def test_the_default_client_uses_no_proxy(monkeypatch, tmp_path):
    # A proxy would connect to an address the client never checked, so the
    # one the process names is not used, and the request goes to the host.
    proxy = _TunnelProxy(TLS_RESPONSE, tmp_path)
    server = _TlsServer(TLS_RESPONSE, tmp_path)
    _trust(monkeypatch, server)
    monkeypatch.setattr(
        urllib.request, "getproxies",
        lambda: {"https": proxy.url.replace("https:", "http:")})
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: False)
    try:
        answer = UrllibHttpClient(SystemTimer()).get(
            server.url, {}, HOLD_LIMIT_SECONDS)
        assert answer.status == 200
        assert b"".join(answer.chunks) == TLS_BODY
        answer.close()
        assert proxy.requested is None
    finally:
        proxy.close()
        server.close()


# The addresses a name resolves to are each checked before any is connected
# to.

def _resolving_name_to(monkeypatch, *hosts, port=443):
    def getaddrinfo(host, *args, **kwargs):
        return [(socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
                 (address, port, 0, 0)) if ":" in address else
                (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
                 (address, port)) for address in hosts]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


def _connecting_to(monkeypatch):
    """Records each address the client connects to, and refuses every one
    but the loopback address at once, so a test whose client tries one it
    should not fails rather than waits."""
    targets = []
    connect_one = directory._Exchange._connect_one

    def record(self, sock, target, share_end=None):
        targets.append(target[0])
        if target[0] != LOOPBACK:
            raise directory._ConnectFailed(
                errno.ECONNREFUSED, "the connection was refused")
        return connect_one(self, sock, target, share_end)

    monkeypatch.setattr(directory._Exchange, "_connect_one", record)
    return targets


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.0.0.1", "169.254.169.254"])
def test_a_name_that_resolves_to_a_refused_address_is_not_fetched(
        monkeypatch, caplog, address):
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    monkeypatch.setattr(directory, "_connectable", CONNECTABLE)
    _resolving_name_to(monkeypatch, address)
    targets = _connecting_to(monkeypatch)
    timer = ManualTimer()
    entry = DirectoryFetcher(
        UrllibHttpClient(timer), Clock(NOW_SECONDS),
        DEFAULT_MAX_RESPONSE_BYTES, timer=timer).fetch(
        AGENT_DIRECTORY_URL, AGENT_TYPE_DIRECTORY, FETCH_TIMEOUT_SECONDS)
    assert not entry.success
    assert entry.failure_reason == directory.ADDRESS_REFUSED
    assert targets == []
    # Nothing was connected to, so nothing failed to warn of.
    assert [record.levelname for record in caplog.records] == ["DEBUG"]


def test_a_refused_address_is_passed_over_for_one_that_may_be_connected(
        monkeypatch):
    server = _Server(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}")
    port = int(server.url.split(":")[2].split("/")[0])
    # The loopback address stands for a public one, as it is allowed here.
    _resolving_name_to(monkeypatch, "10.0.0.1", "169.254.169.254", LOOPBACK,
                       port=port)
    targets = _connecting_to(monkeypatch)
    try:
        answer = UrllibHttpClient(ManualTimer()).get(
            "http://agent.test:%d/keys" % port, {}, HOLD_LIMIT_SECONDS)
        assert answer.status == 200
        assert b"".join(answer.chunks) == b"{}"
        answer.close()
        assert targets == [LOOPBACK]
    finally:
        server.close()


@pytest.mark.parametrize("host,connectable", [
    ("2606:4700::1111", True),
    ("2606:4700::1111%2", True),
    ("fe80::1%eth0", False),
    ("fe80::1", False),
    ("8.8.8.8", True),
    ("10.0.0.1", False),
    ("agent.test", False),
    ("", False),
])
def test_an_address_a_resolver_gives_is_read_without_its_zone(
        host, connectable):
    assert CONNECTABLE(host) is connectable


@pytest.mark.parametrize("address", ["::1", "fd00::1", "fe80::1",
                                     "::ffff:127.0.0.1", "64:ff9b::a00:1"])
def test_a_name_that_resolves_to_a_refused_ipv6_address_is_not_fetched(
        monkeypatch, address):
    monkeypatch.setattr(directory, "_connectable", CONNECTABLE)
    _resolving_name_to(monkeypatch, address)
    targets = _connecting_to(monkeypatch)
    timer = ManualTimer()
    entry = DirectoryFetcher(
        UrllibHttpClient(timer), Clock(NOW_SECONDS),
        DEFAULT_MAX_RESPONSE_BYTES, timer=timer).fetch(
        AGENT_DIRECTORY_URL, AGENT_TYPE_DIRECTORY, FETCH_TIMEOUT_SECONDS)
    assert entry.failure_reason == directory.ADDRESS_REFUSED
    assert targets == []


def test_a_name_that_resolves_to_a_public_ipv6_address_is_connected_to(
        monkeypatch):
    monkeypatch.setattr(directory, "_connectable", CONNECTABLE)
    _resolving_name_to(monkeypatch, "fd00::1", "2606:4700::1111")
    targets = _connecting_to(monkeypatch)
    timer = ManualTimer()
    entry = DirectoryFetcher(
        UrllibHttpClient(timer), Clock(NOW_SECONDS),
        DEFAULT_MAX_RESPONSE_BYTES, timer=timer).fetch(
        AGENT_DIRECTORY_URL, AGENT_TYPE_DIRECTORY, FETCH_TIMEOUT_SECONDS)
    # The test refuses the connection, so the fetch fails, though not as an
    # address that may not be fetched.
    assert not entry.success
    assert entry.failure_reason != directory.ADDRESS_REFUSED
    assert targets == ["2606:4700::1111"]


# The cache and the default client together, as the element runs them. Both
# stop a fetch at the same moment, and neither may hold up the timer.

# A key set's headers and the first byte of its body, after which the
# server sends nothing more, so a read of the body waits.
STALLED_BODY = (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                b"Content-Length: 100\r\n\r\n{")
# A limit short enough that a test with the real timer ends at once.
SHORT_FETCH_TIMEOUT_SECONDS = 0.2


def _reading_bodies():
    """The number of threads waiting inside a read of a body."""
    count = 0
    for frame in sys._current_frames().values():
        names = set()
        while frame is not None:
            names.add(frame.f_code.co_name)
            frame = frame.f_back
        if "_read_body" in names and "readinto" in names:
            count += 1
    return count


class _ClientWithItsOwnLimit:

    """The default client, given a time limit of its own rather than the
    time the fetch has left."""

    def __init__(self, client, timeout_seconds):
        self._client = client
        self._timeout_seconds = timeout_seconds

    def get(self, url, headers, timeout_seconds):
        return self._client.get(url, headers, self._timeout_seconds)


def _stalled_fetches(monkeypatch, timer, fetch_timeout, count,
                     client_timeout=None):
    # The loopback address is refused in use, and allowed here so the
    # server can be reached.
    monkeypatch.setattr(directory, "is_safe_url", lambda url: True)
    servers = [_Server(STALLED_BODY) for _ in range(count)]
    clock = Clock(NOW_SECONDS)
    client = UrllibHttpClient(timer)
    if client_timeout is not None:
        client = _ClientWithItsOwnLimit(client, client_timeout)
    cache = DirectoryCache(
        DirectoryFetcher(client, clock,
                         DEFAULT_MAX_RESPONSE_BYTES, timer=timer),
        clock, 10, LIFETIME_SECONDS, NEGATIVE_LIFETIME_SECONDS, 0,
        fetch_timeout, count, timer)
    agents = [SignatureAgentEntry("a", server.url, AGENT_TYPE_JWKS_URI,
                                  server.url, None) for server in servers]
    return servers, cache, agents


def _failure_reason(cache, agent):
    pending, entry = cache.lookup(agent)
    return None if pending else entry.failure_reason


def test_the_cache_and_the_default_client_stop_a_fetch_together(
        monkeypatch, woken_only):
    # A limit only the hand-moved timer reaches, so no read of a socket
    # times out first.
    timer = ManualTimer()
    servers, cache, agents = _stalled_fetches(
        monkeypatch, timer, CLIENT_TIMEOUT_SECONDS, 2)
    try:
        for agent in agents:
            assert cache.lookup(agent) == (True, None)
        assert wait_until(lambda: _reading_bodies() == 2)
        # Each fetch's two limits fall due at once, the cache's first. The
        # timer runs them all and is not held up by a read.
        advancing = threading.Thread(
            target=timer.advance, args=(CLIENT_TIMEOUT_SECONDS,),
            daemon=True)
        advancing.start()
        advancing.join(HOLD_LIMIT_SECONDS)
        assert not advancing.is_alive()
        for agent in agents:
            assert _failure_reason(cache, agent) == TIMED_OUT
        # The fetch threads are woken, and end.
        assert wait_until(lambda: _reading_bodies() == 0)
    finally:
        for server in servers:
            server.close()


def test_the_real_timer_stops_one_stalled_fetch_after_another(
        monkeypatch, woken_only):
    timer = SystemTimer()
    # The client is given a limit far beyond the test, so no socket times
    # out, and only the cache's stop, run by the timer, ends each fetch.
    servers, cache, agents = _stalled_fetches(
        monkeypatch, timer, SHORT_FETCH_TIMEOUT_SECONDS, 3,
        CLIENT_TIMEOUT_SECONDS)
    stopped = []
    timed_out = cache._fetcher.timed_out

    def stop(url):
        stopped.append(url)
        return timed_out(url)

    monkeypatch.setattr(cache._fetcher, "timed_out", stop)
    try:
        for count, agent in enumerate(agents, 1):
            cache.lookup(agent)
            # Each limit fires, so the one before it held nothing up. A
            # timer that runs late passes, as long as it runs within the
            # hold limit.
            assert wait_until(
                lambda: _failure_reason(cache, agent) == TIMED_OUT)
            assert stopped == [a.key_url for a in agents[:count]]
        assert wait_until(lambda: _reading_bodies() == 0)
    finally:
        for server in servers:
            server.close()


def test_a_read_that_is_stopped_gives_the_limit_as_the_reason(
        monkeypatch, woken_only):
    # The timer is not moved and the client is given a limit far beyond the
    # test, so only the stop can end the read of the body, and only the
    # read can say why it ended.
    monkeypatch.setattr(directory, "is_safe_url", lambda url: True)
    server = _Server(STALLED_BODY)
    timer = ManualTimer()
    fetcher = DirectoryFetcher(
        _ClientWithItsOwnLimit(UrllibHttpClient(timer),
                               CLIENT_TIMEOUT_SECONDS),
        Clock(NOW_SECONDS), DEFAULT_MAX_RESPONSE_BYTES, timer=timer)
    attempt = FetchAttempt()
    entries = []
    fetching = threading.Thread(target=lambda: entries.append(fetcher.fetch(
        server.url, AGENT_TYPE_JWKS_URI, FETCH_TIMEOUT_SECONDS, attempt)),
        daemon=True)
    fetching.start()
    try:
        assert wait_until(lambda: _reading_bodies() == 1)
        attempt.stop()
        fetching.join(HOLD_LIMIT_SECONDS)
        assert not fetching.is_alive()
        assert entries[0].failure_reason == TIMED_OUT
    finally:
        server.close()


class _ShortBodyClient:

    """A client whose response ends a byte before its declared length,
    with any further headers a test gives it."""

    def __init__(self, headers=None):
        self._headers = headers or {}

    def get(self, url, headers, timeout_seconds):
        body = directory_json(ED25519_TEST_KEY).encode("utf-8")
        answer = {"content-type": DIRECTORY_MEDIA_TYPE}
        answer.update(self._headers)
        return HttpResponse(200, url, answer, len(body) + 1, iter([body]))


class _DecodingClient:

    """A client that decodes a compressed response, giving the decoded
    body with the length the server declared for the encoded one."""

    def get(self, url, headers, timeout_seconds):
        body = directory_json(ED25519_TEST_KEY).encode("utf-8")
        return HttpResponse(
            200, url, {"content-type": DIRECTORY_MEDIA_TYPE,
                       "content-encoding": "gzip"},
            len(body) + ENCODED_EXTRA_BYTES, iter([body]))


# How much longer than the decoded body the encoded one is, as compressing
# a short document can make it.
ENCODED_EXTRA_BYTES = 20


def test_a_decoded_body_is_read_whatever_length_was_declared():
    assert _fetch(_DecodingClient()).success


@pytest.mark.parametrize("headers", [
    pytest.param({}, id="no-encoding"),
    # The identity encoding leaves the body as it is, so its length is the
    # body's own.
    pytest.param({"content-encoding": " Identity "}, id="identity"),
])
def test_a_body_shorter_than_its_declared_length_is_not_read(headers):
    entry = _fetch(_ShortBodyClient(headers))
    assert not entry.success
    assert entry.failure_reason == directory.SHORT_BODY


def test_a_stop_after_the_wait_for_data_still_reads_as_the_stop(
        monkeypatch):
    # The stop lands once the wait for data has ended and before the read,
    # whose connection it has shut down, so the read gives no bytes. The
    # server sends no body, so nothing is held to read before it.
    server = _Server(HEADERS_WITHOUT_BODY)
    stop_next = threading.Event()
    wait = directory._Exchange._wait

    def stop_then_wait(self, sock, events=selectors.EVENT_WRITE,
                       share_end=None):
        if events == selectors.EVENT_READ and stop_next.is_set():
            stop_next.clear()
            self.stop()
            return True
        return wait(self, sock, events, share_end)

    monkeypatch.setattr(directory._Exchange, "_wait", stop_then_wait)
    answer = UrllibHttpClient(ManualTimer()).get(
        server.url, {}, CLIENT_TIMEOUT_SECONDS)
    try:
        stop_next.set()
        with pytest.raises(TimeoutError):
            b"".join(answer.chunks)
    finally:
        answer.close()
        server.close()


# A response's headers, declaring a body the server never sends.
HEADERS_WITHOUT_BODY = b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n"


class _ClosingServer(_Server):

    """A server that closes the connection once it has sent the response."""

    def _serve(self):
        super(_ClosingServer, self)._serve()
        if self._connection is not None:
            self._connection.close()


def test_a_server_that_closes_before_the_declared_length_gives_a_short_body(
        monkeypatch):
    monkeypatch.setattr(directory, "is_safe_url", lambda url: True)
    server = _ClosingServer(STALLED_BODY)
    try:
        timer = ManualTimer()
        entry = DirectoryFetcher(
            UrllibHttpClient(timer), Clock(NOW_SECONDS),
            DEFAULT_MAX_RESPONSE_BYTES, timer=timer).fetch(
            server.url, AGENT_TYPE_JWKS_URI, FETCH_TIMEOUT_SECONDS)
        assert entry.failure_reason == directory.SHORT_BODY
    finally:
        server.close()


class _LateTimer(SystemTimer):

    """A timer in real time whose callbacks fall due after the test ends,
    as on a machine too busy to run the timer's thread on time."""

    def call_later(self, seconds, callback):
        return TimerHandle(callback)


def test_a_read_that_times_out_at_the_limit_gives_the_limit_as_the_reason(
        monkeypatch):
    # The socket's own time limit, set to the time the fetch has left, ends
    # the read before the timer stops the fetch.
    timer = _LateTimer()
    servers, cache, agents = _stalled_fetches(
        monkeypatch, timer, SHORT_FETCH_TIMEOUT_SECONDS, 1)
    try:
        assert cache.lookup(agents[0]) == (True, None)
        assert wait_until(
            lambda: _failure_reason(cache, agents[0]) is not None)
        assert _failure_reason(cache, agents[0]) == TIMED_OUT
    finally:
        for server in servers:
            server.close()


class _FailingClient:

    """A client whose request fails, after the time it is given has passed
    on the timer."""

    def __init__(self, timer, failure, seconds):
        self._timer = timer
        self._failure = failure
        self._seconds = seconds

    def get(self, url, headers, timeout_seconds):
        self._timer.now += self._seconds
        raise self._failure


@pytest.mark.parametrize("failure, seconds, reason", [
    pytest.param(TimeoutError("timed out"), 0, TIMED_OUT, id="timeout"),
    # How urllib gives a timeout while connecting, in the TLS handshake or
    # while sending.
    pytest.param(urllib.error.URLError(TimeoutError("timed out")), 0,
                 TIMED_OUT, id="timeout-in-urlerror"),
    pytest.param(ConnectionResetError("the connection was reset"),
                 FETCH_TIMEOUT_SECONDS, TIMED_OUT, id="failure-at-the-limit"),
    pytest.param(ConnectionResetError("the connection was reset"),
                 FETCH_TIMEOUT_SECONDS - TRICKLE_WAIT_SECONDS,
                 "the connection was reset", id="failure-within-the-limit"),
])
def test_a_timeout_or_a_failure_at_the_limit_gives_the_limit_as_the_reason(
        failure, seconds, reason):
    timer = ManualTimer()
    entry = _fetch(_FailingClient(timer, failure, seconds), timer=timer)
    assert not entry.success
    assert entry.failure_reason == reason


class _ClientWithoutAbort:

    """A client whose response gives no abort, and whose close waits until
    the test lets it finish, as a close that waits for a read does."""

    def __init__(self):
        self.closing = threading.Event()
        self.close_may_finish = threading.Event()

    def get(self, url, headers, timeout_seconds):
        def close():
            self.closing.set()
            # Longer than the test waits for anything, so a close run by
            # the timer would hold the timer past every check.
            self.close_may_finish.wait(2 * HOLD_LIMIT_SECONDS)

        def chunks():
            yield b"{"
            self.close_may_finish.wait(HOLD_LIMIT_SECONDS)
            raise ConnectionError("the response was closed")

        return HttpResponse(200, url, {"content-type": JSON_MEDIA_TYPE},
                            None, chunks(), close)


def test_a_close_that_waits_holds_up_no_time_limit():
    timer = ManualTimer()
    client = _ClientWithoutAbort()
    cache = _cache(client, Clock(NOW_SECONDS), wait=0, timer=timer)
    agent = parse_signature_agent(
        'a="' + JWKS_URL + '";type="jwks_uri"', False)[0]
    try:
        cache.lookup(agent)
        assert wait_until(lambda: http_reading(cache))
        advancing = threading.Thread(
            target=timer.advance, args=(FETCH_TIMEOUT_SECONDS,), daemon=True)
        advancing.start()
        assert wait_until(lambda: not advancing.is_alive())
        assert cache.lookup(agent)[1].failure_reason == TIMED_OUT
        # The close runs, on a thread of its own.
        assert client.closing.wait(HOLD_LIMIT_SECONDS)
    finally:
        client.close_may_finish.set()


def http_reading(cache):
    return cache.fetch_count == 1 and _reading_stub_bodies() == 1


def _reading_stub_bodies():
    count = 0
    for frame in sys._current_frames().values():
        names = set()
        while frame is not None:
            names.add(frame.f_code.co_name)
            frame = frame.f_back
        if "_read_body" in names and "chunks" in names:
            count += 1
    return count


class _TimerThatCannotStart(ManualTimer):

    def __init__(self, raised):
        super(_TimerThatCannotStart, self).__init__()
        self._raised = raised

    def call_later(self, seconds, callback):
        raise self._raised


def _not_read(caplog, count=None):
    # The level of each line that says a directory could not be read, and why
    # it could not, once there are as many as count.
    start = "The key directory at '%s' could not be read because " \
        % AGENT_DIRECTORY_URL

    def found():
        return [(record.levelname,
                 record.getMessage()[len(start):].split(". The request")[0])
                for record in caplog.records
                if record.getMessage().startswith(start)]

    if count is not None:
        assert wait_until(lambda: len(found()) >= count)
    return found()


# What an exception gives as the reason, and how a log line carries it.
NOT_STARTED = [
    (RuntimeError("no new thread"), "no new thread"),
    (MemoryError(), "MemoryError"),
]


@pytest.mark.parametrize("raised,reason", NOT_STARTED)
def test_a_timer_that_cannot_start_gives_a_failure_and_one_debug_line(
        caplog, raised, reason):
    http = _directory_http()
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    cache = _cache(http, Clock(NOW_SECONDS),
                   timer=_TimerThatCannotStart(raised))
    pending, entry = cache.lookup(AGENT)
    assert not pending
    assert entry.failure_reason == reason
    assert http.call_count == 0
    assert wait_until(lambda: cache._runner._running == 0)
    assert _not_read(caplog, 1) == [("DEBUG", reason)]
    # The address still has its warning.
    assert cache._fetcher._warned == set()


@pytest.mark.parametrize("raised,reason", NOT_STARTED)
def test_a_fetch_with_no_thread_gives_a_failure_and_one_debug_line(
        caplog, monkeypatch, raised, reason):
    http = _directory_http()
    clock = Clock(NOW_SECONDS)
    cache = _cache(http, clock)
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)

    def refuse(thread):
        raise raised

    with monkeypatch.context() as patch:
        patch.setattr(directory.threading.Thread, "start", refuse)
        # The second lookup is given the failure of the first.
        for _ in range(2):
            pending, entry = cache.lookup(AGENT)
            assert not pending
            assert entry.failure_reason == reason
    assert cache.fetch_count == 1
    assert http.call_count == 0
    assert _not_read(caplog) == [("DEBUG", reason)]
    assert cache._fetcher._warned == set()
    clock.now += NEGATIVE_LIFETIME_SECONDS + 1
    assert cache.lookup(AGENT)[1].success


def test_a_fetch_that_ends_before_its_start_raises_keeps_its_result(
        caplog, monkeypatch):
    http = _directory_http()
    cache = _cache(http, Clock(NOW_SECONDS))
    caplog.set_level("DEBUG", logger=directory.LOGGER.name)
    start = threading.Thread.start

    def start_and_raise(thread):
        start(thread)
        thread.join(HOLD_LIMIT_SECONDS)
        raise RuntimeError("raised once the thread had run")

    with monkeypatch.context() as patch:
        patch.setattr(directory.threading.Thread, "start", start_and_raise)
        assert cache.lookup(AGENT)[1].success
    assert http.call_count == 1
    assert _not_read(caplog) == []


# The default client's limit covers finding the host's addresses and every
# attempt to connect to one of them.

class _UnansweredSocket(socket.socket):

    """A socket whose attempt to connect starts and is never answered, as
    one to a host that drops every packet. Systems differ in what a
    loopback listener with a full queue does with one more attempt, so the
    attempt is made here rather than left to the system. The socket is one
    end of a pair, and _SilentSelector never reports it as connected."""

    def connect_ex(self, address):
        return errno.EINPROGRESS


class _SilentSelector(selectors.DefaultSelector):

    """The system's selector, for which an unanswered attempt never becomes
    ready to write. It is waited on for data instead, which the other end of
    its pair never sends."""

    def register(self, fileobj, events, data=None):
        if isinstance(fileobj, _UnansweredSocket):
            events = selectors.EVENT_READ
        return super().register(fileobj, events, data)


class _Unanswering:

    """Makes the sockets the default client connects with, each one an
    unanswered attempt."""

    def __init__(self, count):
        self._pairs = []
        for _ in range(count):
            self._pairs.append(socket.socketpair())
        self._unused = list(self._pairs)

    def socket(self, *args, **kwargs):
        if not self._unused:
            raise OSError(errno.EMFILE, "no unanswered socket is left")
        near, _ = self._unused.pop()
        return _UnansweredSocket(fileno=near.detach())

    def used(self):
        """The far end of each socket made so far."""
        return [far for pair in self._pairs if pair not in self._unused
                for far in pair[1:]]

    def close(self):
        for near, far in self._pairs:
            near.close()
            far.close()


class _SocketModule:

    """The socket module as the client sees it, with the sockets it
    connects with made by a test."""

    def __init__(self, make):
        self.socket = make

    def __getattr__(self, name):
        return getattr(socket, name)


def _connecting_with(monkeypatch, make, selector=_SilentSelector):
    """The default client connects with the sockets make gives it, and waits
    for them with the selector."""
    monkeypatch.setattr(directory, "socket", _SocketModule(make))
    monkeypatch.setattr(directory.selectors, "DefaultSelector", selector)


# The port an unanswering host is asked on, which no socket is opened for.
UNANSWERED_PORT = 9
# The addresses an unanswering host resolves to.
UNANSWERING_ADDRESSES = 3


def _resolving_to(monkeypatch, port, count, called, release=None):
    def getaddrinfo(host, *args, **kwargs):
        called.set()
        if release is not None:
            release.wait(2 * HOLD_LIMIT_SECONDS)
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
                 ("127.0.0.1", port))] * count

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


def _fetch_in_thread(timer, url):
    outcome = []

    def fetch():
        try:
            UrllibHttpClient(timer).get(url, {}, CLIENT_TIMEOUT_SECONDS)
            outcome.append("answered")
        except Exception as error:  # noqa: B902
            outcome.append(type(error).__name__)

    reader = threading.Thread(target=fetch, daemon=True)
    reader.start()
    return reader, outcome


def test_the_default_client_stops_connecting_to_unanswering_addresses(
        monkeypatch):
    unanswering = _Unanswering(UNANSWERING_ADDRESSES)
    _connecting_with(monkeypatch, unanswering.socket)
    called = threading.Event()
    _resolving_to(monkeypatch, UNANSWERED_PORT, UNANSWERING_ADDRESSES,
                  called)
    timer = ManualTimer()
    try:
        reader, outcome = _fetch_in_thread(
            timer, "http://agent.test:%d/keys" % UNANSWERED_PORT)
        assert called.wait(HOLD_LIMIT_SECONDS)
        assert wait_until(lambda: _connecting() == 1)
        assert not outcome
        timer.advance(CLIENT_TIMEOUT_SECONDS)
        reader.join(HOLD_LIMIT_SECONDS)
        assert not reader.is_alive()
        assert outcome and outcome[0] != "answered"
    finally:
        unanswering.close()


def test_the_default_client_stops_while_the_host_is_being_resolved(
        monkeypatch):
    called = threading.Event()
    release = threading.Event()
    _resolving_to(monkeypatch, 9, 1, called, release)
    timer = ManualTimer()
    try:
        reader, outcome = _fetch_in_thread(timer, "http://agent.test/keys")
        assert called.wait(HOLD_LIMIT_SECONDS)
        timer.advance(CLIENT_TIMEOUT_SECONDS)
        reader.join(HOLD_LIMIT_SECONDS)
        assert not reader.is_alive()
        assert outcome and outcome[0] != "answered"
    finally:
        release.set()


def _connecting():
    """The number of threads waiting to connect."""
    count = 0
    for frame in sys._current_frames().values():
        names = set()
        while frame is not None:
            names.add(frame.f_code.co_name)
            frame = frame.f_back
        if "create_connection" in names or "_connect_one" in names:
            count += 1
    return count


def test_the_default_client_tries_the_next_address_when_one_refuses(
        monkeypatch):
    refused = socket.socket()
    refused.bind(("127.0.0.1", 0))
    refused_port = refused.getsockname()[1]
    # Closed without listening, so a connection to it is refused at once.
    refused.close()
    server = _Server(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}")
    port = int(server.url.split(":")[2].split("/")[0])

    def getaddrinfo(host, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
                 ("127.0.0.1", refused_port)),
                (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
                 ("127.0.0.1", port))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    try:
        # The timer is moved by hand, so the time left never runs out here.
        # The test ends only if the client moves on from the refused address.
        answer = UrllibHttpClient(ManualTimer()).get(
            "http://agent.test:%d/keys" % port, {}, HOLD_LIMIT_SECONDS)
        assert answer.status == 200
        assert b"".join(answer.chunks) == b"{}"
        answer.close()
    finally:
        server.close()


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs os.fork")
def test_a_child_process_fetches_though_its_parent_was_fetching():
    timer = ManualTimer()
    http = StubHttpClient()
    held = Route(directory_json(ED25519_TEST_KEY), held=True)
    http.add(_url("a"), held)
    http.add_directory(_url("b"), directory_json(ED25519_TEST_KEY))
    cache = _cache(http, Clock(NOW_SECONDS), wait=0, concurrency=1,
                   timer=timer)
    cache.lookup(_agent("a"))
    assert wait_until(lambda: http.running == 1)
    reader, writer = os.pipe()
    with warnings.catch_warnings():
        # Forking while threads run is the case this test is about.
        warnings.simplefilter("ignore", DeprecationWarning)
        child = os.fork()
    if child == 0:
        # The child has no thread running agent a's fetch, so it must start
        # its own fetches rather than wait for that one.
        os.close(reader)
        found = wait_until(lambda: cache.lookup(_agent("b"))[1] is not None
                           and cache.lookup(_agent("b"))[1].success)
        os.write(writer, b"1" if found else b"0")
        os._exit(0)
    os.close(writer)
    try:
        answer = os.read(reader, 1)
        os.waitpid(child, 0)
    finally:
        os.close(reader)
        held.release()
    assert answer == b"1"


def test_a_fetch_that_finishes_before_its_limit_is_not_reported_stopped(
        monkeypatch):
    timer = ManualTimer()
    http = _directory_http()
    cache = _cache(http, Clock(NOW_SECONDS), timer=timer)
    stopped = []
    monkeypatch.setattr(cache._fetcher, "timed_out",
                        lambda url: stopped.append(url))
    assert cache.lookup(AGENT)[1].success
    timer.advance(FETCH_TIMEOUT_SECONDS)
    assert stopped == []
    assert cache.lookup(AGENT)[1].success



def _answering_server():
    server = _Server(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}")
    return server, int(server.url.split(":")[2].split("/")[0])


# Each address of a host is tried in turn, in an equal share of the time left.

# A time limit that two, three, and four addresses share exactly.
SHARED_LIMIT_SECONDS = 12
# What each address of a host does with a connection.
SILENT = "silent"
REFUSES = "refuses"
ANSWERS = "answers"


class _RefusedSocket(socket.socket):

    """A socket whose connection is refused at once, on every system."""

    def connect_ex(self, address):
        return errno.ECONNREFUSED


class _Addresses:

    """The sockets the default client connects with, one for each address in
    turn, and the time of each attempt."""

    def __init__(self, timer, *kinds):
        self._timer = timer
        self._kinds = list(kinds)
        self._unanswering = _Unanswering(kinds.count(SILENT))
        self.attempts = []

    def socket(self, *args, **kwargs):
        self.attempts.append(self._timer.monotonic())
        kind = self._kinds[len(self.attempts) - 1]
        if kind == SILENT:
            return self._unanswering.socket()
        if kind == REFUSES:
            return _RefusedSocket(*args, **kwargs)
        return socket.socket(*args, **kwargs)

    def given_up(self):
        """The far ends of the silent attempts made so far."""
        return self._unanswering.used()

    def close(self):
        self._unanswering.close()


def _selector_that_moves(timer, waits):
    """A selector whose wait for an unanswered connection moves the timer on
    by as long as the wait may last, so no test waits in real time. Other
    waits are real ones. Each wait to read is added to waits."""

    class Selector(_SilentSelector):

        def select(self, timeout=None):
            keys = list(self.get_map().values())
            if any(isinstance(key.fileobj, _UnansweredSocket)
                   for key in keys):
                timer.advance(timeout)
                return []
            if any(isinstance(key.fileobj, socket.socket) and
                   key.events == selectors.EVENT_READ
                   for key in keys[1:]):
                waits.append(timeout)
            return super(Selector, self).select(HOLD_LIMIT_SECONDS)

    return Selector


def _host_with(monkeypatch, timer, *kinds, port=443, refused=()):
    """A host with an address of each kind, after any refused addresses."""
    addresses = _Addresses(timer, *kinds)
    waits = []
    _connecting_with(monkeypatch, addresses.socket,
                     _selector_that_moves(timer, waits))
    _resolving_name_to(
        monkeypatch, *refused, *[LOOPBACK] * len(kinds), port=port)
    return addresses, waits


@pytest.mark.parametrize("kinds,refused,attempts", [
    pytest.param([SILENT, ANSWERS], [], [0, 6], id="second-of-two"),
    pytest.param([SILENT, SILENT, ANSWERS], [], [0, 4, 8],
                 id="third-of-three"),
    pytest.param([SILENT, ANSWERS], ["10.0.0.1", "169.254.169.254"], [0, 6],
                 id="an-address-that-may-not-be-fetched-takes-no-share"),
    pytest.param([REFUSES, SILENT, SILENT, ANSWERS], [], [0, 0, 4, 8],
                 id="one-that-refuses-gives-its-time-to-the-next"),
    pytest.param([SILENT, REFUSES, ANSWERS], [], [0, 4, 4],
                 id="one-that-refuses-after-a-silent-one"),
    pytest.param([REFUSES] * 7 + [ANSWERS], ["10.0.0.1"], [0] * 8,
                 id="the-eighth-that-may-be-fetched"),
    pytest.param([SILENT, ANSWERS] + [REFUSES] * 7, [], [0, 1.5],
                 id="nine-share-the-time-as-eight"),
])
def test_each_address_of_a_host_has_an_equal_share_of_the_time_left(
        monkeypatch, kinds, refused, attempts):
    timer = ManualTimer()
    server, port = _answering_server()
    addresses, _ = _host_with(
        monkeypatch, timer, *kinds, port=port, refused=refused)
    try:
        answer = UrllibHttpClient(timer).get(
            "http://agent.test:%d/keys" % port, {}, SHARED_LIMIT_SECONDS)
        assert answer.status == 200
        assert b"".join(answer.chunks) == b"{}"
        answer.close()
        assert addresses.attempts == attempts
    finally:
        addresses.close()
        server.close()


def test_the_addresses_are_tried_in_the_order_the_resolver_gave(monkeypatch):
    server, port = _answering_server()
    hosts = ["10.0.0.2", "10.0.0.1", LOOPBACK]
    # Each address stands for one that may be fetched, and all but the last
    # are refused without a connection.
    monkeypatch.setattr(directory, "_connectable", lambda host: True)
    _resolving_name_to(monkeypatch, *hosts, port=port)
    targets = _connecting_to(monkeypatch)
    try:
        answer = UrllibHttpClient(ManualTimer()).get(
            "http://agent.test:%d/keys" % port, {}, HOLD_LIMIT_SECONDS)
        assert answer.status == 200
        answer.close()
        assert targets == hosts
    finally:
        server.close()


def test_a_host_has_at_most_eight_of_its_addresses_tried(monkeypatch):
    timer = ManualTimer()
    server, port = _answering_server()
    addresses, _ = _host_with(
        monkeypatch, timer, *[REFUSES] * 8, ANSWERS, port=port)
    try:
        with pytest.raises(urllib.error.URLError) as raised:
            UrllibHttpClient(timer).get(
                "http://agent.test:%d/keys" % port, {}, SHARED_LIMIT_SECONDS)
        assert raised.value.reason.errno == errno.ECONNREFUSED
        assert len(addresses.attempts) == 8
    finally:
        addresses.close()
        server.close()


@pytest.mark.parametrize("kinds,attempts", [
    ([SILENT], [0]),
    ([SILENT, SILENT], [0, 6]),
    ([SILENT, SILENT, SILENT], [0, 4, 8]),
    ([REFUSES, SILENT], [0, 0]),
])
def test_a_fetch_no_address_answers_ends_at_its_time_limit(
        monkeypatch, kinds, attempts):
    timer = ManualTimer()
    addresses, _ = _host_with(monkeypatch, timer, *kinds)
    try:
        entry = DirectoryFetcher(
            UrllibHttpClient(timer), Clock(NOW_SECONDS),
            DEFAULT_MAX_RESPONSE_BYTES, timer=timer).fetch(
            AGENT_DIRECTORY_URL, AGENT_TYPE_DIRECTORY, SHARED_LIMIT_SECONDS)
        assert entry.failure_reason == TIMED_OUT
        assert timer.monotonic() == SHARED_LIMIT_SECONDS
        assert addresses.attempts == attempts
    finally:
        addresses.close()


def test_the_reason_is_the_failure_of_the_last_address(monkeypatch):
    timer = ManualTimer()
    addresses, _ = _host_with(monkeypatch, timer, SILENT, REFUSES)
    try:
        entry = DirectoryFetcher(
            UrllibHttpClient(timer), Clock(NOW_SECONDS),
            DEFAULT_MAX_RESPONSE_BYTES, timer=timer).fetch(
            AGENT_DIRECTORY_URL, AGENT_TYPE_DIRECTORY, SHARED_LIMIT_SECONDS)
        assert "the connection was refused" in entry.failure_reason
        assert addresses.attempts == [0, 6]
        assert timer.monotonic() == 6
    finally:
        addresses.close()


def test_no_address_is_tried_once_the_time_is_up(monkeypatch):
    timer = ManualTimer()
    # The time runs out during the first share, before the timer's stop.
    monkeypatch.setattr(
        timer, "advance",
        lambda seconds: setattr(timer, "now", SHARED_LIMIT_SECONDS))
    addresses, _ = _host_with(monkeypatch, timer, SILENT, SILENT)
    try:
        entry = DirectoryFetcher(
            UrllibHttpClient(timer), Clock(NOW_SECONDS),
            DEFAULT_MAX_RESPONSE_BYTES, timer=timer).fetch(
            AGENT_DIRECTORY_URL, AGENT_TYPE_DIRECTORY, SHARED_LIMIT_SECONDS)
        assert entry.failure_reason == TIMED_OUT
        assert addresses.attempts == [0]
    finally:
        addresses.close()


def test_a_lookup_that_takes_all_the_time_is_a_fetch_that_timed_out(
        monkeypatch):
    timer = ManualTimer()
    exchange = directory._Exchange(timer, SHARED_LIMIT_SECONDS)

    def resolve(host, port):
        timer.now = SHARED_LIMIT_SECONDS
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
                 ("10.0.0.1", port))]

    monkeypatch.setattr(exchange, "_resolve", resolve)
    try:
        with pytest.raises(TimeoutError):
            exchange.connect(("agent.test", 443))
    finally:
        exchange.finish()


def test_the_response_has_all_the_time_left_and_not_a_share(monkeypatch):
    timer = ManualTimer()
    server, port = _answering_server()
    addresses, waits = _host_with(
        monkeypatch, timer, SILENT, ANSWERS, SILENT, port=port)
    try:
        answer = UrllibHttpClient(timer).get(
            "http://agent.test:%d/keys" % port, {}, SHARED_LIMIT_SECONDS)
        assert b"".join(answer.chunks) == b"{}"
        answer.close()
        assert addresses.attempts == [0, 4]
        assert waits and set(waits) == {SHARED_LIMIT_SECONDS - 4}
    finally:
        addresses.close()
        server.close()


def _tls_host_with(monkeypatch, tmp_path, timer, *kinds):
    """A host as _host_with makes, which answers over TLS. Gives the names
    its server is asked for too."""
    server = _TlsServer(TLS_RESPONSE, tmp_path)
    _trust(monkeypatch, server)
    names = []
    server.context.sni_callback = \
        lambda connection, name, context: names.append(name)
    port = int(server.url.split(":")[2].split("/")[0])
    addresses, waits = _host_with(monkeypatch, timer, *kinds, port=port)
    return server, port, addresses, waits, names


def test_tls_at_a_later_address_has_the_name_of_the_host(
        monkeypatch, tmp_path):
    timer = ManualTimer()
    server, port, addresses, waits, names = _tls_host_with(
        monkeypatch, tmp_path, timer, SILENT, ANSWERS, SILENT)
    try:
        answer = UrllibHttpClient(timer).get(
            "https://%s:%d/keys" % (TUNNELED_HOST, port), {},
            SHARED_LIMIT_SECONDS)
        assert b"".join(answer.chunks) == TLS_BODY
        answer.close()
        assert names == [TUNNELED_HOST]
        assert addresses.attempts == [0, 4]
        # The handshake and the response have all the time left.
        assert waits and set(waits) == {SHARED_LIMIT_SECONDS - 4}
    finally:
        addresses.close()
        server.close()


def test_tls_at_a_later_address_checks_the_name_of_the_host(
        monkeypatch, tmp_path):
    timer = ManualTimer()
    server, port, addresses, _, names = _tls_host_with(
        monkeypatch, tmp_path, timer, SILENT, ANSWERS, ANSWERS)
    try:
        # A name the server's certificate does not have.
        with pytest.raises(urllib.error.URLError) as raised:
            UrllibHttpClient(timer).get(
                "https://other.test:%d/keys" % port, {},
                SHARED_LIMIT_SECONDS)
        assert isinstance(raised.value.reason, ssl.SSLCertVerificationError)
        assert names == ["other.test"]
        # The third address isn't tried.
        assert addresses.attempts == [0, 4]
    finally:
        addresses.close()
        server.close()


def test_giving_up_one_connection_leaves_another_to_be_stopped():
    exchange = directory._Exchange(ManualTimer(), SHARED_LIMIT_SECONDS)
    given_up, given_up_far = socket.socketpair()
    kept, kept_far = socket.socketpair()
    try:
        kept_copy = exchange.track(kept)
        exchange._give_up(given_up, exchange.track(given_up))
        given_up_far.settimeout(HOLD_LIMIT_SECONDS)
        assert given_up_far.recv(1) == b""
        assert kept_copy.fileno() != -1
        # The kept socket is open, so only the stop ends its connection.
        kept_far.settimeout(SHORT_WAIT_SECONDS)
        with pytest.raises(socket.timeout):
            kept_far.recv(1)
        exchange.stop()
        kept_far.settimeout(HOLD_LIMIT_SECONDS)
        assert kept_far.recv(1) == b""
    finally:
        exchange.finish()
        for sock in (given_up, given_up_far, kept, kept_far):
            sock.close()


def test_an_attempt_to_connect_ends_when_the_next_address_is_tried(
        monkeypatch):
    timer = ManualTimer()
    server, port = _answering_server()
    addresses, _ = _host_with(monkeypatch, timer, SILENT, ANSWERS, port=port)
    try:
        answer = UrllibHttpClient(timer).get(
            "http://agent.test:%d/keys" % port, {}, SHARED_LIMIT_SECONDS)
        far, = addresses.given_up()
        far.settimeout(HOLD_LIMIT_SECONDS)
        assert far.recv(1) == b""
        answer.close()
    finally:
        addresses.close()
        server.close()


# A host with as many addresses as are tried, so that the first one's share is
# short. All but the last of the others refuse at once, so the last one has
# most of the time limit left.
MANY_ADDRESSES = directory.MAX_ADDRESSES_TRIED


def test_the_share_of_an_address_ends_in_real_time(monkeypatch):
    timer = SystemTimer()
    server, port = _answering_server()
    addresses = _Addresses(
        timer, SILENT, *[REFUSES] * (MANY_ADDRESSES - 2), ANSWERS)
    _connecting_with(monkeypatch, addresses.socket)
    _resolving_name_to(monkeypatch, *[LOOPBACK] * MANY_ADDRESSES, port=port)
    try:
        answer = UrllibHttpClient(timer).get(
            "http://agent.test:%d/keys" % port, {}, HOLD_LIMIT_SECONDS)
        assert answer.status == 200
        answer.close()
        assert len(addresses.attempts) == MANY_ADDRESSES
    finally:
        addresses.close()
        server.close()


# More descriptors than select.select can wait on.
MANY_DESCRIPTORS = 1100


def test_the_default_client_fetches_in_a_process_with_many_descriptors():
    resource = pytest.importorskip("resource")
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    needed = MANY_DESCRIPTORS + 256
    raised = False
    if soft != resource.RLIM_INFINITY and soft < needed:
        if hard != resource.RLIM_INFINITY and hard < needed:
            pytest.skip("the open file limit is below %d" % needed)
        resource.setrlimit(resource.RLIMIT_NOFILE, (needed, hard))
        raised = True
    held = []
    server = None
    try:
        for _ in range(MANY_DESCRIPTORS):
            held.append(os.open(os.devnull, os.O_RDONLY))
        server, port = _answering_server()
        answer = UrllibHttpClient(ManualTimer()).get(
            "http://127.0.0.1:%d/keys" % port, {}, HOLD_LIMIT_SECONDS)
        assert answer.status == 200
        assert b"".join(answer.chunks) == b"{}"
        answer.close()
    finally:
        if server is not None:
            server.close()
        for descriptor in held:
            os.close(descriptor)
        if raised:
            resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


# An address family number no operating system has.
UNKNOWN_FAMILY = 255


def test_an_address_of_a_family_the_host_cannot_open_is_passed_over(
        monkeypatch):
    server, port = _answering_server()

    def getaddrinfo(host, *args, **kwargs):
        # No such address family, so a socket of it cannot be made.
        return [(UNKNOWN_FAMILY, socket.SOCK_STREAM, 0, "", ("x", port)),
                (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
                 ("127.0.0.1", port))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    try:
        answer = UrllibHttpClient(ManualTimer()).get(
            "http://agent.test:%d/keys" % port, {}, HOLD_LIMIT_SECONDS)
        assert answer.status == 200
        answer.close()
    finally:
        server.close()


class _FailingConnection:

    """A socket whose connection fails after it has started, as the
    operating system reports one connecting without blocking."""

    def __init__(self):
        self.closed = False

    def setblocking(self, flag):
        pass

    def connect_ex(self, target):
        return errno.EINPROGRESS

    def getsockopt(self, level, option):
        return errno.ECONNREFUSED

    def fileno(self):
        return 1000000


class _SelectorReportingWrite:

    """Reports the connecting socket ready to write, as the selector of each
    platform does when a connection fails, Windows included, where the
    failure arrives among the exceptional conditions and the standard
    library's selector reports it as ready to write."""

    selected = 0

    def __init__(self):
        self._keys = []

    def register(self, fileobj, events, data=None):
        key = selectors.SelectorKey(fileobj, 0, events, data)
        self._keys.append(key)
        return key

    def select(self, timeout=None):
        _SelectorReportingWrite.selected += 1
        return [(key, selectors.EVENT_WRITE) for key in self._keys
                if key.events & selectors.EVENT_WRITE]

    def close(self):
        pass


def test_a_connection_that_fails_after_starting_is_given_up_at_once(
        monkeypatch):
    monkeypatch.setattr(directory.selectors, "DefaultSelector",
                        _SelectorReportingWrite)
    _SelectorReportingWrite.selected = 0
    exchange = directory._Exchange(ManualTimer(), HOLD_LIMIT_SECONDS)
    try:
        with pytest.raises(OSError) as raised:
            exchange._connect_one(_FailingConnection(), ("127.0.0.1", 1))
        assert raised.value.errno == errno.ECONNREFUSED
        assert _SelectorReportingWrite.selected == 1
    finally:
        exchange.finish()


class _TimingOutConnection(_FailingConnection):

    """A socket whose connection fails with the operating system's own
    connect timeout, as a host that never answers gives after a time."""

    def getsockopt(self, level, option):
        return errno.ETIMEDOUT


def test_a_connection_the_system_times_out_lets_the_next_address_be_tried(
        monkeypatch):
    monkeypatch.setattr(directory.selectors, "DefaultSelector",
                        _SelectorReportingWrite)
    exchange = directory._Exchange(ManualTimer(), HOLD_LIMIT_SECONDS)
    try:
        with pytest.raises(OSError) as raised:
            exchange._connect_one(_TimingOutConnection(), ("127.0.0.1", 1))
        assert raised.value.errno == errno.ETIMEDOUT
        # TimeoutError ends the request, so this failure must not be one.
        assert not isinstance(raised.value, TimeoutError)
    finally:
        exchange.finish()
