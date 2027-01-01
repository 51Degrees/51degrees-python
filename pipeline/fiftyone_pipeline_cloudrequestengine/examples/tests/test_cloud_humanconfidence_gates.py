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
The two Human Confidence gate examples, each started as its own process,
as a person starts it, with _51DEGREES_CLOUD_ENDPOINT naming a stand-in
for the cloud on this machine. No real cloud service is called.
"""

import importlib
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

STEP1 = "fiftyone_pipeline_examples.cloud.humanconfidence_gate"
JA4 = "fiftyone_pipeline_examples.cloud.humanconfidence_ja4_gate"
LICENSE = "AQTestLicenseKey"
RESOURCE = "AQTestResourceKey"
SEALED = "sealedResultNotReal_0123456789"


class StandIn:
    """
    A stand-in for the cloud that records each call and answers it. The
    answer function is given the call and returns (status, body), or None
    to send nothing until the caller's limit has run out.
    """

    def __init__(self, answer):
        self.calls = []
        stand_in = self

        class Handler(BaseHTTPRequestHandler):

            def do_GET(self):
                self.reply()

            def do_POST(self):
                self.reply()

            def log_message(self, format, *args):
                pass

            def reply(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length).decode()
                call = {"method": self.command, "path": self.path,
                        "headers": {k.lower(): v
                                    for k, v in self.headers.items()},
                        "body": body,
                        "form": urllib.parse.parse_qsl(
                            body, keep_blank_values=True)}
                stand_in.calls.append(call)
                reply = answer(call)
                if reply is None:
                    time.sleep(3)
                    return
                status, body = reply
                data = (body if isinstance(body, str)
                        else json.dumps(body)).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.base = (f"http://127.0.0.1:{self.server.server_address[1]}"
                     "/api/v4/")
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


# Runs a module as python -m does, with a socket.getfqdn that gives back the
# name it's asked about. A server of http.server asks for the full name of its
# own address when it starts, which takes 35 seconds on GitHub's macOS runners.
RUN = """
import runpy, socket, sys
socket.getfqdn = lambda name="": name
runpy.run_module(sys.argv.pop(1), run_name="__main__", alter_sys=True)
"""


class Example:
    """An example started with the stand-in as its cloud, on a free port."""

    def __init__(self, module, base, env=None):
        port = free_port()
        # Only the settings given here, none from the environment.
        settings = {name: value for name, value in os.environ.items()
                    if not name.startswith("_51DEGREES_")}
        settings.update({
            "_51DEGREES_CLOUD_ENDPOINT": base,
            "_51DEGREES_LICENSE_KEY": LICENSE,
            "_51DEGREES_RESOURCE_KEY": RESOURCE,
            "_51DEGREES_EXAMPLE_HTTP_PORTS": str(port),
            **(env or {})})
        self.process = subprocess.Popen(
            [sys.executable, "-c", RUN, module], env=settings,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.first = self.process.stdout.readline()
        assert self.first.startswith("Open http://localhost:"), \
            self.process.stderr.read()
        self.url = f"http://127.0.0.1:{port}"

    def stop(self):
        self.process.terminate()
        out, err = self.process.communicate(timeout=10)
        return self.first + out, err


class Browser:
    """A browser stand-in that keeps the session cookie between requests."""

    def __init__(self, base, headers=None):
        self.base = base
        self.headers = headers or {}
        self.cookie = ""

    def visit(self, route, method="GET", headers=None, data=None):
        response = requests.request(
            method, self.base + route, data=data, allow_redirects=False,
            headers={**self.headers, **(headers or {}),
                     "Cookie": self.cookie}, timeout=10)
        cookie = response.headers.get("Set-Cookie")
        if cookie:
            self.cookie = cookie.split(";")[0]
        return response

    def post(self, sealed):
        """Posts a sealed value to /human-check, as the holding page does."""
        return self.visit(
            "/human-check", "POST",
            {"Content-Type": "application/x-www-form-urlencoded"},
            "humanconfidence=" + urllib.parse.quote(sealed, safe=""))


@pytest.fixture
def set_up():
    """Starts a stand-in and an example using it, both stopped after."""
    running = []

    def start(module, answer, env=None):
        cloud = StandIn(answer)
        running.append(cloud.close)
        if env is GA4_ENV:
            env = {
                "_51DEGREES_GA4_MEASUREMENT_ID": "G-TEST123",
                "_51DEGREES_GA4_API_SECRET": GA4_SECRET,
                "_51DEGREES_GA4_ENDPOINT": cloud.base.replace(
                    "/api/v4/", "/mp/collect")}
        example = Example(module, cloud.base, env)
        running.append(example.stop)
        return cloud, example

    yield start
    while running:
        running.pop()()


GA4_SECRET = "NotARealGa4ApiSecret"
GA4_ENV = {"use_the_stand_in_for_ga4": True}


def redeemed(status, level):
    return lambda call: (200, {"status": status, "humanConfidence": level})


def to_ga4(cloud):
    return [call for call in cloud.calls
            if call["path"].startswith("/mp/collect")]


# The step 1 gate.

def test_step1_sends_the_holding_page_with_its_transaction(set_up):
    _, example = set_up(STEP1, redeemed("success", "High"))
    browser = Browser(example.url)
    page = browser.visit("/products/1")
    assert page.headers["Cache-Control"] == "no-store"
    transaction = re.search(r'\.js\?transaction=([0-9a-f]{64})"', page.text)
    assert transaction
    assert f"/api/v4/{RESOURCE}.js" in page.text
    assert "10000" in page.text
    # A reload keeps the same transaction until it is used.
    assert transaction.group(1) in browser.visit("/products/1").text


def test_step1_redeems_with_the_key_in_a_header_and_the_transaction_once(
        set_up):
    cloud, example = set_up(STEP1, redeemed("success", "High"))
    browser = Browser(example.url)
    html = browser.visit("/products/1").text
    transaction = re.search(r"transaction=([0-9a-f]{64})", html).group(1)
    assert browser.post(SEALED).status_code == 204
    call = cloud.calls[0]
    assert call["path"] == "/api/v4/hc/redeem"
    assert call["headers"]["x-51d-license-key"] == LICENSE
    assert dict(call["form"]) == {
        "sealedResult": SEALED, "transaction": transaction}
    assert LICENSE not in call["path"]
    assert browser.visit("/products/1").status_code == 200
    assert browser.visit("/api/prices/1").json() == {"price": 19.99}
    # The transaction was used, so a second value has none and is not sent.
    browser.post(SEALED)
    assert len(cloud.calls) == 1


@pytest.mark.parametrize("answer, location", [
    (redeemed("success", "Low"), "/automated-access"),
    (redeemed("success", "Medium"), "/challenge"),
    (redeemed("replayed", "High"), "/challenge"),
    (lambda call: (500, {"status": "success", "humanConfidence": "High"}),
     "/challenge"),
    (lambda call: (200, "not json"), "/challenge"),
], ids=["Low", "Medium", "a status other than success", "an error status",
        "an answer that is not JSON"])
def test_step1_redirects(set_up, answer, location):
    _, example = set_up(STEP1, answer)
    browser = Browser(example.url, {"User-Agent": "A browser"})
    browser.visit("/products/1")
    browser.post(SEALED)
    page = browser.visit("/products/1")
    assert page.status_code == 302
    assert page.headers["Location"] == location
    assert browser.visit("/api/prices/1").status_code == 403
    out, _ = example.stop()
    # A Low visitor is logged with the IP address and User-Agent.
    assert ("Low: 127.0.0.1 A browser" in out) == (
        location == "/automated-access")


def test_step1_counts_a_slow_cloud_as_medium(set_up):
    _, example = set_up(STEP1, lambda call: None)
    browser = Browser(example.url)
    browser.visit("/products/1")
    started = time.monotonic()
    browser.post(SEALED)
    assert time.monotonic() - started < 4
    page = browser.visit("/products/1")
    assert page.status_code == 302
    assert page.headers["Location"] == "/challenge"
    assert browser.visit("/api/prices/1").status_code == 403


@pytest.mark.parametrize("sealed", ["", "x" * 16385],
                         ids=["an empty value", "an oversized value"])
def test_step1_never_sends_and_counts_as_medium(set_up, sealed):
    cloud, example = set_up(STEP1, redeemed("success", "High"))
    browser = Browser(example.url)
    browser.visit("/products/1")
    browser.post(sealed)
    assert cloud.calls == []
    assert browser.visit("/products/1").headers["Location"] == "/challenge"


@pytest.mark.parametrize("level, answer", [
    ("High", redeemed("success", "High")),
    ("Medium", lambda call: None),
], ids=["High", "Medium when the cloud does not answer"])
def test_step1_sends_the_level_to_ga4_as_the_page_event_with_its_ids(
        set_up, level, answer):
    cloud, example = set_up(STEP1, lambda call: (204, "") if call[
        "path"].startswith("/mp/collect") else answer(call), GA4_ENV)
    browser = Browser(example.url)
    html = browser.visit("/products/1").text
    assert "googletagmanager.com/gtag/js?id=G-TEST123" in html
    assert "send_page_view: false" in html
    assert GA4_SECRET not in html
    browser.visit(
        "/human-check", "POST",
        {"Content-Type": "application/x-www-form-urlencoded"},
        "humanconfidence=" + SEALED +
        "&ga_client_id=1234567890.1765380000&ga_session_id=1765380000")
    sent = to_ga4(cloud)
    assert len(sent) == 1
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(sent[0]["path"]).query)
    assert query["measurement_id"] == ["G-TEST123"]
    assert query["api_secret"] == [GA4_SECRET]
    assert sent[0]["headers"]["content-type"] == "application/json"
    assert sent[0]["body"] == (
        '{"client_id":"1234567890.1765380000","events":[{"name":"fod",'
        '"params":{"derived_humanconfidence":"' + level +
        '","session_id":1765380000}}]}')


@pytest.mark.parametrize("env, extra", [
    ({}, "&ga_client_id=1.2"),
    (None, ""),
    (None, "&ga_client_id=" + urllib.parse.quote('x"><script>', safe="")),
], ids=["without the GA4 settings", "without a client ID",
        "with a client ID that is not one"])
def test_step1_sends_nothing_to_ga4(set_up, env, extra):
    cloud, example = set_up(STEP1, lambda call: (204, "") if call[
        "path"].startswith("/mp/collect") else redeemed("success", "High")(
            call), GA4_ENV if env is None else env)
    browser = Browser(example.url)
    html = browser.visit("/products/1").text
    if env is not None:
        assert "googletagmanager" not in html
    browser.visit(
        "/human-check", "POST",
        {"Content-Type": "application/x-www-form-urlencoded"},
        "humanconfidence=" + SEALED + extra)
    assert to_ga4(cloud) == []
    assert browser.visit("/products/1").status_code == 200


def test_step1_never_sends_a_value_from_a_session_with_no_transaction(
        set_up):
    cloud, example = set_up(STEP1, redeemed("success", "High"))
    Browser(example.url).post(SEALED)
    assert cloud.calls == []


def test_step1_prints_the_find_out_more_links(set_up):
    _, example = set_up(STEP1, redeemed("success", "High"))
    # The section follows the first line, up to the Contact us link.
    out = ""
    while "Contact us" not in out:
        out += example.process.stdout.readline()
    assert out.startswith("Find out more:")
    assert "humanconfidence_gate.py&utm_term=find-out-more-" in out


@pytest.mark.parametrize("module", [STEP1, JA4])
def test_a_new_session_takes_the_place_of_the_oldest(module, monkeypatch):
    gate = importlib.import_module(module)
    monkeypatch.setattr(gate, "sessions", {})
    monkeypatch.setattr(gate, "MAX_SESSIONS", 3)

    class Request:
        def __init__(self, cookie=""):
            self.headers = {"Cookie": cookie}
            self.cookie = None

    cookies = []
    for _ in range(4):
        request = Request()
        gate.session_of(request)
        cookies.append(request.cookie.split(";")[0])
    assert len(gate.sessions) == 3
    # The newest three are still known, and the first gets a new cookie.
    for cookie in cookies[1:]:
        request = Request(cookie)
        gate.session_of(request)
        assert request.cookie is None
    request = Request(cookies[0])
    gate.session_of(request)
    assert request.cookie


# The JA4 gate.

KEYS = ["header.user-agent", "header.accept-language", "header.protocol",
        "header.signature", "header.ja4", "header.h2", "header.referer",
        "header.cookie", "header.authorization",
        "header.proxy-authorization", "header.request-method",
        "header.request-path", "header.request-query", "query.user-agent"]
MEASURED = {
    "x-ja4": "t13d1516h2_8daaf6152771_02713d6af862",
    "x-h2": "1:65536;2:0;4:6291456;6:262144|15663105|0|m,a,s,p",
}
JA4_ENV = {"_51DEGREES_JA4_HEADER": "x-ja4", "_51DEGREES_H2_HEADER": "x-h2"}


def ja4_answer(level):
    return lambda call: (200, KEYS) if call["path"].endswith(
        "evidencekeys") else (200, {"derived": {"humanconfidence": level}})


def asked(cloud):
    return [call for call in cloud.calls if call["path"].endswith("/json")]


def test_ja4_sends_only_the_listed_headers_and_client_ip_last(set_up):
    cloud, example = set_up(JA4, ja4_answer("High"), JA4_ENV)
    browser = Browser(example.url, {
        **MEASURED, "User-Agent": "A browser", "Accept-Language": "en-GB",
        "protocol": "forged", "signature": "forged", "ja4": "forged",
        "Authorization": "secret", "X-Not-Listed": "a value"})
    assert browser.visit("/products/1").status_code == 200
    call = asked(cloud)[0]
    form = dict(call["form"])
    assert form["user-agent"] == "A browser"
    assert form["accept-language"] == "en-GB"
    assert form["ja4"] == MEASURED["x-ja4"]
    assert form["h2"] == MEASURED["x-h2"]
    assert form["license"] == LICENSE
    assert form["values"] == \
        "derived.humanconfidence,derived.humanconfidencesource"
    for name in ("protocol", "signature", "authorization", "x-not-listed"):
        assert name not in form
    assert call["form"][-1] == ("client-ip", "127.0.0.1")
    assert LICENSE not in call["path"]


def test_ja4_sends_the_referer_without_its_query_string(set_up):
    cloud, example = set_up(JA4, ja4_answer("High"), JA4_ENV)
    Browser(example.url, {
        **MEASURED, "Referer": "https://example.com/search?q=shoes?a=1"
    }).visit("/products/1")
    form = dict(asked(cloud)[0]["form"])
    assert form["referer"] == "https://example.com/search"


def test_ja4_never_sends_the_dropped_headers_when_the_cloud_lists_them(
        set_up):
    dropped = ["authorization", "proxy-authorization", "request-method",
               "request-path", "request-query"]
    cloud, example = set_up(JA4, ja4_answer("High"), JA4_ENV)
    browser = Browser(example.url, {
        **MEASURED, **{name: "a value" for name in dropped}})
    browser.cookie = "basket=1"
    browser.visit("/products/1")
    form = dict(asked(cloud)[0]["form"])
    assert not {"cookie", *dropped} & set(form)


def test_ja4_reads_the_evidence_keys_once(set_up):
    cloud, example = set_up(JA4, ja4_answer("High"), JA4_ENV)
    Browser(example.url, MEASURED).visit("/products/1")
    Browser(example.url, MEASURED).visit("/products/1")
    keys = [call for call in cloud.calls
            if call["path"].endswith("evidencekeys")]
    assert len(keys) == 1
    assert len(asked(cloud)) == 2


def test_ja4_never_sends_a_body_over_16384_bytes(set_up):
    cloud, example = set_up(JA4, ja4_answer("High"), JA4_ENV)
    browser = Browser(example.url, {**MEASURED, "User-Agent": "x" * 16384})
    assert browser.visit("/products/1").headers["Location"] == "/challenge"
    assert asked(cloud) == []


def test_ja4_keeps_the_answer_for_the_same_visitor_only(set_up):
    cloud, example = set_up(JA4, ja4_answer("High"), JA4_ENV)
    browser = Browser(example.url, MEASURED)
    browser.visit("/products/1")
    browser.visit("/products/1")
    assert browser.visit("/api/prices/1").status_code == 200
    assert len(asked(cloud)) == 1
    browser.visit("/products/1", headers={"x-ja4": "another"})
    assert len(asked(cloud)) == 2
    browser.visit("/products/1", headers={"x-h2": "another"})
    assert len(asked(cloud)) == 3


@pytest.mark.parametrize("answer, location", [
    (ja4_answer("Low"), "/automated-access"),
    (ja4_answer(None), "/challenge"),
    (lambda call: (200, KEYS) if call["path"].endswith("evidencekeys")
     else (500, {}), "/challenge"),
    (lambda call: (200, KEYS) if call["path"].endswith("evidencekeys")
     else (200, "not json"), "/challenge"),
], ids=["Low", "no value", "an error status", "an answer that is not JSON"])
def test_ja4_redirects(set_up, answer, location):
    _, example = set_up(JA4, answer, JA4_ENV)
    browser = Browser(example.url, {**MEASURED, "User-Agent": "A browser"})
    assert browser.visit("/products/1").headers["Location"] == location
    assert browser.visit("/api/prices/1").status_code == 403
    out, _ = example.stop()
    assert ("Low: 127.0.0.1 A browser" in out) == (
        location == "/automated-access")


def test_ja4_counts_a_slow_cloud_as_medium(set_up):
    _, example = set_up(JA4, lambda call: None, JA4_ENV)
    browser = Browser(example.url, MEASURED)
    started = time.monotonic()
    page = browser.visit("/products/1")
    assert time.monotonic() - started < 4
    assert page.status_code == 302
    assert page.headers["Location"] == "/challenge"
    assert browser.visit("/api/prices/1").status_code == 403


def test_ja4_prints_the_find_out_more_links(set_up):
    _, example = set_up(JA4, ja4_answer("High"), JA4_ENV)
    # The section follows the first line, up to the Contact us link.
    out = ""
    while "Contact us" not in out:
        out += example.process.stdout.readline()
    assert out.startswith("Find out more:")
    assert "humanconfidence_ja4_gate.py&utm_term=find-out-more-" in out
