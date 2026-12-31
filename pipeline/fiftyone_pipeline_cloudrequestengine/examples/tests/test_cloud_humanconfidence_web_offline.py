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
Runs the Human Confidence web example against a stand-in for the cloud
service, so each step is checked with known values and without a key. The
stand-in answers in the shapes the example reads, and keeps the requests it
was sent, so the tests see what the example passed on.
"""

import json
import os
import re
import shutil
import subprocess
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from fiftyone_pipeline_examples.cloud.humanconfidence_web import (
    app as example)
from fiftyone_pipeline_examples.example_utils import ExampleUtils

import test_cloud_humanconfidence_web as live

API = "https://cloud.example/api/v4/"
RESOURCE_KEY = "a-resource-key"
LICENCE_KEY = "a-licence-key"

DESKTOP_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

# Every name a setting of the example is read from.
SETTINGS = [
    ExampleUtils.RESOURCE_KEY_ENV_VAR,
    ExampleUtils.LICENSE_KEY_ENV_VAR,
    ExampleUtils.CLOUD_ENDPOINT_ENV_VAR,
    "_51DEGREES_EXAMPLE_HTTP_PORTS",
]

# A 51degrees.com link.
LINK = re.compile(r"https://51degrees\.com/\S+")

# The tags every link the example prints carries, up to the name of its
# file.
TAGS = (
    "?utm_source=code&utm_medium=example&utm_campaign=51degrees-python"
    "&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-"
    "fiftyone_pipeline_examples-cloud-humanconfidence_web-app.py&utm_term=")


class StubResponse:

    def __init__(self, body, status_code=200):
        self.status_code = status_code
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return json.loads(self.text)


class StubCloud:
    """
    Answers as the cloud service does for a key carrying the named
    properties, and keeps the requests it was sent as method, address and
    form fields.
    """

    def __init__(self, properties):
        self.properties = properties
        self.requests = []
        # The headers and time limit of each request, in order.
        self.headers = []
        self.timeouts = []
        # The answer to a redeem call.
        self.redeem_answer = StubResponse({
            "humanConfidence": "High", "status": "success",
            "verifiedAt": "2026-12-08T10:00:00Z", "secondsSinceVerified": 0,
            "humanConfidenceSource": "Active"})
        # An answer to give in place of the usual one, by the end of the
        # address, as a StubResponse or an exception to raise.
        self.instead = {}
        # Whether each request would follow a redirect, in order.
        self.follows_redirects = []

    def sent_to(self, ending):
        """The requests sent to the addresses with the ending."""
        return [sent for sent in self.requests if sent[1].endswith(ending)]

    def request(self, method, url, data=None, headers=None, timeout=None,
                allow_redirects=True):
        data = dict(data or {})
        self.requests.append((method, url, data))
        self.headers.append(dict(headers or {}))
        self.timeouts.append(timeout)
        self.follows_redirects.append(allow_redirects)
        assert url.startswith(API), url
        path = url[len(API):]

        for ending, answer in self.instead.items():
            if path.endswith(ending):
                if isinstance(answer, BaseException):
                    raise answer
                return answer

        # The example asks with a GET and the Cloud Request Engine, which
        # holds a License Key, with a POST that spells it accessibleProperties.
        if path.lower().startswith("accessibleproperties"):
            return StubResponse({"Products": {"derived": {"Properties": [
                {"Name": name, "Type": "String"}
                for name in self.properties]}}})

        if path == "evidencekeys":
            return StubResponse([
                "header.user-agent", "header.sec-ch-ua", "query.client-ip",
                "query.humanconfidence"])

        if path == "hc/redeem":
            return self.redeem_answer

        if path.split("?")[0] == RESOURCE_KEY + ".json":
            return StubResponse({"derived": {
                "humanconfidence": "Medium",
                "humanconfidencesource": "Passive"}})

        return StubResponse("Not Found", 404)


@pytest.fixture
def cloud(monkeypatch):
    """Makes a stand-in for the cloud service answer every request."""

    def stand_in(properties=("HumanConfidence", "HumanConfidenceSource")):
        stub = StubCloud(properties)
        monkeypatch.setattr(requests, "request", stub.request)
        return stub

    return stand_in


def client_for(license_key=LICENCE_KEY):
    return example.create_app(RESOURCE_KEY, license_key, API).test_client()


# The page.

SCRIPT_URL = re.compile(r'var SCRIPT_URL = "([^"]+)";')
PAGE_ID = re.compile(r'var PAGE = "([^"]+)";')


def page_of(client):
    """The script address and the page id a page load gives."""
    html = client.get("/").get_data(as_text=True)
    return SCRIPT_URL.search(html).group(1), PAGE_ID.search(html).group(1)


def transaction_of(script_url):
    query = urllib.parse.urlparse(script_url).query
    return urllib.parse.parse_qs(query)["transaction"][0]


def test_page_carries_the_script_address_with_the_transaction(cloud):
    cloud()
    client = client_for()
    response = client.get("/")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Human Confidence demo" in html
    script_url, page_id = page_of(client)
    # The address of the cloud's client script for the Resource Key, with
    # the transaction the server made for the page.
    assert script_url.startswith(
        API + RESOURCE_KEY + ".js?transaction=")
    assert transaction_of(script_url)
    assert page_id
    assert transaction_of(script_url) not in page_id
    # The transaction is only in the script address.
    shown = transaction_of(SCRIPT_URL.search(html).group(1))
    assert html.count(shown) == 1
    assert '<link rel="stylesheet" href="/css/examples-main.min.css">' in html
    assert client.get("/css/examples-main.min.css").status_code == 200


def test_each_page_load_gets_its_own_transaction(cloud):
    cloud()
    client = client_for()
    first, second = page_of(client), page_of(client)
    assert transaction_of(first[0]) != transaction_of(second[0])
    assert first[1] != second[1]


def test_page_is_never_kept_by_a_cache(cloud):
    cloud()
    assert client_for().get("/").headers["Cache-Control"] == "no-store"


def test_page_is_served_without_asking_the_cloud(cloud):
    stub = cloud()
    client_for().get("/")
    assert stub.requests == []


def test_licence_key_never_reaches_the_page(cloud):
    cloud()
    assert LICENCE_KEY not in client_for().get("/").get_data(as_text=True)


def test_page_ends_with_its_find_out_more_section(cloud):
    cloud()
    html = client_for().get("/").get_data(as_text=True)
    section = html.split("Find out more", 1)[1]
    links = LINK.findall(section)
    assert links
    for link in links:
        assert "utm_medium=example" in link
        assert "utm_term=find-out-more" in link
        assert "-humanconfidence_web-templates-index.html&" in link


# Step 1, passive.

def test_passive_is_read_from_the_answer_of_the_cloud(cloud):
    cloud()
    response = client_for().get(
        "/passive", headers={"User-Agent": DESKTOP_CHROME})

    assert response.status_code == 200
    assert response.get_json() == {
        "source": "Passive", "humanConfidence": "Medium"}


def test_passive_passes_on_the_headers_the_cloud_lists_and_the_address(
        cloud):
    stub = cloud()
    client_for().get("/passive", headers={
        "User-Agent": DESKTOP_CHROME,
        "Sec-CH-UA": '"Chromium";v="120"',
        "Authorization": "Bearer a-secret",
        "Cookie": "session=a-secret"})

    method, url, data = stub.requests[-1]
    assert method == "POST"
    assert url == API + RESOURCE_KEY + ".json"
    # The values as the browser sent them, under the names the cloud
    # lists, with the address of the connection. Nothing else is sent.
    assert data == {
        "user-agent": DESKTOP_CHROME,
        "sec-ch-ua": '"Chromium";v="120"',
        "client-ip": "127.0.0.1"}


def test_address_of_the_connection_replaces_one_a_header_names(cloud):
    stub = cloud()
    stub.instead["evidencekeys"] = StubResponse(
        ["header.user-agent", "header.client-ip"])
    client_for().get("/passive", headers={
        "User-Agent": DESKTOP_CHROME, "Client-IP": "203.0.113.9"})

    assert stub.requests[-1][2]["client-ip"] == "127.0.0.1"


# Headers only a server may supply, or that are not the visitor's to set.
VISITOR_SET = {
    "ja4": "t13d1516h2_visitor", "h2": "1:1|visitor",
    "client-ip": "203.0.113.9", "protocol": "HTTP/9",
    "id.usage": "visitor", "id.email": "visitor@example.com",
    "id.salt": "visitor", "id.other": "visitor", "signature": "visitor",
    "signature-input": "visitor", "signature-agent": "visitor"}


def test_passive_never_passes_on_headers_the_visitor_cannot_set(cloud):
    stub = cloud()
    stub.instead["evidencekeys"] = StubResponse(
        ["header.user-agent"] + ["header." + name for name in VISITOR_SET])
    client_for().get("/passive", headers=dict(
        VISITOR_SET, **{"User-Agent": DESKTOP_CHROME}))

    # The cloud lists them all, and none of the visitor's values is sent.
    # The address is the one of the connection.
    assert stub.requests[-1][2] == {
        "user-agent": DESKTOP_CHROME, "client-ip": "127.0.0.1"}


def test_list_of_headers_is_asked_for_once(cloud):
    stub = cloud()
    client = client_for()
    client.get("/passive")
    client.get("/passive")

    assert len(stub.sent_to("evidencekeys")) == 1
    assert len(stub.sent_to(".json")) == 2


def test_passive_never_sends_the_licence_key(cloud):
    stub = cloud()
    client_for().get("/passive")

    for _, url, data in stub.requests:
        assert LICENCE_KEY not in url
        assert LICENCE_KEY not in data.values()


def test_passive_without_the_properties_returns_neither(cloud):
    stub = cloud()
    stub.instead[".json"] = StubResponse({"device": {"ismobile": False}})

    assert client_for().get("/passive").get_json() == {
        "source": None, "humanConfidence": None}


# The Basic product does not offer HumanConfidenceSource, so a Basic key is
# answered with no source, and with or without a level. The example gives
# what the cloud gave and makes up neither.
@pytest.mark.parametrize("level", [None, "Medium"])
def test_passive_for_a_basic_key_returns_no_source(cloud, level):
    stub = cloud()
    derived = {
        "humanconfidence": level,
        "humanconfidencesource": None,
        "humanconfidencesourcenullreason":
            "The key does not give this property a value."}
    if level is None:
        derived["humanconfidencenullreason"] = (
            "The key does not give this property a value.")
    stub.instead[".json"] = StubResponse({"derived": derived})

    assert client_for().get("/passive").get_json() == {
        "source": None, "humanConfidence": level}


# With no Basic key set, the live test skips, naming the variable it reads
# and what a Basic key is there to check.
def test_the_live_basic_key_test_skips_naming_its_variable(monkeypatch):
    monkeypatch.delenv(live.BASIC_KEY_NAME, raising=False)

    with pytest.raises(pytest.skip.Exception) as skipped:
        live.test_a_basic_key_gets_no_source(API, None)

    assert live.BASIC_KEY_NAME == "_51DEGREES_RESOURCE_KEY_BASIC"
    assert f"{live.BASIC_KEY_NAME} is not set" in str(skipped.value)
    assert ("The Basic product does not offer HumanConfidenceSource"
            in str(skipped.value))


def test_passive_says_what_the_cloud_refused(cloud):
    stub = cloud()
    stub.instead[".json"] = StubResponse(
        '{"errors":["The resource key is not valid."]}', 400)
    answer = client_for().get("/passive").get_json()

    assert answer["error"].startswith("HTTP 400: ")
    assert "The resource key is not valid." in answer["error"]


def test_passive_answers_when_the_cloud_cannot_be_reached(cloud):
    stub = cloud()
    stub.instead[".json"] = requests.exceptions.ConnectionError(
        "The stand-in service cannot be reached.")
    response = client_for().get("/passive")

    assert response.status_code == 200
    assert "cannot be reached" in response.get_json()["error"]


# Redirects. No call the example makes to the cloud follows one.

class RedirectingCloud:
    """
    Two stand-in servers on local ports. The first answers a request to an
    address ending in redirect_path with a redirect to the same address on
    the second, and any other request with the header list the cloud gives.
    The second keeps each request that reaches it as method and path.
    """

    def __init__(self, status, redirect_path):
        self.second_requests = []
        cloud = self

        def write(handler, status_code, body):
            handler.send_response(status_code)
            handler.send_header("Content-Type", "application/json")
            handler.send_header("Content-Length", str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)

        class First(BaseHTTPRequestHandler):

            def answer(self):
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                if self.path.split("?")[0].endswith(redirect_path):
                    self.send_response(status)
                    self.send_header("Location", cloud.second_url + self.path)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                write(self, 200, b'["header.user-agent"]')

            do_GET = do_POST = answer

            def log_message(self, *args):
                pass

        class Second(BaseHTTPRequestHandler):

            def answer(self):
                cloud.second_requests.append((self.command, self.path))
                length = int(self.headers.get("Content-Length") or 0)
                if length:
                    self.rfile.read(length)
                write(self, 200, b"{}")

            do_GET = do_POST = answer

            def log_message(self, *args):
                pass

        self._servers = [ThreadingHTTPServer(("127.0.0.1", 0), First),
                         ThreadingHTTPServer(("127.0.0.1", 0), Second)]
        self.api = "http://127.0.0.1:{0}/api/v4/".format(
            self._servers[0].server_address[1])
        self.second_url = "http://127.0.0.1:{0}".format(
            self._servers[1].server_address[1])

    def __enter__(self):
        for server in self._servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *args):
        for server in self._servers:
            server.shutdown()
            server.server_close()
        return False


def assert_redirect_failure(message, endpoint, status):
    """The failure names the endpoint and the status, and no key."""
    assert endpoint in message
    assert "'{0}'".format(status) in message
    for key in (RESOURCE_KEY, LICENCE_KEY):
        assert key not in message


@pytest.mark.parametrize("status", [302, 307])
def test_the_key_check_does_not_follow_a_redirect(status):
    with RedirectingCloud(status, "accessibleproperties") as cloud:
        with pytest.raises(ValueError) as raised:
            example.carries_human_confidence(cloud.api, RESOURCE_KEY)

    assert_redirect_failure(
        str(raised.value), cloud.api + "accessibleproperties", status)
    assert cloud.second_requests == []


@pytest.mark.parametrize("status", [302, 307])
@pytest.mark.parametrize("path, endpoint", [
    ("evidencekeys", "evidencekeys"),
    (RESOURCE_KEY + ".json", "(hidden).json")])
def test_passive_does_not_follow_a_redirect(status, path, endpoint):
    with RedirectingCloud(status, path) as cloud:
        client = example.create_app(
            RESOURCE_KEY, LICENCE_KEY, cloud.api).test_client()
        answer = client.get(
            "/passive", headers={"User-Agent": DESKTOP_CHROME}).get_json()

    assert_redirect_failure(answer["error"], cloud.api + endpoint, status)
    assert cloud.second_requests == []


def test_no_call_to_the_cloud_follows_a_redirect(cloud):
    stub = cloud()
    example.carries_human_confidence(API, RESOURCE_KEY)
    client = client_for()
    client.get("/passive", headers={"User-Agent": DESKTOP_CHROME})
    send(client)

    # The example's own calls and the Cloud Request Engine's.
    assert len(stub.follows_redirects) == len(stub.requests) > 3
    assert not any(stub.follows_redirects)


# Step 3, read on the server. The page sends the sealed value back with its
# page id, and the example redeems it with the cloud for the page's
# transaction, with the License Key in a header, then acts on the level.

EXAMPLE_FILES = [
    example.__file__,
    os.path.join(os.path.dirname(example.__file__), "templates",
                 "index.html")]


def send(client, sealed="a-sealed-value", page_id=None):
    """Loads the page, then sends the sealed value with its page id, as
    the page does. Gives the answer and the page's script address."""
    script_url, issued = page_of(client)
    response = client.post("/humanconfidence", data={
        "humanconfidence": sealed,
        "humanconfidencepage": issued if page_id is None else page_id})
    assert response.status_code == 200
    return response.get_json(), script_url


