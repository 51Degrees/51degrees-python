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

"""Each warning the Cloud Request Engine gives is logged as well, to the log
of each pipeline the engine is in. One given before that is logged to the
first pipeline the engine is added to. Each is still given through Python's
warnings."""

import json
import unittest
import warnings

import requests

from .test_discovery_at_build import (
    EVIDENCE_KEYS, PROPERTIES, RESOURCE_KEY, RETRY_WARNING, DiscoveryClient,
    RecordingLogger, build, build_quietly, pipeline_for)

WARNED = json.dumps({"device": {"value": 1}, "warnings": ["W1"]})


def process(pipeline, evidence, action="always"):
    """Process the evidence, and give the FlowData and the text of each
    Python warning given meanwhile."""

    data = pipeline.create_flowdata()
    data.evidence.add_from_dict(evidence)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter(action)
        data.process()
    return data, [str(warning.message) for warning in caught]


class WarningsLoggedTests(unittest.TestCase):

    def setUp(self):
        self.logger = RecordingLogger()

    def logged(self):
        return [message for level, message in self.logger.logged
                if level == "warning"]

    def test_a_warning_of_an_answer_is_logged_and_given(self):
        pipeline = pipeline_for(
            build(DiscoveryClient(WARNED)), logger=self.logger)

        given = []
        with warnings.catch_warnings(record=True) as caught:
            # Python shows a repeated warning once.
            warnings.simplefilter("default")
            for _ in range(3):
                pipeline.create_flowdata().process()
            given = [str(warning.message) for warning in caught]

        self.assertEqual(["W1"], given)
        self.assertEqual(["W1"] * 3, self.logged())

    def test_a_warning_turned_into_an_error_is_logged_and_raised(self):
        pipeline = pipeline_for(
            build(DiscoveryClient(WARNED)), suppress=True, logger=self.logger)

        data, _ = process(pipeline, {}, "error")

        self.assertIsInstance(
            data.errors["cloud"].exception_instance, UserWarning)
        self.assertEqual(["W1"], self.logged())

    def test_a_warning_goes_to_the_log_of_each_pipeline(self):
        engine = build(DiscoveryClient(WARNED))
        other = RecordingLogger()
        pipeline_for(engine, logger=other)

        process(pipeline_for(engine, logger=self.logger), {})

        self.assertEqual(["W1"], self.logged())
        self.assertIn(("warning", "W1"), other.logged)

    def test_the_warnings_about_a_request_are_logged(self):
        cases = (
            ({"a.value": "1", "b.value": "2"}, {}, "evidence conflicts"),
            ({"server.license": "1"}, {}, "is not sent"),
            ({}, {"requested_properties": ["device.other"]}, "device.other"))
        for evidence, settings, expected in cases:
            with self.subTest(expected=expected):
                self.logger.logged = []
                pipeline = pipeline_for(
                    build(DiscoveryClient(), **settings), logger=self.logger)
                _, given = process(pipeline, evidence)
                self.assertEqual(1, len(given), given)
                self.assertIn(expected, given[0])
                self.assertEqual(given, self.logged())

    def test_a_failure_when_the_engine_is_built_is_logged_by_the_first_pipeline(self):
        def fail(url):
            raise requests.ConnectionError("No answer from " + url)

        client = DiscoveryClient()
        client.failures = {PROPERTIES: fail, EVIDENCE_KEYS: fail}

        engine = build_quietly(client)
        pipeline_for(engine, logger=self.logger)

        self.assertEqual(1, len(self.logged()))
        text = self.logged()[0]
        self.assertIn(RETRY_WARNING, text)
        self.assertIn(PROPERTIES, text)
        self.assertNotIn(RESOURCE_KEY, text)

        # Another pipeline does not log it again.
        other = RecordingLogger()
        pipeline_for(engine, logger=other)
        self.assertNotIn(text, [message for _, message in other.logged])


if __name__ == "__main__":
    unittest.main()
