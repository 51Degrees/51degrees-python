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
"""!
Tests that a pipeline from the Device Detection Cloud Pipeline Builder has
the browserderived cloud engine after the Cloud Request Engine. The user
adds nothing, the browser tests are in the FlowData as JavaScript
properties, and the only request made is the Cloud Request Engine's one.
The names are made up. No network connection or resource key is needed.
"""

import json
import unittest
from unittest.mock import Mock

from requests import Response

from fiftyone_pipeline_cloudrequestengine.requestclient import RequestClient

from fiftyone_devicedetection_cloud.devicedetection_cloud_pipelinebuilder import DeviceDetectionCloudPipelineBuilder


class StandInCloud(RequestClient):
    """!
    A stand in for the cloud service that counts every request. It has a
    browser test with a made-up name and the JavaScript type.
    """

    def __init__(self):
        self.requests = []

    def request(self, type, url, content, originHeader, timeout_seconds=None):
        self.requests.append(url)
        if "accessibleProperties" in url:
            body = {"Products": {
                "device": {"Properties": [
                    {"Name": "IsMobile", "Type": "Boolean"}]},
                "browserderived": {"Properties": [
                    {"Name": "Q7Hx2b", "Type": "JavaScript"}]}}}
        elif "evidencekeys" in url:
            body = ["header.user-agent", "query.user-agent"]
        else:
            body = {"device": {"ismobile": False},
                    "browserderived": {"q7hx2b": "window.q7=1;"}}
        response = Mock(spec=Response)
        response.status_code = 200
        response.text = json.dumps(body)
        response.content = response.text.encode("utf-8")
        response.json = lambda: json.loads(response.text)
        return response


class BuilderBrowserTestsTests(unittest.TestCase):

    def test_a_cloud_pipeline_carries_the_browser_tests(self):
        cloud = StandInCloud()
        pipeline = DeviceDetectionCloudPipelineBuilder(
            resource_key="a-resource-key", http_client=cloud).build()
        self.addCleanup(pipeline.close)

        keys = [element.datakey for element in pipeline.flow_elements]
        self.assertEqual(keys.index("cloud") + 1,
                         keys.index("browserderived"))
        properties = pipeline.get_element("browserderived").get_properties()
        self.assertEqual("JavaScript", properties["q7hx2b"]["type"])

        before = len(cloud.requests)
        data = pipeline.create_flowdata()
        data.evidence.add("header.user-agent", "Mozilla/5.0")
        data.process()
        self.assertEqual("window.q7=1;",
                         data.get("browserderived").get("q7hx2b").value())
        self.assertIn("browserderived.q7hx2b",
                      data.get("jsonbundler").get("json")[
                          "javascriptProperties"])
        self.assertEqual(1, len(cloud.requests) - before,
                         "one request, the data request, and no other")
