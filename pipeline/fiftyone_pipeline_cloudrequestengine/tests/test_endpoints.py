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

"""Each endpoint of the cloud service has a setting of its own, as the
DataEndPoint, PropertiesEndPoint, and EvidenceKeysEndPoint options of the
cloud request engine specification say. One that isn't set is made from the
base address."""

import unittest

from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine

from .test_evidence_left_out import reply
from .test_discovery_at_build import pipeline_for

BASE = "https://cloud.example/api/v4/"
DATA = "https://data.example/d"
PROPERTIES = "https://properties.example/p"
EVIDENCE_KEYS = "https://keys.example/e"


class StandIn(object):
    """Answers the three requests in the order they are made."""

    def __init__(self):
        self.requests = []

    def request(self, type, url, content, origin):
        self.requests.append((type, url, content))
        return reply((
            {"Products": {}}, ["header.user-agent"],
            {"device": {"ismobile": True}})[len(self.requests) - 1])


class EndpointTests(unittest.TestCase):

    def requests(self, **settings):
        """The requests made to build an engine and process once."""

        client = StandIn()
        pipeline_for(CloudRequestEngine({
            "cloud_endpoint": BASE, "http_client": client,
            **settings})).create_flowdata().process()
        return client.requests

    def addresses(self, **settings):
        return [url for _, url, _ in self.requests(**settings)]

    def test_each_endpoint_is_used_as_it_is_given(self):
        requests = self.requests(
            resource_key="key", data_endpoint=DATA,
            properties_endpoint=PROPERTIES,
            evidence_keys_endpoint=EVIDENCE_KEYS)

        self.assertEqual(
            [PROPERTIES + "?resource=key", EVIDENCE_KEYS, DATA],
            [url for _, url, _ in requests])
        # The address has no key in it, so the body names it.
        self.assertEqual("key", requests[2][2]["resource"])

    def test_one_endpoint_leaves_the_others_on_the_base_address(self):
        base = [BASE + "accessibleProperties?resource=key",
                BASE + "evidencekeys", BASE + "key.json?"]
        for place, name, address, expected in (
                (0, "properties_endpoint", PROPERTIES,
                 PROPERTIES + "?resource=key"),
                (1, "evidence_keys_endpoint", EVIDENCE_KEYS, EVIDENCE_KEYS),
                (2, "data_endpoint", DATA, DATA)):
            with self.subTest(name=name):
                self.assertEqual(
                    base[:place] + [expected] + base[place + 1:],
                    self.addresses(resource_key="key", **{name: address}))

    def test_an_endpoint_that_is_empty_or_none_is_not_set(self):
        for value in (None, "", " "):
            with self.subTest(value=value):
                self.assertEqual(
                    [BASE + "accessibleProperties?resource=key",
                     BASE + "evidencekeys", BASE + "key.json?"],
                    self.addresses(
                        resource_key="key", data_endpoint=value,
                        properties_endpoint=value,
                        evidence_keys_endpoint=value))

    def test_a_properties_endpoint_keeps_its_own_query_string(self):
        self.assertEqual(
            PROPERTIES + "?a=b&resource=key",
            self.addresses(resource_key="key",
                           properties_endpoint=PROPERTIES + "?a=b")[0])

    def test_a_licence_key_alone_is_posted_to_each_endpoint(self):
        requests = self.requests(
            license_key="ABCDEFGHIJKL",
            requested_properties=["device.ismobile"], data_endpoint=DATA,
            properties_endpoint=PROPERTIES)

        self.assertEqual(("POST", PROPERTIES), requests[0][:2])
        self.assertEqual(("POST", DATA), requests[2][:2])
        self.assertEqual("ABCDEFGHIJKL", requests[2][2]["license"])


if __name__ == "__main__":
    unittest.main()