def test_the_example_redeems_without_the_package():
    with open(example.__file__, encoding="utf-8") as handle:
        source = handle.read()
    for name in ("CloudRequestEngine", "DerivedCloud",
                 "HumanConfidenceTransactions", "PipelineBuilder"):
        assert name not in source, name


def test_the_example_redeems_with_the_license_key_in_a_header(cloud):
    stub = cloud()
    answer, script_url = send(client_for())

    assert answer == {"source": "Active", "humanConfidence": "High",
                      "reason": None, "action": example.ACTIONS["High"]}
    redeems = stub.sent_to("hc/redeem")
    assert len(redeems) == 1
    method, url, data = redeems[0]
    assert method == "POST"
    assert url == API + "hc/redeem"
    # The sealed value as the page sent it, and the transaction the server
    # kept for the page, as a form.
    assert data == {"sealedResult": "a-sealed-value",
                    "transaction": transaction_of(script_url)}
    index = stub.requests.index(redeems[0])
    assert stub.headers[index] == {"X-51D-License-Key": LICENCE_KEY}
    assert stub.timeouts[index] == example.REDEEM_TIMEOUT
    assert stub.follows_redirects[index] is False
    # Nothing goes to the cloud's JSON call.
    assert stub.sent_to(".json") == []


def test_the_example_gives_the_level_and_source_the_cloud_redeemed(cloud):
    stub = cloud()
    stub.redeem_answer = StubResponse({
        "humanConfidence": "Low", "status": "success",
        "humanConfidenceSource": "Passive"})
    answer = send(client_for())[0]

    assert answer["humanConfidence"] == "Low"
    assert answer["source"] == "Passive"
    assert answer["action"] == example.ACTIONS["Low"]


