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

"""The cloud service names the licence key in the errors it answers with, and
the engine's exception shows only the key's last four characters."""

import json
import warnings
from unittest.mock import Mock

import requests

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_cloudrequestengine.cloudengine import CloudEngine
from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_cloudrequestengine._hidden_text import HiddenValues
from fiftyone_pipeline_cloudrequestengine.cloudrequestexception import \
    CloudRequestException

from .classes.cloudrequestengine_testbase import CloudRequestEngineTestsBase
from .test_hidden_text import NEAR

KEY = "ABCDEFGHIJKL"
# The licence key is hidden whole, so not even its last four characters
# are kept.
HIDDEN = "(hidden)"


def answer(status, text):
    reply = Mock()
    reply.status_code = status
    reply.text = text
    reply.json = lambda: json.loads(text)
    reply.headers = {}
    reply.url = "https://cloud.51degrees.com/api/v4/json"
    return reply


class LicenceKeyErrorTests(CloudRequestEngineTestsBase):

    def engine(self):
        return CloudRequestEngine({
            "license_key": KEY,
            "requested_properties": ["device.ismobile"],
            "http_client": self.mock_http(),
        })

    def test_the_errors_text_hides_the_whole_key(self):
        text = json.dumps({"errors": [
            "The license key is not valid. License key(s): '" + KEY + "'"]})
        with self.assertRaises(CloudRequestException) as caught:
            self.engine().validate_response(answer(400, text))
        self.assertNotIn(KEY[:8], str(caught.exception))
        self.assertNotIn(KEY[-4:], str(caught.exception))
        self.assertIn(HIDDEN, str(caught.exception))

    def test_content_that_is_not_json_hides_the_whole_key(self):
        with self.assertRaises(CloudRequestException) as caught:
            self.engine().validate_response(
                answer(500, "Licence " + KEY + " refused"))
        self.assertNotIn(KEY[:8], str(caught.exception))
        self.assertNotIn(KEY[-4:], str(caught.exception))
        self.assertIn(HIDDEN, str(caught.exception))


class ReasonHttp:
    """Answers discovery, then answers for data with the text given."""

    def __init__(self, text):
        self.text = text

    def request(self, method, url, *_):
        if "evidencekeys" in url.lower():
            return answer(200, '["header.user-agent"]')
        if "accessibleproperties" in url.lower():
            return answer(200, json.dumps({"Products": {"device": {
                "DataTier": "CloudV4Free",
                "Properties": [{"Name": "IsMobile", "Type": "Boolean",
                                "Category": "Device"}]}}}))
        return answer(200, self.text)


