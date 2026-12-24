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
# page. It comes in two ways, and this demo shows both.
#
# 1. Asked by the server. This server asks the cloud itself, sending the
#    visitor's request headers and IP address with the Resource Key. A
#    call with the Resource Key alone is the browser's route, so
#    HumanConfidence comes back sealed, and the page shows it as sealed.
#    Only a call with a License Key valid for Human Confidence that also
#    sends the visitor's ja4, h2 and client-ip, the server route, gets a
#    plain level on the first call. A web server like this one doesn't
#    see ja4 or h2, which come from the visitor's TLS connection, so this
#    example doesn't make that call.
# 2. In the page. The page loads the 51Degrees client script, which runs
#    the browser tests and sends the answers to the cloud. When the script
#    completes, HumanConfidence holds a sealed result the browser can't
#    read or change, whether HumanConfidenceSource is Active or Passive.
#    The package gives each page its own script address, which binds the
#    sealed result to that page.
# 3. Read on the server. The page always sends the sealed result back to
#    this server as humanconfidence, with its page id as
#    humanconfidencepage, and never looks at HumanConfidenceSource to
#    decide. The server adds them to the evidence of a
#    pipeline holding the Cloud Request Engine, and reads the two
#    properties from flowdata.derived. The package redeems the sealed
#    result itself, with the License Key, so this server never redeems it
#    and the browser never sees the License Key. A sealed result redeems
#    once, so sending it again gives Medium and no source, with the reason.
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
#   to redeem
# - _51DEGREES_CLOUD_ENDPOINT, the API base including the /api/v4/
#   segment, defaults to https://cloud.51degrees.com/api/v4/
# - _51DEGREES_EXAMPLE_HTTP_PORTS, the port to listen on, defaults to 5151
#
# Required PyPI dependencies:
# - [flask](https://pypi.org/project/flask/)
# - [requests](https://pypi.org/project/requests/)

import ipaddress
import logging
import os
import sys
import threading
import urllib.parse

import requests
from flask import Flask, jsonify, make_response, render_template
from flask import request

from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_cloudrequestengine.constants import Constants
from fiftyone_pipeline_cloudrequestengine.humanconfidence import \
    DerivedCloud, HumanConfidenceTransactions
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_examples.example_utils import ExampleUtils

DEFAULT_API = "https://cloud.51degrees.com/api/v4/"

# The property the Resource Key has to carry.
PROPERTY = "HumanConfidence"

# A short limit, in seconds, so a slow cloud can't hang the demo.
TIMEOUT = 10

# What the page is told when the pipeline can't be built or a property
# can't be read. The details go to the server's log instead, because an
# error's text can name the License Key, which no page may receive.
BUILD_FAILED = "The pipeline could not be built. See the server's log."
READ_FAILED = "The property could not be read. See the server's log."

LOGGER = logging.getLogger(__name__)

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


def ask_cloud(method, url, endpoint, data=None):

    """!
    Send one request to the cloud and give its answer. A redirect is never
    followed, whatever the request carries, as the Cloud Request Engine
    follows none. It is a failure whose message names the endpoint, with
    no key in it, and the status. See
    https://github.com/51Degrees/specifications/blob/main/pipeline-specification/pipeline-elements/cloud-request-engine.md#http-requests
    """

    answer = requests.request(method, url, data=data, timeout=TIMEOUT,
                              allow_redirects=False)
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


