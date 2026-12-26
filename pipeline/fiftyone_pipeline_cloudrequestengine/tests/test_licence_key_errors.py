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
import time
from unittest.mock import Mock, patch

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_cloudrequestengine.cloudengine import CloudEngine
from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine, _hide
from fiftyone_pipeline_cloudrequestengine.cloudrequestexception import \
    CloudRequestException

from .classes.cloudrequestengine_testbase import CloudRequestEngineTestsBase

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
                     "ABCD%2BEFGHIJKL"):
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

    def test_a_sealed_result_of_a_million_characters_is_hidden(self):
        # It comes from the browser, so it can be anything. Each takes about
        # 0.1 seconds, and the limit leaves room for a busy machine.
        half = 500000
        for name, sealed in (
                ("letters", "Ab1." * (half // 2)),
                ("characters an expression escapes", "+" * (2 * half)),
                ("one that nearly matches everywhere",
                 "a" * half + "b" + "a" * (half - 1))):
            with self.subTest(name):
                engine = LicenceKeyErrorTests.engine(self)
                engine._hidden.values = [sealed]
                almost = "a" * (2 * half)
                text = " ".join(
                    ("Refused", KEY.lower(), "and", sealed, almost))
                started = time.monotonic()

                # No expression may be made while the values are hidden.
                with patch("re.compile", side_effect=AssertionError), \
                        patch("re.sub", side_effect=AssertionError):
                    hidden = _hide(text, [sealed, KEY])
                with self.assertRaises(CloudRequestException) as caught:
                    engine.validate_response(answer(500, text))

                self.assertLess(time.monotonic() - started, 5)
                # Compared first, so a failure doesn't print the whole text.
                self.assertTrue(
                    hidden == "Refused " + HIDDEN + " and " + HIDDEN + " "
                    + almost)
                error = str(caught.exception).lower()
                self.assertFalse(KEY.lower() in error)
                self.assertFalse(sealed.lower()[:half + 1] in error)

    def test_a_sealed_result_that_overlaps_the_key_leaves_no_part_of_it(self):
        # A page can guess the words around the key in the cloud's answer.
        after = " for this account of yours, sorry"
        for sealed, shown in (
                (KEY[-1] + after, "The license key " + HIDDEN),
                ("The license key " + KEY[0], HIDDEN + after),
                (KEY[4:8], "The license key " + HIDDEN + after),
                (after, "The license key " + HIDDEN)):
            with self.subTest(sealed=sealed):
                engine = LicenceKeyErrorTests.engine(self)
                engine._hidden.values = [sealed]
                self.assertEqual(
                    shown, engine.masked("The license key " + KEY + after))

    def test_a_value_that_overlaps_itself_is_hidden_whole(self):
        self.assertEqual("is " + HIDDEN + ".",
                         _hide("is abcabcabc.", ["abcabc"]))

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
