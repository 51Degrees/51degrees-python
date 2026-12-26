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
Runs the cloud web examples with the cloud service out of reach, in the two
ways a runner's network has failed: a host name that does not resolve, and
a port that refuses the connection. Each route that asks the cloud service
must answer 503 Service Unavailable with the error in its body, and with no
key in it, rather than 200 with empty values. A cloud service that refuses
a request, or answers with an error, must give 502 Bad Gateway in the same
way, and one that does not answer in time 503. These tests need no key and
no network.
"""

import json
import socket
import threading
import urllib.parse
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from fiftyone_pipeline_core.logger import Logger

from fiftyone_pipeline_examples.cloud.humanconfidence_web import (
    app as humanconfidence_web)
from fiftyone_pipeline_examples.cloud.mixed.gettingstarted_web.app import (
    create_app, create_pipeline)

import test_cloud_humanconfidence_web_offline as offline
from test_cloud_humanconfidence_web_offline import cloud, page_of  # noqa: F401
from test_cloud_mixed_web_offline import PROPERTIES

# Keys that must not appear in any answer, as they are or quoted.
RESOURCE_KEY = "a-resource-key/that+must=stay-hidden"
LICENCE_KEY = "a-licence-key-that-must-stay-hidden"

DESKTOP_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def refusing_endpoint():
    """A cloud endpoint on a port of this machine that nothing listens on,
    so a connection to it is refused, and the text the error has."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    return f"http://127.0.0.1:{port}/api/v4/", "Connection refused"


def unresolvable_endpoint():
    """A cloud endpoint whose host name never resolves, as the .invalid
    top level domain is kept for (RFC 6761 section 6.4), and the text the
    error has."""
    return "http://cloud.invalid/api/v4/", "cloud.invalid"


ENDPOINTS = pytest.mark.parametrize(
    "endpoint", [refusing_endpoint, unresolvable_endpoint],
    ids=lambda endpoint: endpoint.__name__)


def assert_unreachable(response, cause):
    body = response.get_data(as_text=True)
    assert response.status_code == 503, body
    assert "The cloud service could not be reached" in body
    assert cause in body
    assert_no_key_and_not_kept(response, body)


def assert_no_key_and_not_kept(response, body, keys=(RESOURCE_KEY,
                                                    LICENCE_KEY)):
    """The answer names no form of the keys, and no browser keeps it."""
    for key in keys:
        for hidden in (key, urllib.parse.quote(key, safe="")):
            assert hidden not in body
    assert response.headers.get("Cache-Control") == "private, no-cache"
    assert "ETag" not in response.headers


# The Human Confidence example asks the cloud service itself for the passive
# level, and through its pipeline for the level after the browser tests.

@ENDPOINTS
def test_passive_answers_503_when_the_cloud_cannot_be_reached(endpoint):
    address, cause = endpoint()
    client = humanconfidence_web.create_app(
        RESOURCE_KEY, LICENCE_KEY, address).test_client()
    response = client.get("/passive", headers={"User-Agent": DESKTOP_CHROME})

    assert_unreachable(response, cause)
    assert "error" in response.get_json()


@ENDPOINTS
def test_the_level_answers_503_when_the_cloud_cannot_be_reached(endpoint):
    address, cause = endpoint()
    client = humanconfidence_web.create_app(
        RESOURCE_KEY, LICENCE_KEY, address).test_client()
    _, page_id = page_of(client)
    # The engine warns that it could not ask the cloud service what the key
    # carries when the pipeline is built on this first request.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        response = client.post("/humanconfidence", data={
            "humanconfidence": "a-sealed-value",
            "humanconfidencepage": page_id})

    assert_unreachable(response, cause)
    assert "error" in response.get_json()


class AnswerWithHeaders(offline.StubResponse):
    """A stand-in answer with the headers and address a refusal reads."""

    headers = {}
    url = ""


def test_a_refused_pipeline_build_answers_502_with_the_error(cloud):
    stub = cloud()
    # The licence key is refused when the pipeline is built, on the first
    # request for the level.
    stub.instead["accessibleProperties"] = AnswerWithHeaders(
        '{"errors":["The licence key a-licence-key is not valid."]}', 400)
    client = offline.client_for()
    _, page_id = page_of(client)
    response = client.post("/humanconfidence", data={
        "humanconfidence": "a-sealed-value",
        "humanconfidencepage": page_id})
    body = response.get_data(as_text=True)

    # The page is told the pipeline could not be built, and nothing of what
    # the cloud said, which goes to the server's log.
    assert response.status_code == 502, body
    assert response.get_json()["error"] == humanconfidence_web.BUILD_FAILED
    assert "not valid" not in body
    assert_no_key_and_not_kept(response, body, (offline.LICENCE_KEY,))


