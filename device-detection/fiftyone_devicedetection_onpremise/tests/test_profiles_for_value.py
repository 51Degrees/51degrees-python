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

"""The ids of the profiles that hold a value of a property, which the engine
gives with or without an index of that property's values."""

import unittest

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_devicedetection_onpremise.constants import ENGINE_CLOSED
from fiftyone_devicedetection_onpremise.devicedetection_onpremise import \
    DeviceDetectionOnPremise

data_file = "../../cxx/data/device-detection/51Degrees-LiteV4.1.hash"


class ProfilesForValueTests(unittest.TestCase):

    def build(self, **options):
        element = DeviceDetectionOnPremise(data_file_path=data_file, **options)
        pipeline = PipelineBuilder(
            {"add_javascript_builder": False}).add(element).build()
        self.addCleanup(pipeline.close)
        return element

    def profiles_holding(self, element, name, value):
        """The ids the data file's own metadata gives, read profile by
        profile."""
        metadata = element.engine.getMetaData()
        profiles = metadata.getProfiles()
        ids = []
        for index in range(profiles.getSize()):
            profile = profiles.getByIndex(index)
            values = metadata.getValuesForProfile(profile)
            for place in range(values.getSize()):
                held = values.getByIndex(place)
                if held.getName() == value and metadata.getPropertyForValue(
                        held).getName() == name:
                    ids.append(profile.getProfileId())
                    break
        return ids

    def test_the_ids_are_those_of_the_profiles_holding_the_value(self):
        element = self.build()
        ids = element.get_profile_ids_for_property_value(
            "PlatformName", "iOS")
        self.assertNotEqual([], ids)
        self.assertEqual(
            self.profiles_holding(element, "PlatformName", "iOS"), ids)

    def test_an_indexed_property_gives_the_same_ids(self):
        ids = self.build().get_profile_ids_for_property_value(
            "PlatformName", "iOS")
        for names in (["PlatformName", "BrowserName"],
                      "PlatformName, BrowserName"):
            with self.subTest(names):
                element = self.build(indexed_properties=names)
                self.assertEqual(
                    ["PlatformName", "BrowserName"],
                    list(element.config.getIndexedProperties()))
                self.assertEqual(
                    ids, element.get_profile_ids_for_property_value(
                        "PlatformName", "iOS"))

    def test_no_property_is_indexed_unless_it_is_named(self):
        self.assertEqual(
            [], list(self.build().config.getIndexedProperties()))

    def test_names_and_values_are_matched_with_their_case(self):
        element = self.build(indexed_properties=["PlatformName"])
        for name, value in (("PlatformName", "ios"), ("PlatformName", "none"),
                            ("platformname", "iOS"), ("NotAProperty", "iOS")):
            with self.subTest(name=name, value=value):
                self.assertEqual(
                    [], element.get_profile_ids_for_property_value(
                        name, value))

    def test_a_closed_engine_says_so(self):
        element = self.build()
        element.close()
        with self.assertRaises(Exception) as raised:
            element.get_profile_ids_for_property_value("PlatformName", "iOS")
        self.assertEqual(ENGINE_CLOSED, str(raised.exception))


if __name__ == "__main__":
    unittest.main()
