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

## @example cloud/humanconfidence_web/app.py
#
# Human Confidence demo server. A Flask web application. Run:
# ```
# python -m fiftyone_pipeline_examples.cloud.humanconfidence_web
# ```
# then open http://localhost:5151/
#
# Human Confidence says how likely it is that a person is looking at the
# page. The server can ask for it, or the page can, and this demo shows
# both, then how the server reads the answer.
#
# 1. Asked by the server. This server asks the cloud itself, sending the
#    visitor's request headers and IP address with the Resource Key. A
#    call with the Resource Key alone is the browser's route, so
#    HumanConfidence comes back sealed, and the page shows it as sealed.
#    Headers the visitor could use to pose as the server, such as ja4, h2
#    and client-ip, are never passed on. The IP address is the one of the
#    connection, set by this server.
# 2. In the page. For each page this server makes a random transaction
#    and keeps it on the server. The page loads the 51Degrees client
#    script with the transaction in its address. When the script
#    completes, HumanConfidence holds a sealed value the browser can't
#    read or change, whether HumanConfidenceSource is Active or Passive.
# 3. Read on the server. The page always sends the sealed value back to
#    this server as humanconfidence, with its page id as
#    humanconfidencepage, and never looks at HumanConfidenceSource to
#    decide. The server takes the page's transaction out of its store and
#    posts both to the cloud's hc/redeem address with the License Key in
#    a header, so the browser never sees the License Key. Unless the cloud
#    answers with the status success, the visitor counts as Medium. The
#    server acts on the level, then shows it in the page. A sealed result
#    redeems once, so sending it again gives Medium and no source, with
#    the reason, and the server doesn't send it to the cloud.
#
# The page code a consumer writes, once the client script completes:
# ```
# var body = new URLSearchParams();
# body.set("humanconfidence", data.derived.humanconfidence || "");
# body.set("humanconfidencepage", PAGE);
# fetch("humanconfidence", { method: "POST", body: body });
# ```
#
# This example is available in full on [GitHub](https://github.com/51Degrees/51degrees-python/blob/main/pipeline/fiftyone_pipeline_cloudrequestengine/examples/src/fiftyone_pipeline_examples/cloud/humanconfidence_web/app.py).
#
# Environment variables:
# - _51DEGREES_RESOURCE_KEY, the Resource Key, required
# - _51DEGREES_LICENSE_KEY, a License Key of the same account, required
#   to redeem the sealed value
# - _51DEGREES_CLOUD_ENDPOINT, the API base including the /api/v4/
#   segment, defaults to https://cloud.51degrees.com/api/v4/
# - _51DEGREES_EXAMPLE_HTTP_PORTS, the port to listen on, defaults to 5151
#
# It runs from the examples package in this repository, installed as the
# examples readme says, which brings these from PyPI:
# - [fiftyone_pipeline_cloudrequestengine](https://pypi.org/project/fiftyone-pipeline-cloudrequestengine/)
# - [flask](https://pypi.org/project/flask/)
# - [requests](https://pypi.org/project/requests/)

import hashlib
import ipaddress
import logging
import os
import secrets
import sys
import threading
import time
import urllib.parse

import requests
from flask import Flask, jsonify, make_response, render_template
from flask import request

from fiftyone_pipeline_cloudrequestengine.constants import Constants
from fiftyone_pipeline_examples.example_utils import ExampleUtils

DEFAULT_API = "https://cloud.51degrees.com/api/v4/"

# The property the Resource Key has to carry.
PROPERTY = "HumanConfidence"

# A short limit, in seconds, so a slow cloud can't hang the demo.
TIMEOUT = 10

# The redeem call has a shorter limit, as the page waits for it.
REDEEM_TIMEOUT = 2

# Larger than any sealed value. A larger one is never sent to the cloud.
MAX_SEALED = 16384

# Why the level is Medium for a sealed value this server has sent before.
ALREADY_SENT = "This sealed value was already sent."

# How long, in seconds, a page's transaction is kept for its sealed value,
# and how many pages' transactions are kept at most.
KEEP_SECONDS = 60
MAX_KEPT = 10000

# The levels HumanConfidence takes.
LEVELS = ("High", "Medium", "Low")

# Headers the cloud lists that only a server may supply, or that are not
# the visitor's to set. Any the visitor sends are never passed on. The
# address of the connection is set as client-ip instead.
DROPPED = ("ja4", "h2", "client-ip", "protocol", "id.usage", "id.email",
           "id.salt", "signature", "signature-input", "signature-agent")

