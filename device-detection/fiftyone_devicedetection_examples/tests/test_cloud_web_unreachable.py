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

"""!
Runs the cloud web examples with the cloud service out of reach, in the
two ways a runner's network has failed: a host name that does not resolve,
and a port that refuses the connection, and with a service that answered
while the example started and then stopped. Each route that processes a
request must answer 503 Service Unavailable with the error in its body, and
with no key in it, rather than 200 with empty values or a bare 500. A
service that answers with an error, or with an answer that cannot be read,
must give 502 Bad Gateway in the same way. These tests need no key and no
network.
"""

import http.server
import os
import socket
import threading
import urllib.parse
import warnings
from contextlib import contextmanager
from unittest import mock

import pytest

from fiftyone_pipeline_core.logger import Logger

from fiftyone_devicedetection_examples.example_utils import ExampleUtils
from fiftyone_devicedetection_examples.cloud.gettingstarted_web import (
    app as gettingstarted_web)
from fiftyone_devicedetection_examples.cloud.useragentclienthints_web import (
    app as useragentclienthints_web)

from .test_cloud_paid_key_note import (
    FREE_PROPERTIES, StandInHandler, stand_in_cloud)

# A resource key that must not appear in any answer, as it is or quoted.
RESOURCE_KEY = "a-resource-key/that+must=stay-hidden"

USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 9; SAMSUNG SM-G960U) AppleWebKit/537.36 "
    "(KHTML, like Gecko) SamsungBrowser/10.1 Chrome/71.0.3578.99 Mobile "
    "Safari/537.36")


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Answers the look-up of cloud.invalid here, as a name that doesn't
    exist, and keeps any proxy of the computer out of the tests."""
    look_up = socket.getaddrinfo

    def answer(host, *args, **kwargs):
        if host in ("cloud.invalid", b"cloud.invalid"):
            raise socket.gaierror(socket.EAI_NONAME, "no such name")
        return look_up(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", answer)
    monkeypatch.setenv("NO_PROXY", "*")


def refusing_endpoint():
    """A cloud endpoint on a port of this machine that nothing listens on,
    so a connection to it is refused."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    return f"http://127.0.0.1:{port}/api/v4/"


def unresolvable_endpoint():
    """A cloud endpoint whose host name never resolves, as the .invalid
    top level domain is kept for (RFC 6761 section 6.4)."""
    return "http://cloud.invalid/api/v4/"


ENDPOINTS = [refusing_endpoint, unresolvable_endpoint]

# Each web example, the class that builds its pipeline and app, and the
# routes that process a request, with the method each is asked by.
ROUTES = [
    (gettingstarted_web.GettingStartedWeb, "GET", "/"),
    (gettingstarted_web.GettingStartedWeb, "POST", "/json"),
    (gettingstarted_web.GettingStartedWeb, "GET", "/51Degrees.core.js"),
    (useragentclienthints_web.UserAgentClientHintsWeb, "GET", "/"),
]


@contextmanager
def built(example, endpoint):
    """The example built against the endpoint, with the pipeline it had put
    back afterwards."""
    previous = example.__dict__.get("pipeline")
    with mock.patch.dict(os.environ):
        os.environ.pop(ExampleUtils.LICENSE_KEY_ENV_VAR, None)
        os.environ[ExampleUtils.CLOUD_ENDPOINT_ENV_VAR] = endpoint
        # The engine warns that it could not ask the cloud service what the
        # key carries, and asks again when a request is processed.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            example().build(RESOURCE_KEY, Logger(min_level="critical"))
        try:
            yield example.app.test_client()
        finally:
            example.pipeline.close()
            if previous is not None:
                example.pipeline = previous
            else:
                del example.pipeline


@pytest.mark.parametrize("endpoint", ENDPOINTS,
                         ids=lambda endpoint: endpoint.__name__)
@pytest.mark.parametrize("example, method, path", ROUTES,
                         ids=lambda value: getattr(value, "__name__", value))
def test_an_unreachable_cloud_answers_503_with_the_error(
        example, method, path, endpoint):
    address = endpoint()
    with built(example, address) as client:
        response = client.open(
            path, method=method, headers={"User-Agent": USER_AGENT})
    body = response.get_data(as_text=True)

    assert response.status_code == 503, body
    assert "The cloud service could not be reached" in body
    assert_no_key_and_not_kept(response, body)


