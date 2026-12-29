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

"""The cache headers of the client-side JavaScript and JSON responses, as
the cache header detail of the web integration specification sets them."""

import os
import re
import subprocess
import sys
from types import MappingProxyType
import unittest
from unittest import mock

from flask import Flask, request

from fiftyone_pipeline_core import web
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.elementdata_dictionary import \
    ElementDataDictionary
from fiftyone_pipeline_core.evidence_keyfilter import EvidenceKeyFilter
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_core.web import javascript_response, json_response

CHROME = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36")
SAFARI = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
          "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 "
          "Safari/605.1.15")

CACHEABLE = "max-age=1800, private"
NOT_CACHEABLE = "private, no-cache"

# A weak entity tag of RFC 9110 section 8.8.3, because the ETag depends on
# the evidence alone and the response can change while the evidence does not.
WEAK_ETAG = re.compile(r'W/"[0-9a-f]{32}"\Z')

# The session id the JavaScript builder writes into the script, which is
# minified by default.
SESSION_ID = re.compile(r'var sessionId\s*=\s*"([^"]*)"')


class Switchable(FlowElement):
    """An element that fails while failing is set, as a cloud request does
    while the service cannot be reached."""

    failing = False

    def __init__(self):
        super(Switchable, self).__init__()
        self.datakey = "switchable"
        self.properties = {"answer": {"type": "int"}}

    def process_internal(self, flowdata):
        if Switchable.failing:
            raise Exception("The stand-in service cannot be reached.")
        flowdata.set_element_data(ElementDataDictionary(self, {"answer": 42}))

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter(["header.user-agent"])


class Listed(FlowElement):
    """An element that accepts the evidence keys it is given, as most
    elements do, so its filter can list them."""

    def __init__(self, keys):
        super(Listed, self).__init__()
        self.datakey = "listed"
        self.keys = keys

    def process_internal(self, flowdata):
        flowdata.set_element_data(ElementDataDictionary(self, {}))

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter(self.keys)


class Unlisted(FlowElement):
    """An element whose filter decides key by key and cannot list what it
    accepts, as the cloud request engine's does."""

    def __init__(self):
        super(Unlisted, self).__init__()
        self.datakey = "unlisted"

    def process_internal(self, flowdata):
        flowdata.set_element_data(ElementDataDictionary(self, {}))

    def get_evidence_key_filter(self):
        return OnlyUserAgent()


class Unread(FlowElement):
    """An element whose filter raises while it is down, as the Cloud Request
    Engine's does while its list of keys can't be fetched."""

    def __init__(self):
        super(Unread, self).__init__()
        self.datakey = "unread"
        self.down = True

    def process_internal(self, flowdata):
        self.get_evidence_key_filter()
        flowdata.set_element_data(ElementDataDictionary(self, {}))

    def get_evidence_key_filter(self):
        if self.down:
            raise ConnectionError("a-made-up-message")
        return BasicListEvidenceKeyFilter(["header.user-agent"])


class UnreadKey(Unread):
    """An element whose filter is given at any time, and raises when it is
    asked about a key while the element is down."""

    def get_evidence_key_filter(self):
        return AsksItsElement(self)


class AsksItsElement(BasicListEvidenceKeyFilter):

    def __init__(self, element):
        super(AsksItsElement, self).__init__(["header.user-agent"])
        self.element = element

    def filter_evidence_key(self, key):
        if self.element.down:
            raise ConnectionError("a-made-up-message")
        return super(AsksItsElement, self).filter_evidence_key(key)


class StopsAnswering(Unread):
    """An element whose filter raises from when it has processed."""

    def __init__(self):
        super(StopsAnswering, self).__init__()
        self.down = False

    def process_internal(self, flowdata):
        super(StopsAnswering, self).process_internal(flowdata)
        self.down = True


class AnswersItself(Unread):
    """An element that decides on each key itself and raises while it is
    down, though it always gives its filter."""

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter(["header.user-agent"])

    def filter_evidence_key(self, key):
        if self.down:
            raise ConnectionError("a-made-up-message")
        return super(AnswersItself, self).filter_evidence_key(key)


