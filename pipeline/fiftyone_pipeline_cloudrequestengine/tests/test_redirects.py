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
No request the Cloud Request Engine makes follows a redirect, whatever
credential it carries. A redirect is a failure whose error names the
endpoint and the status code and holds no credential, and the server it
points to receives nothing. The engine uses its own RequestClient against
stand-in servers on local ports.
"""

import json
import unittest

from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_cloudrequestengine.cloudrequestexception import \
    CloudRequestException
from fiftyone_pipeline_cloudrequestengine.constants import Constants
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

from .redirect_servers import RedirectServers

RESOURCE = "redirect-test-resource-key"
LICENCE = "REDIRECTTESTLICENCE123"

# What the engine discovered, so it is built without a request.
DISCOVERY = json.dumps({
    Constants.DISCOVERY_STATE_EVIDENCE_KEYS: ["header.user-agent"],
    Constants.DISCOVERY_STATE_ACCESSIBLE_PROPERTIES: {"Products": {
        "device": {"Properties": [{"Name": "IsMobile", "Type": "Bool"}]}}}})

CREDENTIALS = (
    {"resource_key": RESOURCE},
    {"license_key": LICENCE, "requested_properties": "device.ismobile"},
    {"resource_key": RESOURCE, "license_key": LICENCE})


class RedirectTests(unittest.TestCase):

    def engine(self, servers, credentials):
        settings = dict(credentials)
        settings["cloud_endpoint"] = servers.first_url + "/api/v4/"
        settings["discovery_state"] = DISCOVERY
        return CloudRequestEngine(settings)

    def assert_redirect_error(self, servers, status, error):
        message = str(error)
        self.assertIsInstance(error, CloudRequestException)
        self.assertEqual(status, error.httpStatusCode)
        self.assertIn(servers.first_url + "/api/v4/", message)
        self.assertIn(str(status), message)
        for secret in (RESOURCE, LICENCE):
            self.assertNotIn(secret, message)

    def test_discovery_requests_do_not_follow_a_redirect(self):
        for status in (302, 307):
            for credentials in CREDENTIALS:
                with RedirectServers(status) as servers:
                    engine = self.engine(servers, credentials)
                    for name in ("get_engine_properties",
                                 "get_evidence_keys"):
                        with self.subTest(status=status, call=name,
                                          credentials=sorted(credentials)):
                            with self.assertRaises(
                                    CloudRequestException) as raised:
                                getattr(engine, name)()
                            self.assert_redirect_error(
                                servers, status, raised.exception)
                    self.assertEqual([], servers.second_requests)

    def test_the_json_call_does_not_follow_a_redirect(self):
        for status in (302, 307):
            for credentials in CREDENTIALS:
                with self.subTest(status=status,
                                  credentials=sorted(credentials)):
                    with RedirectServers(status) as servers:
                        pipeline = PipelineBuilder({
                            "add_javascript_builder": False,
                            "use_setheader_properties": False,
                            "suppress_process_exceptions": True}) \
                            .add(self.engine(servers, credentials)).build()
                        data = pipeline.create_flowdata()
                        data.evidence.add("header.user-agent", "Mozilla/5.0")
                        data.process()
                        pipeline.close()
                        self.assertEqual(["cloud"], list(data.errors))
                        self.assert_redirect_error(
                            servers, status,
                            data.errors["cloud"].exception_instance)
                        self.assertEqual([], servers.second_requests)


if __name__ == "__main__":
    unittest.main()
