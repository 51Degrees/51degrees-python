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

"""The JSON Builder gives each weighted value the rawweighting key that the
Serializing section of the weighted values page of the specification names,
from 0 to 65535, beside the weighting key from 0 to 1."""

import json
import struct
import unittest

from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue
from fiftyone_pipeline_core.elementdata_dictionary import ElementDataDictionary
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.jsonbundler import json_value
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder


class WeightedElement(FlowElement):

    def __init__(self, value):
        super(WeightedElement, self).__init__()
        self.datakey = "ip"
        self.properties = {"mcc": {"name": "Mcc", "type": "array"}}
        self.value = value

    def process_internal(self, flowdata):
        flowdata.set_element_data(
            ElementDataDictionary(self, {"mcc": self.value}))


class JsonBuilderWeightedValueTests(unittest.TestCase):

    def process(self, value):
        pipeline = PipelineBuilder({}).add(WeightedElement(value)).build()
        self.addCleanup(pipeline.close)
        flowdata = pipeline.create_flowdata()
        flowdata.process()
        return flowdata

    def test_a_weighted_value_has_both_weightings(self):
        weighted = [{"value": "234", "weighting": 32768 / 65535},
                    {"value": "235", "weighting": 32767 / 65535}]
        expected = [
            {"value": "234", "weighting": 32768 / 65535,
             "rawweighting": 32768},
            {"value": "235", "weighting": 32767 / 65535,
             "rawweighting": 32767}]
        for value in (AspectPropertyValue(value=weighted), weighted):
            with self.subTest(type=type(value).__name__):
                flowdata = self.process(value)
                self.assertEqual(
                    expected, flowdata.jsonbundler.json["ip"]["mcc"])
                self.assertIn(
                    '"rawweighting": 32768',
                    json.dumps(flowdata.jsonbundler.json))

    def test_the_value_in_the_element_data_is_unchanged(self):
        weighted = [{"value": "234", "weighting": 1.0}]
        flowdata = self.process(AspectPropertyValue(value=weighted))
        self.assertEqual(
            [{"value": "234", "weighting": 1.0}],
            flowdata.ip.mcc.value())

    def test_every_raw_weighting_is_given_back_exactly(self):
        """The cloud engine divides the raw weighting as a double, and the
        on-premise engine as a single precision number."""

        for raw in range(65536):
            double = raw / 65535
            single = struct.unpack("f", struct.pack("f", double))[0]
            for weighting in (double, single):
                written = json_value({"value": 1, "weighting": weighting})
                self.assertEqual(raw, written.get("rawweighting"), weighting)

    def test_a_record_that_is_not_a_weighted_value_is_unchanged(self):
        for record in (
                {"value": 1, "weighting": 300},
                {"value": 1, "weighting": -0.5},
                {"value": 1, "weighting": float("inf")},
                {"value": 1, "weighting": True},
                {"value": 1, "weighting": "0.5"},
                {"value": 1, "weighting": 0.5, "unit": "kg"},
                {"value": 1, "weighting": 0.5, "rawweighting": 7},
                {"weighting": 0.5},
                {"value": 1}):
            with self.subTest(record=record):
                self.assertEqual(record, json_value(record))
                self.assertEqual(
                    [record],
                    self.process([record]).jsonbundler.json["ip"]["mcc"])


if __name__ == "__main__":
    unittest.main()