class AnswersFor(FlowElement):
    """An element that answers the number of times it is given, and raises
    whenever it is asked after that."""

    def __init__(self, times):
        super(AnswersFor, self).__init__()
        self.datakey = "answers-for"
        self.left = times

    def process_internal(self, flowdata):
        flowdata.set_element_data(ElementDataDictionary(self, {}))

    def answer(self):
        if self.left == 0:
            raise ConnectionError("a-made-up-message")
        self.left -= 1

    def get_evidence_key_filter(self):
        self.answer()
        return BasicListEvidenceKeyFilter(["header.user-agent"])

    def filter_evidence_key(self, key):
        self.answer()
        return key == "header.user-agent"


class Recording(Logger):
    """Keeps the warnings and the errors logged."""

    def __init__(self):
        super(Recording, self).__init__("warning")
        self.logged = []

    def log_internal(self, level, log):
        self.logged.append((level, log["message"]))

    def about_the_response(self):
        """What the web integration logged, as other parts of the Pipeline
        can log about the same element."""
        return [(level, message) for level, message in self.logged
                if "client-side response" in message]


class OnlyUserAgent(EvidenceKeyFilter):

    def filter_evidence_key(self, key):
        return key.lower() == "header.user-agent"


class Counted(FlowElement):
    """An element that counts the requests it processes."""

    def __init__(self):
        super(Counted, self).__init__()
        self.datakey = "counted"
        self.processed = 0

    def process_internal(self, flowdata):
        self.processed += 1
        flowdata.set_element_data(ElementDataDictionary(self, {}))

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter(["header.user-agent"])


def client():
    """A test client of an application serving the two client-side
    endpoints."""

    pipeline = PipelineBuilder({
        "javascript_builder_settings": {"endpoint": "/json"},
        "suppress_process_exceptions": True,
    }).add(Switchable()).build()

    app = Flask(__name__)

    @app.route("/51Degrees.core.js")
    def javascript():
        return javascript_response(pipeline, request)

    @app.route("/json", methods=["POST"])
    def results():
        return json_response(pipeline, request)

    return app.test_client()


def script_etag():
    """The ETag of the JavaScript for a fixed request. Run in a process of
    its own by the test that compares processes."""

    return client().get(
        "/51Degrees.core.js", headers={"User-Agent": CHROME}).headers["ETag"]


