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
The on-premise metadata example shows the tier and the publish date of its
data file, every component, and the component of each property. It runs on
the free Lite data file.
"""

import unittest

from fiftyone_pipeline_core.logger import Logger

from fiftyone_devicedetection.devicedetection_pipelinebuilder import DeviceDetectionPipelineBuilder
from fiftyone_devicedetection_examples.example_utils import ExampleUtils
from fiftyone_devicedetection_examples.onpremise.metadata_console import MetaDataConsole
from fiftyone_devicedetection_shared.example_constants import LITE_DATAFILE_NAME

DATA_FILE = ExampleUtils.find_file(LITE_DATAFILE_NAME)


@unittest.skipUnless(DATA_FILE, "The free Lite data file was not found.")
class OnPremiseMetadataTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.printed = []
        MetaDataConsole().run(
            DATA_FILE, Logger(min_level="error"), cls.printed.append)
        with DeviceDetectionPipelineBuilder(
                data_file_path=DATA_FILE, performance_profile="LowMemory",
                usage_sharing=False, auto_update=False,
                licence_keys="").build() as pipeline:
            engine = pipeline.get_element("device")
            cls.tier = engine.engine.getProduct()
            cls.published = engine.data_file.get_published_date()
            cls.components = engine.get_components()
            cls.properties = engine.get_properties()

    def test_the_tier_and_the_publish_date_are_shown(self):
        self.assertIn(f"Data file tier: {self.tier}", self.printed)
        self.assertIn(
            f"Data file published: {self.published:%Y-%m-%d}", self.printed)

    def test_each_component_is_shown(self):
        self.assertIn("Components:", self.printed)
        start = self.printed.index("Components:") + 1
        self.assertEqual(
            ["\t" + name for name in self.components],
            self.printed[start:start + len(self.components)])

    def test_each_property_is_shown_with_its_component(self):
        self.assertTrue(self.properties)
        for name, metadata in self.properties.items():
            with self.subTest(name):
                lines = [line for line in self.printed
                         if f"Property - {name}\u001b" in line]
                self.assertEqual(1, len(lines))
                self.assertTrue(lines[0].endswith(
                    f"[Component: {metadata['component']}]"), lines[0])


if __name__ == "__main__":
    unittest.main()