class LicenceKeyReasonTests(CloudRequestEngineTestsBase):

    def process(self, key, text):
        device = CloudEngine()
        device.datakey = "device"
        pipeline = PipelineBuilder().add(CloudRequestEngine({
            "license_key": key,
            "requested_properties": ["device.ismobile"],
            "http_client": ReasonHttp(text),
        })).add(device).build()
        self.addCleanup(pipeline.close)
        data = pipeline.create_flowdata()
        data.process()
        return data

    def test_no_value_and_no_reason_holds_the_key(self):
        key = "ABCD+EFGHIJKL"
        for sent in (key, key.lower(), "ABCD\\u002BEFGHIJKL",
                     "ABCD%2BEFGHIJKL", "ABCD+EFG\\u0048IJKL",
                     "ABCD%2BEFG\\u0048IJKL"):
            with self.subTest(sent=sent):
                data = self.process(key, (
                    '{"device": {"ismobile": null, '
                    '"ismobilenullreason": "Not with KEY.", '
                    '"name": "Is KEY", "names": [{"inner": "KEY"}]}}'
                ).replace("KEY", sent))
                self.assertEqual("Not with " + HIDDEN + ".",
                                 data.device.ismobile.no_value_message())
                self.assertEqual(
                    "Not with " + HIDDEN + ".",
                    data.jsonbundler.json["device"]["ismobilenullreason"])
                self.assertEqual({
                    "ismobile": None,
                    "ismobilenullreason": "Not with " + HIDDEN + ".",
                    "name": "Is " + HIDDEN,
                    "names": [{"inner": HIDDEN}],
                }, json.loads(
                    data.get("cloud-response").get("cloud"))["device"])

    def test_a_name_and_a_number_that_are_the_key_are_hidden(self):
        for key, text, kept in (
                ("ABCD+EFGHIJKL",
                 '{"device": {"ABCD\\u002BEFGHIJKL": 51.50, "a": [ 1e2 ]}}',
                 '{"device": {"(hidden)": 51.50, "a": [ 1e2 ]}}'),
                ("123456789", '{"device": {"a": 123456789, "b": 1234567890}}',
                 '{"device": {"a": "(hidden)", "b": 1234567890}}')):
            with self.subTest(key=key):
                self.assertEqual(kept, self.process(
                    key, text).get("cloud-response").get("cloud"))

    def test_discovery_hides_the_key(self):
        class Http(ReasonHttp):
            def request(self, method, url, *rest):
                reply = ReasonHttp.request(self, method, url, *rest)
                reply.text = reply.text.replace(
                    '"Device"', '"ABCD\\u002BEFGHIJKL"')
                return reply

        engine = CloudRequestEngine({
            "license_key": "ABCD+EFGHIJKL",
            "requested_properties": ["device.ismobile"],
            "http_client": Http("{}")})
        self.assertEqual(HIDDEN, engine.flow_element_properties[
            "device"]["IsMobile"]["category"])

    def test_an_error_hides_the_key_in_its_headers(self):
        for text in ('{"errors": ["a", "b"]}', '{"errors": "Bad ' + KEY + '"}',
                     "Bad " + KEY, '{"detail": "Bad \\u0041BCDEFGHIJKL"}',
                     '{"errors": [' + "1" * 20 + ']}'):
            with self.subTest(text=text):
                reply = answer(500, text)
                reply.headers = {"X-" + KEY: "one", "Location": "?k=" + KEY,
                                 "Retry-After": "5"}
                with self.assertRaises(CloudRequestException) as caught:
                    LicenceKeyErrorTests.engine(self).validate_response(reply)
                error = caught.exception
                self.assertIsNone(error.__context__)
                for each in (error, *error.exceptions):
                    self.assertNotIn("BCDEFGHIJKL", str(each))
                    self.assertNotIn(KEY, str(dict(each.responseHeaders)))
                    if text.startswith('{"'):
                        self.assertEqual({
                            "X-" + HIDDEN: "one", "Location": "?k=" + HIDDEN,
                            "Retry-After": "5"}, dict(each.responseHeaders))

    def test_a_sealed_result_changes_no_header(self):
        engine = LicenceKeyErrorTests.engine(self)
        engine._hidden.values = ["60"]
        reply = answer(503, '{"errors": ["Wait 60 for ' + KEY + '"]}')
        reply.headers = {"Retry-After": "60", "X-60": "60", "X-Key": KEY}
        with self.assertRaises(CloudRequestException) as caught:
            engine.validate_response(reply)
        self.assertEqual(
            {"Retry-After": "60", "X-60": "60", "X-Key": HIDDEN},
            dict(caught.exception.responseHeaders))
        self.assertIn("Wait " + HIDDEN + " for " + HIDDEN,
                      str(caught.exception))

    def test_a_failure_keeps_its_type_whatever_the_sealed_result_is(self):
        for sealed in ("e", "d", "5", "Error", "hidden"):
            for own in (requests.exceptions.ReadTimeout("timed out"),
                        requests.exceptions.ConnectionError("no route"),
                        KeyboardInterrupt()):
                with self.subTest(sealed=sealed, kind=type(own)):
                    engine = LicenceKeyErrorTests.engine(self)
                    engine._hidden.values = [sealed]
                    engine.http_client = Mock()
                    engine.http_client.request.side_effect = own
                    with self.assertRaises(BaseException) as caught:
                        engine.make_cloud_request("POST", "https://x/", {})
                    self.assertIs(own, caught.exception)

    def test_headers_without_the_key_are_kept_as_they_came(self):
        reply = answer(500, '{"errors": ["a"]}')
        with self.assertRaises(CloudRequestException) as caught:
            LicenceKeyErrorTests.engine(self).validate_response(reply)
        self.assertIs(reply.headers, caught.exception.responseHeaders)

    def test_a_failure_of_the_callers_client_has_no_key_in_its_message(self):
        key = "ABCD+EFGHIJKL"
        sent = []

        def failure(kind, method, url, content):
            request = requests.Request(method, url, data=content).prepare()
            sent.append(request)
            error = kind("cannot send " + str(request.body), request=request)
            error.__cause__ = ValueError(request.body)
            return error

        for kind in (requests.exceptions.ConnectionError,
                     requests.exceptions.Timeout):
            with self.subTest(kind=kind):
                http = ReasonHttp("{}")
                engine = CloudRequestEngine({
                    "license_key": key,
                    "requested_properties": ["device.ismobile"],
                    "http_client": http})
                pipeline = PipelineBuilder().add(engine).build()
                self.addCleanup(pipeline.close)

                def request(method, url, content=None, *_):
                    raise failure(kind, method, url, content)

                http.request = request
                data = pipeline.create_flowdata()
                with self.assertRaises(kind) as caught:
                    data.process()
                error = caught.exception
                self.assertIs(kind, type(error))
                # The request is the caller's own.
                self.assertIs(sent[-1], error.request)
                self.assertIn("license=" + HIDDEN, str(error))
                self.assertNotIn("EFGHIJKL", str(error))
                self.assertIn("EFGHIJKL", error.request.body)
                self.assertIn("EFGHIJKL", str(error.__cause__))

    def test_each_key_of_several_is_hidden(self):
        for setting in ("FIRSTKEY1,SECONDKEY2", "FIRSTKEY1 | SECONDKEY2"):
            for sent in ("FIRSTKEY1", "secondkey2"):
                with self.subTest(setting=setting, sent=sent):
                    data = self.process(setting, json.dumps({"device": {
                        "ismobile": None,
                        "ismobilenullreason": "Not with " + sent + "."}}))
                    self.assertEqual("Not with " + HIDDEN + ".",
                                     data.device.ismobile.no_value_message())
                    engine = CloudRequestEngine({
                        "license_key": setting,
                        "requested_properties": ["device.ismobile"],
                        "http_client": ReasonHttp("{}")})
                    self.assertEqual("Refused " + HIDDEN,
                                     engine.masked("Refused " + sent))

    def test_an_error_hides_the_key_in_lower_case(self):
        text = json.dumps({"errors": ["Refused " + KEY.lower()]})
        with self.assertRaises(CloudRequestException) as caught:
            LicenceKeyErrorTests.engine(self).validate_response(
                answer(400, text))
        self.assertNotIn(KEY.lower(), str(caught.exception))
        self.assertIn(HIDDEN, str(caught.exception))

    def test_a_sealed_result_of_letters_or_plus_signs_is_hidden(self):
        for name, sealed in (
                ("letters", "Ab1." * 250),
                ("plus signs", "+" * 1000)):
            with self.subTest(name):
                engine = LicenceKeyErrorTests.engine(self)
                engine._hidden.values = [sealed]
                with self.assertRaises(CloudRequestException) as caught:
                    engine.validate_response(answer(500, " ".join(
                        ("Refused", KEY.lower(), "and", sealed, "end"))))
                # The rest of the message is kept.
                self.assertTrue(
                    "Refused " + HIDDEN + " and " + HIDDEN + " end"
                    in str(caught.exception))

    def test_a_sealed_result_beside_a_text_close_to_it_is_hidden(self):
        for name, sealed, almost in NEAR:
            with self.subTest(name):
                engine = LicenceKeyErrorTests.engine(self)
                engine._hidden.values = [sealed]
                text = " ".join(("Refused", KEY, "and", sealed, almost))
                self.assertEqual(
                    " ".join(("Refused", HIDDEN, "and", HIDDEN, almost)),
                    engine.masked(text))

    def test_every_error_and_warning_has_the_values_hidden(self):
        engine = LicenceKeyErrorTests.engine(self)
        engine._hidden.values = ["sealed"]
        entries = ["sealed " + KEY + " %d" % i for i in range(5)]
        with warnings.catch_warnings(record=True) as given:
            warnings.simplefilter("always")
            with self.assertRaises(CloudRequestException) as caught:
                engine.validate_response(answer(400, json.dumps(
                    {"errors": entries, "warnings": entries})))
        self.assertEqual(len(entries), len(caught.exception.exceptions))
        for shown in (*caught.exception.exceptions, *given):
            shown = str(getattr(shown, "message", shown))
            self.assertIn(HIDDEN + " " + HIDDEN, shown)

    def test_the_text_is_the_same_for_every_value_that_overlaps_the_key(self):
        before = "Sorry, but this call was refused. The key is "
        after = " for this account of yours, sorry"
        for sealed, shown in (
                (KEY[-1] + after, before + HIDDEN + after),
                ("x" + after, before + HIDDEN + after),
                (before + KEY[0], before + HIDDEN + after),
                (before + "x", before + HIDDEN + after),
                (KEY[4:8], before + HIDDEN + after),
                (after, before + HIDDEN + HIDDEN)):
            with self.subTest(sealed=sealed):
                engine = LicenceKeyErrorTests.engine(self)
                engine._hidden.values = [sealed]
                given = engine.masked(before + KEY + after)
                for start in range(len(KEY) - 3):
                    self.assertNotIn(KEY[start:start + 4], given)
                self.assertEqual(shown, given)

    def test_a_value_that_overlaps_itself_is_hidden_whole(self):
        self.assertEqual("is " + HIDDEN + ".",
                         HiddenValues([], ["abcabc"]).hide("is abcabcabc."))

    def test_text_that_cannot_be_encoded_is_hidden(self):
        engine = LicenceKeyErrorTests.engine(self)
        engine._hidden.values = ["\ud800"]
        self.assertEqual("Is " + HIDDEN, engine.masked("Is \ud800"))

    def test_an_answer_without_the_key_is_kept_as_it_came(self):
        for name in ("No match", "EFGHIJKL"):
            text = '{ "device": {"price": 51.50, "name": "' + name + '" } }'
            with self.subTest(name=name):
                self.assertEqual(text, self.process(
                    "ABCD+EFGHIJKL", text).get("cloud-response").get("cloud"))