# Answers from the redeem call that are not a success with a level. Each
# counts as Medium.
NOT_REDEEMED = [
    StubResponse({"humanConfidence": "Medium", "status": "unreadable"}),
    StubResponse({"humanConfidence": "Medium", "status": "expired"}),
    StubResponse({"humanConfidence": "High", "status": "unknown"}),
    StubResponse({"humanConfidence": "High"}),
    StubResponse({"humanConfidence": "Highest", "status": "success"}),
    StubResponse({"humanConfidence": "High", "status": "success"}, 500),
    StubResponse({"humanConfidence": "High", "status": "success"}, 302),
    StubResponse("High"),
    StubResponse('["success", "High"]'),
    requests.exceptions.ConnectionError("cannot be reached"),
    requests.exceptions.Timeout("took too long"),
]


@pytest.mark.parametrize("redeemed", NOT_REDEEMED)
def test_anything_but_a_success_counts_as_medium(cloud, redeemed):
    stub = cloud()
    stub.instead["hc/redeem"] = redeemed
    answer = send(client_for())[0]

    assert answer["humanConfidence"] == "Medium"
    assert answer["source"] is None
    assert answer["reason"]
    assert answer["action"] == example.ACTIONS["Medium"]


@pytest.mark.parametrize("sealed", ["", "x" * (example.MAX_SEALED + 1)])
def test_an_empty_or_oversized_value_is_never_sent(cloud, sealed):
    stub = cloud()
    answer = send(client_for(), sealed=sealed)[0]

    assert answer["humanConfidence"] == "Medium"
    assert stub.sent_to("hc/redeem") == []


