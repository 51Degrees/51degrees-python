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

"""
No cloud console example shares usage, so each one says that production
should, and how, as device-detection-specification/required-examples.md asks.
Doing what they say puts a usage sharing element last. The pipelines are made
against a stand-in for the cloud service, and no request is processed, so
these tests need no key and no network, and nothing is shared.
"""

import os
import unittest
from pathlib import Path
from unittest import mock

import json5

from fiftyone_devicedetection_cloud.devicedetection_cloud_pipelinebuilder import DeviceDetectionCloudPipelineBuilder
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines_fiftyone.share_usage import ShareUsage

from fiftyone_devicedetection_examples import cloud
from fiftyone_devicedetection_examples.example_utils import ExampleUtils

from . import test_cloud_lookups_without_hardware as hardware
from . import test_cloud_paid_key_note as detection

CLOUD = Path(cloud.__file__).parent

# The examples that read their pipeline from a configuration file.
CONFIGURED = ["gettingstarted_console", "taclookup_console"]


def with_usage_sharing(name):
    """The example's configuration with the usage sharing element in it,
    which the file shows commented out."""
    lines = CLOUD.joinpath(name + ".json").read_text(
        encoding="utf-8").splitlines()
    start = next(index for index, line in enumerate(lines)
                 if line.strip() == "// , {")
    for index in range(start, start + 4):
        lines[index] = lines[index].replace("//", "", 1)
    config = json5.loads("\n".join(lines))
    ExampleUtils.set_resource_key_in_config(config, detection.RESOURCE_KEY)
    return config


class UsageSharingCommentTests(unittest.TestCase):

    def assert_shares_last(self, pipeline):
        with pipeline:
            self.assertIsInstance(pipeline.flow_elements[-1], ShareUsage)

    def test_each_console_example_says_to_share_usage_in_production(self):
        examples = [path for path in sorted(CLOUD.glob("*.py"))
                    if path.name != "__init__.py"]
        self.assertEqual(6, len(examples))
        for path in examples:
            with self.subTest(path.name):
                source = path.read_text(encoding="utf-8")
                self.assertIn("In production turn it on", source)
                self.assertIn("ShareUsage element", source)

    def test_the_element_each_configuration_shows_can_be_used(self):
        for name in CONFIGURED:
            with self.subTest(name), hardware.stand_in_cloud() as server, \
                    mock.patch.dict(os.environ, {
                        ExampleUtils.CLOUD_ENDPOINT_ENV_VAR:
                            f"http://127.0.0.1:{server.server_address[1]}"
                            "/api/v4/"}):
                self.assert_shares_last(
                    PipelineBuilder().build_from_configuration(
                        with_usage_sharing(name)))

    def test_the_element_can_be_added_in_code(self):
        with detection.stand_in_cloud(detection.FREE_PROPERTIES):
            self.assert_shares_last(
                DeviceDetectionCloudPipelineBuilder(
                    resource_key=detection.RESOURCE_KEY)
                .add(ShareUsage()).build())


if __name__ == "__main__":
    unittest.main()
