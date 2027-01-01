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

"""The ignore flow data evidence filter keeps the requests whose evidence
matches it out of usage sharing. See
https://github.com/51Degrees/specifications/blob/main/pipeline-specification/pipeline-elements/usage-sharing-element.md#configuration-options"""

import unittest

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines_fiftyone.share_usage import ShareUsage

from .test_share_usage_accepts_no_evidence import (
    NO_DEFAULT_ELEMENTS, pipeline_with, request_evidence, usage_element)


class ShareUsageIgnoreFilterTests(unittest.TestCase):

    def is_shared(self, ignored, evidence):
        usage = usage_element(ignore_flow_data_evidence_filter=ignored)
        data = pipeline_with(usage).create_flowdata()
        data.evidence.add_from_dict(evidence)
        data.process()
        self.assertEqual({}, dict(data.errors))
        return len(usage.share_data) == 1

    def test_a_request_that_matches_an_entry_is_not_shared(self):
        ignored = "header.user-agent:monitor, query.probe:a:b"
        for evidence, shared in (
                ({"header.user-agent": "monitor"}, False),
                ({"Header.User-Agent": "monitor"}, False),
                ({"header.user-agent": "person", "query.probe": "a:b"}, False),
                ({"header.user-agent": "Monitor"}, True),
                ({"header.user-agent": "monitor/2"}, True),
                ({"header.x-test": "monitor"}, True)):
            with self.subTest(evidence=evidence):
                self.assertEqual(shared, self.is_shared(ignored, evidence))

    def test_the_entries_can_be_a_list(self):
        self.assertFalse(self.is_shared(
            ["header.user-agent:one, two"], {"header.user-agent": "one, two"}))

    def test_a_value_only_in_the_web_request_is_matched(self):
        self.assertFalse(self.is_shared(
            "header.x-monitor:yes",
            request_evidence({"User-Agent": "a", "X-Monitor": "yes"})))

    def test_every_request_is_shared_when_it_is_not_set(self):
        for ignored in (None, "", []):
            with self.subTest(ignored=ignored):
                self.assertTrue(self.is_shared(
                    ignored, {"header.user-agent": "monitor"}))

    def test_an_entry_with_no_key_or_colon_is_refused(self):
        for ignored in ("header.user-agent", "a:b, monitor", ":monitor"):
            with self.subTest(ignored=ignored):
                with self.assertRaises(ValueError) as raised:
                    ShareUsage(ignore_flow_data_evidence_filter=ignored)
                self.assertIn("ignore_flow_data_evidence_filter",
                              str(raised.exception))

    def test_a_configuration_can_set_it(self):
        pipeline = PipelineBuilder(
            NO_DEFAULT_ELEMENTS).build_from_configuration({
                "PipelineOptions": {"Elements": [{
                    "elementName": "ShareUsage",
                    "elementPath":
                        "fiftyone_pipeline_engines_fiftyone.share_usage",
                    "elementParameters": {
                        "requested_package_size": 1000,
                        "endpoint": "http://127.0.0.1:9",
                        "ignore_flow_data_evidence_filter":
                            "header.user-agent:monitor"}}]}})
        usage = pipeline.get_element("shareusage")
        for agent in ("monitor", "person"):
            data = pipeline.create_flowdata()
            data.evidence.add("header.user-agent", agent)
            data.process()

        self.assertEqual(1, len(usage.share_data))
        self.assertIn("person", usage.share_data[0])


if __name__ == "__main__":
    unittest.main()