def test_a_value_of_the_largest_size_is_sent(cloud):
    stub = cloud()
    send(client_for(), sealed="x" * example.MAX_SEALED)

    assert len(stub.sent_to("hc/redeem")) == 1


def test_a_page_the_server_did_not_serve_is_not_sent(cloud):
    stub = cloud()
    answer, _ = send(client_for(), page_id="a-page-never-served")

    assert answer["source"] is None
    assert answer["humanConfidence"] == "Medium"
    assert stub.sent_to("hc/redeem") == []


def test_a_sealed_result_sent_again_is_not_redeemed_again(cloud):
    stub = cloud()
    client = client_for()
    script_url, page_id = page_of(client)
    form = {"humanconfidence": "a-sealed-value",
            "humanconfidencepage": page_id}
    first = client.post("/humanconfidence", data=form).get_json()
    second = client.post("/humanconfidence", data=form).get_json()

    assert first["humanConfidence"] == "High"
    assert second == {
        "source": None, "humanConfidence": "Medium",
        "reason": "No transaction is kept for this page.",
        "action": example.ACTIONS["Medium"]}
    # The transaction was used, so the server did not send the sealed
    # result to the cloud again.
    assert len(stub.sent_to("hc/redeem")) == 1


def test_a_sealed_result_goes_to_the_cloud_for_one_page_only(cloud):
    stub = cloud()
    client = client_for()
    first_page, second_page = page_of(client)[1], page_of(client)[1]
    first = client.post("/humanconfidence", data={
        "humanconfidence": "a-sealed-value",
        "humanconfidencepage": first_page}).get_json()
    second = client.post("/humanconfidence", data={
        "humanconfidence": "a-sealed-value",
        "humanconfidencepage": second_page}).get_json()

    assert first["humanConfidence"] == "High"
    assert second == {
        "source": None, "humanConfidence": "Medium",
        "reason": "This sealed value was already sent.",
        "action": example.ACTIONS["Medium"]}
    assert len(stub.sent_to("hc/redeem")) == 1