# What this demo says it does with each level, as the examples in the
# documentation do. A site does what suits it.
ACTIONS = {
    "High": "served the page",
    "Medium": "would send the visitor to a challenge",
    "Low": "logged the visit and would send the visitor to a page about "
           "licensing the data",
}

LOGGER = logging.getLogger(__name__)

# Where to ask about a paid Resource Key, for a key that does not include
# HumanConfidence.
CONTACT_US = "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_web-app.py&utm_term=paid-resource-key"

# Where to go next. The page ends with these links, and the example prints
# them when it stops before the page is served.
FIND_OUT_MORE = [
    ("Bots and humans",
     "https://51degrees.com/bots-and-humans?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_web-app.py&utm_term=find-out-more-bots-and-humans"),
    ("Resource keys",
     "https://51degrees.com/documentation/_services__cloud__resource_keys.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_web-app.py&utm_term=find-out-more-resource-keys"),
    ("Pricing",
     "https://51degrees.com/pricing?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_web-app.py&utm_term=find-out-more-pricing"),
    ("Contact us",
     "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_web-app.py&utm_term=find-out-more-contact-us"),
    ("Pipeline API for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/pipeline"),
]


def print_find_out_more():

    """!
    Print the "Find out more" section, a line of "=" and then each label
    with its link, to standard output. The example prints it when it stops
    before the page is served, which ends with the same links.
    """

    message = ["=" * 79, "Find out more:"]
    for label, url in FIND_OUT_MORE:
        message.append(f"\t{label}: {url}")
    print("\n".join(message) + "\n")


def api_base(endpoint):

    """!
    The cloud API base ending in /api/v4/, being the endpoint named, or the
    public cloud when none is named.
    """

    endpoint = (endpoint or "").strip()
    return (endpoint or DEFAULT_API).rstrip("/") + "/"


def ask_cloud(method, url, endpoint, data=None, headers=None,
              timeout=TIMEOUT):

    """!
    Send one request to the cloud and give its answer. A redirect is never
    followed, whatever the request carries, as the Cloud Request Engine
    follows none. It is a failure whose message names the endpoint, with
    no key in it, and the status. See
    https://github.com/51Degrees/specifications/blob/main/pipeline-specification/pipeline-elements/cloud-request-engine.md#http-requests
    """

    answer = requests.request(method, url, data=data, headers=headers,
                              timeout=timeout, allow_redirects=False)
    if 300 <= answer.status_code < 400:
        raise ValueError(Constants.MESSAGE_REDIRECT.format(
            endpoint, answer.status_code))
    return answer


def carries_human_confidence(api, resource_key):

    """!
    Whether the Resource Key carries HumanConfidence, from the cloud's own
    list of the properties the key carries.
    """

    answer = ask_cloud(
        "GET",
        api + "accessibleproperties?resource=" +
        urllib.parse.quote(resource_key, safe=""),
        api + "accessibleproperties")
    if answer.status_code != 200:
        raise ValueError(f"HTTP {answer.status_code}: {trim(answer.text)}")
    products = answer.json().get("Products") or {}
    for product in products.values():
        for item in (product or {}).get("Properties") or []:
            if str(item.get("Name", "")).lower() == PROPERTY.lower():
                return True
    return False


class Transactions:

    """!
    The random transaction made for each page, kept on the server by page
    id. Taking one out removes it, so each is used once.
    """

    def __init__(self):
        self._kept = {}
        self._lock = threading.Lock()

    def issue(self):

        """!
        A new page id and transaction. The page id goes in the page, and
        the transaction in the client script address.
        """

        page_id = secrets.token_urlsafe(18)
        transaction = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self._lock:
            # Drop the ones too old to be redeemed, and the oldest when
            # there are too many, so the store can't grow without limit.
            for kept_id, (_, made) in list(self._kept.items()):
                if now - made > KEEP_SECONDS or len(self._kept) >= MAX_KEPT:
                    del self._kept[kept_id]
            self._kept[page_id] = (transaction, now)
        return page_id, transaction

    def take(self, page_id):

        """!
        The transaction kept for the page, removed from the store, or None
        when none is kept or it is too old.
        """

        with self._lock:
            kept = self._kept.pop(page_id, None)
        if kept is None or time.monotonic() - kept[1] > KEEP_SECONDS:
            return None
        return kept[0]


