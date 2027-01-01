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

"""A failure to read the data file while a property is read reaches the
caller as the native code gives it, and not as a property that is missing.
The engine reads its data file as it goes, and the file is cut short after the
evidence is processed."""

import os
import shutil
import tempfile
import unittest

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_ipintelligence_onpremise.ipintelligence_onpremise import \
    IpIntelligenceOnPremise

from .constants import TestConstants

data_file = TestConstants.get_asn_data_file_path()


class ReadFailureTests(unittest.TestCase):

    def process(self, **options):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.path = os.path.join(folder, "data.ipi")
        shutil.copyfile(data_file, self.path)
        self.element = IpIntelligenceOnPremise(
            data_file_path=self.path, create_temp_data_copy=False,
            performance_profile="LowMemory", **options)
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False}).add(self.element).build()
        self.addCleanup(pipeline.close)
        flowdata = pipeline.create_flowdata()
        self.addCleanup(flowdata.close)
        flowdata.evidence.add("query.client-ip", TestConstants.IPV4_ADDRESS)
        flowdata.process()
        return flowdata.ip

    def cut_short(self):
        # The message for a missing property names the product, which the
        # engine reads from the file.
        product = self.element.engine.getProduct()
        self.element.engine.getProduct = lambda: product
        with open(self.path, "r+b") as file:
            file.truncate(1000)

    def test_a_failed_read_raises_the_native_error(self):
        data = self.process()
        self.cut_short()
        with self.assertRaises(RuntimeError) as raised:
            data.get("asnname")
        self.assertNotIn("excluded", str(raised.exception))

    def test_a_failed_read_of_weighted_values_raises_the_native_error(self):
        data = self.process()
        self.cut_short()
        with self.assertRaises(RuntimeError) as raised:
            data.get_weighted("asnname")
        self.assertNotIn("excluded", str(raised.exception))

    def test_a_property_that_was_left_out_says_so(self):
        data = self.process(restricted_properties=["AsnName"])
        self.cut_short()
        with self.assertRaises(Exception) as raised:
            data.get("asnnumber")
        self.assertEqual(
            "Property asnnumber was excluded from ip",
            str(raised.exception))

    def test_a_name_that_is_not_a_property_says_so(self):
        data = self.process()
        self.cut_short()
        with self.assertRaises(Exception) as raised:
            data.get("notaproperty")
        self.assertEqual(
            "Property notaproperty not found in data for element ip. "
            "Please check that the element and property names are correct.",
            str(raised.exception))


if __name__ == "__main__":
    unittest.main()