def test_settings_the_pipeline_cannot_use_are_not_a_cloud_failure():
    # A Resource Key of white space alone and no License Key leave the
    # engine with no credential, which it refuses before asking the cloud.
    client = humanconfidence_web.create_app(
        " ", "", "http://cloud.invalid/api/v4/").test_client()
    _, page_id = page_of(client)
    response = client.post("/humanconfidence", data={
        "humanconfidence": "a-sealed-value",
        "humanconfidencepage": page_id})

    assert response.status_code == 500
    assert "cloud service" not in response.get_data(as_text=True)


def test_a_resource_key_with_spaces_around_it_is_hidden():
    # The engine uses the key without the spaces, so that is what an error
    # names. Without a licence key the key is in the address it was sent to.
    address, cause = refusing_endpoint()
    client = humanconfidence_web.create_app(
        " " + RESOURCE_KEY + " ", "", address).test_client()
    _, page_id = page_of(client)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        response = client.post("/humanconfidence", data={
            "humanconfidence": "a-sealed-value",
            "humanconfidencepage": page_id})

    assert_unreachable(response, cause)


def test_passive_hides_the_key_in_what_the_cloud_refused(cloud):
    stub = cloud()
    stub.instead[".json"] = offline.StubResponse(
        '{"errors":["The resource key ' + offline.RESOURCE_KEY +
        ' is not valid."]}', 400)
    response = offline.client_for().get("/passive")
    body = response.get_data(as_text=True)

    assert response.status_code == 502, body
    assert response.get_json()["error"].startswith("HTTP 400: ")
    assert "is not valid" in body
    assert_no_key_and_not_kept(response, body, (offline.RESOURCE_KEY,))


def test_passive_hides_a_key_the_cloud_text_is_cut_across(cloud):
    stub = cloud()
    # The key starts a few characters before the text is cut short.
    text = "x" * 195 + offline.RESOURCE_KEY + " is not valid."
    stub.instead[".json"] = offline.StubResponse(text, 400)
    response = offline.client_for().get("/passive")
    body = response.get_data(as_text=True)

    assert response.status_code == 502, body
    assert offline.RESOURCE_KEY[:5] not in body


@pytest.mark.parametrize("answers", [
    # Evidence keys that are not text.
    {"evidencekeys": offline.StubResponse([1, 2])},
    # An answer that is a list where an object is read.
    {".json": offline.StubResponse([1, 2])},
], ids=["evidence keys", "answer"])
def test_passive_answers_502_when_the_cloud_answer_is_not_the_shape_expected(
        cloud, answers):
    stub = cloud()
    stub.instead.update(answers)
    response = offline.client_for().get(
        "/passive", headers={"User-Agent": DESKTOP_CHROME})
    body = response.get_data(as_text=True)

    assert response.status_code == 502, body
    assert "error" in response.get_json()
    assert_no_key_and_not_kept(response, body, (offline.RESOURCE_KEY,))


def test_passive_answers_503_when_the_cloud_does_not_answer_in_time(cloud):
    stub = cloud()
    stub.instead[".json"] = requests.exceptions.ReadTimeout(
        "The stand-in service did not answer in time.")
    response = offline.client_for().get("/passive")
    body = response.get_data(as_text=True)

    assert response.status_code == 503, body
    assert "The cloud service could not be reached" in body
    assert "did not answer in time" in body
    assert_no_key_and_not_kept(response, body, (offline.RESOURCE_KEY,))


# The mixed example asks the cloud service what the key carries when it is
# built, so the stand-in answers that and then stops, and every request
# after is refused.

class DiscoveryHandler(BaseHTTPRequestHandler):
    """Answers the accessible properties and evidence keys requests as the
    cloud service does for a key carrying device detection and IP
    intelligence."""

    def do_GET(self):
        self.reply()

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.reply()

    def reply(self):
        path = self.path.split("?", 1)[0].lower()
        if path.endswith("/accessibleproperties"):
            body = {"Products": {section: {"Properties": [
                {"Name": name, "Type": kind}
                for name, kind in PROPERTIES[section]]}
                for section in ("device", "ip")}}
        elif path.endswith("/evidencekeys"):
            body = ["header.user-agent", "query.client-ip"]
        else:
            self.send_error(404)
            return
        content = json.dumps(body).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format, *args):
        pass


def mixed_example_after_the_cloud_stopped():
    """The mixed example's test client, built while a stand-in answered,
    with the stand-in stopped since."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), DiscoveryHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        pipeline = create_pipeline(
            Logger(min_level="critical"), resource_key=RESOURCE_KEY,
            cloud_endpoint=f"http://127.0.0.1:{server.server_address[1]}"
                           "/api/v4/")
    finally:
        server.shutdown()
        server.server_close()
    return pipeline, create_app(pipeline).test_client()


@pytest.mark.parametrize("method, path", [
    ("GET", "/"), ("POST", "/json"), ("GET", "/51Degrees.core.js")])
def test_mixed_answers_503_when_the_cloud_cannot_be_reached(method, path):
    pipeline, client = mixed_example_after_the_cloud_stopped()
    try:
        response = client.open(
            path, method=method, headers={"User-Agent": DESKTOP_CHROME})
    finally:
        pipeline.close()

    assert_unreachable(response, "Connection refused")
