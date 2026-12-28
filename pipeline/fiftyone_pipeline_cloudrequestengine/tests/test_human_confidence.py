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
A sealed Human Confidence result is redeemed by the package, through the
Cloud Request Engine's one JSON call, with the transaction the package kept
for the page. These are the required tests of the Human Confidence page of
the pipeline specification, against a stand-in for the cloud service.
"""

import json
import unittest
import urllib.parse
import warnings
from unittest.mock import Mock

import requests
from flask import Flask, request

from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_cloudrequestengine.humanconfidence import \
    DerivedCloud, HumanConfidenceTransactions
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_core.web import javascript_response, json_response
from fiftyone_pipeline_engines.basic_dictionary_cache import \
    BasicDictionaryCache
from fiftyone_pipeline_engines_fiftyone.share_usage import ShareUsage

RESOURCE = "resource_key"
LICENCE = "LICENCEKEY1234567890"
SEALED = "sealed-result-0123456789"
API = "https://cloud.example/api/v4/"

# Why HumanConfidenceSource has no value, for each case where the sealed
# result is not redeemed.
NOTHING_REDEEMS = (
    "No value: nothing in the Pipeline redeems the sealed result. Add a "
    "Cloud Request Engine with a License Key valid for Human Confidence, as "
    "the package documentation shows.")
NO_LICENSE_KEY = (
    "No value: the Cloud Request Engine has no License Key. Give it a "
    "License Key valid for Human Confidence.")
NO_TRANSACTION = (
    "No value: no transaction is kept for this page. Send the sealed result "
    "once, with its page id, to the server that served the page.")
REQUEST_FAILED = (
    "No value: the request to the remote server failed or timed out. Check "
    "the connection to the remote server and try again.")
NOT_COVERED = (
    "No value: the License Key does not cover HumanConfidence. Use a "
    "License Key valid for Human Confidence.")
NO_VALUE = (
    "No value: the remote server returned no HumanConfidence. Check that the "
    "cloud endpoint supports Human Confidence.")
VALUE_NOT_KNOWN = (
    "No value: the remote server returned a HumanConfidence this package "
    "does not know. Update the package.")
NO_SOURCE = (
    "No value: the remote server returned a HumanConfidenceSource this "
    "package does not know. Update the package.")

# The logger a cloud engine warns through while it is in no pipeline.
CLOUD_ENGINE_LOGGER = "fiftyone_pipeline_cloudrequestengine.cloudengine"

# A null reason as the cloud service gives it for a sealed result it did
# not redeem, recorded here as an answer.
EXPIRED_REASON = (
    "No value: the sealed result expired. Redeem it within 10 seconds of it "
    "being made.")


def reply(body, status=200):
    text = body if isinstance(body, str) else json.dumps(body)
    response = Mock(spec=requests.Response)
    response.status_code = status
    response.text = text
    response.json = lambda: json.loads(text)
    response.headers = {}
    response.url = API
    return response


class RecordingCache(BasicDictionaryCache):
    """Records every read and write made of it."""

    def __init__(self):
        super(RecordingCache, self).__init__()
        self.calls = []

    def get_cache_value(self, key):
        self.calls.append(("get", key))
        return super(RecordingCache, self).get_cache_value(key)

    def set_cache_value(self, key, value):
        self.calls.append(("set", key))
        super(RecordingCache, self).set_cache_value(key, value)


class StandIn(object):
    """Answers discovery for a key carrying the two properties, and each
    data request with the answer set, keeping the data requests made."""

    def __init__(self):
        self.answer = reply({"derived": {
            "humanconfidence": "High", "humanconfidencesource": "Passive"}})
        self.data_requests = []
        self.evidence_keys = ["header.user-agent", "query.humanconfidence",
                              "query.transaction"]

    def request(self, type, url, content, origin):
        if "accessibleProperties" in url:
            return reply({"Products": {"derived": {"Properties": [
                {"Name": "HumanConfidence", "Type": "String"},
                {"Name": "HumanConfidenceSource", "Type": "String"}]}}})
        if url.endswith("evidencekeys"):
            return reply(self.evidence_keys)
        self.data_requests.append(dict(content or {}))
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


class HumanConfidenceTests(unittest.TestCase):

    def setUp(self):
        self.cloud = StandIn()
        self.transactions = HumanConfidenceTransactions()

    def pipeline(self, license_key=LICENCE, cache=None, requested=None,
                 derived=None):
        settings = {
            "resource_key": RESOURCE, "http_client": self.cloud,
            "cloud_endpoint": API,
            "human_confidence_transactions": self.transactions}
        if license_key:
            settings["license_key"] = license_key
        if requested:
            settings["requested_properties"] = requested
        engine = CloudRequestEngine(settings)
        if cache is not None:
            engine.set_cache(cache)
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False,
            "suppress_process_exceptions": True}) \
            .add(engine).add(derived or DerivedCloud()).build()
        self.addCleanup(pipeline.close)
        return pipeline

    def process(self, pipeline, page=True, sealed=SEALED, **evidence):
        data = pipeline.create_flowdata()
        data.evidence.add("header.user-agent", "Mozilla/5.0")
        if sealed is not None:
            data.evidence.add("query.humanconfidence", sealed)
        if page is True:
            page = self.transactions.issue()
            self.page = page
        if page:
            data.evidence.add("query.humanconfidencepage", page.id)
        for key, value in evidence.items():
            data.evidence.add(key.replace("_", "."), value)
        data.process()
        return data

    def kept_transaction(self):
        query = urllib.parse.urlparse(self.page.script_url(API, RESOURCE))
        return urllib.parse.parse_qs(query.query)["transaction"][0]

    def assert_values(self, data, value, source):
        self.assertEqual(value, data.derived.humanconfidence.value())
        self.assertEqual(source, data.derived.humanconfidencesource.value())

    def assert_no_derived_error(self, data):
        self.assertNotIn("derived", data.errors)

    def assert_no_status_property(self, data):
        self.assertEqual(
            [], [name for name in data.derived.contents
                 if "status" in name or "redeemed" in name])

    # A sealed result that redeems.

    def test_a_redeemed_value_and_source_are_the_response_ones(self):
        for value in ("High", "Medium", "Low"):
            for source in ("Passive", "Active"):
                with self.subTest(value=value, source=source):
                    self.cloud.answer = reply({"derived": {
                        "humanconfidence": value,
                        "humanconfidencesource": source}})
                    data = self.process(self.pipeline())
                    self.assert_values(data, value, source)
                    self.assertEqual({}, dict(data.errors))

    def test_the_call_holds_the_sealed_result_and_the_kept_transaction(self):
        self.process(self.pipeline())
        sent = self.cloud.data_requests[-1]
        self.assertEqual(SEALED, sent["humanconfidence"])
        self.assertEqual(self.kept_transaction(), sent["transaction"])
        self.assertEqual(LICENCE, sent["license"])
        values = sent["values"].split(",")
        self.assertIn("derived.humanconfidence", values)
        self.assertIn("derived.humanconfidencesource", values)
        # The page handle is the package's own and goes nowhere.
        self.assertNotIn("humanconfidencepage", sent)

    def test_a_configured_name_is_not_added_twice(self):
        self.process(self.pipeline(requested=[
            "derived.HumanConfidenceSource", "device.ismobile"]))
        self.assertEqual(
            "derived.humanconfidencesource,device.ismobile,"
            "derived.humanconfidence",
            self.cloud.data_requests[-1]["values"])

    def test_the_call_holds_only_the_kept_transaction(self):
        self.process(self.pipeline(), query_transaction="from-the-page",
                     header_transaction="from-a-header",
                     cookie_Challenge="from-a-cookie",
                     query_challenge="from-the-page")
        sent = self.cloud.data_requests[-1]
        self.assertEqual(self.kept_transaction(), sent["transaction"])
        self.assertEqual(
            ["transaction"],
            [name for name in sent
             if name.lower() in ("transaction", "challenge")])

    def test_an_added_property_is_left_out_of_the_report(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            self.cloud.answer = reply({
                "device": {"ismobile": False},
                "derived": {"humanconfidence": "High"}})
            self.process(self.pipeline(requested=["device.ismobile"]))
        self.assertEqual([], [str(w.message) for w in caught
                              if "humanconfidence" in str(w.message)])
        sent = self.cloud.data_requests[-1]
        self.assertEqual(
            "device.ismobile,derived.humanconfidence,"
            "derived.humanconfidencesource", sent["values"])

    # Each case where the sealed result is not redeemed.

    def assert_not_redeemed(self, data, message):
        self.assertEqual("Medium", data.derived.humanconfidence.value())
        source = data.derived.humanconfidencesource
        self.assertFalse(source.has_value())
        self.assertEqual(message, source.no_value_message())
        self.assert_no_derived_error(data)
        self.assert_no_status_property(data)

    def test_no_licence_key_gives_medium_and_sends_no_sealed_result(self):
        data = self.process(self.pipeline(license_key=None))
        self.assert_not_redeemed(data, NO_LICENSE_KEY)
        sent = self.cloud.data_requests[-1]
        self.assertNotIn("humanconfidence", sent)
        self.assertNotIn("transaction", sent)

    def test_no_kept_transaction_gives_medium(self):
        pipeline = self.pipeline()
        for page in (None, Mock(id="never-issued")):
            with self.subTest(page=page):
                data = self.process(pipeline, page=page)
                self.assert_not_redeemed(data, NO_TRANSACTION)
                self.assertNotIn("humanconfidence",
                                 self.cloud.data_requests[-1])

    def test_a_transaction_used_before_gives_medium(self):
        pipeline = self.pipeline()
        self.process(pipeline)
        data = self.process(pipeline, page=self.page)
        self.assert_not_redeemed(data, NO_TRANSACTION)
        self.assertNotIn("humanconfidence", self.cloud.data_requests[-1])

    def test_a_failed_request_gives_medium_and_one_error(self):
        for failure in (requests.exceptions.ConnectionError("refused"),
                        requests.exceptions.Timeout("timed out"),
                        reply("Bad Gateway", 502)):
            with self.subTest(failure=failure):
                self.cloud.answer = failure
                data = self.process(self.pipeline())
                self.assert_not_redeemed(data, REQUEST_FAILED)
                self.assertEqual(["cloud"], list(data.errors))

    def test_an_errors_list_naming_human_confidence_gives_medium(self):
        for status in (200, 400):
            with self.subTest(status=status):
                self.cloud.answer = reply({"errors": [
                    "HumanConfidence is not covered by the license key."]},
                    status)
                data = self.process(self.pipeline())
                self.assert_not_redeemed(data, NOT_COVERED)
                self.assertEqual(["cloud"], list(data.errors))

    def test_another_errors_list_gives_medium(self):
        self.cloud.answer = reply({"errors": ["The service is busy."]}, 400)
        data = self.process(self.pipeline())
        self.assert_not_redeemed(data, REQUEST_FAILED)
        self.assertEqual(["cloud"], list(data.errors))

    def test_no_value_in_the_response_gives_medium(self):
        for body in ({"device": {"ismobile": True}},
                     {"derived": {"humanconfidencesource": "Active"}},
                     {"derived": {
                         "humanconfidencesource": None,
                         "humanconfidencesourcenullreason": EXPIRED_REASON}},
                     {"derived": "High"}):
            with self.subTest(body=body):
                self.cloud.answer = reply(body)
                data = self.process(self.pipeline())
                self.assert_not_redeemed(data, NO_VALUE)
                self.assertEqual({}, dict(data.errors))

    def test_a_value_not_high_medium_or_low_gives_medium(self):
        for body in ({"derived": {"humanconfidence": None,
                                  "humanconfidencenullreason": "Not here.",
                                  "humanconfidencesource": "Active"}},
                     {"derived": {"humanconfidence": "Unknown",
                                  "humanconfidencesource": "Passive"}},
                     {"derived": {"humanconfidence": "high"}},
                     {"derived": {"humanconfidence": 3}},
                     {"derived": {
                         "humanconfidence": None,
                         "humanconfidencesource": None,
                         "humanconfidencesourcenullreason": EXPIRED_REASON}}):
            with self.subTest(body=body):
                self.cloud.answer = reply(body)
                data = self.process(self.pipeline())
                self.assert_not_redeemed(data, VALUE_NOT_KNOWN)
                self.assertEqual({}, dict(data.errors))

    def test_no_source_in_the_response_gives_medium(self):
        for body in ({"derived": {"humanconfidence": "High"}},
                     {"derived": {"humanconfidence": "High",
                                  "humanconfidencesource": "active"}},
                     {"derived": {"humanconfidence": "Low",
                                  "humanconfidencesource": "Sealed"}},
                     {"derived": {"humanconfidence": "Medium",
                                  "humanconfidencesource": None}}):
            with self.subTest(body=body):
                self.cloud.answer = reply(body)
                data = self.process(self.pipeline())
                self.assert_not_redeemed(data, NO_SOURCE)
                self.assertEqual({}, dict(data.errors))

    def test_a_null_source_gives_the_cloud_null_reason_unchanged(self):
        self.cloud.answer = reply({"derived": {
            "humanconfidence": "Medium",
            "humanconfidencesource": None,
            "humanconfidencesourcenullreason": EXPIRED_REASON}})
        data = self.process(self.pipeline())
        self.assert_not_redeemed(data, EXPIRED_REASON)
        self.assertEqual({}, dict(data.errors))

    def test_a_failed_discovery_request_gives_medium(self):
        # Discovery fails when the engine is built, and again while
        # processing, so the engine makes no request for the Flow Data. A
        # request for the Flow Data still reaches the stand-in, which keeps
        # it and would redeem the sealed result as High. The discovery
        # request failed, so the message says the request failed.
        answer = self.cloud.request

        def discovery_fails(type, url, content, origin):
            if "accessibleProperties" in url or url.endswith("evidencekeys"):
                raise requests.exceptions.ConnectionError("unreachable")
            return answer(type, url, content, origin)

        self.cloud.request = discovery_fails
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            data = self.process(self.pipeline())
        self.assertEqual([], self.cloud.data_requests)
        self.assert_not_redeemed(data, REQUEST_FAILED)
        # The failure is the Cloud Request Engine's own error.
        self.assertIn("cloud", data.errors)

    def test_an_engine_error_before_any_request_gives_medium(self):
        # The Cloud Request Engine fails before it sends anything, and it
        # has no recovery period, so nothing in the pipeline redeems the
        # sealed result.
        pipeline = self.pipeline()
        engine = pipeline.flow_elements_list["cloud"]

        def get_content(flowdata, left_out=None):
            raise ValueError("evidence could not be read")

        engine.get_content = get_content
        data = self.process(pipeline)
        self.assertEqual([], self.cloud.data_requests)
        self.assert_not_redeemed(data, NOTHING_REDEEMS)
        self.assertIn("cloud", data.errors)

    def no_engine_pipeline(self):
        # Errors are raised, not kept, so any error fails the test.
        pipeline = PipelineBuilder({"suppress_process_exceptions": False}) \
            .add(DerivedCloud()).build()
        self.addCleanup(pipeline.close)
        return pipeline

    def test_no_cloud_request_engine_gives_medium_and_no_source(self):
        data = self.process(self.no_engine_pipeline())
        self.assert_not_redeemed(data, NOTHING_REDEEMS)
        self.assertEqual("Medium",
                         data.derived.get("HumanConfidence").value())
        self.assertFalse(
            data.derived.get("HumanConfidenceSource").has_value())
        self.assertEqual({}, dict(data.errors))
        self.assertEqual([], self.cloud.data_requests)

    def test_no_cloud_request_engine_gives_no_value_without_one(self):
        for sealed in (None, ""):
            with self.subTest(sealed=sealed):
                data = self.process(self.no_engine_pipeline(), sealed=sealed,
                                    page=None)
                for name in ("humanconfidence", "humanconfidencesource"):
                    value = data.derived.get(name)
                    self.assertFalse(value.has_value())
                    self.assertIn("no Cloud Request Engine",
                                  value.no_value_message())
                self.assertEqual({}, dict(data.errors))

    # Reads, the cache and messages.

    def test_two_reads_make_one_request(self):
        data = self.process(self.pipeline())
        first = data.derived.humanconfidence.value()
        second = data.derived.get("HumanConfidence").value()
        self.assertEqual(first, second)
        self.assertEqual(1, len(self.cloud.data_requests))

    def test_derived_cloud_ignores_a_cache_with_one_warning(self):
        derived = DerivedCloud()
        with self.assertLogs(CLOUD_ENGINE_LOGGER, "WARNING") as logged:
            derived.set_cache(BasicDictionaryCache())
            derived.set_cache(BasicDictionaryCache())
        self.assertEqual(1, len(logged.records))
        message = logged.records[0].getMessage()
        self.assertIn("DerivedCloud ('derived')", message)
        self.assertIn("Cloud Request Engine", message)
        self.assertFalse(hasattr(derived, "cache"))

    def test_a_cache_given_to_derived_cloud_never_serves_a_redeemed_result(
            self):
        for given in ("set_cache", "assigned"):
            with self.subTest(given=given):
                self.cloud.data_requests.clear()
                derived = DerivedCloud()
                cache = RecordingCache()
                if given == "set_cache":
                    with self.assertLogs(CLOUD_ENGINE_LOGGER, "WARNING"):
                        derived.set_cache(cache)
                else:
                    # A cache assigned directly, bypassing set_cache.
                    derived.cache = cache
                pipeline = self.pipeline(derived=derived)
                self.cloud.answer = reply({"derived": {
                    "humanconfidence": "High",
                    "humanconfidencesource": "Active"}})
                self.assert_values(self.process(pipeline), "High", "Active")

                self.cloud.answer = reply({"derived": {
                    "humanconfidence": "Low",
                    "humanconfidencesource": "Passive"}})
                self.assert_values(
                    self.process(pipeline, sealed=None, page=None),
                    "Low", "Passive")
                self.assert_values(self.process(pipeline), "Low", "Passive")
                self.assertEqual(3, len(self.cloud.data_requests))
                self.assertEqual([], cache.calls)

    def test_a_request_with_a_sealed_result_skips_the_cache(self):
        cache = BasicDictionaryCache()
        pipeline = self.pipeline(cache=cache)
        # The same evidence without a sealed result is stored.
        self.process(pipeline, sealed=None, page=None)
        self.process(pipeline, sealed=None, page=None)
        self.assertEqual(1, len(self.cloud.data_requests))
        stored = dict(cache.cache)
        self.process(pipeline)
        self.process(pipeline)
        self.assertEqual(3, len(self.cloud.data_requests))
        self.assertEqual(stored, dict(cache.cache))

    def test_no_message_holds_the_sealed_result_licence_or_transaction(self):
        secrets = []
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            pipeline = self.pipeline()
            page = self.transactions.issue()
            self.page = page
            transaction = self.kept_transaction()
            secrets = [SEALED, LICENCE, transaction, LICENCE[-4:]]
            self.cloud.answer = reply({
                "errors": ["Not valid: " + SEALED + " " + transaction
                           + " " + LICENCE],
                "warnings": ["Echo " + SEALED + " " + LICENCE]}, 400)
            data = self.process(
                pipeline, page=page, header_humanconfidence=SEALED,
                cookie_humanconfidence=SEALED)
        messages = [str(w.message) for w in caught]
        messages += [str(error.exception_instance)
                     for error in data.errors.values()]
        messages += [repr(page)]
        self.assertTrue(data.errors)
        for message in messages:
            for secret in secrets:
                self.assertNotIn(secret, message)

    def assert_no_part_of_the_key(self, messages):
        # Any run of four characters from the key counts as a part of it.
        parts = {LICENCE[i:i + 4] for i in range(len(LICENCE) - 3)}
        for message in messages:
            for part in parts:
                self.assertNotIn(part, message)

    def test_no_message_holds_any_part_of_the_licence_key(self):
        echo = "Not valid: license=" + LICENCE + " key " + LICENCE
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            self.cloud.answer = reply(
                {"errors": [echo], "warnings": [echo]}, 400)
            data = self.process(self.pipeline(), sealed=None, page=None)
        messages = [str(w.message) for w in caught]
        messages += [str(error.exception_instance)
                     for error in data.errors.values()]
        self.assertTrue(data.errors)
        self.assert_no_part_of_the_key(messages)

    def test_a_refused_licence_key_is_hidden_whole_in_the_error(self):
        refusal = reply({"errors": ["The license key " + LICENCE
                                    + " is not valid."]}, 403)
        cloud = Mock()
        cloud.request = lambda *arguments: refusal
        with self.assertRaises(Exception) as raised:
            CloudRequestEngine({
                "resource_key": RESOURCE, "license_key": LICENCE,
                "http_client": cloud, "cloud_endpoint": API})
        self.assert_no_part_of_the_key([str(raised.exception)])

    def test_a_sealed_result_that_is_part_of_the_key_hides_the_key(self):
        sealed = LICENCE[:4]
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            self.cloud.answer = reply({
                "errors": ["Not valid: " + LICENCE],
                "warnings": ["Echo " + LICENCE]}, 400)
            data = self.process(self.pipeline(), sealed=sealed)
        messages = [str(w.message) for w in caught]
        messages += [str(error.exception_instance)
                     for error in data.errors.values()]
        self.assertTrue(data.errors)
        self.assert_no_part_of_the_key(messages)

    def test_a_sealed_result_the_service_does_not_list_is_redeemed(self):
        """The Cloud Request Engine accepts the sealed result itself, so it
        redeems it whatever the cloud service lists."""
        self.cloud.evidence_keys = ["header.user-agent"]
        data = self.process(self.pipeline())
        self.assert_values(data, "High", "Passive")
        sent = self.cloud.data_requests[-1]
        self.assertEqual(SEALED, sent["humanconfidence"])
        self.assertEqual(self.kept_transaction(), sent["transaction"])
        self.assertNotIn("humanconfidencepage", sent)
        self.assertEqual({}, dict(data.errors))

    def test_only_the_request_engine_accepts_the_sealed_result(self):
        self.cloud.evidence_keys = ["header.user-agent"]
        engine = self.pipeline().get_element("cloud")
        for key in ("query.humanconfidence", "query.humanconfidencepage",
                    "Query.HumanConfidence", "QUERY.HUMANCONFIDENCEPAGE"):
            with self.subTest(key):
                self.assertTrue(engine.filter_evidence_key(key))
                self.assertFalse(DerivedCloud().filter_evidence_key(key))
        for key in ("humanconfidence", "header.humanconfidence",
                    "query.myhumanconfidence"):
            with self.subTest(key):
                self.assertFalse(engine.filter_evidence_key(key))

    def test_the_script_carries_neither_the_sealed_result_nor_the_page(self):
        engine = self.pipeline().get_element("cloud")
        pipeline = PipelineBuilder({"use_setheader_properties": False}) \
            .add(engine).add(DerivedCloud()).build()
        self.addCleanup(pipeline.close)
        data = self.process(pipeline)
        self.assertEqual({}, dict(data.errors))
        script = data.get("javascriptbuilder").get("javascript")
        self.assertTrue(script)
        self.assertNotIn(SEALED, script)
        self.assertNotIn(self.page.id, script)

    def test_a_sealed_result_a_page_posts_is_redeemed_once(self):
        """A page posts its sealed result and its page id. The result is
        redeemed once, and neither value is in the JSON, in the script, in
        the Vary header, or in what is shared."""
        self.cloud.evidence_keys = ["header.user-agent"]
        engine = self.pipeline().get_element("cloud")
        # Holds what it would share until it closes.
        usage = ShareUsage(
            requested_package_size=1000, endpoint="http://127.0.0.1:9")
        pipeline = PipelineBuilder({
            "javascript_builder_settings": {
                "endpoint": "/json", "minify": False}}) \
            .add(engine).add(DerivedCloud()).add(usage).build()
        self.addCleanup(pipeline.close)
        app = Flask(__name__)
        app.add_url_rule(
            "/json", "json", lambda: json_response(pipeline, request),
            methods=["POST"])
        app.add_url_rule(
            "/51Degrees.core.js", "script",
            lambda: javascript_response(pipeline, request),
            methods=["POST"])
        client = app.test_client()
        self.page = self.transactions.issue()
        form = {"humanconfidence": SEALED,
                "humanconfidencepage": self.page.id,
                "51D_answer": "the-answer"}

        answers = [client.post(path, data=form)
                   for path in ("/json", "/51Degrees.core.js")]

        self.assertEqual([200, 200], [a.status_code for a in answers])
        first, second = self.cloud.data_requests
        self.assertEqual(SEALED, first["humanconfidence"])
        self.assertEqual(self.kept_transaction(), first["transaction"])
        self.assertNotIn("humanconfidence", second)
        self.assertNotIn("transaction", second)
        for sent in (first, second):
            self.assertNotIn("humanconfidencepage", sent)
        shared = "".join(usage.share_data)
        self.assertIn("the-answer", shared)
        for text in [a.get_data(as_text=True) for a in answers] + [shared]:
            self.assertNotIn(SEALED, text)
            self.assertNotIn(self.page.id, text)
        for answer in answers:
            self.assertNotIn(
                "humanconfidence", answer.headers.get("Vary", "").lower())

    def test_the_page_id_and_a_blank_result_are_not_in_the_cache_key(self):
        cache = RecordingCache()
        pipeline = self.pipeline(cache=cache)
        for sealed in (None, None, "", " "):
            self.process(pipeline, sealed=sealed)
        self.assertEqual(1, len(set(key for _, key in cache.calls)))
        self.assertEqual(1, len(self.cloud.data_requests))

    def test_the_engine_redeems_with_no_element_after_it(self):
        self.cloud.evidence_keys = ["header.user-agent"]
        engine = self.pipeline().get_element("cloud")
        alone = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False}).add(engine).build()
        self.addCleanup(alone.close)
        data = self.process(alone, header_transaction="from-a-header")
        sent = self.cloud.data_requests[-1]
        self.assertEqual(SEALED, sent["humanconfidence"])
        self.assertEqual(self.kept_transaction(), sent["transaction"])
        self.assertEqual({}, dict(data.errors))

    # A sealed result anywhere but a non-empty query.humanconfidence.

    def test_a_sealed_result_under_another_key_is_not_sent(self):
        cases = (
            {"header_humanconfidence": SEALED},
            {"cookie_HumanConfidence": SEALED},
            {"humanconfidence": SEALED},
            {"server_humanconfidence": SEALED})
        for sealed in (None, ""):
            for evidence in cases:
                with self.subTest(query=sealed, evidence=evidence):
                    data = self.process(
                        self.pipeline(), sealed=sealed,
                        query_transaction="from-the-page",
                        header_transaction="from-a-header",
                        cookie_challenge="from-a-cookie",
                        **evidence)
                    sent = self.cloud.data_requests[-1]
                    self.assertEqual(
                        [], [name for name in sent if name.lower() in (
                            "humanconfidence", "transaction", "challenge")])
                    self.assertEqual({}, dict(data.errors))

    def test_an_empty_human_confidence_changes_nothing(self):
        self.process(self.pipeline(), sealed="", page=None,
                     header_humanconfidence="",
                     query_transaction="from-the-page")
        sent = self.cloud.data_requests[-1]
        self.assertEqual("from-the-page", sent["transaction"])

    # A query.humanconfidence that is empty or only white space, as .NET's
    # String.IsNullOrWhiteSpace sees it, is no sealed result.

    BLANK = (" ", "\t ")
    PASSIVE_LOW = {"derived": {
        "humanconfidence": "Low", "humanconfidencesource": "Passive"}}

    def test_a_blank_human_confidence_is_read_as_no_sealed_result(self):
        for blank in self.BLANK:
            with self.subTest(blank=blank):
                self.cloud.answer = reply(self.PASSIVE_LOW)
                data = self.process(self.pipeline(), sealed=blank)
                sent = self.cloud.data_requests[-1]
                self.assertEqual(
                    [], [name for name in sent if name.lower() in (
                        "humanconfidence", "transaction", "challenge")])
                self.assert_values(data, "Low", "Passive")
                self.assertEqual({}, dict(data.errors))

    def test_a_blank_human_confidence_leaves_the_page_transaction(self):
        for blank in self.BLANK:
            with self.subTest(blank=blank):
                pipeline = self.pipeline()
                self.process(pipeline, sealed=blank)
                page = self.page
                self.cloud.answer = reply(self.PASSIVE_LOW)
                data = self.process(pipeline, page=page)
                sent = self.cloud.data_requests[-1]
                self.assertEqual(SEALED, sent["humanconfidence"])
                self.assertEqual(self.kept_transaction(), sent["transaction"])
                self.assert_values(data, "Low", "Passive")

    def test_a_real_looking_sealed_result_is_redeemed(self):
        sealed = "hc1.eyJ2IjoxfQ.c2VhbGVk"
        self.cloud.answer = reply(self.PASSIVE_LOW)
        data = self.process(self.pipeline(), sealed=sealed)
        sent = self.cloud.data_requests[-1]
        self.assertEqual(sealed, sent["humanconfidence"])
        self.assertEqual(self.kept_transaction(), sent["transaction"])
        self.assert_values(data, "Low", "Passive")
        self.assertEqual({}, dict(data.errors))

    def test_white_space_is_what_dotnet_counts_as_white_space(self):
        # Char.IsWhiteSpace: U+0009 to U+000D, U+0085 and the Zs, Zl and Zp
        # categories. Python's str.isspace also counts U+001C to U+001F.
        blank = ("\t\n\x0b\x0c\r \x85\xa0     "
                 "         "
                 "  　")
        for value in ("", blank) + tuple(blank):
            with self.subTest(value=value):
                self.process(self.pipeline(), sealed=value)
                self.assertNotIn("transaction", self.cloud.data_requests[-1])
        for value in ("\x1c", "\x1d", "\x1e", "\x1f", " \x1f ", "​",
                      "﻿"):
            with self.subTest(value=value):
                data = self.process(self.pipeline(), sealed=value)
                sent = self.cloud.data_requests[-1]
                self.assertEqual(value, sent["humanconfidence"])
                self.assertEqual(self.kept_transaction(), sent["transaction"])
                self.assertEqual(
                    "Passive", data.derived.humanconfidencesource.value())

    def test_no_cloud_request_engine_reads_blank_as_no_sealed_result(self):
        for blank in self.BLANK:
            with self.subTest(blank=blank):
                data = self.process(self.no_engine_pipeline(), sealed=blank,
                                    page=None)
                for name in ("humanconfidence", "humanconfidencesource"):
                    self.assertFalse(data.derived.get(name).has_value())

    def test_without_a_sealed_result_the_response_is_read_as_before(self):
        self.cloud.answer = reply({"derived": {
            "humanconfidence": "Low", "humanconfidencesource": "Passive"}})
        data = self.process(self.pipeline(), sealed=None, page=None)
        self.assert_values(data, "Low", "Passive")
        self.assertNotIn("transaction", self.cloud.data_requests[-1])

    # HumanConfidence is only ever High, Medium or Low, the values the
    # property has, whatever text the cloud service returns. Unknown is not
    # one of them.

    OTHER_TEXT = ("hc1.eyJ2IjoxfQ.c2VhbGVk", "high", "", 3, "Unknown")

    def test_a_sealed_request_gives_medium_for_any_other_text(self):
        for value in self.OTHER_TEXT:
            for page, message in ((True, VALUE_NOT_KNOWN),
                                  (None, NO_TRANSACTION)):
                with self.subTest(value=value, page=page):
                    self.cloud.answer = reply({"derived": {
                        "humanconfidence": value,
                        "humanconfidencesource": "Passive"}})
                    data = self.process(self.pipeline(), page=page)
                    self.assert_not_redeemed(data, message)
                    self.assertEqual({}, dict(data.errors))

    def test_without_a_sealed_result_other_text_gives_no_value(self):
        for value in self.OTHER_TEXT + (None,):
            with self.subTest(value=value):
                self.cloud.answer = reply({"derived": {
                    "humanconfidence": value,
                    "humanconfidencesource": "Passive"}})
                data = self.process(self.pipeline(), sealed=None, page=None)
                read = data.derived.humanconfidence
                self.assertFalse(read.has_value())
                with self.assertRaises(Exception) as missing:
                    data.derived.missing_property_service.check(
                        "humanconfidence", data.derived.flow_element)
                self.assertEqual(
                    str(missing.exception), read.no_value_message())
                self.assertEqual(
                    "Passive", data.derived.humanconfidencesource.value())
                self.assertEqual({}, dict(data.errors))

    def test_without_a_sealed_result_each_value_is_read_unchanged(self):
        for value in ("High", "Medium", "Low"):
            with self.subTest(value=value):
                self.cloud.answer = reply({"derived": {
                    "humanconfidence": value,
                    "humanconfidencesource": "Passive"}})
                data = self.process(self.pipeline(), sealed=None, page=None)
                self.assert_values(data, value, "Passive")
                self.assertEqual({}, dict(data.errors))

    def test_a_credential_without_the_property_gives_its_reason(self):
        reason = "The resource key does not include this property."
        self.cloud.answer = reply({"derived": {
            "humanconfidence": None, "humanconfidencenullreason": reason,
            "humanconfidencesource": None,
            "humanconfidencesourcenullreason": reason}})
        data = self.process(self.pipeline(), sealed=None, page=None)
        for name in ("humanconfidence", "humanconfidencesource"):
            value = data.derived.get(name)
            self.assertFalse(value.has_value())
            self.assertEqual(reason, value.no_value_message())

    # The transactions.

    def test_each_page_gets_a_new_transaction_used_once(self):
        first, second = self.transactions.issue(), self.transactions.issue()
        self.assertNotEqual(first.id, second.id)
        self.assertNotEqual(first.script_url(API, RESOURCE),
                            second.script_url(API, RESOURCE))
        self.assertIsNotNone(self.transactions._take(first.id))
        self.assertIsNone(self.transactions._take(first.id))
        self.assertTrue(first.script_url(API, RESOURCE).startswith(
            API + RESOURCE + ".js?transaction="))

    def test_the_consumer_has_no_accessor_for_a_transaction(self):
        engine = self.pipeline().get_element("cloud")
        for store in (self.transactions, engine.human_confidence_transactions,
                      HumanConfidenceTransactions()):
            with self.subTest(store=store):
                public = [name for name in dir(store)
                          if not name.startswith("_")
                          and callable(getattr(store, name))]
                self.assertEqual(["issue"], public)

    def test_an_old_or_pushed_out_transaction_is_dropped(self):
        transactions = HumanConfidenceTransactions(lifetime_seconds=0)
        self.assertIsNone(transactions._take(transactions.issue().id))
        transactions = HumanConfidenceTransactions(capacity=1)
        first = transactions.issue()
        transactions.issue()
        self.assertIsNone(transactions._take(first.id))


if __name__ == "__main__":
    unittest.main()