def test_sent_values_are_remembered_and_others_are_not():
    sent = example.SentValues()

    assert sent.first_time("a-sealed-value")
    assert not sent.first_time("a-sealed-value")
    assert sent.first_time("another-sealed-value")


def test_a_transaction_is_removed_when_taken():
    transactions = example.Transactions()
    page_id, transaction = transactions.issue()

    assert transactions.take(page_id) == transaction
    assert transactions.take(page_id) is None


def test_a_transaction_too_old_is_not_given(monkeypatch):
    transactions = example.Transactions()
    now = [1000.0]
    monkeypatch.setattr(example.time, "monotonic", lambda: now[0])
    page_id, _ = transactions.issue()
    now[0] += example.KEEP_SECONDS + 1

    assert transactions.take(page_id) is None


def test_the_store_of_transactions_is_kept_small(monkeypatch):
    monkeypatch.setattr(example, "MAX_KEPT", 3)
    transactions = example.Transactions()
    pages = [transactions.issue()[0] for _ in range(5)]

    assert [transactions.take(page) is not None for page in pages] == [
        False, False, True, True, True]


def test_without_a_license_key_nothing_is_sent(cloud):
    stub = cloud()
    answer, _ = send(client_for(license_key=""))

    assert answer["humanConfidence"] == "Medium"
    assert stub.sent_to("hc/redeem") == []


def test_the_transaction_never_reaches_an_answer(cloud):
    cloud()
    client = client_for()
    script_url, page_id = page_of(client)
    answer = client.post("/humanconfidence", data={
        "humanconfidence": "a-sealed-value",
        "humanconfidencepage": page_id}).get_data(as_text=True)

    assert transaction_of(script_url) not in answer
    assert LICENCE_KEY not in answer


