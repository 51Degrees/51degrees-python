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

import os
import unittest

from fiftyone_location.location_pipelinebuilder import LocationPipelineBuilder
from .live_cloud import find_resource_key, live_requests, no_resource_key

location_LAT = '51.4578261';
location_LON = '-0.975922996290084';

resource_key = find_resource_key()
if not resource_key:
    raise unittest.SkipTest(no_resource_key(
        "the location product", "the location properties", several=True))

# The Python types the value of a property can have, by the name of its type in
# the cloud's metadata. A Double that is a whole number can be sent without a
# decimal point, and is then an int.
PYTHON_TYPES = {
    "Array": (list,),
    "Boolean": (bool,),
    "Double": (float, int),
    "Int32": (int,),
    "JavaScript": (str,),
    "String": (str,),
}

class PropertyTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Create a simple pipeline to access the engine with and process it
        # with flow data
        pipeline = LocationPipelineBuilder(
            resource_key=resource_key,
            location_provider="fiftyonedegrees").build()
        cls.addClassCleanup(pipeline.close)
        cls.location_engine = pipeline.get_element("location")
        cls.flowData = pipeline.create_flowdata()
        cls.addClassCleanup(cls.flowData.close)
        cls.flowData.evidence.add('query.51D_Pos_latitude', location_LAT)
        cls.flowData.evidence.add('query.51D_Pos_longitude', location_LON)
        cls.flowData.process()

    def test_available_properties_fiftyonedegrees(self):

        """!
        Tests value types of the properties present present in the engine
        """

        location = self.flowData.get(self.location_engine.datakey)

        # Get list of all the properties in the engine
        properties_list = self.location_engine.get_properties()
        for propertykey, propertymeta in properties_list.items():
            property = propertymeta["name"].lower()
            dd_property_value = location[property]
            self.assertIsNotNone(dd_property_value, "Property: " + property +" is not present in the results.")
            if(dd_property_value.has_value()):
                self.assertIsNotNone(dd_property_value.value(), property + ".value should not be null")
            else:
                self.assertTrue(dd_property_value.no_value_message(), property + ".noValueMessage should not be empty")

    def test_value_types_fiftyonedegrees(self):

        """!
        Tests whether the all the properties present in the engine when initialised with a resource key are accessible.
        """

        location = self.flowData.get(self.location_engine.datakey)

        # Get list of all the properties in the engine
        properties_list = self.location_engine.get_properties()

        # Every property whose value is not of the type its metadata names.
        wrong = []
        compared = 0
        for propertymeta in properties_list.values():
            property_value = location[propertymeta["name"].lower()]
            if not property_value.has_value():
                continue
            compared += 1
            value = property_value.value()
            if type(value) not in PYTHON_TYPES.get(propertymeta["type"], ()):
                wrong.append((propertymeta["name"], propertymeta["type"],
                              type(value).__name__))
        self.assertEqual([], wrong)
        self.assertGreater(compared, 0)
