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
When the request to the cloud service fails, a cloud engine's data is there
and each of its properties says that the request failed, as step 1 of the
missing property reasons in the specification says. A StandIn answers in
place of the cloud service.
"""

import json
import unittest

import requests

from fiftyone_pipeline_cloudrequestengine.cloudengine import CloudEngine
from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_cloudrequestengine.cloudrequestexception import \
    CloudRequestException
from fiftyone_pipeline_cloudrequestengine.constants import Constants
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

# What the engine discovered, so it is built without a request.
DISCOVERY = json.dumps({
    Constants.DISCOVERY_STATE_EVIDENCE_KEYS: ["header.user-agent"],
    Constants.DISCOVERY_STATE_ACCESSIBLE_PROPERTIES: {"Products": {
        "device": {"Properties": [{"Name": "IsMobile", "Type": "Bool"}]}}}})

REASON = (
    "Property '{}' not found in data for element 'device'. This is because an "
    "upstream cloud request failed, so no data was available to populate the "
    "property.")


class StandIn(object):
    """Answers each request with the status and text given, or refuses the
    connection where the status is None."""

    def __init__(self, status, text):
        self.status = status
        self.text = text

    def request(self, method, url, *_):
        if self.status is None:
            raise requests.ConnectionError("Refused")
        response = requests.Response()
        response.status_code = self.status
        response._content = self.text.encode("utf-8")
        return response


class CloudRequestFailedTests(unittest.TestCase):

    def process(self, status, text, suppress=True):
        device = CloudEngine()
        device.datakey = "device"
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False,
            "suppress_process_exceptions": suppress}) \
            .add(CloudRequestEngine({
                "resource_key": "test-resource-key",
                "discovery_state": DISCOVERY,
                "http_client": StandIn(status, text)})) \
            .add(device).build()
        self.addCleanup(pipeline.close)
        data = pipeline.create_flowdata()
        data.evidence.add("header.user-agent", "Mozilla/5.0")
        data.process()
        return data

    def test_each_property_says_the_request_failed(self):
        for status, text in (
                (500, "The server failed."),
                (400, json.dumps({"errors": ["Not a key."]})),
                (200, ""),
                (None, "")):
            with self.subTest(status=status):
                data = self.process(status, text)
                # One error, being the request's own.
                self.assertEqual(["cloud"], list(data.errors))
                # A refused connection keeps the client's own error.
                self.assertIsInstance(
                    data.errors["cloud"].exception_instance,
                    requests.ConnectionError if status is None
                    else CloudRequestException)
                for name in ("ismobile", "other"):
                    with self.assertRaises(Exception) as raised:
                        getattr(data.device, name)
                    self.assertEqual(
                        REASON.format(name), str(raised.exception))
                self.assertEqual({}, data.device.as_dictionary())

    def test_the_failure_is_raised_where_errors_are_not_suppressed(self):
        with self.assertRaises(CloudRequestException):
            self.process(500, "The server failed.", suppress=False)

    def test_a_request_that_worked_gives_the_usual_reason(self):
        data = self.process(200, json.dumps({"device": {"ismobile": True}}))
        self.assertEqual({}, data.errors)
        self.assertTrue(data.device.ismobile.value())
        with self.assertRaises(Exception) as raised:
            data.device.other
        self.assertNotIn("request failed", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