def test_a_low_visitor_is_logged_without_the_keys(cloud, caplog):
    stub = cloud()
    stub.redeem_answer = StubResponse({
        "humanConfidence": "Low", "status": "success",
        "humanConfidenceSource": "Active"})
    client = client_for()
    with caplog.at_level("WARNING"):
        _, script_url = send(client)

    assert "Low: 127.0.0.1" in caplog.text
    assert LICENCE_KEY not in caplog.text
    assert transaction_of(script_url) not in caplog.text


# Each answer the server can give the page, with the text the page shows
# for the level. With no level the page shows why, as the null reason.
READ_ANSWERS = [
    ({"source": "Active", "humanConfidence": "High", "reason": None,
      "action": "served the page"}, "High"),
    ({"source": "Passive", "humanConfidence": "Low", "reason": None},
     "Low"),
    ({"source": None, "humanConfidence": "Medium",
      "reason": "Not redeemed, status expired."}, "Medium"),
    ({"source": "Active"}, "no level"),
    ({"error": "HTTP 502"}, "no level"),
]


@pytest.mark.skipif(shutil.which("node") is None,
                    reason="Node is not on the path")
def test_page_shows_the_level_the_server_redeemed():
    template = os.path.join(
        os.path.dirname(example.__file__), "templates", "index.html")
    with open(template, encoding="utf-8") as handle:
        page = handle.read()
    functions = []
    for name in ("levelClass", "showRead"):
        found = re.search(
            r"function " + name + r"\(.*?\n  \}", page, re.S)
        assert found is not None, "the page has a " + name + " function"
        functions.append(found.group(0))
    script = (
        "var PASS = 'pass', FAIL = 'fail', PART = 'part', NONE = 'none';\n"
        "var shown = {};\n"
        "function show(id, text, cls) { shown[id] = text; }\n"
        + "\n".join(functions)
        + "\nconsole.log(JSON.stringify("
        + json.dumps([answer for answer, _ in READ_ANSWERS])
        + ".map(function (answer) { shown = {}; showRead(answer); "
        "return shown['redeem-level']; })));\n")
    finished = subprocess.run(
        [shutil.which("node"), "-e", script], capture_output=True,
        text=True, timeout=60)
    assert finished.returncode == 0, finished.stderr

    assert json.loads(finished.stdout) == [
        expected for _, expected in READ_ANSWERS]


PAGE_TEMPLATE = os.path.join(
    os.path.dirname(example.__file__), "templates", "index.html")


def page_functions(*names):
    """The functions of the page's own code named, as text."""
    with open(PAGE_TEMPLATE, encoding="utf-8") as handle:
        page = handle.read()
    functions = []
    for name in names:
        found = re.search(
            r"function " + name + r"\(.*?\n  \}", page, re.S)
        assert found is not None, "the page has a " + name + " function"
        functions.append(found.group(0))
    return functions


def test_the_page_never_reads_the_source_to_decide():
    with open(PAGE_TEMPLATE, encoding="utf-8") as handle:
        page = handle.read()
    for compared in ('=== "Active"', '!== "Active"', '== "Active"',
                     '!= "Active"', '=== "Passive"', '!== "Passive"'):
        assert compared not in page


# What the client script completes with, by its source. The page sends the
# sealed result in each case.
COMPLETED = [
    {"derived": {"humanconfidence": "sealed-active",
                 "humanconfidencesource": "Active"}},
    {"derived": {"humanconfidence": "sealed-passive",
                 "humanconfidencesource": "Passive"}},
    {"derived": {"humanconfidence": "sealed-no-source"}},
]


@pytest.mark.skipif(shutil.which("node") is None,
                    reason="Node is not on the path")
def test_the_page_always_sends_the_sealed_result_and_page_id():
    script = (
        "var PASS = 'pass', FAIL = 'fail', PART = 'part', NONE = 'none';\n"
        "var PAGE = 'a-page-id';\n"
        "var sent = [];\n"
        "function URLSearchParams() { this.values = {}; }\n"
        "URLSearchParams.prototype.set = function (name, value) {\n"
        "  this.values[name] = value; };\n"
        "function fetch(url, options) {\n"
        "  sent.push({url: url, body: options.body.values});\n"
        "  return Promise.resolve({json: function () { return {}; }}); }\n"
        "function show() {}\n"
        "function seconds() { return '0.0 s'; }\n"
        "function showRead() {}\n"
        "function offerAgain() {}\n"
        + "\n".join(page_functions("send", "completed"))
        + "\nPromise.all(" + json.dumps(COMPLETED)
        + ".map(completed)).then(function () {\n"
        "  console.log(JSON.stringify(sent)); });\n")
    finished = subprocess.run(
        [shutil.which("node"), "-e", script], capture_output=True,
        text=True, timeout=60)
    assert finished.returncode == 0, finished.stderr

    assert json.loads(finished.stdout) == [
        {"url": "humanconfidence",
         "body": {"humanconfidence": completed["derived"]["humanconfidence"],
                  "humanconfidencepage": "a-page-id"}}
        for completed in COMPLETED]


