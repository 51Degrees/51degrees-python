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
The scheme a signature is checked with, and what depends on it. The cases in
fixtures/scheme_cases.tsv are those of the specification.
"""

import csv
import os
from types import SimpleNamespace

import pytest
from flask import Flask, request

from fiftyone_pipeline_core.basiclist_evidence_keyfilter import (
    BasicListEvidenceKeyFilter)
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_core import web

from fiftyone_pipeline_agentsignature import (
    AgentSignatureConfiguration,
    AgentSignatureElement,
    AgentSignatureEvaluator,
)
from fiftyone_pipeline_agentsignature import constants as c
from fiftyone_pipeline_agentsignature.scheme import (
    NOT_GIVEN, forwarded_scheme)

from .signing import (
    AGENT_DIRECTORY_URL, ED25519_TEST_KEY, NOW_SECONDS, directory_json, sign)
from .stub_http import Clock, ManualTimer, StubHttpClient

LONG_WAIT_SECONDS = 5

VERIFIED = (c.STATUS_VERIFIED, c.REASON_VERIFIED)
MISMATCH = (c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH)
UNAVAILABLE = (c.STATUS_UNVERIFIED, c.REASON_COMPONENT_UNAVAILABLE)
OTHER = {"http": "https", "https": "http"}
GATEWAY_HEADERS = ("Forwarded", "X-Origin-Proto", "X-Forwarded-Proto")

with open(os.path.join(os.path.dirname(__file__), "fixtures",
                       "scheme_cases.tsv"), encoding="utf-8",
          newline="") as _file:
    CASES = list(csv.DictReader(
        _file, delimiter="\t", quoting=csv.QUOTE_NONE))


def cases(kind):
    found = [case for case in CASES if case["kind"] == kind]
    return [pytest.param(case, id="%s-%d" % (kind, number))
            for number, case in enumerate(found, 1)]


def settings(**more):
    return dict({
        "http_client": StubHttpClient().add_directory(
            AGENT_DIRECTORY_URL, directory_json(ED25519_TEST_KEY)),
        "clock": Clock(NOW_SECONDS),
        "timer": ManualTimer(),
        "wait_budget_seconds": LONG_WAIT_SECONDS}, **more)


def outcome(evidence, **more):
    result = AgentSignatureEvaluator(AgentSignatureConfiguration(
        **settings(**more))).evaluate(evidence)
    return result.status, result.reason


def signed_for(scheme, **more):
    """A signature over the authority and the scheme given."""
    return sign(extra_components=[('"@scheme"', scheme)], **more).evidence()


def check(evidence, expected, prefix, **more):
    """Signatures made for each scheme, checked against the evidence. Only
    the one for the expected scheme verifies, and where the scheme is not
    known neither can be rebuilt."""
    for scheme in OTHER:
        made = {key.replace("header.", prefix): value
                for key, value in signed_for(scheme).items()
                if key != "header.protocol"}
        made.update(evidence)
        assert outcome(made, **more) == (
            UNAVAILABLE if expected == "<unknown>"
            else VERIFIED if expected == scheme else MISMATCH), scheme


def written(value):
    return "" if value == "<empty>" else value


def test_there_are_73_cases():
    assert [len(cases(kind)) for kind in (
        "direct", "forwarded", "authority")] == [52, 6, 15]
    assert len(CASES) == 73


@pytest.mark.parametrize("case", cases("direct"))
def test_the_scheme_of_a_request_of_its_own(case):
    evidence = {
        key: written(case[key]) for key in (
            "header.forwarded", "header.x-origin-proto",
            "header.x-forwarded-proto", "server.request-scheme",
            "header.protocol") if case[key] != "<none>"}
    fixed = case["fixed-scheme"]
    check(evidence, case["scheme"], "header.",
          trust_forwarded_evidence=case["trusted"] == "yes",
          fixed_scheme=None if fixed == "<none>" else fixed)


def test_a_scheme_is_read_as_written_apart_from_its_ascii_case():
    # The long s folds to an s in Unicode.
    for key in ("header.x-forwarded-proto", "server.request-scheme"):
        check({key: "HTTP\u017f"}, "<unknown>", "header.",
              trust_forwarded_evidence=True)


@pytest.mark.parametrize("fixed", [None, "http", "https"])
@pytest.mark.parametrize("case", cases("forwarded"))
def test_the_scheme_of_a_forwarded_signature(case, fixed):
    evidence = {
        "server.request-scheme": "http", "header.protocol": "http",
        "header.forwarded": "proto=http", "query.request-scheme": "http"}
    if case["query.protocol"] != "<none>":
        evidence["query.protocol"] = written(case["query.protocol"])
    check(evidence, case["scheme"], "query.",
          trust_forwarded_evidence=True, fixed_scheme=fixed)


@pytest.mark.parametrize("prefix", ["header.", "query."])
@pytest.mark.parametrize("case", cases("authority"))
def test_the_authority_in_each_scheme(case, prefix):
    unknown = case["authority"] == "<unavailable>"
    signed = sign(host="example.com" if unknown else case["authority"])
    evidence = {key.replace("header.", prefix): value for key, value
                in signed.evidence(host=case["host"]).items()}
    del evidence[prefix + "protocol"]
    if case["scheme"] != "<unknown>":
        evidence[prefix + "protocol"] = case["scheme"]
    assert outcome(
        evidence, trust_forwarded_evidence=prefix == "query.") == (
            UNAVAILABLE if unknown else VERIFIED)


@pytest.mark.parametrize("scheme,made_for,expected", [
    ("https", "https://example.com/a?b=1", VERIFIED),
    ("https", "http://example.com/a?b=1", MISMATCH),
    ("http", "http://example.com/a?b=1", VERIFIED),
    ("", "https://example.com/a?b=1", UNAVAILABLE)])
def test_the_target_uri_has_the_same_scheme(scheme, made_for, expected):
    evidence = sign(cover_authority=False, extra_components=[
        ('"@target-uri"', made_for)]).evidence(extra={
            "server.request-scheme": scheme, "server.request-path": "/a",
            "server.request-query": "b=1", "server.request-method": "GET"})
    assert outcome(evidence) == expected


@pytest.mark.parametrize("header,expected", [
    pytest.param("", None, id="empty"),
    pytest.param(";", NOT_GIVEN, id="semicolon"),
    pytest.param("proto=https;", "https", id="ends-in-a-semicolon"),
    pytest.param(";;proto=https;;for=a", "https", id="semicolons"),
    pytest.param("\t proto=https \t", "https", id="spaces-around"),
    pytest.param("for=a proto=https", None, id="a-space-between"),
    pytest.param('for="a,b;c";proto=http', "http", id="quoted-separators"),
    pytest.param('for="a\\"b";proto=http', "http", id="quoted-quote"),
    pytest.param('proto="https\\"', None, id="escaped-end"),
    pytest.param('proto=""', None, id="empty-quotes"),
    pytest.param("proto=", None, id="no-value"),
    pytest.param("=https", None, id="no-name"),
    pytest.param("proto=ftp", None, id="another-scheme"),
    pytest.param("bad element, proto=https", None, id="an-earlier-fault"),
    pytest.param("proto=https\n", None, id="a-line-end"),
    pytest.param('for="\u20ac";proto=https', None, id="not-a-field-value"),
    pytest.param("proto=http\u017f", None, id="folds-to-https")])
def test_a_forwarded_header(header, expected):
    assert forwarded_scheme(header) is expected or \
        forwarded_scheme(header) == expected


@pytest.mark.parametrize("scheme", ["", "HTTPS", "ftp", "https ", 443, True])
def test_a_fixed_scheme_is_http_or_https(scheme):
    with pytest.raises(ValueError, match="fixed scheme"):
        AgentSignatureElement(**settings(fixed_scheme=scheme))


def test_a_pipeline_configuration_sets_the_fixed_scheme():
    element = AgentSignatureElement(**settings(FixedScheme="https"))
    assert element.configuration.fixed_scheme == "https"


# The scheme a Flask request brings.

def flask_evidence(base_url, headers=None):
    with Flask(__name__).test_request_context(
            "/", base_url=base_url, headers=headers):
        return web.webevidence(request)


@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("header", GATEWAY_HEADERS)
def test_a_flask_request_has_the_scheme_of_its_connection(scheme, header):
    other = OTHER[scheme]
    evidence = flask_evidence(scheme + "://example.com", {
        header: "proto=" + other if header == "Forwarded" else other,
        "Referer": other + "://example.com/"})
    assert evidence["server.request-scheme"] == scheme
    assert evidence["server.http-request"]["server.request-scheme"] == scheme
    signature = {key: value for key, value in evidence.items()
                 if key != "header.host"}
    check(signature, scheme, "header.")
    check(signature, other, "header.", trust_forwarded_evidence=True)
    check(signature, "https", "header.", fixed_scheme="https")


# Caching.

def pipeline_with(*others, **more):
    builder = PipelineBuilder({"use_setheader_properties": False})
    for other in others:
        builder.add(other)
    return builder.add(AgentSignatureElement(**settings(**more))).build()


class ForwardedProtoElement(FlowElement):
    """Accepts and lists header.x-forwarded-proto."""

    datakey = "forwarded-proto"

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter(["header.x-forwarded-proto"])

    def process_internal(self, flowdata):
        pass


FIXED_AND_TRUSTED = [
    (fixed, trusted) for fixed in (None, "https") for trusted in (True, False)]


@pytest.mark.parametrize("fixed,trusted", FIXED_AND_TRUSTED)
@pytest.mark.parametrize("key,first,second", [
    ("server.request-scheme", "http", "https"),
    ("server.request-scheme", "", None),
    ("header.forwarded", "proto=http", "proto=https"),
    ("header.x-origin-proto", "http", "https"),
    ("header.x-forwarded-proto", "http", "https")])
def test_the_etag_covers_what_settles_the_scheme(
        fixed, trusted, key, first, second):
    pipeline = pipeline_with(
        fixed_scheme=fixed, trust_forwarded_evidence=trusted)

    def tag(value):
        evidence = flask_evidence("https://example.com")
        del evidence["server.request-scheme"]
        if value is not None:
            evidence[key] = value
        supplied = web._supplied(evidence)
        accepted, _, not_read = web._accepted(
            pipeline, supplied, SimpleNamespace(headers=()))
        assert not not_read
        return web._opaque_tag(accepted, supplied)

    assert (tag(first) == tag(second)) is (fixed is not None)
    assert tag(first) == tag(first)


def gateway_headers_in_vary(pipeline, headers):
    with Flask(__name__).test_request_context(
            "/json", base_url="https://example.com", headers=headers):
        response = web.json_response(pipeline, request)
    named = response.headers["Vary"].split(", ")
    assert "Signature" in named
    return [name for name in GATEWAY_HEADERS if name in named]


@pytest.mark.parametrize("fixed,trusted", FIXED_AND_TRUSTED)
def test_the_vary_header_names_a_gateways_headers_where_they_count(
        fixed, trusted):
    more = {"fixed_scheme": fixed, "trust_forwarded_evidence": trusted}
    counted = list(GATEWAY_HEADERS) if trusted and fixed is None else []
    for headers in ({}, {"X-Forwarded-Proto": "https"}):
        assert gateway_headers_in_vary(
            pipeline_with(**more), headers) == counted
        # Another element that lists one of them has it named as well.
        assert gateway_headers_in_vary(
            pipeline_with(ForwardedProtoElement(), **more), headers) == (
                counted or ["X-Forwarded-Proto"])
