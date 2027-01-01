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
Runs the mixed cloud web example with the cloud service out of reach. Each
route that asks the cloud service must answer 503 Service Unavailable with
the error in its body, and with no key in it, rather than 200 with empty
values. These tests need no key and no network.
"""

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from fiftyone_pipeline_core.logger import Logger

from fiftyone_pipeline_examples.cloud.mixed.gettingstarted_web.app import (
    create_app, create_pipeline)

from test_cloud_mixed_web_offline import PROPERTIES

@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    """Keeps any proxy of the computer out of the tests."""
    monkeypatch.setenv("NO_PROXY", "*")


# The key that must not appear in any answer, as it is or quoted.
RESOURCE_KEY = "a-resource-key/that+must=stay-hidden"

DESKTOP_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def assert_unreachable(response):
    body = response.get_data(as_text=True)
    assert response.status_code == 503, body
    assert "The cloud service could not be reached" in body
    assert_no_key_and_not_kept(response, body)


def assert_no_key_and_not_kept(response, body):
    """The answer names no form of the key, and no browser keeps it."""
    for hidden in (RESOURCE_KEY, urllib.parse.quote(RESOURCE_KEY, safe="")):
        assert hidden not in body
    assert response.headers.get("Cache-Control") == "private, no-cache"
    assert "ETag" not in response.headers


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

    assert_unreachable(response)