def test_the_licence_key_never_reaches_the_page_after_a_read(cloud):
    cloud()
    client = client_for()
    response = client.post("/humanconfidence", data={
        "humanconfidence": "a-sealed-value"})
    assert LICENCE_KEY not in response.get_data(as_text=True)


def test_no_part_of_the_license_key_reaches_the_page_when_redeeming_fails(
        cloud, caplog):
    stub = cloud()
    key = "LK-0123456789-WXYZ"
    # The failure names the key, so its text must go nowhere as it is.
    stub.instead["hc/redeem"] = requests.exceptions.ConnectionError(
        "The license key " + key + " could not be sent.")
    with caplog.at_level("ERROR"):
        response, _ = send(client_for(license_key=key))
    page = json.dumps(response)

    parts = {key[i:i + 4] for i in range(len(key) - 3)}
    assert [part for part in parts if part in page] == []
    assert "could not be sent" not in page
    # The details go to the server's log, still without the key.
    assert caplog.records
    assert [part for part in parts if part in caplog.text] == []


# The cloud address.

def test_cloud_address_defaults_to_the_public_cloud():
    assert example.api_base("") == "https://cloud.51degrees.com/api/v4/"
    assert example.api_base(None) == "https://cloud.51degrees.com/api/v4/"


@pytest.mark.parametrize("named", [
    "https://cloud.example.test/api/v4",
    "https://cloud.example.test/api/v4/",
    " https://cloud.example.test/api/v4// "])
def test_cloud_address_named_ends_in_one_slash(named):
    assert example.api_base(named) == \
        "https://cloud.example.test/api/v4/"


# Before the flow.

class Started(Exception):
    """Raised in place of starting the web server."""


@pytest.fixture
def start(monkeypatch):
    """Runs main with the settings given and no others but the address of
    the stand-in for the cloud service, with a stand-in for the web server,
    and returns what create_app and run were given, or None when the server
    was not started."""

    def run_main(argv=(), **settings):
        for name in SETTINGS:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv(ExampleUtils.CLOUD_ENDPOINT_ENV_VAR, API)
        for name, value in settings.items():
            monkeypatch.setenv(name, value)
        given = {}

        class Server:

            def run(self, **arguments):
                given["run"] = arguments
                raise Started()

        def create_app(*arguments):
            given["create_app"] = arguments
            return Server()

        monkeypatch.setattr(example, "create_app", create_app)
        try:
            example.main(list(argv))
        except Started:
            return given
        return None

    return run_main


def assert_ends_with_find_out_more(printed):
    assert "Find out more:" in printed
    for _, url in example.FIND_OUT_MORE:
        assert url in printed
    links = LINK.findall(printed.split("Find out more:", 1)[1])
    assert links
    for link in links:
        assert TAGS + "find-out-more" in link


def test_starts_when_the_key_carries_human_confidence(cloud, start, capsys):
    stub = cloud()
    given = start(**{
        ExampleUtils.RESOURCE_KEY_ENV_VAR: RESOURCE_KEY,
        ExampleUtils.LICENSE_KEY_ENV_VAR: LICENCE_KEY,
        ExampleUtils.CLOUD_ENDPOINT_ENV_VAR: API.rstrip("/")})

    assert given["create_app"] == (RESOURCE_KEY, LICENCE_KEY, API)
    assert given["run"] == {"port": 5151}
    # The key was checked with the cloud named, before anything else.
    method, url, _ = stub.requests[0]
    assert method == "GET"
    assert url == API + "accessibleproperties?resource=" + RESOURCE_KEY
    assert f"http://localhost:5151/, using {API}" in capsys.readouterr().out


def test_listens_on_the_port_named(cloud, start):
    cloud()
    given = start(**{
        "_51DEGREES_EXAMPLE_HTTP_PORTS": "8080",
        ExampleUtils.RESOURCE_KEY_ENV_VAR: RESOURCE_KEY})

    assert given["run"] == {"port": 8080}


def test_resource_key_can_be_the_first_argument(cloud, start):
    cloud()
    given = start([RESOURCE_KEY])

    assert given["create_app"][0] == RESOURCE_KEY


def test_starts_without_a_licence_key_and_says_so(cloud, start, capsys):
    cloud()
    given = start(**{ExampleUtils.RESOURCE_KEY_ENV_VAR: RESOURCE_KEY})

    assert given is not None
    assert ExampleUtils.LICENSE_KEY_ENV_VAR in capsys.readouterr().out


