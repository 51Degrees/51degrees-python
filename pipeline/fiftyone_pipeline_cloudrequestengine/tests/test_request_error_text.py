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

"""The text of the error of a failed cloud request names the address that
was called, the status, and the content as it came, as the HTTP requests
section of the cloud request engine specification gives it. The error for a
429 gives the value of the Retry-After header, as the exception handling
specification asks."""

import json
import unittest

from parameterized import parameterized
from requests import Response

from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_cloudrequestengine.cloudrequestexception import \
    CloudRequestException

from .classes.constants import Constants

BASE = "https://cloud.example/api/v4/"
RESOURCE_KEY = "AQRrsc-Key_1"

HTML = "<html><body>Something broke</body></html>"
JSON = '{"device": {"value": "abc"}}'


def error_text(message):
    return "Error returned from 51Degrees cloud service: '" + message + "'"


class StandIn(object):
    """Answers discovery, and each data request with the answer given."""

    def __init__(self, status=200, text="", headers=None):
        self.status = status
        self.text = text
        self.headers = headers or {}

    def request(self, type, url, content, origin):
        if "accessibleProperties" in url:
            return self.reply(url, 200, json.dumps(
                Constants.accessiblePropertiesResponse), {})
        if url.endswith("evidencekeys"):
            return self.reply(url, 200, '["header.user-agent"]', {})
        return self.reply(url, self.status, self.text, self.headers)

    @staticmethod
    def reply(url, status, text, headers):
        response = Response()
        response.url = url
        response.status_code = status
        response._content = text.encode("utf-8")
        response.headers.update(headers)
        return response


class RequestErrorTextTests(unittest.TestCase):

    def raised(self, *answer, **settings):
        """The error of a data request with the answer given."""

        settings = settings or {"resource_key": RESOURCE_KEY}
        engine = CloudRequestEngine({
            "cloud_endpoint": BASE, "http_client": StandIn(*answer),
            **settings})
        url = BASE + (RESOURCE_KEY + ".json?" if "resource_key" in settings
                      else "json")
        with self.assertRaises(CloudRequestException) as caught:
            engine.make_cloud_request("POST", url, {})
        return caught.exception

    @parameterized.expand([("html", HTML), ("json", JSON)])
    def test_the_address_the_status_and_the_content_are_given(self, _, text):
        error = self.raised(500, text)

        self.assertEqual(
            error_text("Cloud service at '" + BASE + "(hidden).json' returned "
                       "status code '500' with content " + text),
            error.message)
        self.assertEqual(500, error.httpStatusCode)

    def test_an_empty_answer_names_the_address_in_quotes(self):
        error = self.raised(200, "")

        self.assertEqual(
            error_text("No data in response from cloud service at '"
                       + BASE + "(hidden).json'"),
            error.message)

    @parameterized.expand([("html", HTML), ("json", JSON), ("empty", "")])
    def test_a_429_gives_the_retry_after_value(self, _, text):
        for name in ("Retry-After", "retry-after"):
            with self.subTest(name=name):
                error = self.raised(429, text, {name: "37"})
                self.assertIn("Retry-After", error.message)
                self.assertIn("'37'", error.message)
                self.assertEqual("37", error.responseHeaders["Retry-After"])

    def test_a_429_with_several_errors_gives_the_value_once(self):
        error = self.raised(
            429, json.dumps({"errors": ["First.", "Second."]}),
            {"Retry-After": "37"})

        self.assertIn("'37'", error.message)
        self.assertEqual(1, str(error).count("Retry-After"))
        self.assertEqual([error_text("First."), error_text("Second.")],
                         [inner.message for inner in error.exceptions])

    def test_the_value_is_not_given_without_a_429_or_a_header(self):
        for answer in ((429, HTML), (503, HTML, {"Retry-After": "37"})):
            with self.subTest(answer=answer):
                self.assertNotIn("Retry-After", self.raised(*answer).message)

    def test_the_error_of_content_that_is_not_json_has_the_headers(self):
        error = self.raised(503, HTML, {"X-Test": "yes"})

        self.assertEqual("yes", error.responseHeaders["x-test"])


if __name__ == "__main__":
    unittest.main()
