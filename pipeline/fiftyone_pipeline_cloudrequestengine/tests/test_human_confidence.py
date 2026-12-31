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
import logging
import time
import unittest
import urllib.parse
import uuid
import warnings
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests
from flask import Flask, request

from fiftyone_pipeline_cloudrequestengine import humanconfidence
from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_cloudrequestengine.constants import Constants
from fiftyone_pipeline_cloudrequestengine.humanconfidence import \
    DerivedCloud, HumanConfidenceTransactions
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_core.web import javascript_response, json_response
from fiftyone_pipeline_engines.basic_dictionary_cache import \
    BasicDictionaryCache
from fiftyone_pipeline_engines_fiftyone.share_usage import ShareUsage

from .test_hidden_text import HiddenValues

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


class Failing(FlowElement):
    """An element that fails with an error of its own."""

    def __init__(self):
        super(Failing, self).__init__()
        self.datakey = "another"
        self.text = "no route"

    def process_internal(self, flowdata):
        raise ValueError(self.text)


class HumanConfidenceTests(unittest.TestCase):

    def setUp(self):
        self.cloud = StandIn()
        self.transactions = HumanConfidenceTransactions()

    def pipeline(self, license_key=LICENCE, cache=None, requested=None,
                 derived=None, first=None):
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
        builder = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False,
            "suppress_process_exceptions": True})
        if first is not None:
            builder.add(first)
        pipeline = builder.add(engine).add(derived or DerivedCloud()).build()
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
        # Runs before the close, which would send what is still held.
        self.addCleanup(usage.share_data.clear)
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
        # The store has no transaction for these pages, so the cache is used.
        for number, sealed in enumerate((None, None, "", " ")):
            page = SimpleNamespace(id="no-such-page-" + str(number))
            self.process(pipeline, page=page, sealed=sealed)
        self.assertEqual(1, len(set(key for _, key in cache.calls)))
        self.assertEqual(1, len(self.cloud.data_requests))

    def test_an_engine_that_leaves_the_sealed_result_out_redeems_nothing(self):
        class Own(CloudRequestEngine):
            def get_evidence_key_filter(self):
                return BasicListEvidenceKeyFilter(["header.user-agent"])

        engine = Own({
            "resource_key": RESOURCE, "license_key": LICENCE,
            "http_client": self.cloud, "cloud_endpoint": API,
            "human_confidence_transactions": self.transactions})
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False}) \
            .add(engine).add(DerivedCloud()).build()
        self.addCleanup(pipeline.close)
        data = self.process(pipeline)
        sent = self.cloud.data_requests[-1]
        self.assertNotIn("humanconfidence", sent)
        self.assertNotIn("transaction", sent)
        self.assertNotIn("humanconfidence", sent.get("values", ""))
        self.assertEqual("Medium", data.derived.humanconfidence.value())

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

    def test_values_no_element_accepts_are_hidden(self):
        self.cloud.evidence_keys = ["header.user-agent"]
        self.page = self.transactions.issue()
        kept = self.kept_transaction()
        self.cloud.answer = reply({"errors": [
            "Refused " + SEALED + ", from-a-header, and " + kept + "."]}, 400)
        data = self.process(self.pipeline(), page=self.page,
                            header_transaction="from-a-header")
        self.assertIn(
            "Refused (hidden), (hidden), and (hidden).",
            str(data.errors["cloud"].exception_instance))

    def test_what_replaced_the_key_is_not_searched(self):
        for sealed in ("hidden", "hid", "n)"):
            with self.subTest(sealed=sealed), \
                    warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                self.cloud.answer = reply({
                    "errors": ["Refused " + LICENCE + "."],
                    "warnings": ["Echo " + LICENCE + "."]}, 400)
                data = self.process(self.pipeline(), sealed=sealed)
                self.assertEqual(
                    sealed, self.cloud.data_requests[-1]["humanconfidence"])
                self.assertIn("Refused (hidden).", str(
                    data.errors["cloud"].exception_instance))
                self.assertIn("Echo (hidden).",
                              [str(each.message) for each in caught])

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

    # An error of the site's own HTTP client, or of another element.

    def test_an_error_of_the_sites_client_has_no_value_in_its_message(self):
        class ClientError(Exception):
            """An error as an HTTP library gives one."""

        pipeline = self.pipeline()
        pipeline.log = lambda level, message: None
        page = self.transactions.issue()
        text = "Refused {} {} {}".format(LICENCE, SEALED, page._transaction)
        error = ClientError(text)
        error.status = 503
        error.sent = text
        error.__cause__ = cause = OSError(5, "reset")
        self.cloud.answer = error
        data = self.process(pipeline, page=page)
        kept = data.errors["cloud"].exception_instance
        self.assertIs(error, kept)
        self.assertEqual("Refused (hidden) (hidden) (hidden)", str(kept))
        self.assertEqual((503, text), (kept.status, kept.sent))
        self.assertIs(cause, kept.__cause__)
        self.assertEqual((5, "reset"), cause.args)
        self.assert_not_redeemed(data, REQUEST_FAILED)

    def test_the_text_kept_and_logged_about_an_error_has_no_value(self):
        class Fixed(Exception):
            """An exception whose message can't be changed."""

            def __str__(self):
                return self.text

        class Another(DerivedCloud):
            """A second element that fails with the first one's error, or
            with one that came from it."""

            def process_internal(self, flowdata):
                own = flowdata.errors["cloud"].exception_instance
                if wrapped:
                    raise ValueError("no route") from own
                raise own

        pipeline = self.pipeline(derived=Another())
        logged = []
        pipeline.log = lambda level, message: logged.append(message)
        for kind, wrapped in ((OSError, False), (Fixed, False),
                              (Fixed, True)):
            with self.subTest(kind=kind, wrapped=wrapped):
                logged.clear()
                page = self.transactions.issue()
                script = urllib.parse.urlparse(page.script_url(API, RESOURCE))
                transaction = urllib.parse.parse_qs(
                    script.query)["transaction"][0]
                text = "Refused {} {} {}".format(LICENCE, SEALED, transaction)
                error = kind(text)
                error.text = text
                error.__cause__ = ValueError(text)
                self.cloud.answer = error
                data = self.process(pipeline, page=page)

                kept = [data.errors["cloud"], data.errors["derived"]]
                self.assertIs(error, kept[0].exception_instance)
                self.assertEqual(
                    not wrapped, kept[1].exception_instance is error)
                entries = [entry for entry in logged if "Refused" in entry]
                self.assertEqual(2, len(entries))
                for shown in entries + [
                        one.exception_traceback for one in kept]:
                    self.assertIn("Refused (hidden) (hidden) (hidden)", shown)
                    for value in (LICENCE, SEALED, transaction):
                        self.assertNotIn(value, shown)

    def test_another_elements_error_is_logged_without_the_values(self):
        class Another(FlowElement):
            """An element that fails with an error of its own."""

            def __init__(self):
                super().__init__()
                self.datakey = "another"

            def process_internal(self, flowdata):
                raise ValueError(text)

        for before in (False, True):
            for licence in (LICENCE, None):
                with self.subTest(before=before, licence=licence):
                    # The first comes before the engine's request.
                    pipeline = self.pipeline(
                        license_key=licence,
                        **{"first" if before else "derived": Another()})
                    logged = []
                    pipeline.log = \
                        lambda level, message: logged.append(message)
                    page = self.transactions.issue()
                    transaction = page._transaction
                    text = "no route {} {} {}".format(
                        LICENCE, SEALED, transaction)
                    data = self.process(pipeline, page=page)
                    entries = [one for one in logged if " of another" in one]
                    self.assertEqual(1, len(entries))
                    error = data.errors["another"]
                    for shown in entries + [error.exception_traceback]:
                        self.assertIn("ValueError: no route {} {}".format(
                            "(hidden)" if licence else LICENCE,
                            "(hidden) (hidden)"), shown)
                        self.assertNotIn(SEALED, shown)
                        self.assertNotIn(transaction, shown)
                    self.assertEqual(text, str(error.exception_instance))
                    if before and licence:
                        self.assertEqual(
                            transaction,
                            self.cloud.data_requests[-1]["transaction"])

    def assert_logged_without(self, pipeline, element, *values, **request):
        """Processes a request, and checks that the element's error, whose
        text is the values, is logged and kept with each left out."""
        element.text = " ".join(("no route",) + values)
        logged = []
        pipeline.log = lambda level, message: logged.append(message)
        data = self.process(pipeline, **request)
        entries = [one for one in logged if " of another" in one]
        self.assertEqual(1, len(entries))
        shown = "no route" + " (hidden)" * len(values)
        for text in entries + [data.errors["another"].exception_traceback]:
            self.assertIn("ValueError: " + shown + "\n", text)
            for value in values:
                self.assertNotIn(value, text)
        return data

    def test_a_store_of_the_sites_own_needs_only_issue_and_take(self):
        class Store:
            """Keeps transactions with the two methods the engine calls, and
            gives one that isn't a string."""

            def _take(self, page_id):
                taken.append(page_id)
                return uuid.UUID(int=5) if len(taken) == 1 else None

            def issue(self):
                return kept.issue()

        class Inherited(Store, HumanConfidenceTransactions):
            """The same store as a subclass of the package's own."""

        kept = self.transactions
        class Reads(Store):
            """The same store with the method that takes nothing."""

            def _read(self, page_id):
                return uuid.UUID(int=5)

        for store, place in ((Store(), "derived"), (Inherited(), "derived"),
                             (Reads(), "first"), (Reads(), "derived")):
            with self.subTest(store=type(store), place=place):
                taken = []
                self.transactions = store
                another = Failing()
                self.assert_logged_without(
                    self.pipeline(**{place: another}), another,
                    LICENCE, SEALED, str(uuid.UUID(int=5)))
                self.assertEqual([self.page.id], taken)
                self.assertEqual(
                    uuid.UUID(int=5),
                    self.cloud.data_requests[-1]["transaction"])

    def test_a_store_that_fails_leaves_the_other_values_hidden(self):
        self.transactions = Mock()
        self.transactions._take.side_effect = OSError("no store " + SEALED)
        self.transactions.issue = HumanConfidenceTransactions().issue
        another = Failing()
        data = self.assert_logged_without(
            self.pipeline(first=another), another, LICENCE, SEALED)
        self.assertIn("no store (hidden)",
                      data.errors["cloud"].exception_traceback)
        self.assertEqual([], self.cloud.data_requests)

    def test_a_transaction_logged_first_is_used_once(self):
        another = Failing()
        pipeline = self.pipeline(first=another)
        page = self.transactions.issue()
        self.assert_logged_without(
            pipeline, another, page._transaction, page=page)
        self.assertEqual(page._transaction,
                         self.cloud.data_requests[-1]["transaction"])
        # A second FlowData of the same page has none to redeem with.
        sent = len(self.cloud.data_requests)
        data = self.process(pipeline, page=page)
        self.assert_not_redeemed(data, NO_TRANSACTION)
        for request in self.cloud.data_requests[sent:]:
            self.assertNotIn("transaction", request)

    def test_a_second_try_after_a_failed_discovery_redeems(self):
        request = self.cloud.request

        def discovery_fails(type, url, content, origin):
            if "accessibleProperties" in url or url.endswith("evidencekeys"):
                raise requests.exceptions.ConnectionError("no route")
            return request(type, url, content, origin)

        class OwnIssue(HumanConfidenceTransactions):
            """A subclass that takes as the package's own store does."""

            def issue(self):
                return super().issue()

        for store in (HumanConfidenceTransactions(), OwnIssue(),
                      self.SiteStore()):
            with self.subTest(store=type(store)), warnings.catch_warnings():
                warnings.simplefilter("ignore")
                self.transactions = store
                self.cloud.request = discovery_fails
                self.cloud.data_requests.clear()
                another = Failing()
                pipeline = self.pipeline(first=another)
                page = store.issue()
                data = self.assert_logged_without(
                    pipeline, another, SEALED, page._transaction, page=page)
                self.assertIn("cloud", data.errors)
                self.assertEqual([], self.cloud.data_requests)

                self.cloud.request = request
                data = self.assert_logged_without(
                    pipeline, another, SEALED, page._transaction, page=page)
                self.assert_values(data, "High", "Passive")
                self.assertEqual(page._transaction,
                                 self.cloud.data_requests[-1]["transaction"])

                # Redeemed once, so a third try has none.
                data = self.process(pipeline, page=page)
                self.assert_not_redeemed(data, NO_TRANSACTION)

    def test_a_short_value_is_left_out(self):
        # The specification gives no shortest length.
        for request in ({"sealed": "o"},
                        {"sealed": None, "query_challenge": "O"}):
            with self.subTest(request=request):
                self.cloud.answer = error = OSError("no route")
                pipeline = self.pipeline()
                logged = []
                pipeline.log = lambda level, message: logged.append(message)
                data = self.process(pipeline, **request)
                self.assertIs(error, data.errors["cloud"].exception_instance)
                self.assertEqual("n(hidden) r(hidden)ute", str(error))
                entries = [one for one in logged if " of cloud. " in one]
                self.assertEqual(1, len(entries))
                self.assertIn("n(hidden) r(hidden)ute", entries[0])

    def test_a_response_that_cannot_be_read_has_no_value_in_its_error(self):
        class Unreadable:
            """A response whose text, address, or status fails to be read."""

            headers = {}

            def __init__(self, failing):
                self.failing = failing

            def read(self, name):
                if name == self.failing:
                    raise error
                return 200 if name == "status_code" else ""

            status_code = property(lambda self: self.read("status_code"))
            text = property(lambda self: self.read("text"))
            url = property(lambda self: self.read("url"))

        for failing in ("text", "url", "status_code"):
            with self.subTest(failing=failing):
                page = self.transactions.issue()
                error = OSError(" ".join(
                    ("cannot read", LICENCE, SEALED, page._transaction)))
                self.cloud.answer = Unreadable(failing)
                data = self.process(self.pipeline(), page=page)
                self.assertIs(error, data.errors["cloud"].exception_instance)
                self.assertEqual(
                    "cannot read (hidden) (hidden) (hidden)", str(error))

    def test_the_key_is_left_out_where_the_other_values_fail(self):
        another = Failing()
        pipeline = self.pipeline(first=another)
        with patch.object(humanconfidence, "values_to_hide",
                          side_effect=ValueError("no")):
            self.assert_logged_without(pipeline, another, LICENCE)

    def engines_pipeline(self, keys, another=None, place=0, stores=None):
        """A Pipeline of an engine for each License Key, each with its own
        store of transactions where they are given, and with another element
        at the place given."""
        elements = [CloudRequestEngine({
            "resource_key": RESOURCE, "license_key": key,
            "http_client": self.cloud, "cloud_endpoint": API,
            "human_confidence_transactions": store})
            for key, store in zip(keys, stores or [None] * len(keys))]
        if another is not None:
            elements.insert(place, another)
        builder = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False,
            "suppress_process_exceptions": True})
        for each in elements:
            builder.add(each)
        pipeline = builder.build()
        self.addCleanup(pipeline.close)
        return pipeline

    # A transaction, and requests that hold two characters of it.
    KEPT = "Q7Zx9Wk4Vb2Jm8"
    PIECES = ({"query_transaction": "Zx"}, {"cookie_challenge": "b2"},
              {"query_transaction": "Zx", "cookie_challenge": "b2"})

    class SiteStore(HumanConfidenceTransactions):
        """A store whose _take isn't the package's."""

        def _take(self, page_id):
            self.taken = getattr(self, "taken", 0) + 1
            return super()._take(page_id)

    def page_of(self, store):
        """A page of the store given, whose transaction is KEPT."""
        with patch.object(humanconfidence.secrets, "token_urlsafe",
                          side_effect=["page-id", self.KEPT]):
            return store.issue()

    def two_stores(self):
        """Two stores of each kind, a page of one of them, the pieces its
        request holds, and a name for the case."""
        for kind in (HumanConfidenceTransactions, self.SiteStore):
            for owner in (0, 1):
                for pieces in self.PIECES:
                    stores = kind(), kind()
                    yield (stores, self.page_of(stores[owner]), pieces,
                           (kind.__name__, owner, *pieces))

    def test_a_transaction_another_engine_keeps_is_left_out_whole(self):
        for place in (0, 1, 2):
            for stores, page, pieces, name in self.two_stores():
                with self.subTest(place=place, name=name):
                    another = Failing()
                    self.cloud.data_requests.clear()
                    self.assert_logged_without(
                        self.engines_pipeline(
                            (LICENCE, "SECONDKEY"), another, place, stores),
                        another, self.KEPT, page=page, **pieces)
                    # The engine that keeps it still redeems with it, once.
                    sent = [request.get("transaction")
                            for request in self.cloud.data_requests]
                    self.assertEqual(1, sent.count(self.KEPT))

    def test_an_error_of_an_engine_has_no_transaction_of_another(self):
        text = "Refused " + self.KEPT
        for make in (OSError, lambda text: reply({"errors": [text]}, 400)):
            for stores, page, pieces, name in self.two_stores():
                self.cloud.answer = answer = make(text)
                with self.subTest(answer=type(answer), name=name):
                    data = self.process(self.engines_pipeline(
                        (LICENCE, "SECONDKEY"), stores=stores), page=page,
                        **pieces)
                    message = str(data.errors["cloud"].exception_instance)
                    self.assertIn("Refused (hidden)", message)
                    self.assertNotIn("Wk4", message)

    def test_a_warning_has_no_transaction_of_another_engine(self):
        for stores, page, pieces, name in self.two_stores():
            with self.subTest(name=name):
                texts = self.conflict_warnings(lambda: self.process(
                    self.engines_pipeline(
                        (LICENCE, "SECONDKEY"), stores=stores), page=page,
                    server_x=self.KEPT, header_x=self.KEPT, **pieces))
                self.assertEqual(
                    ["WARNING: 'header.x' evidence conflicts with server.x"]
                    * 2, texts)

    def test_a_kept_transaction_is_left_out_with_no_sealed_result(self):
        another = Failing()
        for place in ("first", "derived"):
            with self.subTest(place=place):
                pipeline = self.pipeline(**{place: another})
                page = self.page_of(self.transactions)
                texts = self.conflict_warnings(
                    lambda: self.assert_logged_without(
                        pipeline, another, self.KEPT, page=page, sealed=None,
                        server_x=self.KEPT, header_x=self.KEPT))
                self.assertEqual(1, len(texts))
                self.assertNotIn(self.KEPT, texts[0])
                # It is still kept, so the page's sealed result redeems.
                self.process(pipeline, page=page)
                self.assertEqual(
                    self.KEPT, self.cloud.data_requests[-1]["transaction"])

    def test_get_content_alone_leaves_out_the_kept_transaction(self):
        for store in (HumanConfidenceTransactions(), self.SiteStore()):
            with self.subTest(store=type(store)):
                self.transactions = store
                pipeline = self.pipeline()
                page = self.page_of(store)
                data = pipeline.create_flowdata()
                for key, value in (("query.humanconfidence", SEALED),
                                   ("query.humanconfidencepage", page.id),
                                   ("server.x", self.KEPT),
                                   ("header.x", self.KEPT)):
                    data.evidence.add(key, value)
                texts = self.conflict_warnings(
                    lambda: pipeline.get_element("cloud").get_content(data))
                self.assertEqual(1, len(texts))
                self.assertNotIn(self.KEPT, texts[0])
                # It is read from the store and stays there.
                self.assertEqual(0, getattr(store, "taken", 0))
                self.assertEqual(self.KEPT, store._take(page.id))

    def test_a_store_with_no_read_of_its_own_is_warned_of_once(self):
        class TakesOnly:
            """A store of the site's own with the two methods it must have."""

            def __init__(self):
                self.taken = []

            def issue(self):
                return HumanConfidenceTransactions().issue()

            def _take(self, page_id):
                self.taken.append(page_id)
                return "kept-elsewhere-5"

        class Reads(TakesOnly):
            """The same store with the method that takes nothing."""

            def _read(self, page_id):
                return "kept-elsewhere-5"

        class Inherits(TakesOnly, HumanConfidenceTransactions):
            """One that takes for itself and reads as the package's does."""

        class Issues(HumanConfidenceTransactions):
            """One that takes and reads as the package's own does."""

            def issue(self):
                return super().issue()

        class Unreadable(TakesOnly):
            """One whose _read can't be looked up."""

            _read = property(lambda self: 1 / 0)

        for store, warned in ((TakesOnly(), 1), (Unreadable(), 1),
                              (Inherits(), 1), (self.SiteStore(), 1),
                              (Reads(), 0),
                              (Issues(), 0),
                              (HumanConfidenceTransactions(), 0), (None, 0)):
            with self.subTest(store=type(store)), self.assertLogs(
                    "fiftyone_pipeline_cloudrequestengine") as logs:
                # assertLogs needs one entry.
                logging.getLogger("fiftyone_pipeline_cloudrequestengine"
                                  ).warning("first")
                self.transactions = store
                pipeline = self.pipeline()
                if store is not None:
                    self.process(pipeline)
                self.assertEqual(
                    [Constants.MESSAGE_STORE_WITH_NO_READ] * warned,
                    [each.getMessage() for each in logs.records[1:]])

        # Without it, the request still redeems once.
        self.transactions = store = TakesOnly()
        self.cloud.data_requests.clear()
        another = Failing()
        self.assert_logged_without(
            self.pipeline(first=another), another, LICENCE, SEALED)
        self.assertEqual([self.page.id], store.taken)
        self.assertEqual(
            ["kept-elsewhere-5"],
            [sent["transaction"] for sent in self.cloud.data_requests])

    def test_a_store_is_asked_to_take_only_to_redeem(self):
        class NoRead(self.SiteStore):
            """A store with the two methods it must have."""

            _read = None

        for kind in (self.SiteStore, NoRead):
            for sealed in (None, SEALED):
                with self.subTest(kind=kind, sealed=sealed):
                    self.transactions = store = kind()
                    engine = self.pipeline().get_element("cloud")
                    data = engine.pipelines[0].create_flowdata()
                    data.evidence.add("query.humanconfidencepage",
                                      store.issue().id)
                    if sealed is not None:
                        data.evidence.add("query.humanconfidence", sealed)
                    engine.error_log_text("no route", data, None)
                    self.conflict_warnings(lambda: engine.get_content(data))
                    self.assertEqual(0, getattr(store, "taken", 0))
                    self.assertIsNotNone(engine._transaction_of(data))
                    self.assertEqual(1, store.taken)

    def test_one_letter_values_are_hidden_in_a_text(self):
        pipeline = self.pipeline()
        data = pipeline.create_flowdata()
        for prefix in ("query", "header", "cookie"):
            for name in ("humanconfidence", "transaction", "challenge"):
                data.evidence.add(prefix + "." + name, "a")
        run = "a" * 50
        self.assertEqual(
            "(hidden)\\%+(hidden)",
            pipeline.get_element("cloud").error_log_text(
                run + "\\%+" + run, data, None))

    def test_a_null_reason_has_no_value_the_request_sent(self):
        page = self.page_of(self.transactions)
        text = ('{"derived": {"humanconfidence": "High", "n": 51.50,\n'
                ' "humanconfidencesource" : null, "a": ["%s", "%s"],\n'
                ' "humanconfidencesourcenullreason" : "No \\u00e9 %s, %s.",\n'
                ' "bnullreason": null, "c": "%s", "d": ":", "e": "%s"}}')
        values = (SEALED, self.KEPT)
        self.cloud.answer = reply(text % (values * 3))
        data = self.process(self.pipeline(), page=page)
        reason = ("(hidden)", "(hidden)")
        self.assertEqual(
            json.loads(text % (values + reason + values)),
            json.loads(data.get("cloud").get("cloud")))
        self.assertIn('"n": 51.50,\n', data.get("cloud").get("cloud"))
        self.assertEqual(
            "No \u00e9 (hidden), (hidden).",
            data.derived.humanconfidencesource.no_value_message())

    def test_a_null_reason_leaves_out_what_a_log_entry_does(self):
        # Nothing is redeemed in any of these requests.
        text = ('{"derived": {"humanconfidence": null, "a": "%s and other", '
                '"humanconfidencenullreason": "No %s and other."}}')
        page = self.page_of(self.transactions)
        for name, value, request in (
                ("transaction", "from-the-request",
                 {"query_transaction": "from-the-request"}),
                ("challenge", "from-the-request",
                 {"cookie_challenge": "from-the-request"}),
                ("kept for the page", self.KEPT, {"page": page}),
                ("sealed result", SEALED, {"sealed": SEALED})):
            with self.subTest(name):
                self.cloud.answer = reply(text % (value, value))
                data = self.process(self.pipeline(), **{
                    "sealed": None, "page": None, **request})
                self.assertEqual(text % (value, "(hidden)"),
                                 data.get("cloud").get("cloud"))
                self.assertNotIn("cloud", data.errors)

    def test_an_answer_whose_null_reasons_cannot_be_read_is_not_given(self):
        with patch.object(HiddenValues, "hide_in_null_reasons",
                          side_effect=ValueError("no " + SEALED)):
            data = self.process(self.pipeline())
        error = data.errors["cloud"].exception_instance
        self.assertEqual("no (hidden)", str(error))
        self.assertNotIn("cloud", data.data)

    def test_a_request_with_a_value_to_leave_out_skips_the_cache(self):
        value = self.KEPT
        text = ('{"derived": {"humanconfidence": null, '
                '"humanconfidencenullreason": "No %s."}}')
        self.cloud.answer = reply(text % value)
        for name in ("query_transaction", "cookie_challenge",
                     "header_humanconfidence", "query_humanconfidence",
                     "page"):
            for first in (True, False):
                with self.subTest(name, first=first):
                    self.transactions = HumanConfidenceTransactions()
                    given = {name: self.page_of(self.transactions)
                             if name == "page" else value}
                    cache = RecordingCache()
                    pipeline = self.pipeline(cache=cache)
                    self.cloud.data_requests.clear()

                    def ask(**request):
                        data = self.process(pipeline, **{
                            "sealed": None, "page": None, **request})
                        self.assertEqual({}, dict(data.errors))
                        return data.get("cloud").get("cloud")

                    def ask_with():
                        calls = len(cache.calls)
                        self.assertEqual(text % "(hidden)", ask(**given))
                        self.assertEqual(calls, len(cache.calls))

                    if first:
                        ask_with()
                    # A request with none is stored, and served, as it came.
                    self.assertEqual([text % value] * 2, [ask(), ask()])
                    self.assertEqual(
                        ["get", "set", "get"], [call for call, _ in cache.calls])
                    ask_with()
                    self.assertEqual(text % value, ask())
                    self.assertEqual(2 + first, len(self.cloud.data_requests))

    def test_a_null_reason_with_no_value_to_hide_is_kept_as_it_came(self):
        text = ('{"derived": {"humanconfidence": "Medium",'
                ' "humanconfidencesource": null, '
                '"humanconfidencesourcenullreason": "No \\u0076alue: ' +
                EXPIRED_REASON[10:] + '"}}')
        self.cloud.answer = reply(text)
        data = self.process(self.pipeline())
        self.assertEqual(text, data.get("cloud").get("cloud"))
        self.assertEqual(
            EXPIRED_REASON,
            data.derived.humanconfidencesource.no_value_message())

    def test_a_store_of_the_sites_own_keeps_it_with_no_sealed_result(self):
        self.transactions = store = self.SiteStore()
        another = Failing()
        page = store.issue()
        self.assert_logged_without(
            self.pipeline(first=another), another, page=page, sealed=None)
        self.assertEqual(0, getattr(store, "taken", 0))

    def test_an_error_of_an_engine_has_no_key_of_another(self):
        # The transaction is one character of the second key.
        keys = ("FIRSTKEYAB", "SECONDKEY7")
        text = "Refused FIRSTKEYAB SECONDKEY7 7"
        for order in (keys, keys[::-1]):
            for answer in (OSError(text), reply({"errors": [text]}, 400)):
                with self.subTest(order=order, answer=type(answer)):
                    self.cloud.answer = answer
                    data = self.process(
                        self.engines_pipeline(order), sealed=None, page=None,
                        query_transaction="7")
                    error = data.errors["cloud"].exception_instance
                    if isinstance(answer, OSError):
                        self.assertIs(answer, error)
                    self.assertIn(
                        "Refused (hidden) (hidden) (hidden)", str(error))

    def test_an_engine_whose_key_cannot_be_read_leaves_the_rest_hidden(self):
        class Unreadable(CloudRequestEngine):
            """An engine that gives no License Key and changes no text."""

            license_key = property(lambda self: self.missing)

            def process_internal(self, flowdata):
                pass

            def error_log_text(self, text, flowdata, error):
                return text

        for place in (0, 1):
            with self.subTest(place=place):
                another = Failing()
                pipeline = self.engines_pipeline(
                    (LICENCE, "SECONDKEY"), another)
                engines = [each for each in pipeline.flow_elements
                           if isinstance(each, CloudRequestEngine)]
                engines[place].__class__ = Unreadable
                self.assert_logged_without(
                    pipeline, another, (LICENCE, "SECONDKEY")[1 - place],
                    SEALED, "from-the-request",
                    query_transaction="from-the-request")

    def test_the_key_of_every_engine_is_found_before_a_value(self):
        # The transaction is one character of the second key.
        keys = ("FIRSTKEYAB", "SECONDKEY7,THIRDKEY7")
        for order in (keys, keys[::-1]):
            for place in (0, 2):
                with self.subTest(order=order, place=place):
                    another = Failing()
                    pipeline = self.engines_pipeline(order, another, place)
                    self.assert_logged_without(
                        pipeline, another, "FIRSTKEYAB", "SECONDKEY7",
                        "THIRDKEY7", sealed=None, page=None,
                        query_transaction="7")

    def test_a_warning_of_an_evidence_conflict_has_no_value(self):
        names = ("humanconfidence", "Transaction", "CHALLENGE")
        for name in names:
            for processing in (True, False):
                with self.subTest(name=name, processing=processing), \
                        warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always")
                    pipeline = self.pipeline()
                    given = {"server." + name: "first-value",
                             "header." + name: "second-value"}
                    if processing:
                        self.process(pipeline, sealed=None, page=None, **{
                            key.replace(".", "_"): value
                            for key, value in given.items()})
                    else:
                        data = pipeline.create_flowdata()
                        for key, value in given.items():
                            data.evidence.add(key, value)
                        pipeline.get_element("cloud").get_content(data)
                    texts = [str(one.message) for one in caught
                             if "conflicts with" in str(one.message)]
                    # A sealed result under these keys is never sent.
                    self.assertEqual(
                        int(not processing or name != names[0]), len(texts))
                    for text in texts:
                        self.assertEqual(
                            "WARNING: 'header.{0}' evidence conflicts with "
                            "server.{0}".format(name), text)

    def conflict_warnings(self, work):
        """The texts of the evidence conflict warnings the work gives."""
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            work()
        return [str(one.message) for one in caught
                if "conflicts with" in str(one.message)]

    def test_a_value_under_another_key_too_is_left_out_of_a_warning(self):
        kept = self.transactions.issue()
        given = "from-the-request"
        for name, value, request in (
                ("sealed, sent", SEALED, {}),
                ("sealed, not sent", SEALED, {"page": None}),
                ("transaction", given, {"query_transaction": given}),
                ("transaction, not sealed", given,
                 {"query_transaction": given, "sealed": None}),
                ("challenge", given, {"cookie_Challenge": given}),
                ("kept for the page", kept._transaction, {"page": kept})):
            with self.subTest(name=name):
                pipeline = self.pipeline()
                texts = self.conflict_warnings(lambda: self.process(
                    pipeline, server_x=value, header_x=value, **request))
                self.assertEqual(
                    ["WARNING: 'header.x' evidence conflicts with server.x"], texts)
                self.assertEqual(
                    name != "sealed, not sent",
                    "transaction" in self.cloud.data_requests[-1])

    def test_a_warning_of_an_evidence_conflict_lists_the_keys_of_that_name(self):
        texts = self.conflict_warnings(lambda: self.process(
            self.pipeline(), sealed=None, page=None, **{
                "server_x": "first", "header_X": "second",
                "server_x-other": "third", "header_max": "fourth"}))
        self.assertEqual(
            ["WARNING: 'header.X' evidence conflicts with server.x"], texts)

    def test_a_transaction_in_a_name_is_left_out_of_a_warning(self):
        given = "from-the-request"
        texts = self.conflict_warnings(lambda: self.process(
            self.pipeline(), query_transaction=given,
            **{"server_x-" + given: "first", "header_x-" + given: "second"}))
        self.assertEqual(
            ["WARNING: 'header.x-(hidden)' evidence conflicts with "
             "server.x-(hidden)"], texts)

    def test_a_value_get_content_leaves_out_is_left_out_of_a_warning(self):
        pipeline = self.pipeline()
        data = pipeline.create_flowdata()
        for key in ("query.humanconfidence", "server.x", "header.x"):
            data.evidence.add(key, SEALED)
        engine = pipeline.get_element("cloud")
        texts = self.conflict_warnings(
            lambda: engine.get_content(data, {"humanconfidence"}))
        self.assertEqual(1, len(texts))
        self.assertNotIn(SEALED, texts[0])
        # Nothing of this request is looked for once it is done.
        self.assertEqual(SEALED, engine.masked(SEALED))

    def test_add_query_data_alone_gives_a_warning_without_the_values(self):
        engine = self.pipeline().get_element("cloud")
        evidence = {"header.transaction": SEALED, "cookie.transaction": SEALED}
        texts = self.conflict_warnings(lambda: engine.add_query_data(
            {"transaction": SEALED}, evidence, dict(list(
                evidence.items())[:1])))
        self.assertEqual(1, len(texts))
        self.assertNotIn(SEALED, texts[0])

    def test_a_warning_has_no_key_of_another_engine(self):
        value = "FIRSTKEYAB-SECONDKEY7"
        for order in (("FIRSTKEYAB", "SECONDKEY7"),
                      ("SECONDKEY7", "FIRSTKEYAB")):
            with self.subTest(order=order):
                pipeline = self.engines_pipeline(order)
                texts = self.conflict_warnings(lambda: self.process(
                    pipeline, sealed=None, page=None, server_x=value,
                    header_x=value, query_transaction="7"))
                self.assertEqual(
                    ["WARNING: 'header.x' evidence conflicts with server.x"]
                    * 2, texts)

    def test_the_evidence_is_left_out_where_the_engine_keeps_nothing(self):
        another = Failing()
        pipeline = self.pipeline(first=another)
        engine = pipeline.get_element("cloud")
        with patch.object(engine, "_kept_for", side_effect=ValueError("no")):
            self.assert_logged_without(
                pipeline, another, LICENCE, SEALED, "from-the-request",
                query_transaction="from-the-request")

    def test_a_sealed_result_with_space_around_it_is_left_out(self):
        for place in ("first", "derived"):
            with self.subTest(place=place):
                another = Failing()
                self.assert_logged_without(
                    self.pipeline(**{place: another}), another, SEALED,
                    sealed=" " + SEALED + "\t")

    def test_a_value_with_no_text_leaves_the_others_hidden(self):
        class NoText:
            """A value that can't be written as text."""

            def __str__(self):
                raise ValueError("no text")

        for key in ("header_transaction", "query_challenge"):
            for place in ("first", "derived"):
                with self.subTest(key=key, place=place):
                    another = Failing()
                    page = self.transactions.issue()
                    self.assert_logged_without(
                        self.pipeline(**{place: another}), another,
                        LICENCE, SEALED, page._transaction,
                        "from-the-request", page=page,
                        **{key: NoText(),
                           "cookie_transaction": "from-the-request"})
        # The sealed result itself has no text.
        another = Failing()
        self.assert_logged_without(
            self.pipeline(first=another), another,
            LICENCE, "from-the-request", sealed=NoText(),
            cookie_transaction="from-the-request")

    def test_a_transaction_read_for_a_log_entry_stays_left_out(self):
        # Another FlowData of the page takes it between two log entries.
        pipeline = self.pipeline()
        engine = pipeline.get_element("cloud")
        page = self.transactions.issue()
        first, second = pipeline.create_flowdata(), pipeline.create_flowdata()
        for data in (first, second):
            data.evidence.add("query.humanconfidence", SEALED)
            data.evidence.add("query.humanconfidencepage", page.id)
        text = "no route " + page._transaction
        for _ in range(2):
            self.assertEqual("no route (hidden)",
                             engine.error_log_text(text, first, None))
            engine._transaction_of(second)
        self.assertIsNone(engine._transaction_of(first))

    def test_a_transaction_is_taken_once_by_many_threads(self):
        class Slow(HumanConfidenceTransactions):
            """Lets the other threads in while it takes."""

            def _take(self, page_id):
                taken.append(page_id)
                time.sleep(0.05)
                return super()._take(page_id)

        def given_to(flowdatas):
            engine = pipeline.get_element("cloud")
            taken.clear()
            page = self.transactions.issue()
            for data in set(flowdatas):
                data.evidence.add("query.humanconfidence", SEALED)
                data.evidence.add("query.humanconfidencepage", page.id)
            with ThreadPoolExecutor(len(flowdatas)) as threads:
                return page._transaction, list(
                    threads.map(engine._transaction_of, flowdatas))

        taken = []
        for store in (Slow(), HumanConfidenceTransactions()):
            with self.subTest(store=type(store)):
                self.transactions = store
                pipeline = self.pipeline()
                # One FlowData on every thread: each is given it.
                wanted, given = given_to([pipeline.create_flowdata()] * 8)
                self.assertEqual([wanted] * 8, given)
                self.assertEqual(int(isinstance(store, Slow)), len(taken))
                # A FlowData for each thread, of one page: one is given it.
                wanted, given = given_to(
                    [pipeline.create_flowdata() for _ in range(8)])
                self.assertEqual(1, given.count(wanted))
                self.assertEqual(7, given.count(None))

    def test_a_transaction_the_request_came_with_is_left_out(self):
        for key in ("query.transaction", "header.Transaction",
                    "cookie.CHALLENGE", "query.challenge", "transaction"):
            for place in ("first", "derived"):
                for sealed in (SEALED, None):
                    with self.subTest(key=key, place=place, sealed=sealed):
                        another = Failing()
                        self.assert_logged_without(
                            self.pipeline(**{place: another}), another,
                            LICENCE, "from-the-request", sealed=sealed,
                            **{key.replace(".", "_"): "from-the-request"})

    def test_a_refusal_of_a_request_with_its_own_transaction_hides_it(self):
        self.cloud.answer = reply(
            {"errors": ["Refused from-the-request"]}, 400)
        data = self.process(self.pipeline(), sealed=None, page=None,
                            query_transaction="from-the-request")
        self.assertIn("Refused (hidden)",
                      str(data.errors["cloud"].exception_instance))

    def test_the_transaction_is_left_out_where_no_request_is_made(self):
        # With no License Key, and while discovery still fails.
        request = self.cloud.request

        def discovery_fails(type, url, content, origin):
            if "accessibleProperties" in url or url.endswith("evidencekeys"):
                raise requests.exceptions.ConnectionError("no route")
            return request(type, url, content, origin)

        for licence, send in ((None, request), (LICENCE, discovery_fails)):
            for place in ("first", "derived"):
                with self.subTest(licence=licence, place=place), \
                        warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    self.cloud.request = send
                    sent = len(self.cloud.data_requests)
                    another = Failing()
                    page = self.transactions.issue()
                    self.assert_logged_without(
                        self.pipeline(license_key=licence,
                                      **{place: another}),
                        another, SEALED, page._transaction, page=page)
                    for made in self.cloud.data_requests[sent:]:
                        self.assertNotIn("transaction", made)

    def test_another_element_with_the_engines_key_changes_nothing(self):
        class Cloud(FlowElement):
            """An element with the engine's data key that isn't one."""

            def __init__(self):
                super().__init__()
                self.datakey = "cloud"

            def process_internal(self, flowdata):
                pass

        class Derived(DerivedCloud):
            """Takes nothing from the element before it."""

            def on_registration(self, pipeline):
                pass

        another = Failing()
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False,
            "suppress_process_exceptions": True}).add(another).add(
                Cloud()).add(Derived()).build()
        self.addCleanup(pipeline.close)
        self.assert_logged_without(pipeline, another, SEALED)

    def test_no_cloud_request_engine_logs_no_sealed_result(self):
        for keys in ({}, {"header_humanconfidence": "another-sealed-result",
                          "query_Transaction": "from-the-request"}):
            for before in (True, False):
                with self.subTest(keys=keys, before=before):
                    another = Failing()
                    elements = [another, DerivedCloud()]
                    builder = PipelineBuilder({
                        "add_javascript_builder": False,
                        "use_setheader_properties": False,
                        "suppress_process_exceptions": True})
                    for each in elements if before else elements[::-1]:
                        builder.add(each)
                    pipeline = builder.build()
                    self.addCleanup(pipeline.close)
                    data = self.assert_logged_without(
                        pipeline, another, SEALED, *keys.values(), **keys)
                    self.assert_not_redeemed(data, NOTHING_REDEEMS)

    def test_an_error_raised_from_none_has_no_value_in_its_log(self):
        class Another(DerivedCloud):
            """An element that raises its own error in place of another."""

            def process_internal(self, flowdata):
                try:
                    raise flowdata.errors["cloud"].exception_instance
                except Exception:
                    raise ValueError("no route " + SEALED) from None

        pipeline = self.pipeline(license_key=LICENCE, derived=Another())
        logged = []
        pipeline.log = lambda level, message: logged.append(message)
        self.cloud.answer = reply({"errors": ["Refused"]}, 400)
        self.process(pipeline)
        entries = [one for one in logged if " of derived" in one]
        self.assertEqual(1, len(entries))
        self.assertIn("ValueError: no route (hidden)", entries[0])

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