class ClientSideCacheTests(unittest.TestCase):

    def setUp(self):
        Switchable.failing = False
        self.client = client()

    def tearDown(self):
        Switchable.failing = False

    def responses(self, headers):
        """The JavaScript and the JSON responses to the same evidence."""
        return [
            self.client.get("/51Degrees.core.js", headers=headers),
            self.client.post("/json", headers=headers),
        ]

    def test_a_good_response_may_be_kept_by_the_browser_alone(self):
        for response in self.responses({"User-Agent": CHROME}):
            self.assertEqual(200, response.status_code)
            self.assertEqual(CACHEABLE, response.headers.get("Cache-Control"))
            etag = response.headers.get("ETag")
            self.assertIsNotNone(etag, "a good response carries an ETag")
            self.assertRegex(etag, WEAK_ETAG)
            self.assertIn("User-Agent", response.headers.get("Vary", ""))

    def test_the_content_type_says_which_endpoint_answered(self):
        script, results = self.responses({"User-Agent": CHROME})
        self.assertEqual("application/x-javascript",
                         script.headers["Content-Type"])
        self.assertEqual("application/json", results.headers["Content-Type"])
        self.assertIn(b"fiftyoneDegreesManager", script.data)
        self.assertEqual(42, results.get_json()["switchable"]["answer"])

    def test_the_content_length_is_the_length_of_what_was_sent(self):
        for response in self.responses({"User-Agent": CHROME}):
            self.assertEqual(str(len(response.data)),
                             response.headers.get("Content-Length"))

    def test_the_etag_follows_the_evidence(self):
        first = self.client.get(
            "/51Degrees.core.js", headers={"User-Agent": CHROME})
        again = self.client.get(
            "/51Degrees.core.js", headers={"User-Agent": CHROME})
        other = self.client.get(
            "/51Degrees.core.js", headers={"User-Agent": SAFARI})
        self.assertEqual(first.headers["ETag"], again.headers["ETag"])
        self.assertNotEqual(first.headers["ETag"], other.headers["ETag"])

    def test_the_etag_covers_the_request_line_an_element_accepts(self):
        """The method, path and query of the request line are in the ETag
        when an element accepts them, and are not when none does."""

        def requests_of(keys):
            pipeline = PipelineBuilder({
                "add_javascript_builder": False,
                "use_setheader_properties": False,
            }).add(Listed(keys)).build()
            app = Flask(__name__)

            @app.route("/<path:path>")
            def answer(path):
                return web._client_side_response(
                    pipeline, request, lambda _: "answer", "text/plain", 60)

            return app.test_client()

        targets = (("GET", "/a"), ("HEAD", "/a"), ("GET", "/b"),
                   ("GET", "/a?x=1"), ("GET", "/a?x=2"))
        client = requests_of([
            "server.request-method", "server.request-path",
            "server.request-query"])
        etags = {}
        for method, target in targets:
            etags[method, target] = client.open(
                target, method=method).headers["ETag"]
        self.assertEqual(len(targets), len(set(etags.values())))
        for method, target in targets:
            for made_for, etag in etags.items():
                with self.subTest(
                        method=method, target=target, made_for=made_for):
                    response = client.open(
                        target, method=method,
                        headers={"If-None-Match": etag})
                    self.assertEqual(
                        304 if made_for == (method, target) else 200,
                        response.status_code)

        # With a server that does not give the request target the method and
        # the query are still in the ETag, and the path is not.
        without = {
            (method, target): client.open(
                target, method=method, environ_overrides={
                    "RAW_URI": "", "REQUEST_URI": ""}).headers["ETag"]
            for method, target in targets}
        self.assertEqual(without["GET", "/a"], without["GET", "/b"])
        self.assertEqual(len(targets) - 1, len(set(without.values())))

        client = requests_of(["header.user-agent"])
        self.assertEqual(1, len({
            client.open(target, method=method).headers["ETag"]
            for method, target in targets}))

    def test_the_etag_is_the_same_in_every_process(self):
        """Python seeds the hash of a string afresh in each process, so the
        two processes are given different seeds."""

        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        code = ("import sys; sys.path.insert(0, sys.argv[1]); "
                "from tests.test_web_client_side import script_etag; "
                "print(script_etag())")
        etags = []
        for seed in ("1", "2"):
            finished = subprocess.run(
                [sys.executable, "-c", code, root], capture_output=True,
                text=True, cwd=root, timeout=120,
                env=dict(os.environ, PYTHONHASHSEED=seed))
            self.assertEqual(0, finished.returncode, finished.stderr)
            etags.append(finished.stdout.strip().splitlines()[-1])
        self.assertRegex(etags[0], WEAK_ETAG)
        self.assertEqual(etags[0], etags[1])
        self.assertEqual(script_etag(), etags[0])

    def test_the_etag_is_the_same_from_two_pipelines(self):
        self.assertRegex(script_etag(), WEAK_ETAG)
        self.assertEqual(script_etag(), script_etag())

    def test_the_session_id_the_sequence_element_adds_is_not_in_the_etag(
            self):
        """The sequence element gives a request with no session id a new one
        while processing, and the script carries it. The ETag covers only the
        evidence the request supplied, so it is the same for both
        requests."""

        responses = [
            self.client.get(
                "/51Degrees.core.js", headers={"User-Agent": CHROME})
            for _ in range(2)]
        session_ids = [
            SESSION_ID.search(response.get_data(as_text=True)).group(1)
            for response in responses]
        self.assertTrue(session_ids[0], "the script carries a session id")
        self.assertNotEqual(session_ids[0], session_ids[1])
        self.assertRegex(responses[0].headers["ETag"], WEAK_ETAG)
        self.assertEqual(
            responses[0].headers["ETag"], responses[1].headers["ETag"])

    def test_revalidation_with_the_etag_is_answered_not_modified(self):
        good = self.client.get(
            "/51Degrees.core.js", headers={"User-Agent": CHROME})
        for method in (self.client.get, self.client.head):
            # A browser that revalidates sends Cache-Control as well when
            # the page is reloaded, and neither header is evidence.
            response = method("/51Degrees.core.js", headers={
                "User-Agent": CHROME,
                "If-None-Match": good.headers["ETag"],
                "Cache-Control": "max-age=0",
            })
            self.assertEqual(304, response.status_code)
            self.assertEqual(b"", response.data)
            # The headers of the good response that RFC 9110 section 15.4.5
            # asks a 304 to repeat.
            for name in ("ETag", "Cache-Control", "Vary"):
                self.assertEqual(good.headers.get(name),
                                 response.headers.get(name), name)

    def test_a_matching_request_is_not_processed(self):
        """The endpoints compare If-None-Match with the ETag before the
        pipeline processes the request, and do not process a request that
        matches, as the cache header detail of the web integration
        specification asks."""

        counted = Counted()
        pipeline = PipelineBuilder({
            "javascript_builder_settings": {"endpoint": "/json"},
        }).add(counted).build()
        app = Flask(__name__)

        @app.route("/51Degrees.core.js")
        def javascript():
            return javascript_response(pipeline, request)

        @app.route("/json", methods=["POST"])
        def json_endpoint():
            return json_response(pipeline, request)

        client = app.test_client()
        script = client.get(
            "/51Degrees.core.js", headers={"User-Agent": CHROME})
        results = client.post("/json", headers={"User-Agent": CHROME})
        self.assertEqual(2, counted.processed)

        for method, path, good, status in (
                (client.get, "/51Degrees.core.js", script, 304),
                (client.head, "/51Degrees.core.js", script, 304),
                (client.post, "/json", results, 412)):
            response = method(path, headers={
                "User-Agent": CHROME,
                "If-None-Match": good.headers["ETag"]})
            self.assertEqual(status, response.status_code)

        self.assertEqual(2, counted.processed)

    def test_the_json_served_is_the_json_builders_json(self):
        """The JavaScript Builder specification says the endpoint the
        script calls back MUST return JSON in the same form as the JSON
        within the script, which is the JSON Builder's. The flow data the
        endpoint processes keeps its JSON as it closes, because its
        ElementData can't be read once it has closed, so the body can be
        compared with that JSON."""

        pipeline = PipelineBuilder({
            "javascript_builder_settings": {"endpoint": "/json"},
        }).add(Switchable()).build()
        processed = []
        create_flowdata = pipeline.create_flowdata

        def create_and_keep():
            flowdata = create_flowdata()
            close = flowdata.close

            def keep_and_close():
                processed.append(flowdata.jsonbundler.json)
                close()

            flowdata.close = keep_and_close
            return flowdata

        app = Flask(__name__)

        @app.route("/json", methods=["POST"])
        def json_endpoint():
            return json_response(pipeline, request)

        with mock.patch.object(pipeline, "create_flowdata", create_and_keep):
            response = app.test_client().post(
                "/json", headers={"User-Agent": CHROME})

        self.assertEqual(200, response.status_code)
        self.assertEqual(1, len(processed))
        self.assertEqual(processed[0], response.get_json())
        self.assertEqual(42, response.get_json()["switchable"]["answer"])

    def test_a_post_with_a_matching_etag_is_refused(self):
        """RFC 9110 section 13.1.2 allows a 304 for GET and HEAD only, and
        asks for 412 Precondition Failed for any other method."""

        etag = self.client.post(
            "/json", headers={"User-Agent": CHROME}).headers["ETag"]
        response = self.client.post("/json", headers={
            "User-Agent": CHROME, "If-None-Match": etag})
        self.assertEqual(412, response.status_code)
        self.assertEqual(b"", response.data)
        self.assertNotIn("ETag", response.headers)

    def test_the_web_request_value_is_not_in_the_etag(self):
        """The web integration may add the request itself as
        server.http-request, for the usage sharing element. It holds the
        request's every header, If-None-Match included, so it must not be
        hashed, whatever the elements accept."""

        def with_web_request(request):
            evidence = webevidence(request)
            evidence["server.http-request"] = MappingProxyType(dict(evidence))
            return evidence

        webevidence = web.webevidence
        with mock.patch.object(web, "webevidence", with_web_request):
            etag = self.client.get(
                "/51Degrees.core.js", headers={"User-Agent": CHROME}) \
                .headers["ETag"]
            response = self.client.get("/51Degrees.core.js", headers={
                "User-Agent": CHROME, "If-None-Match": etag})
        self.assertEqual(304, response.status_code)

    @staticmethod
    def if_none_match_cases(etag):
        """Values of If-None-Match, each with whether it matches the ETag by
        RFC 9110 section 13.1.2. A value that is neither "*" nor a list of
        entity tags matches nothing, even when it holds the ETag."""

        quoted = etag[len("W/"):]
        return [
            # The weak comparison ignores W/ on either side.
            (etag, True),
            (quoted, True),
            ("*", True),
            ('"other", ' + etag, True),
            ('W/"other", ' + quoted, True),
            # A list may hold a comma inside a tag, a tab or no space
            # around a comma, and empty elements (RFC 9110 section 5.6.1.2).
            ('W/"a,b", ' + etag, True),
            ('"other",\t' + etag, True),
            ('"other"\t,' + etag, True),
            ('"other",' + etag, True),
            (", " + etag + " ,", True),
            ('"other"', False),
            ('W/"other", "another"', False),
            ("", False),
            # Not a list of entity tags.
            (etag + ", other", False),
            ("other, " + etag, False),
            ('"other" ' + etag, False),
            ('"other"' + etag, False),
            (etag + ' "other"', False),
            (etag + ', "a b"', False),
            (quoted[:-1] + ' "', False),
            ("w/" + quoted, False),
            ("W/ " + quoted, False),
            ("*, " + etag, False),
            (etag + ", *", False),
            (quoted[1:-1], False),
            (quoted[:-1], False),
        ]

    def test_if_none_match_on_a_get_is_compared_weakly(self):
        good = self.client.get(
            "/51Degrees.core.js", headers={"User-Agent": CHROME})
        self.assertRegex(good.headers["ETag"], WEAK_ETAG)
        for value, matches in self.if_none_match_cases(good.headers["ETag"]):
            with self.subTest(value=value):
                response = self.client.get("/51Degrees.core.js", headers={
                    "User-Agent": CHROME, "If-None-Match": value})
                self.assertEqual(304 if matches else 200,
                                 response.status_code)
                self.assertEqual(good.headers["ETag"],
                                 response.headers.get("ETag"))

    def test_if_none_match_on_a_post_is_compared_weakly(self):
        good = self.client.post("/json", headers={"User-Agent": CHROME})
        self.assertRegex(good.headers["ETag"], WEAK_ETAG)
        for value, matches in self.if_none_match_cases(good.headers["ETag"]):
            with self.subTest(value=value):
                response = self.client.post("/json", headers={
                    "User-Agent": CHROME, "If-None-Match": value})
                self.assertEqual(412 if matches else 200,
                                 response.status_code)
                if matches:
                    self.assertEqual(b"", response.data)
                    self.assertNotIn("ETag", response.headers)
                else:
                    self.assertEqual(
                        42, response.get_json()["switchable"]["answer"])

    def test_if_none_match_fields_are_one_list(self):
        """Several If-None-Match fields are one comma-separated list, as RFC
        9110 section 5.3 says."""

        etag = self.client.get(
            "/51Degrees.core.js", headers={"User-Agent": CHROME}) \
            .headers["ETag"]
        response = self.client.get("/51Degrees.core.js", headers=[
            ("User-Agent", CHROME),
            ("If-None-Match", '"other"'),
            ("If-None-Match", etag)])
        self.assertEqual(304, response.status_code)

    def test_a_response_to_a_failed_request_carries_no_etag(self):
        Switchable.failing = True
        for response in self.responses({"User-Agent": CHROME}):
            self.assertEqual(200, response.status_code)
            self.assertEqual(
                NOT_CACHEABLE, response.headers.get("Cache-Control"))
            self.assertNotIn("ETag", response.headers)

    def test_a_good_copy_is_kept_while_processing_fails(self):
        etag = self.client.get(
            "/51Degrees.core.js", headers={"User-Agent": CHROME}) \
            .headers["ETag"]
        Switchable.failing = True
        response = self.client.get("/51Degrees.core.js", headers={
            "User-Agent": CHROME, "If-None-Match": etag})
        self.assertEqual(304, response.status_code)

    def test_a_failed_response_is_replaced_once_processing_works(self):
        """The browser kept the failed response with no ETag, so it has
        nothing to revalidate with and asks again in full."""

        Switchable.failing = True
        failed = self.client.get(
            "/51Degrees.core.js", headers={"User-Agent": CHROME})
        Switchable.failing = False
        headers = {"User-Agent": CHROME}
        if "ETag" in failed.headers:
            headers["If-None-Match"] = failed.headers["ETag"]
        response = self.client.get("/51Degrees.core.js", headers=headers)
        self.assertEqual(200, response.status_code)
        self.assertEqual(CACHEABLE, response.headers.get("Cache-Control"))

    def unread(self, suppress, element):
        """The logger, and a client of the two endpoints, whose Pipeline
        holds the element and one that lists header.x-field."""

        logger = Recording()
        pipeline = PipelineBuilder({
            "javascript_builder_settings": {"endpoint": "/json"},
            "suppress_process_exceptions": suppress,
        }).add(element).add(Listed(["header.x-field"])) \
            .add_logger(logger).build()
        self.addCleanup(pipeline.close)
        app = Flask(__name__)
        app.testing = True

        @app.route("/51Degrees.core.js")
        def javascript():
            return javascript_response(pipeline, request)

        @app.route("/json", methods=["POST"])
        def results():
            return json_response(pipeline, request)

        return logger, app.test_client()

    def test_a_request_is_processed_while_a_filter_cannot_be_read(self):
        """There is no ETag to match, so "*" gets no 304 or 412 either. The
        web integration and the JavaScript Builder each log one warning for
        a request, and neither holds any evidence."""

        not_read = (
            "The evidence accepted by unread (ConnectionError) could not be "
            "read, so the client-side response has no ETag and no max-age.")
        for element in (Unread(), UnreadKey(), AnswersItself()):
            with self.subTest(type(element).__name__):
                self.processed_while_down(element, not_read)

    def processed_while_down(self, element, not_read):
        logger, browser = self.unread(True, element)
        headers = {"User-Agent": CHROME, "If-None-Match": "*"}
        address = "/51Degrees.core.js?field=a-value"
        for send in (
                lambda: browser.get(address, headers=headers),
                lambda: browser.post(
                    "/json", data={"field": "a-value"}, headers=headers)):
            del logger.logged[:]
            response = send()
            self.assertEqual(200, response.status_code)
            self.assertTrue(response.get_data())
            self.assertEqual(
                NOT_CACHEABLE, response.headers.get("Cache-Control"))
            self.assertNotIn("ETag", response.headers)
            self.assertIn("X-Field", response.headers["Vary"])
            self.assertEqual(
                [("warning", not_read)], logger.about_the_response())
            self.assertEqual(
                [not_read,
                 "The evidence accepted by unread could not be read, so the "
                 "JavaScript has no parameters that only it accepts."],
                [message for level, message in logger.logged
                 if level == "warning"])

        element.down = False
        del logger.logged[:]
        response = browser.get(address, headers={"User-Agent": CHROME})
        self.assertEqual(200, response.status_code)
        self.assertEqual(CACHEABLE, response.headers.get("Cache-Control"))
        self.assertRegex(response.headers["ETag"], WEAK_ETAG)
        self.assertIn("User-Agent", response.headers["Vary"])
        self.assertEqual([], logger.logged)

    def test_a_filter_is_asked_again_when_the_headers_are_set(self):
        element = StopsAnswering()
        logger, browser = self.unread(True, element)
        response = browser.get(
            "/51Degrees.core.js", headers={"User-Agent": CHROME})
        self.assertTrue(element.down)
        self.assertEqual(200, response.status_code)
        self.assertEqual(
            NOT_CACHEABLE, response.headers.get("Cache-Control"))
        self.assertNotIn("ETag", response.headers)
        self.assertEqual([(
            "warning",
            "The evidence accepted by unread (ConnectionError) could not be "
            "read, so the client-side response has no ETag and no max-age.")],
            logger.about_the_response())

    def test_an_element_can_stop_answering_at_any_time(self):
        """The element raises from its first answer on, then from its
        second, and so on until it answers throughout. The request is
        processed each time, and has an ETag only when it answered
        throughout."""

        plenty = 1000
        element = AnswersFor(plenty)
        headers = {"User-Agent": CHROME}
        good = self.unread(True, element)[1].get(
            "/51Degrees.core.js", headers=headers)
        self.assertRegex(good.headers["ETag"], WEAK_ETAG)
        answers = plenty - element.left
        self.assertGreater(answers, 0)
        for times in range(answers + 1):
            with self.subTest(times=times):
                logger, browser = self.unread(True, AnswersFor(times))
                response = browser.get("/51Degrees.core.js", headers=headers)
                self.assertEqual(200, response.status_code)
                self.assertTrue(response.get_data())
                self.assertLessEqual(len(logger.about_the_response()), 1)
                if times == answers:
                    self.assertEqual(
                        good.headers["ETag"], response.headers["ETag"])
                    self.assertEqual([], logger.logged)
                else:
                    self.assertNotIn("ETag", response.headers)
                    self.assertEqual(
                        NOT_CACHEABLE, response.headers["Cache-Control"])

    def test_the_applications_setting_decides_whether_the_error_is_raised(
            self):
        logger, browser = self.unread(False, Unread())
        with self.assertRaisesRegex(ConnectionError, "a-made-up-message"):
            browser.get("/51Degrees.core.js", headers={"User-Agent": CHROME})
        self.assertEqual(
            ["warning"], [level for level, _ in logger.about_the_response()])

    def test_the_max_age_can_be_set(self):
        pipeline = PipelineBuilder({
            "javascript_builder_settings": {"endpoint": "/json"},
        }).add(Switchable()).build()
        app = Flask(__name__)

        @app.route("/51Degrees.core.js")
        def javascript():
            return javascript_response(pipeline, request, 60)

        @app.route("/json", methods=["POST"])
        def results():
            return json_response(pipeline, request, max_age_seconds=60)

        client = app.test_client()
        for response in (
                client.get("/51Degrees.core.js",
                           headers={"User-Agent": CHROME}),
                client.post("/json", headers={"User-Agent": CHROME})):
            self.assertEqual("max-age=60, private",
                             response.headers.get("Cache-Control"))

    def test_vary_names_a_header_the_request_did_not_carry(self):
        # The Vary header names every header in the pipeline's evidence key
        # filter, not only the ones this request happened to carry, so a
        # cache re-fetches when a header that was absent appears.
        pipeline = PipelineBuilder({
            "javascript_builder_settings": {"endpoint": "/json"},
        }).add(Listed(["header.user-agent", "header.sec-ch-ua-model"])).build()
        app = Flask(__name__)

        @app.route("/51Degrees.core.js")
        def javascript():
            return javascript_response(pipeline, request)

        response = app.test_client().get(
            "/51Degrees.core.js", headers={"User-Agent": CHROME})

        # Host comes from the JavaScript Builder, which reads it to build
        # the callback URL the script posts to.
        self.assertEqual("Host, Sec-Ch-Ua-Model, User-Agent",
                         response.headers.get("Vary"))

    def test_vary_leaves_out_the_headers_a_browser_revalidates_with(self):
        # If-None-Match and the rest differ between a request and its
        # revalidation, so naming them would stop any response being reused.
        pipeline = PipelineBuilder({
            "javascript_builder_settings": {"endpoint": "/json"},
        }).add(Listed(["header.user-agent", "header.if-none-match",
                       "header.cache-control"])).build()
        app = Flask(__name__)

        @app.route("/51Degrees.core.js")
        def javascript():
            return javascript_response(pipeline, request)

        response = app.test_client().get(
            "/51Degrees.core.js", headers={"User-Agent": CHROME})

        self.assertEqual("Host, User-Agent", response.headers.get("Vary"))

    def test_vary_falls_back_to_the_request_for_a_filter_that_cannot_list(
            self):
        # An element whose filter is not a list cannot say which headers it
        # accepts, so the request's own headers are asked of it one by one.
        pipeline = PipelineBuilder({
            "javascript_builder_settings": {"endpoint": "/json"},
        }).add(Unlisted()).build()
        app = Flask(__name__)

        @app.route("/51Degrees.core.js")
        def javascript():
            return javascript_response(pipeline, request)

        response = app.test_client().get(
            "/51Degrees.core.js",
            headers={"User-Agent": CHROME, "Accept-Language": "en"})

        # User-Agent from the element below, Host from the JavaScript
        # Builder, and no Accept-Language, which neither accepts.
        self.assertEqual("Host, User-Agent", response.headers.get("Vary"))


if __name__ == "__main__":
    unittest.main()
