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
The on-premise metadata example shows what the engine knows about its data
file: the tier and the publish date, each property with its component, and
the evidence keys it accepts. It runs on the free ASN data file.
"""

import unittest

from fiftyone_pipeline_core.logger import Logger

from fiftyone_ipintelligence.ipintelligence_pipelinebuilder import IpIntelligencePipelineBuilder
from fiftyone_ipintelligence_examples.example_utils import ExampleUtils
from fiftyone_ipintelligence_examples.onpremise.metadata_console import MetadataConsole
from fiftyone_ipintelligence_shared.example_constants import ASN_DATAFILE_NAME

DATA_FILE = ExampleUtils.find_file(ASN_DATAFILE_NAME)


@unittest.skipUnless(DATA_FILE, "The free ASN data file was not found.")
class OnPremiseMetadataTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.printed = []
        MetadataConsole().run(
            DATA_FILE, Logger(min_level="error"), cls.printed.append)
        with IpIntelligencePipelineBuilder(
                data_file_path=DATA_FILE, performance_profile="LowMemory",
                usage_sharing=False, auto_update=False,
                licence_keys="").build() as pipeline:
            engine = pipeline.get_element("ip")
            cls.tier = engine.engine.getProduct()
            cls.published = engine.data_file.get_published_date()
            cls.properties = list(engine.properties.values())
            cls.keys = list(engine.get_evidence_key_filter().list)

    def test_the_tier_and_the_publish_date_are_shown(self):
        self.assertIn(f"  Tier: {self.tier}", self.printed)
        self.assertIn(
            f"  Published: {self.published:%Y-%m-%d}", self.printed)

    def test_each_property_is_shown_with_its_component(self):
        self.assertTrue(self.properties)
        for metadata in self.properties:
            with self.subTest(metadata["name"]):
                self.assertTrue(metadata["component"])
                self.assertIn(
                    f"  {metadata['name']} ({metadata['type']}) - "
                    f"category: {metadata['category']}, "
                    f"component: {metadata['component']}", self.printed)

    def test_each_evidence_key_is_shown(self):
        self.assertIn("query.client-ip", self.keys)
        self.assertIn("Accepted evidence keys:", self.printed)
        shown = self.printed[self.printed.index("Accepted evidence keys:"):]
        for key in self.keys:
            self.assertIn(f"  {key}", shown)


if __name__ == "__main__":
    unittest.main()
