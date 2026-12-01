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
The Device Detection Cloud Pipeline Builder adds its cache setting to the
Cloud Request Engine, which keys it on the evidence it sends. These tests
need no network connection and no resource key.
"""

import json
import unittest
from unittest.mock import Mock

from requests import Response

from fiftyone_pipeline_cloudrequestengine.requestclient import RequestClient
from fiftyone_pipeline_engines.lru_cache import LRUEngineCache

from fiftyone_devicedetection_cloud.devicedetection_cloud_pipelinebuilder import DeviceDetectionCloudPipelineBuilder

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 11_2 like Mac OS X)"
ANDROID = "Mozilla/5.0 (Linux; Android 14; Pixel 8)"


class StandInCloud(RequestClient):
    """!
    Stands in for the cloud service, answering each request for data with
    the User-Agent it was sent as the browser name, and counting them.
    """

    def __init__(self):
        self.data_requests = 0

    def request(self, type, url, content, originHeader, timeout_seconds=None):
        if "accessibleProperties" in url:
            body = {"Products": {"device": {
                "DataTier": "CloudV4Free",
                "Properties": [{"Name": "BrowserName", "Type": "String",
                                "Category": "Browser"}]}}}
        elif "evidencekeys" in url:
            body = ["header.user-agent", "query.user-agent"]
        else:
            self.data_requests += 1
            body = {"device": {
                "browsername": dict(content or {}).get("user-agent")}}
        response = Mock(spec=Response)
        response.status_code = 200
        response.text = json.dumps(body)
        response.content = response.text.encode("utf-8")
        response.json = lambda: json.loads(response.text)
        return response


class BuilderCacheTests(unittest.TestCase):

    def pipeline(self, cloud, cache, **settings):
        pipeline = DeviceDetectionCloudPipelineBuilder(
            resource_key="a-resource-key", http_client=cloud, cache=cache,
            **settings).build()
        self.addCleanup(pipeline.close)
        return pipeline

    @staticmethod
    def browser_name(pipeline, user_agent):
        data = pipeline.create_flowdata()
        data.evidence.add("header.user-agent", user_agent)
        data.process()
        return data.device.browsername.value()

    def test_the_cache_is_added_to_the_cloud_request_engine(self):
        cache = LRUEngineCache()
        pipeline = self.pipeline(StandInCloud(), cache)

        self.assertIs(cache, pipeline.get_element("cloud").cache)
        self.assertFalse(hasattr(pipeline.get_element("device"), "cache"))

    def test_two_user_agents_give_two_results(self):
        pipeline = self.pipeline(StandInCloud(), LRUEngineCache())

        self.assertEqual(IPHONE, self.browser_name(pipeline, IPHONE))
        self.assertEqual(ANDROID, self.browser_name(pipeline, ANDROID))

    def test_the_same_user_agent_again_is_answered_from_the_cache(self):
        # With the JavaScript builder, the sequence element gives every
        # request a session id, which the Cloud Request Engine never
        # answers from its cache, so the JavaScript builder is off here.
        cloud = StandInCloud()
        pipeline = self.pipeline(
            cloud, LRUEngineCache(), add_javascript_builder=False)

        self.assertEqual(IPHONE, self.browser_name(pipeline, IPHONE))
        self.assertEqual(ANDROID, self.browser_name(pipeline, ANDROID))
        self.assertEqual(IPHONE, self.browser_name(pipeline, IPHONE))
        self.assertEqual(2, cloud.data_requests)

    def test_with_the_javascript_builder_each_request_reaches_the_cloud(self):
        # The builder's defaults add the sequence element, which gives every
        # request a session id and a sequence, so the Cloud Request Engine
        # sends each request to the cloud service and stores no answer.
        cloud = StandInCloud()
        cache = LRUEngineCache()
        pipeline = self.pipeline(cloud, cache)

        for _ in range(3):
            self.assertEqual(IPHONE, self.browser_name(pipeline, IPHONE))
        self.assertEqual(3, cloud.data_requests)
        self.assertEqual(0, len(cache.cache))


if __name__ == "__main__":
    unittest.main()