def test_without_a_key_says_how_to_get_one_and_ends(start, capsys):
    assert start() is None

    printed = capsys.readouterr().out
    assert ExampleUtils.RESOURCE_KEY_ENV_VAR in printed
    assert "https://51degrees.com/configure" + TAGS in printed
    assert_ends_with_find_out_more(printed)


def test_key_without_human_confidence_is_told_to_create_a_new_key(
        cloud, start, capsys):
    # The example printed only a contact link for such a key. It did not
    # say the key lacks HumanConfidence, or that a new key is needed
    # because a key's properties are fixed when it is created, as the
    # other cloud examples say.
    stub = cloud(properties=("IsMobile",))

    with pytest.raises(SystemExit):
        start(**{ExampleUtils.RESOURCE_KEY_ENV_VAR: RESOURCE_KEY})

    printed = capsys.readouterr().out
    assert "The Resource Key does not include HumanConfidence." in printed
    note = ExampleUtils.get_paid_key_note(
        ["HumanConfidence"], example.CONTACT_US)
    assert printed.count(note) == 1, printed
    assert ExampleUtils.CONFIGURE in printed
    assert example.CONTACT_US.startswith(
        "https://51degrees.com/contact-us" + TAGS + "paid-resource-key")
    assert_ends_with_find_out_more(printed)
    # Nothing was asked of the cloud beyond what the key carries.
    assert len(stub.requests) == 1


def test_key_the_cloud_refuses_ends_with_what_the_cloud_said(
        cloud, start, capsys):
    stub = cloud()
    stub.instead["accessibleproperties?resource=" + RESOURCE_KEY] = \
        StubResponse('{"errors":["The resource key is not valid."]}', 400)

    with pytest.raises(SystemExit):
        start(**{ExampleUtils.RESOURCE_KEY_ENV_VAR: RESOURCE_KEY})

    printed = capsys.readouterr().out
    assert "The resource key is not valid." in printed
    assert_ends_with_find_out_more(printed)


def test_cloud_that_cannot_be_reached_ends_saying_so(cloud, start, capsys):
    stub = cloud()
    stub.instead["accessibleproperties?resource=" + RESOURCE_KEY] = \
        requests.exceptions.ConnectionError(
            "The stand-in service cannot be reached.")

    with pytest.raises(SystemExit):
        start(**{ExampleUtils.RESOURCE_KEY_ENV_VAR: RESOURCE_KEY})

    printed = capsys.readouterr().out
    assert "cannot be reached" in printed
    assert_ends_with_find_out_more(printed)


def test_property_is_found_whichever_product_holds_it(cloud):
    stub = cloud()
    stub.instead["accessibleproperties?resource=" + RESOURCE_KEY] = \
        StubResponse({"Products": {
            "device": {"Properties": [{"Name": "IsMobile"}]},
            "another": {"Properties": [{"Name": "humanconfidence"}]}}})

    assert example.carries_human_confidence(API, RESOURCE_KEY) is True


# What the server's step 1 may answer, and what the page shows for each.
# With the Resource Key the cloud seals HumanConfidence, so a sealed result
# is shown as one and never as if it were a level.
PASSIVE_ANSWERS = [
    ({"humanConfidence": "Low", "source": "Passive"}, "Low"),
    ({"humanConfidence": "x" * 54},
     "sealed value, 54 characters, unreadable here"),
    ({}, "not returned"),
    ({"error": "HTTP 502"}, "HTTP 502"),
]


@pytest.mark.skipif(shutil.which("node") is None,
                    reason="Node is not on the path")
def test_page_shows_a_sealed_step_1_answer_as_sealed():
    script = (
        "var PASS = 'pass', FAIL = 'fail', PART = 'part', NONE = 'none';\n"
        "var shown = {};\n"
        "function show(id, text, cls) { shown[id] = text; }\n"
        + "\n".join(page_functions("levelClass", "showPassive"))
        + "\nconsole.log(JSON.stringify("
        + json.dumps([answer for answer, _ in PASSIVE_ANSWERS])
        + ".map(function (answer) { shown = {}; showPassive(answer); "
        "return shown['passive-level']; })));\n")
    finished = subprocess.run(
        [shutil.which("node"), "-e", script], capture_output=True,
        text=True, timeout=60)
    assert finished.returncode == 0, finished.stderr

    assert json.loads(finished.stdout) == [
        expected for _, expected in PASSIVE_ANSWERS]


def test_every_file_the_example_points_to_is_beside_it():
    folder = os.path.dirname(example.__file__)
    with open(os.path.join(folder, "app.py"), encoding="utf-8") as handle:
        source = handle.read()
    for name in re.findall(r"See (\S+) beside this file", source):
        assert os.path.exists(os.path.join(folder, name)), name
