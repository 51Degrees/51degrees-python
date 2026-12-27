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
Runs the Human Confidence web example against the cloud service through
Flask's test client. The resource key has to carry HumanConfidence, which
the example asks the cloud service about before anything else. These tests
skip themselves when no key is set, and fail, naming the variable that holds
the key, when the key does not carry it.

The example's passive call presents the Resource Key, which is the
browser's route, so the cloud seals HumanConfidence and the example gives
the sealed result. A source given beside it is Passive, as no browser
tests have run. The Basic product does not offer HumanConfidenceSource, so
a Basic key gets no source.

A server's call presents a License Key valid for Human Confidence, read
from _51DEGREES_LICENSE_KEY, requests HumanConfidence and supplies the
visitor's ja4, h2 and client-ip, and gets High, Medium or Low itself.
Without those three it gets no value and the reason.

The production cloud does not seal a Resource Key call yet, so these tests
are marked staging and call the staging cloud that CLOUD_STAGING_ENDPOINT
names, with the Bespoke key in RESOURCE_KEY_BESPOKE_STAGING and the Basic
key in _51DEGREES_RESOURCE_KEY_BASIC. Only the Cloud Human Confidence
workflow sets the two staging names, and without them these tests skip.
The other tests call the cloud _51DEGREES_CLOUD_ENDPOINT names.

Only the passive step is run here. The active step needs the browser tests,
which only a browser runs.
"""

import urllib.parse

import pytest
import requests

from fiftyone_pipeline_cloudrequestengine.humanconfidence import is_blank
from fiftyone_pipeline_examples.cloud.humanconfidence_web import (
    app as example)
from fiftyone_pipeline_examples.example_utils import ExampleUtils

from live_cloud import (
    RESOURCE_KEY_NAMES, find_resource_key, lacks_property, read_environment)

DESKTOP_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

HEADERS = {"User-Agent": DESKTOP_CHROME}

# The values HumanConfidence takes as a level. Any other text is a sealed
# result.
LEVELS = ("High", "Medium", "Low")

# A visitor's JA4, in the form a TLS terminator reports it, the visitor's
# HTTP/2 SETTINGS, WINDOW_UPDATE, PRIORITY and pseudo-header order, and a
# public address the cloud can look up.
VISITOR = {
    "ja4": "t13d1516h2_8daaf6152771_02713d6af862",
    "h2": "1:65536;2:0;4:6291456;6:262144|15663105|0|m,a,s,p",
    "client-ip": "8.8.8.8",
}

# The variable holding a resource key of the Basic product.
BASIC_KEY_NAME = "_51DEGREES_RESOURCE_KEY_BASIC"

# The variable holding the staging cloud's API base, ending /api/v4/. Only
# CI sets it, and there is no default, so a staging test never calls the
# production cloud.
STAGING_ENDPOINT_NAME = "CLOUD_STAGING_ENDPOINT"

# The variable holding a Bespoke resource key the staging cloud knows.
STAGING_KEY_NAME = "RESOURCE_KEY_BESPOKE_STAGING"

# The properties the passive tests name in their request, so the answer
# carries both whatever the key's own list of properties holds.
PROPERTIES = "derived.humanconfidence,derived.humanconfidencesource"


@pytest.fixture(scope="module")
def key():
    resource_key = find_resource_key()
    if not resource_key:
        pytest.skip(
            f"{', '.join(RESOURCE_KEY_NAMES)} is not set. Set it to a "
            "resource key that carries HumanConfidence to run the Human "
            "Confidence cloud tests.")
    return resource_key


@pytest.fixture(scope="module")
def api():
    return example.api_base(ExampleUtils.get_cloud_endpoint())


@pytest.fixture
def naming_the_properties(monkeypatch):
    """Adds the properties to each request the example makes for the
    passive level, and leaves its evidence as it is. Gives the cloud's
    answers to those requests, in order, so a test can check what the
    cloud sent as well as what the example made of it."""

    real = requests.request
    answers = []

    def request(method, url, data=None, **kwargs):
        named = method == "POST" and url.endswith(".json")
        if named:
            data = dict(data or {}, values=PROPERTIES)
        response = real(method, url, data=data, **kwargs)
        if named:
            answers.append(response)
        return response

    monkeypatch.setattr(requests, "request", request)
    return answers


# The failures below hold the key in an argument or a local, which pytest
# prints with a failure's traceback, so they fail with pytrace=False, which
# reports the message alone.


def carries_human_confidence(api, resource_key, name):
    """Whether the resource key carries HumanConfidence. A failure to ask
    fails the test with the error, with the key replaced by the name of the
    variable that holds it, as the error can hold the request's URL."""
    failure = None
    try:
        return example.carries_human_confidence(api, resource_key)
    except Exception as error:  # pylint: disable=broad-exception-caught
        failure = str(error).replace(
            resource_key, "<" + name + ">").replace(
            urllib.parse.quote(resource_key, safe=""), "<" + name + ">")
    pytest.fail("Could not ask the cloud whether the resource key carries "
                "HumanConfidence: " + failure, pytrace=False)


@pytest.fixture(scope="module")
def client(key, api):
    if not carries_human_confidence(api, key, RESOURCE_KEY_NAMES[0]):
        pytest.fail(lacks_property(example.PROPERTY, "derived"),
                    pytrace=False)
    return example.create_app(
        key, ExampleUtils.get_license_key(), api).test_client()


@pytest.fixture(scope="module")
def staging_api():
    endpoint = read_environment(STAGING_ENDPOINT_NAME)
    if not endpoint:
        pytest.skip(
            f"{STAGING_ENDPOINT_NAME} is not set. Set it to the staging "
            "cloud's API base to run the tests the production cloud cannot "
            "answer yet.")
    return example.api_base(endpoint)


