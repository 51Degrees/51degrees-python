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
A cache never stores or serves a Cloud Request Engine response made for one
visitor. That is a response holding a 51Did, being a top-level member named
fodid in any case, a sealed Human Confidence result, or a browser test, and a
response to a request carrying a session id, a sequence, a JA4, HTTP/2
settings, a transaction, or a challenge, under any prefix in any letter case, or
to one with a transaction kept for its page. The cache key holds
every query and cookie value whose name starts 51D_, so two requests that
differ only in one share no answer.
"""

import json
import warnings

from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_cloudrequestengine.constants import Constants
from fiftyone_pipeline_core.constants import Constants as CoreConstants
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines.aspectdata_dictionary import \
    AspectDataDictionary
from fiftyone_pipeline_engines.basic_dictionary_cache import \
    BasicDictionaryCache

from .classes.cloudrequestengine_testbase import CloudRequestEngineTestsBase
from .classes.mockrequestclient import MockRequestClient

# A sealed result is text the browser can't read. Any text that is not blank
# and is none of High, Medium or Low, letter case ignored, is one.
SEALED = "3z|q7Lx0aB-mN2vR8sT4uW6yZ1cE5gI9kO"

# The browser tests' script the page runs.
SCRIPT = "(function(){/* the browser tests */})();"

# The values that make a request one made for one visitor, by the name the
# cloud service gets each under. The service lists none of them among its
# evidence keys, so a request carrying one has the same cache key as one
# carrying only the User-Agent.
PER_VISITOR_VALUES = {
    "session-id": "6f0c1a52-3d4e-4b8a-9c27-5e1f0a3b7d64",
    "sequence": "2",
    "ja4": "t13d1516h2_8daaf6152771_02713d6af862",
    "h2": "1:65536;2:0;4:6291456;6:262144|15663105|0|m,a,s,p",
}


def human_confidence(value, source):
    """A response holding HumanConfidence and HumanConfidenceSource under
    derived, where source None leaves HumanConfidenceSource out."""

    derived = {"humanconfidence": value}
    if source is not None:
        derived["humanconfidencesource"] = source
    return {"device": {"ismobile": True}, "derived": derived}


class CountingClient(MockRequestClient):
    """Counts the data requests and answers each with the same text. If
    products are given, they answer the accessible properties request."""

    def __init__(self, answer, products=None):
        super(CountingClient, self).__init__()
        self.answer = answer
        self.products = products
        self.data_requests = 0

    def request(self, type, url, content, originHeader):
        response = super(CountingClient, self).request(
            type, url, content, originHeader)
        if "resource_key.json" in url:
            self.data_requests += 1
            response.text = self.answer
        elif "accessibleProperties" in url and self.products is not None:
            response.text = json.dumps({"Products": self.products})
        return response


class AnswerEchoingClient(MockRequestClient):
    """Answers every data request with the value it carried under one name
    as the device value, and counts them."""

    def __init__(self, name):
        super(AnswerEchoingClient, self).__init__()
        self.name = name
        self.data_requests = 0

    def request(self, type, url, content, originHeader):
        response = super(AnswerEchoingClient, self).request(
            type, url, content, originHeader)
        if "resource_key.json" in url:
            self.data_requests += 1
            response.text = json.dumps(
                {"device": {"value": content.get(self.name)}})
        return response


class AlwaysHitCache(BasicDictionaryCache):
    """Answers every lookup with the one entry it holds, so that a reader
    reaches an entry the engine never stored itself."""

    def __init__(self):
        super(AlwaysHitCache, self).__init__()
        self.entry = None

    def get_cache_value(self, key):
        return self.entry


class ResponseWriter(FlowElement):
    """Shares the data the Cloud Request Engine gives under cloud-response."""

    shared_data_keys = ("cloud-response",)

    def __init__(self):
        super(ResponseWriter, self).__init__()
        self.datakey = "writer"


class TestCloudRequestEngineCache(CloudRequestEngineTestsBase):

    def pipeline_for(self, client, cache):
        """A pipeline holding one Cloud Request Engine with the cache given.
        Gives the engine and the pipeline."""

        engine = CloudRequestEngine({
            "resource_key": "resource_key", "http_client": client})
        engine.set_cache(cache)
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False}).add(engine).build()
        self.addCleanup(pipeline.close)
        return engine, pipeline

    def answer_for(self, pipeline, extra=()):
        """One request through the pipeline, with the evidence in extra
        beside the User-Agent. Gives the response text the request ended
        with."""

        data = pipeline.create_flowdata()
        data.evidence.add("query.User-Agent", "iPhone")
        for key, value in extra:
            data.evidence.add(key, value)
        data.process()
        return data.get("cloud").get("cloud")

    def requests_for(self, answer, products=None):
        """Two requests with the same evidence, through a cache. Gives how
        many reached the cloud service."""

        client = CountingClient(answer, products)
        _, pipeline = self.pipeline_for(client, BasicDictionaryCache())
        for _ in range(2):
            self.assertEqual(answer, self.answer_for(pipeline))
        return client.data_requests

    def found_in_cache(self, entry_text, products=None):
        """One request whose cache answers with an entry holding entry_text,
        where the cloud service answers with something else. Gives the
        response text the request ended with and how many requests reached
        the service."""

        answer = json.dumps({"device": {"ismobile": False}})
        client = CountingClient(answer, products)
        cache = AlwaysHitCache()
        engine, pipeline = self.pipeline_for(client, cache)
        cache.entry = AspectDataDictionary(engine, {"cloud": entry_text})
        return self.answer_for(pipeline), client.data_requests

    def test_an_engine_whose_cache_was_removed_asks_the_service_each_time(
            self):
        answer = json.dumps({"device": {"ismobile": True}})
        client = CountingClient(answer)
        engine, pipeline = self.pipeline_for(client, BasicDictionaryCache())
        engine.set_cache(None)
        for _ in range(2):
            self.assertEqual(answer, self.answer_for(pipeline))
            self.assertEqual(answer, self.answer_for(
                pipeline, [("query.ja4", PER_VISITOR_VALUES["ja4"])]))
        self.assertEqual(4, client.data_requests)

    def test_the_engine_holds_its_data_under_both_keys(self):
        engine = CloudRequestEngine({
            "resource_key": "resource_key",
            "http_client": CountingClient("{}")})
        self.assertEqual(("cloud", "cloud-response"),
                         engine.element_data_keys())

    def test_an_element_writing_the_cloud_response_refuses_a_cache(self):
        answer = json.dumps({"device": {"ismobile": True}})
        for when in ("before", "after"):
            with self.subTest(given=when):
                engine = CloudRequestEngine({
                    "resource_key": "resource_key",
                    "http_client": CountingClient(answer)})
                builder = PipelineBuilder({
                    "add_javascript_builder": False,
                    "use_setheader_properties": False}) \
                    .add(engine).add(ResponseWriter())
                if when == "before":
                    engine.set_cache(BasicDictionaryCache())
                    with self.assertRaises(ValueError) as raised:
                        builder.build()
                else:
                    pipeline = builder.build()
                    self.addCleanup(pipeline.close)
                    with self.assertRaises(ValueError) as raised:
                        engine.set_cache(BasicDictionaryCache())
                self.assertIn("ResponseWriter", str(raised.exception))

    def test_an_ordinary_response_is_cached(self):
        answer = json.dumps({"device": {"ismobile": True}})
        self.assertEqual(1, self.requests_for(answer))

    def test_a_response_with_a_fodid_is_neither_stored_nor_served(self):
        for name in ("fodid", "FodId", "FODID"):
            answer = json.dumps({"device": {"ismobile": True}, name: "abc"})
            self.assertEqual(2, self.requests_for(answer), name)

    def test_a_fodid_below_the_top_level_does_not_count(self):
        answer = json.dumps({"device": {"fodid": "abc"}})
        self.assertEqual(1, self.requests_for(answer))

    def test_an_entry_without_a_fodid_is_served(self):
        """The cache really is read, so the test below says something."""

        entry_text = json.dumps({"device": {"ismobile": True}})
        served, requests = self.found_in_cache(entry_text)
        self.assertEqual(entry_text, served)
        self.assertEqual(0, requests)

    def test_an_entry_holding_a_fodid_is_not_served(self):
        for name in ("fodid", "FodId", "FODID"):
            entry_text = json.dumps({"device": {"ismobile": True},
                                     name: "abc"})
            served, requests = self.found_in_cache(entry_text)
            self.assertNotEqual(entry_text, served, name)
            self.assertEqual(1, requests, name)

    def test_a_sealed_passive_result_is_neither_stored_nor_served(self):
        """A sealed result is told from the HumanConfidence value, so one
        whose source is Passive is kept out of the cache as well."""

        answer = json.dumps(human_confidence(SEALED, "Passive"))
        self.assertEqual(2, self.requests_for(answer))
        served, requests = self.found_in_cache(answer)
        self.assertNotEqual(answer, served)
        self.assertEqual(1, requests)

    def test_a_sealed_result_is_kept_out_whatever_its_source(self):
        for source in ("Active", None, "Unexpected"):
            answer = json.dumps(human_confidence(SEALED, source))
            self.assertEqual(2, self.requests_for(answer), source)

    def test_a_sealed_result_is_found_in_any_case(self):
        for data_key, name in (("Derived", "HumanConfidence"),
                               ("DERIVED", "humanConfidence")):
            answer = json.dumps({data_key: {name: SEALED}})
            self.assertEqual(2, self.requests_for(answer), data_key)

    def test_an_unsealed_active_value_is_cached(self):
        """Active does not mean sealed. A server's call with a License Key
        gets the level itself, and nothing else in the response makes it
        one made for one visitor."""

        for level in ("High", "Medium", "Low"):
            answer = json.dumps(human_confidence(level, "Active"))
            self.assertEqual(1, self.requests_for(answer), level)

    def test_a_value_in_any_case_is_cached(self):
        """A value HumanConfidence has, in another letter case, is not a
        sealed result."""

        for level, source in (("HIGH", "Active"), ("medium", "Passive"),
                              ("lOW", None)):
            answer = json.dumps(human_confidence(level, source))
            self.assertEqual(1, self.requests_for(answer), level)

    def test_unknown_is_neither_stored_nor_served(self):
        """Unknown is not a value HumanConfidence has, so it is text other
        than High, Medium or Low and counts as a sealed result."""

        for level, source in (("Unknown", None), ("Unknown", "Passive"),
                              ("Unknown", "Active"), ("unknown", None)):
            answer = json.dumps(human_confidence(level, source))
            self.assertEqual(2, self.requests_for(answer), level)
            served, requests = self.found_in_cache(answer)
            self.assertNotEqual(answer, served, level)
            self.assertEqual(1, requests, level)

    def test_a_null_human_confidence_is_cached(self):
        answer = json.dumps({"derived": {
            "humanconfidence": None,
            "humanconfidencenullreason": "No value for this request."}})
        self.assertEqual(1, self.requests_for(answer))

    def test_a_blank_human_confidence_is_cached(self):
        for blank in ("", " ", "\t\n"):
            answer = json.dumps(human_confidence(blank, None))
            self.assertEqual(1, self.requests_for(answer), repr(blank))

    def test_a_sealed_result_under_another_data_key_does_not_count(self):
        answer = json.dumps({"device": {"humanconfidence": SEALED}})
        self.assertEqual(1, self.requests_for(answer))

    # Every name here is made up. A browser test is a JavaScript Property
    # of browserderived, picked out as the caching rule gives.

    TYPED = {"device": {"Properties": [
        {"Name": "IsMobile", "Type": "Boolean"}]},
        "browserderived": {"Properties": [
            {"Name": "Q7Hx2b", "Type": "JavaScript"},
            {"Name": "R5Vn3D", "Type": "javascript"},
            {"Name": "W4tLabel", "Type": "String"}]}}
    # The type is text, which leaves javascriptProperties as the only way
    # this can be a JavaScript Property.
    TEXT_TYPED = {"device": {"Properties": [
        {"Name": "IsMobile", "Type": "Boolean"}]},
        "browserderived": {"Properties": [
            {"Name": "K2Mz9P", "Type": "String"}]}}
    UNTYPED = {"device": {"Properties": [
        {"Name": "IsMobile", "Type": "Boolean"}]},
        "browserderived": {"Properties": []}}

    BROWSER_TEST_CASES = (
        ("only the accessible properties type it, in another letter case",
         TYPED, {"browserderived": {"Q7HX2B": SCRIPT},
                 "javascriptProperties": []}),
        ("only the accessible properties type the second one", TYPED,
         {"browserderived": {"r5vn3d": SCRIPT, "q7hx2b": ""}}),
        ("only javascriptProperties lists it", TEXT_TYPED,
         {"browserderived": {"k2mz9p": SCRIPT},
          "javascriptProperties": ["browserderived.k2mz9p"]}),
        ("only javascriptProperties lists it, in another letter case",
         TEXT_TYPED, {"browserderived": {"k2mz9p": SCRIPT},
                      "javascriptProperties": ["BrowserDerived.K2Mz9P"]}),
        ("the accessible properties give no type and nothing lists it",
         UNTYPED, {"browserderived": {"k2mz9p": SCRIPT}}),
        ("the accessible properties give no type and the list leaves it out",
         UNTYPED, {"browserderived": {"k2mz9p": SCRIPT},
                   "javascriptProperties": ["browserderived.other"]}),
    )

    def test_a_response_with_a_browser_test_is_neither_stored_nor_served(
            self):
        for case, products, body in self.BROWSER_TEST_CASES:
            with self.subTest(case=case):
                answer = json.dumps(body)
                self.assertEqual(2, self.requests_for(answer, products))
                served, requests = self.found_in_cache(answer, products)
                self.assertNotEqual(answer, served)
                self.assertEqual(1, requests)

    def test_a_response_whose_browserderived_property_is_not_a_test_is_cached(
            self):
        for case, products, body in (
                ("typed as text", self.TYPED,
                 {"browserderived": {"w4tlabel": "x"},
                  "javascriptProperties": []}),
                ("typed as text and left out of the list", self.TEXT_TYPED,
                 {"browserderived": {"k2mz9p": SCRIPT},
                  "javascriptProperties": ["browserderived.q7hx2b"]}),
                ("a JavaScript property of another element", self.TYPED,
                 {"device": {"q7hx2b": SCRIPT},
                  "javascriptProperties": ["device.q7hx2b"]})):
            with self.subTest(case=case):
                self.assertEqual(
                    1, self.requests_for(json.dumps(body), products))

    def test_a_response_with_a_blank_browser_test_is_cached(self):
        """The property comes back with no value where the keys in use do
        not cover it."""

        for value in (None, "", " "):
            answer = json.dumps({"browserderived": {
                "q7hx2b": value, "q7hx2bnullreason": "Not covered."}})
            self.assertEqual(1, self.requests_for(answer, self.TYPED),
                             repr(value))

    def assert_sent_and_never_cached(self, name, keys):
        """A request carrying the value PER_VISITOR_VALUES gives for name,
        under each of the keys in turn and with no other value made for one
        visitor, goes to the cloud service carrying it. The request is not
        answered from a cache that holds an entry for its evidence, and its
        answer is not stored, so the same request again goes to the cloud
        service too."""

        value = PER_VISITOR_VALUES[name]
        answer = json.dumps({"device": {"ismobile": False}})
        for key in keys:
            with self.subTest(key=key):
                extra = ((key, value),)
                # A parameter is sent where the service lists it.
                listed = json.dumps(["query.User-Agent", key])

                client = CountingClient(answer)
                client.evidence_keys = listed
                cache = AlwaysHitCache()
                engine, pipeline = self.pipeline_for(client, cache)
                cache.entry = AspectDataDictionary(engine, {
                    "cloud": json.dumps({"device": {"ismobile": True}})})
                self.assertEqual(answer, self.answer_for(pipeline, extra))
                self.assertEqual(1, client.data_requests)
                body = [content for (_, url, content) in client.requests
                        if "resource_key.json" in url][0]
                self.assertEqual(value, body[key.partition(".")[2]])
                self.assertEqual(
                    {name},
                    {sent.lower() for sent in body} & set(PER_VISITOR_VALUES))

                client = CountingClient(answer)
                client.evidence_keys = listed
                cache = BasicDictionaryCache()
                _, pipeline = self.pipeline_for(client, cache)
                for _ in range(2):
                    self.assertEqual(
                        answer, self.answer_for(pipeline, extra))
                self.assertEqual(2, client.data_requests)
                self.assertEqual({}, cache.cache)

    def test_only_evidence_that_is_sent_makes_the_cache_key(self):
        """The service lists every key here. A request whose value differs in
        one that is not sent has the answer of the first, and one that
        differs in a key that is sent goes to the service."""

        cases = [(key, False) for key in sorted(
            CoreConstants.EVIDENCE_NEVER_PASSED_ON)] + [
                ("server.request-path", False),
                ("server.request-query", False),
                ("header.request-method", False),
                ("header.authorization", False),
                ("header.proxy-authorization", False),
                ("header.cookie", False),
                ("cookie.session", False),
                ("header.host", True),
                ("server.request-method", True),
                ("header.x-forwarded-proto", True)]
        for key, differs in cases:
            for one, two in ((key, key), (key, key.upper())):
                with self.subTest(one=one, two=two):
                    client = CountingClient('{"device": {}}')
                    engine, pipeline = self.pipeline_for(
                        client, BasicDictionaryCache())
                    engine.evidence_keys = [
                        "query.user-agent"] + [key for key, _ in cases]
                    self.answer_for(pipeline, [(one, "a")])
                    self.answer_for(pipeline, [(two, "b")])
                    self.answer_for(pipeline)
                    self.assertEqual(
                        3 if differs else 1, client.data_requests)

    def test_the_cache_key_has_the_referer_as_it_is_sent(self):
        client = CountingClient('{"device": {}}')
        engine, pipeline = self.pipeline_for(client, BasicDictionaryCache())
        engine.evidence_keys = ["query.user-agent", "header.referer"]
        for value, requests in (
                ("/a?q=1", 1), ("/a?q=2", 1), ("/a", 1), ("/b?q=1", 2)):
            self.answer_for(pipeline, [("header.referer", value)])
            self.assertEqual(requests, client.data_requests, value)

    def test_a_reserved_name_is_not_in_the_cache_key(self):
        """The service lists each and the request has the engine's own."""

        for name in Constants.RESERVED_EVIDENCE_SUFFIXES:
            for prefix in ("query.", "Query.", "header."):
                with self.subTest(prefix + name):
                    client = CountingClient('{"device": {}}')
                    engine, pipeline = self.pipeline_for(
                        client, BasicDictionaryCache())
                    engine.evidence_keys = ["query.user-agent", (
                        prefix + name).lower()]
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        for value in ("a", "b"):
                            self.answer_for(
                                pipeline, [(prefix + name, value)])
                    self.assertEqual(1, client.data_requests)

    def test_a_humanconfidence_under_another_key_has_its_own_answer(self):
        """The request then goes without the transaction and the challenge,
        so it never has the answer of the one with both. A request with any
        of the three is neither answered from the cache nor kept in it."""

        both = [("query.transaction", "t"), ("query.challenge", "c")]
        for key in ("header.humanconfidence", "cookie.HumanConfidence",
                    "humanconfidence"):
            for first in (True, False):
                with self.subTest(key=key, first=first):
                    client = AnswerEchoingClient("transaction")
                    engine, pipeline = self.pipeline_for(
                        client, BasicDictionaryCache())
                    engine.evidence_keys = [
                        "query.user-agent", "query.transaction",
                        "query.challenge", "header.humanconfidence"]
                    rounds = [(both + [(key, "x")], None), (both, "t"),
                              ([], None), (both[1:] + [(key, "y")], None)]
                    for extra, expected in rounds if first else rounds[::-1]:
                        answer = json.loads(self.answer_for(pipeline, extra))
                        self.assertEqual(expected, answer["device"]["value"])
                    self.assertEqual(4, client.data_requests)
                    self.answer_for(pipeline, [])
                    self.assertEqual(4, client.data_requests)
                    self.answer_for(pipeline, both)
                    self.assertEqual(5, client.data_requests)

    def test_a_blank_humanconfidence_and_the_page_id_are_not_in_the_key(self):
        client = CountingClient('{"device": {}}')
        engine, pipeline = self.pipeline_for(client, BasicDictionaryCache())
        engine.evidence_keys = [
            "query.user-agent", "header.humanconfidence",
            "header.humanconfidencepage"]
        self.answer_for(pipeline)
        for value in ("", " "):
            self.answer_for(pipeline, [("header.humanconfidence", value)])
        for value in ("a", "b"):
            self.answer_for(pipeline, [("header.humanconfidencepage", value)])
        self.assertEqual(1, client.data_requests)

    def test_the_cache_key_asks_no_other_element(self):
        """The engine accepts every key in its own cache key."""

        asked = []

        class Asked(FlowElement):
            datakey = "asked"

            def get_evidence_key_filter(self):
                asked.append(True)
                return super(Asked, self).get_evidence_key_filter()

        engine = CloudRequestEngine({
            "resource_key": "resource_key",
            "http_client": CountingClient('{"device": {}}')})
        engine.evidence_keys = ["query.user-agent", "query.id.email"]
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False}).add(
                Asked()).add(engine).build()
        self.addCleanup(pipeline.close)
        data = pipeline.create_flowdata()
        data.evidence.add("query.user-agent", "ua")
        data.evidence.add("query.id.email", "e")
        asked.clear()
        self.assertEqual({"query.user-agent": "ua", "query.id.email": "e"},
                         engine.filter_evidence(data))
        self.assertEqual([], asked)

    def test_a_session_id_alone_is_sent_and_never_cached(self):
        self.assert_sent_and_never_cached(
            "session-id", ("query.session-id", "header.Session-Id"))

    def test_a_sequence_alone_is_sent_and_never_cached(self):
        self.assert_sent_and_never_cached(
            "sequence", ("query.sequence", "header.SEQUENCE"))

    def test_a_ja4_alone_is_sent_and_never_cached(self):
        self.assert_sent_and_never_cached("ja4", ("query.ja4", "header.JA4"))

    def test_http2_settings_alone_are_sent_and_never_cached(self):
        self.assert_sent_and_never_cached("h2", ("query.h2", "server.H2"))

    def test_a_51d_query_or_cookie_value_is_part_of_the_cache_key(self):
        """A page's scripts send their answers under a name that starts
        51D_ and changes with each script, so the cloud service lists none
        of them among its evidence keys. Two requests that differ only in
        such a value each reach the cloud service and get their own answer,
        and the same value again is answered from the cache."""

        for key in ("query.51D_k3Jq9xT", "cookie.51d_Pos_m8Rt", "Query.51D_",
                    "COOKIE.51D_x"):
            with self.subTest(key=key):
                client = AnswerEchoingClient(key.partition(".")[2])
                _, pipeline = self.pipeline_for(
                    client, BasicDictionaryCache())
                answers = [
                    json.loads(self.answer_for(
                        pipeline, ((key, value),)))["device"]["value"]
                    for value in ("first", "second", "first")]
                self.assertEqual(["first", "second", "first"], answers)
                self.assertEqual(2, client.data_requests)

    def test_a_value_is_part_of_the_cache_key_by_its_name(self):
        """Which values are part of the cache key, as the number of requests
        that three requests with two values send."""

        keys = json.dumps(["query.User-Agent", "query.kept",
                           "query.dotted.name", "query.resource",
                           "server.request-path"])
        for key, count in (
                ("query.kept", 2), ("header.kept", 2), ("Header.KEPT", 2),
                ("server.kept", 2), ("kept", 2), ("own.kept", 2),
                ("header.dotted.name", 2),
                ("header.51D_x", 2), ("server.51d_x", 2),
                ("header.other", 1), ("cookie.kept", 1),
                ("header.resource", 1), ("header.license", 1),
                ("header.x51D_x", 1), ("query.request-path", 1)):
            with self.subTest(key=key):
                client = CountingClient('{"device": {"ismobile": true}}')
                client.evidence_keys = keys
                _, pipeline = self.pipeline_for(
                    client, BasicDictionaryCache())
                for value in ("first", "second", "first"):
                    self.answer_for(pipeline, ((key, value),))
                self.assertEqual(count, client.data_requests)

    def test_a_value_json_cannot_write_is_answered_each_time(self):
        """A request with a value JSON has no form for is answered by the
        cloud service each time, and one with a number or a list is
        answered from the cache."""

        loop = []
        loop.append(loop)
        for key, value, count in (
                ("header.kept", b"bytes", 3), ("header.kept", object(), 3),
                ("header.kept", loop, 3), ("query.kept", b"bytes", 3),
                ("header.kept", 1, 2), ("header.kept", ["a", "b"], 2)):
            with self.subTest(key=key, value=type(value)):
                client = CountingClient('{"device": {"ismobile": true}}')
                client.evidence_keys = json.dumps(
                    ["query.User-Agent", "query.kept"])
                _, pipeline = self.pipeline_for(
                    client, BasicDictionaryCache())
                for evidence in (((key, value),), ((key, value),), (), ()):
                    self.answer_for(pipeline, evidence)
                self.assertEqual(count, client.data_requests)

    def test_the_engine_accepts_every_51d_query_and_cookie_value(self):
        """The engine accepts a query or cookie value whose name starts
        51D_, in any letter case, the bare name 51D_ included, beside the
        evidence keys the cloud service lists. The answers have no names to
        list, so the filter's list holds the listed keys alone."""

        engine, _ = self.pipeline_for(
            MockRequestClient(), BasicDictionaryCache())
        key_filter = engine.get_evidence_key_filter()
        for key in ("query.51d_q7hx2b", "cookie.51d_w4tl8n",
                    "Query.51D_Q7Hx2b", "COOKIE.51D_x", "query.51d_",
                    "cookie.51D_", "query.User-Agent"):
            self.assertTrue(key_filter.filter_evidence_key(key), key)
        for key in ("query.51d", "header.51d_q7hx2b", "server.51d_q7hx2b",
                    "query.x51d_q7hx2b", "query.51dq7hx2b", "51d_q7hx2b",
                    "query.é1d_q7hx2b", "query.other"):
            self.assertFalse(key_filter.filter_evidence_key(key), key)
        self.assertEqual(["query.user-agent"], key_filter.list)