class SentValues:

    """!
    The sealed values this server has sent to the cloud, kept as hashes for
    as long as a transaction is kept. A sealed value goes to the cloud
    once, whichever page posts it.
    """

    def __init__(self):
        self._sent = {}
        self._lock = threading.Lock()

    def first_time(self, sealed):

        """!
        True when the sealed value has not been seen before, and it is then
        remembered. False when it has.
        """

        digest = hashlib.sha256(sealed.encode("utf-8")).hexdigest()
        now = time.monotonic()
        with self._lock:
            # Drop the ones too old to be redeemed, and the oldest when
            # there are too many, so the store can't grow without limit.
            for kept, made in list(self._sent.items()):
                if now - made > KEEP_SECONDS or len(self._sent) >= MAX_KEPT:
                    del self._sent[kept]
            if digest in self._sent:
                return False
            self._sent[digest] = now
        return True


def script_url(api, resource_key, transaction):

    """!
    The address of the 51Degrees client script for the Resource Key, with
    the page's transaction.
    """

    return (api + urllib.parse.quote(resource_key, safe="") +
            ".js?transaction=" + urllib.parse.quote(transaction, safe=""))


def redeem(api, license_key, sealed, transaction):

    """!
    Redeem a sealed value with the cloud for the page's transaction. Gives
    the level, the source, and why the level is Medium when it was not
    redeemed. Never raises.
    """

    # An empty or oversized value is never sent, and counts as Medium. So
    # is one for a page with no kept transaction, or with no License Key.
    if not sealed:
        return "Medium", None, "No sealed value was sent."
    if len(sealed.encode("utf-8")) > MAX_SEALED:
        return "Medium", None, "The sealed value is too large to send."
    if not transaction:
        return "Medium", None, "No transaction is kept for this page."
    if not license_key:
        return "Medium", None, "No License Key is set on the server."
    try:
        # The License Key goes in a header, never the address or the page.
        # The cloud redeems the value only for the transaction it was made
        # for.
        answer = ask_cloud(
            "POST", api + "hc/redeem", api + "hc/redeem",
            data={"sealedResult": sealed, "transaction": transaction},
            headers={"X-51D-License-Key": license_key},
            timeout=REDEEM_TIMEOUT)
    except (requests.RequestException, ValueError) as error:
        # Only the kind of error is logged, as its text can hold the
        # License Key.
        LOGGER.error("Redeeming failed: %s", type(error).__name__)
        return "Medium", None, "The cloud could not be reached."
    if answer.status_code != 200:
        return ("Medium", None,
                f"The cloud answered HTTP {answer.status_code}.")
    try:
        result = answer.json()
    except ValueError:
        result = None
    if not isinstance(result, dict):
        return "Medium", None, "The cloud's answer is not JSON."
    status = result.get("status")
    level = result.get("humanConfidence")
    if status != "success" or level not in LEVELS:
        return ("Medium", None,
                f"Not redeemed, status {read(result, 'status')}.")
    return level, read(result, "humanConfidenceSource"), None


def act_on(level):

    """!
    Act on the redeemed level, and say what was done. This demo logs a Low
    visitor. A site acts here before it sends anything.
    """

    if level == "Low":
        LOGGER.warning("Low: %s %s", request.remote_addr,
                       request.headers.get("User-Agent", ""))
    return ACTIONS[level]


