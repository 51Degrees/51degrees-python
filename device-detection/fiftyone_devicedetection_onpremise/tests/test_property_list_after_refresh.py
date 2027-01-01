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

"""After a refresh the engine lists the properties of the data it now has. The
later data here is the free Lite data file with one property given another
name, so it has no IsMobile."""

import unittest

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines.datafile_update_service import \
    DataFileUpdateService
from fiftyone_devicedetection_onpremise.devicedetection_onpremise import \
    DeviceDetectionOnPremise

data_file = "../../cxx/data/device-detection/51Degrees-LiteV4.1.hash"


class PropertyListAfterRefreshTests(unittest.TestCase):

    def setUp(self):
        with open(data_file, "rb") as file:
            self.data = file.read()
        self.later = self.data.replace(b"IsMobile\0", b"IsMobilf\0")
        self.assertNotEqual(self.data, self.later)
        self.service = DataFileUpdateService()
        self.element = DeviceDetectionOnPremise(
            data_file_path=data_file, download=False)
        self.pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "data_file_update_service": self.service
        }).add(self.element).build()
        self.addCleanup(self.pipeline.close)

    def refresh(self, data):
        # Refreshed from memory, so the data file on disk is left alone.
        self.element.data_file.data = data
        self.element.data_file.refresh()

    def read(self):
        with self.pipeline.create_flowdata() as flowdata:
            flowdata.evidence.add("header.user-agent",
        "Mozilla/5.0 (iPhone; CPU iPhone OS 11_2 like Mac OS X) "
        "AppleWebKit/604.4.7 (KHTML, like Gecko) Mobile/15C114")
            flowdata.process()
            return flowdata.device.get("ismobile")

    def test_the_list_follows_the_data(self):
        listed = self.element.get_properties()
        self.assertIn("ismobile", listed)

        self.refresh(self.later)
        later = self.element.get_properties()
        self.assertEqual({"ismobile"}, set(listed) - set(later))

        self.refresh(self.data)
        self.assertEqual(listed, self.element.get_properties())

    def test_a_property_the_data_no_longer_has_reads_as_no_value(self):
        self.assertTrue(self.read().has_value())
        for _ in range(2):
            self.refresh(self.later)
            value = self.read()
            self.assertFalse(value.has_value())
            self.assertTrue(value.no_value_message())

        self.refresh(self.data)
        self.assertTrue(self.read().has_value())

    def test_each_property_listed_says_it_is_available(self):
        for name, metadata in self.element.get_properties().items():
            with self.subTest(name):
                self.assertIs(True, metadata["available"])


if __name__ == "__main__":
    unittest.main()
