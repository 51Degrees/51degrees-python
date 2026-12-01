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
The IP Intelligence builder, given a resource key, adds its cache setting
to the Cloud Request Engine, which keys it on the evidence it sends. The
fiftyone_ipintelligence package has no tests of its own, so its builder is
tested here. These tests need no network connection and no resource key.
"""

import json
import unittest
from unittest.mock import Mock

from requests import Response

from fiftyone_pipeline_cloudrequestengine.requestclient import RequestClient
from fiftyone_pipeline_engines.lru_cache import LRUEngineCache
from fiftyone_ipintelligence.ipintelligence_pipelinebuilder import IpIntelligencePipelineBuilder

IP_EVIDENCE = "query.client-ip-51d"
FIRST_ADDRESS = "185.28.167.78"
SECOND_ADDRESS = "2001:4860:4860::8888"


class StandInCloud(RequestClient):
    """
    Stands in for the cloud service, answering each request for data with
    the IP address it was sent as the registered name, and counting them.
    """

    def __init__(self):
        self.data_requests = 0

    def request(self, type, url, content, originHeader, timeout_seconds=None):
        if "accessibleProperties" in url:
            body = {"Products": {"ip": {
                "DataTier": "CloudV4Free",
                "Properties": [{"Name": "RegisteredName", "Type": "String",
                                "Category": "IP Metrics"}]}}}
        elif "evidencekeys" in url:
            body = [IP_EVIDENCE, "server.client-ip-51d"]
        else:
            self.data_requests += 1
            body = {"ip": {
                "registeredname": dict(content or {}).get("client-ip-51d")}}
        response = Mock(spec=Response)
        response.status_code = 200
        response.text = json.dumps(body)
        response.content = response.text.encode("utf-8")
        response.json = lambda: json.loads(response.text)
        return response


class BuilderCacheTests(unittest.TestCase):

    def pipeline(self, cloud, cache, **settings):
        pipeline = IpIntelligencePipelineBuilder(
            resource_key="a-resource-key", http_client=cloud, cache=cache,
            **settings).build()
        self.addCleanup(pipeline.close)
        return pipeline

    @staticmethod
    def registered_name(pipeline, address):
        data = pipeline.create_flowdata()
        data.evidence.add(IP_EVIDENCE, address)
        data.process()
        return data.ip.registeredname.value()

    def test_the_cache_is_added_to_the_cloud_request_engine(self):
        cache = LRUEngineCache()
        pipeline = self.pipeline(StandInCloud(), cache)

        self.assertIs(cache, pipeline.get_element("cloud").cache)
        self.assertFalse(hasattr(pipeline.get_element("ip"), "cache"))

    def test_two_addresses_give_two_results(self):
        pipeline = self.pipeline(StandInCloud(), LRUEngineCache())

        self.assertEqual(
            FIRST_ADDRESS, self.registered_name(pipeline, FIRST_ADDRESS))
        self.assertEqual(
            SECOND_ADDRESS, self.registered_name(pipeline, SECOND_ADDRESS))

    def test_the_same_address_again_is_answered_from_the_cache(self):
        # With the JavaScript builder, the sequence element gives every
        # request a session id, which the Cloud Request Engine never
        # answers from its cache, so the JavaScript builder is off here.
        cloud = StandInCloud()
        pipeline = self.pipeline(
            cloud, LRUEngineCache(), add_javascript_builder=False)

        self.assertEqual(
            FIRST_ADDRESS, self.registered_name(pipeline, FIRST_ADDRESS))
        self.assertEqual(
            SECOND_ADDRESS, self.registered_name(pipeline, SECOND_ADDRESS))
        self.assertEqual(
            FIRST_ADDRESS, self.registered_name(pipeline, FIRST_ADDRESS))
        self.assertEqual(2, cloud.data_requests)


if __name__ == "__main__":
    unittest.main()