def create_app(resource_key, license_key, api):

    """!
    Create the Flask application that serves the page, asks the cloud for
    the passive level, and redeems the sealed value from the page with the
    License Key.
    """

    # Serve the files in the static folder from the root, so the stylesheet
    # is at /css, as in the other web examples.
    app = Flask(__name__, static_url_path="")

    # Keeps each page's transaction here, on the server.
    transactions = Transactions()

    # Remembers each sealed value sent to the cloud, so none is sent again.
    sent = SentValues()

    # The request headers the cloud reads, from its own list, fetched once.
    # Only these are passed on, so headers such as Authorization stay here.
    fetched = []

    def cloud_headers():
        if not fetched:
            answer = ask_cloud(
                "GET", api + "evidencekeys", api + "evidencekeys")
            if answer.status_code != 200:
                raise ValueError(
                    f"HTTP {answer.status_code}: {trim(answer.text)}")
            fetched.append({
                key[len("header."):].lower() for key in answer.json()
                if key.lower().startswith("header.")})
        return fetched[0]

    @app.route("/")
    def index():

        # A new transaction for each page. The page loads the client script
        # with it, and sends back the page id.
        page_id, transaction = transactions.issue()
        response = make_response(render_template(
            "index.html",
            script_url=script_url(api, resource_key, transaction),
            page_id=page_id))
        # The page must never come from a cache, as each load runs the
        # tests.
        response.headers["Cache-Control"] = "no-store"
        return response

    # Step 1: this server asks the cloud for the visitor, with the
    # visitor's headers and IP address and the Resource Key. With the
    # Resource Key alone the cloud seals HumanConfidence, so the answer
    # holds a sealed value rather than a level.
    @app.route("/passive")
    def passive():

        try:
            names = cloud_headers()
            evidence = {}
            for name, value in request.headers.items():
                name = name.lower()
                if name in names and name not in DROPPED and \
                        not name.startswith(("id.", "signature")):
                    evidence[name] = value
            # Behind a load balancer or CDN, use the visitor's address it
            # passes on. Set last, so no header can replace it.
            if request.remote_addr:
                evidence["client-ip"] = client_ip(request.remote_addr)
            answer = ask_cloud(
                "POST",
                api + urllib.parse.quote(resource_key, safe="") + ".json",
                api + Constants.HIDDEN_VALUE + ".json", data=evidence)
            if answer.status_code >= 400:
                return jsonify(
                    error=f"HTTP {answer.status_code}: {trim(answer.text)}")
            derived = answer.json().get("derived")
            return jsonify(
                source=read(derived, "humanconfidencesource"),
                humanConfidence=read(derived, "humanconfidence"))
        except (requests.RequestException, ValueError) as error:
            return jsonify(error=str(error))

    # Active: the page sends the sealed value and its page id. The server
    # redeems the value for the page's transaction, acts on the level, and
    # only then tells the page.
    @app.route("/humanconfidence", methods=["POST"])
    def human_confidence():

        sealed = request.form.get("humanconfidence", "")
        transaction = transactions.take(
            request.form.get("humanconfidencepage", ""))
        if transaction is not None and sealed.strip() \
                and not sent.first_time(sealed):
            level, source, reason = "Medium", None, ALREADY_SENT
        else:
            level, source, reason = redeem(
                api, license_key, sealed, transaction)
        action = act_on(level)
        return jsonify(source=source, humanConfidence=level, reason=reason,
                       action=action)

    return app


def client_ip(address):

    """!
    The address of the connection, as IPv4 when it is an IPv4 address
    written as IPv6.
    """

    try:
        mapped = getattr(ipaddress.ip_address(address), "ipv4_mapped", None)
    except ValueError:
        return address
    return str(mapped) if mapped else address


def read(parent, name):

    """!
    The text held under name, or None when there is none.
    """

    value = parent.get(name) if isinstance(parent, dict) else None
    return value if isinstance(value, str) else None


def trim(text):
    return text[:200]


def main(argv):

    # A Resource Key given on the command line is used as it is. Otherwise
    # it comes from the environment.
    resource_key = argv[0] if len(argv) > 0 else \
        ExampleUtils.get_resource_key()
    if not resource_key.strip():
        print(f"Set {ExampleUtils.RESOURCE_KEY_ENV_VAR} to the Resource Key "
              "of the page. Resource keys are created at "
              "https://51degrees.com/configure?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_web-app.py&utm_term=resource-key-required")
        print_find_out_more()
        return

    license_key = ExampleUtils.get_license_key().strip()
    api = api_base(ExampleUtils.get_cloud_endpoint())

    # Before the flow, ask the cloud whether the key carries
    # HumanConfidence, so a key without it is told so here.
    try:
        carried = carries_human_confidence(api, resource_key)
    except (requests.RequestException, ValueError) as error:
        print(error)
        print_find_out_more()
        sys.exit(1)
    if carried == False:
        # A key's properties are fixed when it is created, so the person
        # must create a new key.
        print(f"The Resource Key does not include {PROPERTY}.")
        print(ExampleUtils.get_paid_key_note([PROPERTY], CONTACT_US))
        print_find_out_more()
        sys.exit(1)

    if not license_key.strip():
        print(f"No {ExampleUtils.LICENSE_KEY_ENV_VAR} set. The page still "
              "shows Passive and Active, but this server redeems a sealed "
              "value only with one, so the level after the browser tests "
              "will be Medium.")

    app = create_app(resource_key, license_key, api)
    port = os.environ.get("_51DEGREES_EXAMPLE_HTTP_PORTS", 5151)
    print(f"Human Confidence demo on http://localhost:{port}/, using {api}")
    app.run(port=int(os.environ.get("_51DEGREES_EXAMPLE_HTTP_PORTS", 5151)))


if __name__ == "__main__":
    main(sys.argv[1:])