@pytest.fixture(scope="module")
def staging_client(staging_api):
    staging_key = read_environment(STAGING_KEY_NAME)
    if not staging_key:
        pytest.skip(
            f"{STAGING_KEY_NAME} is not set. Set it to a Bespoke resource "
            "key the staging cloud knows.")
    if not carries_human_confidence(
            staging_api, staging_key, STAGING_KEY_NAME):
        pytest.fail(lacks_property(
            example.PROPERTY, "derived", names=(STAGING_KEY_NAME,)),
            pytrace=False)
    # The passive step never uses the License Key.
    return example.create_app(staging_key, None, staging_api).test_client()


def test_page_is_served_and_never_kept(client, key):
    response = client.get("/", headers=HEADERS)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    # key is an argument, so the failure reports its message alone, without
    # the traceback that would show the key.
    if key not in response.get_data(as_text=True):
        pytest.fail("The page does not hold the resource key.", pytrace=False)


def is_sealed(value):
    """Whether value is a sealed result, being text that is not a level."""
    return isinstance(value, str) and not is_blank(value) \
        and value not in LEVELS


@pytest.mark.staging
def test_passive_call_with_the_resource_key_gets_a_sealed_result(
        staging_client, naming_the_properties):
    """The example's passive call presents the Resource Key, which is the
    browser's route, so the cloud seals HumanConfidence whatever the
    source."""
    answer = staging_client.get("/passive", headers=HEADERS).get_json()
    assert "error" not in answer, answer
    assert is_sealed(answer["humanConfidence"]), answer
    assert answer["source"] in (None, "Passive"), answer


@pytest.fixture(scope="module")
def license_key():
    value = ExampleUtils.get_license_key()
    if not value:
        pytest.skip(
            f"{ExampleUtils.LICENSE_KEY_ENV_VAR} is not set. Set it to a "
            "License Key valid for Human Confidence to check a server's "
            "call.")
    return value


def servers_call(staging_api, license_key, visitor):
    """The derived member of the staging cloud's answer to a server's call,
    which presents the License Key alone, in the body and never the URL,
    and requests HumanConfidence. visitor holds the visitor's values the
    call supplies."""

    def redact(text):
        return str(text).replace(license_key, "<License Key>")

    failure = None
    try:
        answer = requests.request(
            "POST", staging_api + "json",
            data=dict(visitor, **{
                "license": license_key, "values": PROPERTIES,
                "user-agent": DESKTOP_CHROME}),
            timeout=example.TIMEOUT)
    except requests.RequestException as error:
        failure = "The server's call failed: " + redact(error)
    if failure:
        pytest.fail(failure)
    assert answer.status_code == 200, (
        "The server's call did not succeed: " + redact(answer.text))
    derived = answer.json().get("derived")
    assert isinstance(derived, dict), (
        "The answer has no derived object: " + redact(answer.text))
    return derived


@pytest.mark.staging
def test_a_servers_call_with_the_visitors_values_gets_a_level(
        staging_api, license_key):
    """A server's call with a License Key valid for Human Confidence and the
    visitor's ja4, h2 and client-ip gets the level itself, with the source
    Passive."""
    derived = servers_call(staging_api, license_key, VISITOR)
    assert derived.get("humanconfidence") in LEVELS, derived
    assert derived.get("humanconfidencesource") == "Passive", derived


@pytest.mark.staging
def test_a_servers_call_without_the_visitors_values_gets_no_value(
        staging_api, license_key):
    """The same call without the visitor's ja4, h2 and client-ip gets no
    value, and the reason."""
    derived = servers_call(staging_api, license_key, {})
    assert derived.get("humanconfidence") is None, derived
    reason = derived.get("humanconfidencenullreason")
    assert isinstance(reason, str) and reason.strip(), derived


@pytest.mark.staging
def test_a_basic_key_gets_no_source(staging_api, naming_the_properties):
    """The Basic product does not offer HumanConfidenceSource, so the cloud
    answers the property with no value and the reason, and the example
    gives no source."""
    basic = read_environment(BASIC_KEY_NAME)
    if not basic:
        pytest.skip(
            f"{BASIC_KEY_NAME} is not set. The Basic product does not offer "
            "HumanConfidenceSource. Set the variable to a Basic resource "
            "key to check that such a key gets no source.")
    client = example.create_app(basic, None, staging_api).test_client()
    answer = client.get("/passive", headers=HEADERS).get_json()
    assert "error" not in answer, "The cloud refused the request."
    assert answer["source"] is None, answer

    # The example gives no source for a property the cloud left out too,
    # so the cloud's own answer must name the property, with no value and
    # a reason.
    assert naming_the_properties, "The example did not ask the cloud."
    derived = naming_the_properties[-1].json().get("derived") or {}
    assert "humanconfidencesource" in derived, (
        "The cloud's answer leaves out humanconfidencesource, so it says "
        "nothing about what the Basic product offers.")
    assert derived["humanconfidencesource"] is None, (
        derived["humanconfidencesource"])
    assert isinstance(
        derived.get("humanconfidencesourcenullreason"), str), (
        "The cloud gave no humanconfidencesourcenullreason.")


def test_licence_key_never_reaches_the_browser(client):
    licence_key = ExampleUtils.get_license_key()
    if not licence_key:
        pytest.skip(
            f"{ExampleUtils.LICENSE_KEY_ENV_VAR} is not set, so there is no "
            "licence key to look for.")
    for response in (client.get("/", headers=HEADERS),
                     client.get("/passive", headers=HEADERS)):
        assert licence_key.encode() not in response.data