def create_app(resource_key, license_key, api):

    """!
    Create the Flask application that serves the page, asks the cloud for
    the passive level, and reads the active level through a pipeline,
    whose Cloud Request Engine redeems the sealed result.
    """

    # Serve the files in the static folder from the root, so the stylesheet
    # is at /css, as in the other web examples.
    app = Flask(__name__, static_url_path="")

    # Issues each page its transaction and keeps it here, on the server.
    transactions = HumanConfidenceTransactions()

    # The pipeline, built on first use, so the page is served without
    # asking the cloud anything.
    built = []
    building = threading.Lock()

    def pipeline():
        with building:
            if not built:
                settings = {
                    "resource_key": resource_key,
                    "cloud_endpoint": api,
                    "timeout_seconds": TIMEOUT,
                    "human_confidence_transactions": transactions}
                if license_key:
                    settings["license_key"] = license_key
                built.append(PipelineBuilder({
                    "add_javascript_builder": False,
                    "use_setheader_properties": False,
                    # A failed cloud request still gives the two
                    # properties, so it is recorded rather than raised,
                    # and the route answers it with 503 or 502, the
                    # error and the two properties.
                    "suppress_process_exceptions": True})
                    .add(CloudRequestEngine(settings))
                    .add(DerivedCloud())
                    .build())
        return built[0]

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

    def failed(answer, error, status):
        """!
        The answer to a request the cloud failed, with the error beside
        the values in answer, the keys hidden, as an error can name the
        address, which holds the Resource Key, and the header that keeps
        it out of every cache. A failure is not kept.
        """
        response = jsonify(**answer, error=ExampleUtils.hide_keys(
            error, resource_key, license_key))
        response.status_code = status
        response.headers["Cache-Control"] = "private, no-cache"
        return response

    @app.route("/")
    def index():

        # A new transaction for each page. The page loads the client script
        # from the address the package gives, and sends back the page id.
        page = transactions.issue()
        response = make_response(render_template(
            "index.html", script_url=page.script_url(api, resource_key),
            page_id=page.id))
        # The page must never come from a cache, as each load runs the
        # tests.
        response.headers["Cache-Control"] = "no-store"
        return response

    # Step 1: this server asks the cloud for the visitor, with the
    # visitor's headers and IP address and the Resource Key. With the
    # Resource Key alone the cloud seals HumanConfidence, so the answer
    # holds a sealed result rather than a level.
    @app.route("/passive")
    def passive():

        try:
            names = cloud_headers()
            evidence = {}
            for name, value in request.headers.items():
                if name.lower() in names:
                    evidence[name.lower()] = value
            # Behind a load balancer or CDN, use the visitor's address it
            # passes on. Set last, so no header can replace it.
            if request.remote_addr:
                evidence["client-ip"] = client_ip(request.remote_addr)
            answer = ask_cloud(
                "POST", api + resource_key + ".json",
                api + Constants.HIDDEN_VALUE + ".json", data=evidence)
            if answer.status_code >= 400:
                # The keys are hidden before the text is cut short, so no
                # part of one is left at the cut.
                text = trim(ExampleUtils.hide_keys(
                    answer.text, resource_key, license_key))
                return failed({}, f"HTTP {answer.status_code}: {text}", 502)
            derived = answer.json().get("derived")
            return jsonify(
                source=read(derived, "humanconfidencesource"),
                humanConfidence=read(derived, "humanconfidence"))
        except requests.RequestException as error:
            # 503 when the cloud could not be reached, and 502 for any other
            # failure of the request.
            return failed(
                {}, ExampleUtils.get_cloud_failure_message(error),
                ExampleUtils.get_cloud_failure_status(error))
        except ValueError as error:
            # A redirect, or an answer that is not the JSON asked for.
            return failed({}, str(error), 502)
        except (AttributeError, KeyError, TypeError) as error:
            # JSON that is not the shape asked for, such as a list where an
            # object is read.
            return failed(
                {}, "The cloud service gave an answer that could not be "
                    f"used. {type(error).__name__}: {error}", 502)

    # Active: the page sends the sealed result and its page id. They go
    # into the evidence, and the two properties are read from the derived
    # data. The package redeems the sealed result while processing.
    @app.route("/humanconfidence", methods=["POST"])
    def human_confidence():

        try:
            flowdata = pipeline().create_flowdata()
        except ExampleUtils.CLOUD_FAILURES as error:
            # For example the cloud refused the License Key when the
            # pipeline asked what it carries. The page is told only that
            # the pipeline could not be built, and the server's log what
            # the cloud said. Settings the engine cannot use are not the
            # cloud's failure, and are raised.
            LOGGER.error("Building the pipeline failed: %s",
                         ExampleUtils.hide_keys(
                             str(error), resource_key, license_key))
            return failed(
                {}, BUILD_FAILED,
                ExampleUtils.get_cloud_failure_status(error))
        for name in ("humanconfidence", "humanconfidencepage"):
            flowdata.evidence.add(
                "query." + name, request.form.get(name, ""))
        flowdata.process()
        source, source_reason = property_of(
            flowdata, "humanconfidencesource")
        value, reason = property_of(flowdata, "humanconfidence")
        answer = dict(source=source, humanConfidence=value,
                      humanConfidenceNullReason=reason,
                      humanConfidenceSourceNullReason=source_reason)
        # The request to the cloud failed, so the level is not the one the
        # browser tests earned. Say so with 503 or 502 and the error.
        failure = flowdata.errors.get(ExampleUtils.CLOUD_REQUEST_KEY)
        if failure is not None:
            error = failure.exception_instance
            return failed(
                answer, ExampleUtils.get_cloud_failure_message(error),
                ExampleUtils.get_cloud_failure_status(error))
        return jsonify(**answer)

    return app


def property_of(flowdata, name):

    """!
    A property of the derived data as its value and the reason it has none,
    one of them None.
    """

    try:
        value = flowdata.derived.get(name)
    except Exception as error:
        LOGGER.error("Reading %s failed: %s", name, error)
        return None, READ_FAILED
    if value.has_value():
        return value.value(), None
    return None, value.no_value_message()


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

    license_key = ExampleUtils.get_license_key()
    api = api_base(ExampleUtils.get_cloud_endpoint())

    # Before the flow, ask the cloud whether the key carries
    # HumanConfidence, so a key without it is told so here.
    try:
        carried = carries_human_confidence(api, resource_key)
    except (requests.RequestException, ValueError) as error:
        print(error)
        print_find_out_more()
        sys.exit(1)
    if not carried:
        print("Contact us: "
              "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_cloudrequestengine-examples-src-fiftyone_pipeline_examples-cloud-humanconfidence_web-app.py&utm_term=human-confidence-required")
        print_find_out_more()
        sys.exit(1)

    if not license_key.strip():
        print(f"No {ExampleUtils.LICENSE_KEY_ENV_VAR} set. The page still "
              "shows Passive and Active, but the package redeems a sealed "
              "result only with one, so the level after the browser tests "
              "will be Medium.")

    app = create_app(resource_key, license_key, api)
    port = os.environ.get("_51DEGREES_EXAMPLE_HTTP_PORTS", 5151)
    print(f"Human Confidence demo on http://localhost:{port}/, using {api}")
    app.run(port=int(os.environ.get("_51DEGREES_EXAMPLE_HTTP_PORTS", 5151)))


if __name__ == "__main__":
    main(sys.argv[1:])
