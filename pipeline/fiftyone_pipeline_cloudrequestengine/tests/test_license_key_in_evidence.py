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
A License Key given as evidence is left out of errors and warnings, and a
request that has one is cached as any other is.
"""

import unittest
import warnings

from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines.basic_dictionary_cache import \
    BasicDictionaryCache

from .test_human_confidence import API, StandIn, reply

KEY = "EVIDENCEKEY-0001"
TEXT = "the value '%s' is not valid"


class LicenseKeyInEvidenceTests(unittest.TestCase):

    def process(self, answer, evidence, times=1, cache=None):
        """The texts of the errors and warnings of the last request."""
        self.cloud = StandIn()
        self.cloud.answer = answer
        engine = CloudRequestEngine({
            "resource_key": "resource_key", "http_client": self.cloud,
            "cloud_endpoint": API})
        if cache is not None:
            engine.set_cache(cache)
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False,
            "suppress_process_exceptions": True}).add(engine).build()
        self.addCleanup(pipeline.close)
        for _ in range(times):
            data = pipeline.create_flowdata()
            data.evidence.add("header.user-agent", "Mozilla/5.0")
            for key, value in evidence.items():
                data.evidence.add(key, value)
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                data.process()
        return [str(error.exception_instance)
                for error in data.errors.values()] + \
            [str(one.message) for one in caught]

    def test_it_is_left_out_of_an_error_and_a_warning(self):
        for key in ("fiftyone.license-key", "server.License-Key", "license-key",
                    "header.license-key", "query.license-key"):
            for value, shown in (
                    (KEY, "(hidden)"),
                    (KEY + ",OTHERKEY-0002", "(hidden)")):
                for answer in (
                        reply({"errors": [TEXT % value]}, 400),
                        reply({"warnings": [TEXT % value], "device": {}})):
                    with self.subTest(key=key, value=value):
                        texts = self.process(answer, {key: value})
                        self.assertEqual(1, len(texts))
                        self.assertIn(TEXT % shown, texts[0])

    def test_a_request_with_one_is_cached(self):
        for key in ("fiftyone.license-key", "header.license-key"):
            with self.subTest(key=key):
                self.process(reply({"device": {"ismobile": True}}),
                             {key: KEY}, 3, BasicDictionaryCache())
                self.assertEqual(1, len(self.cloud.data_requests))


if __name__ == "__main__":
    unittest.main()