@pytest.mark.parametrize("example, method, path", ROUTES,
                         ids=lambda value: getattr(value, "__name__", value))
def test_a_cloud_that_stopped_answering_answers_503_with_the_error(
        example, method, path):
    previous = example.__dict__.get("pipeline")
    # The stand-in answers what the key carries while the example is built,
    # and stops before the request, which is then refused.
    with stand_in_cloud(FREE_PROPERTIES):
        example().build(RESOURCE_KEY, Logger(min_level="critical"))
    try:
        response = example.app.test_client().open(
            path, method=method, headers={"User-Agent": USER_AGENT})
    finally:
        example.pipeline.close()
        if previous is not None:
            example.pipeline = previous
        else:
            del example.pipeline
    body = response.get_data(as_text=True)

    assert response.status_code == 503, body
    assert "The cloud service could not be reached" in body
    assert_no_key_and_not_kept(response, body)


def assert_no_key_and_not_kept(response, body):
    """The answer names neither form of the key, and no browser keeps it."""
    assert response.headers.get("Cache-Control") == "private, no-cache"
    assert "ETag" not in response.headers
    for hidden in (RESOURCE_KEY, urllib.parse.quote(RESOURCE_KEY, safe="")):
        assert hidden not in body


class FailingHandler(StandInHandler):
    """Answers what the key carries as the cloud service does, and the
    request for results with the answer the server is given."""

    def reply(self):
        path = self.path.split("?", 1)[0].lower()
        if not path.endswith(".json"):
            super().reply()
            return
        status, headers, content = self.server.results_answer
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


# Answers to the request for results that the example cannot use: an error
# from the service, and a body that says it is compressed and is not.
FAILING_ANSWERS = {
    "an error": (500, {"Content-Type": "application/json"},
                 b'{"errors": ["The service failed."]}'),
    "an unreadable body": (200, {"Content-Type": "application/json",
                                 "Content-Encoding": "gzip"},
                           b"not compressed"),
}


@pytest.mark.parametrize("answer", list(FAILING_ANSWERS))
@pytest.mark.parametrize("example, method, path", ROUTES,
                         ids=lambda value: getattr(value, "__name__", value))
def test_a_cloud_answer_that_cannot_be_used_answers_502_with_the_error(
        example, method, path, answer):
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), FailingHandler)
    server.properties = FREE_PROPERTIES
    server.results_answer = FAILING_ANSWERS[answer]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with built(example, f"http://127.0.0.1:{server.server_address[1]}"
                            "/api/v4/") as client:
            response = client.open(
                path, method=method, headers={"User-Agent": USER_AGENT})
    finally:
        server.shutdown()
        server.server_close()
    body = response.get_data(as_text=True)

    assert response.status_code == 502, body
    assert "The cloud service gave an answer that could not be used" in body
    assert_no_key_and_not_kept(response, body)


class UnreadableHandler(StandInHandler):
    """Answers every request with a body that says it is compressed and is
    not, so the example cannot learn what the key carries when it starts,
    nor when it asks again."""

    def reply(self):
        content = b"not compressed"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)


# The routes that work out an ETag, which asks the cloud request engine for
# the evidence keys before the request is processed.
CLIENT_SIDE_ROUTES = [route for route in ROUTES if route[2] != "/"]


@pytest.mark.parametrize("example, method, path", CLIENT_SIDE_ROUTES,
                         ids=lambda value: getattr(value, "__name__", value))
def test_evidence_keys_that_cannot_be_read_answer_502_with_the_error(
        example, method, path):
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), UnreadableHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with built(example, f"http://127.0.0.1:{server.server_address[1]}"
                            "/api/v4/") as client:
            response = client.open(
                path, method=method, headers={"User-Agent": USER_AGENT})
    finally:
        server.shutdown()
        server.server_close()
    body = response.get_data(as_text=True)

    assert response.status_code == 502, body
    assert "The cloud service gave an answer that could not be used" in body
    assert "ContentDecodingError" in body
    assert_no_key_and_not_kept(response, body)
