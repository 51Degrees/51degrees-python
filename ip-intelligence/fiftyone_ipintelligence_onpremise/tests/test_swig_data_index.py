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

"""Element Data reads each property by its index in the list of names the
engine was built with, through the engine's table, so the same index names
the same property after a reload."""

import unittest

from fiftyone_ipintelligence_onpremise.constants import RESULTS_CLOSED
from fiftyone_ipintelligence_onpremise.swig_data import SwigData
from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue


class Value:

    def __init__(self, value):
        self.value = value

    def hasValue(self):
        return True

    def getValue(self):
        return self.value


class RecordingResults:
    """Stands in for the native results and records what each read asks for."""

    def __init__(self):
        self.asked = []

    def read(self, target):
        self.asked.append(target)
        return Value(True)

    getValueAsBool = read
    getValueAsInteger = read



class WeightedItem:

    def __init__(self, value, weight):
        self.value = value
        self.weight = weight

    def getValue(self):
        return self.value

    def getWeight(self):
        return self.weight


class WeightedResults:
    """Stands in for the native results, with weighted reads only. Each gives
    the name of the read and two values."""

    def __init__(self, values):
        self.values = values
        self.asked = []

    def __getattr__(self, read):
        def answer(target):
            self.asked.append((read, target))
            return Value([
                WeightedItem(self.values[0], 0.75),
                WeightedItem(self.values[1], 0.25)])
        return answer


class FakeElement:
    datakey = "ip"
    properties = {
        "isproxy": {"name": "IsProxy", "type": "bool"},
        "accuracyradius": {"name": "AccuracyRadius", "type": "int"},
        "notbuilt": {"name": "NotBuilt", "type": "int"}}
    # The build-time names were AccuracyRadius then IsProxy.
    property_indexes = {"accuracyradius": 0, "isproxy": 1}


class SwigDataIndexTests(unittest.TestCase):

    def test_each_read_goes_by_the_build_time_index(self):
        results = RecordingResults()
        data = SwigData(FakeElement(), results)
        self.assertTrue(data.get("IsProxy").value())
        data.get("accuracyradius")
        # Each read asks the native results once or more, always by the
        # index.
        self.assertEqual({1, 0}, set(results.asked))

    def test_a_name_outside_the_table_is_read_by_name(self):
        results = RecordingResults()
        SwigData(FakeElement(), results).get("notbuilt")
        self.assertEqual({"NotBuilt"}, set(results.asked))

    def test_a_property_of_each_type_is_read_as_weighted_values(self):
        text = ("getValuesAsWeightedUTF8StringList", (b"US", b"GB"),
                ["US", "GB"])
        whole = ("getValuesAsWeightedIntegerList", (1, 2), [1, 2])
        real = ("getValuesAsWeightedDoubleList", (1.5, 2.5), [1.5, 2.5])
        flag = ("getValuesAsWeightedBoolList", (True, False), [True, False])
        types = {
            "string": text, "javascript": text, "ipaddress": text,
            "wkb": text, "wkbr": text, "string[]": text, "other": text,
            "weightedstring": text, "weightedwkb": text,
            "weightedwkbr": text, "weightedipaddress": text,
            "weightedbyte": text,
            "int": whole, "weightedint": whole,
            "single": real, "double": real, "weightedsingle": real,
            "weighteddouble": real,
            "bool": flag, "weightedbool": flag}

        for name, (read, values, expected) in types.items():
            with self.subTest(type=name):
                element = FakeElement()
                element.properties = {
                    "example": {"name": "Example", "type": name}}
                element.property_indexes = {"example": 7}
                results = WeightedResults(values)
                self.assertEqual(
                    [{"value": expected[0], "weighting": 0.75},
                     {"value": expected[1], "weighting": 0.25}],
                    SwigData(element, results).get_weighted("EXAMPLE").value())
                self.assertEqual([(read, 7)], results.asked)

    def test_a_weighted_coordinate_is_rounded(self):
        element = FakeElement()
        element.properties = {
            "latitude": {"name": "Latitude", "type": "single"}}
        data = SwigData(element, WeightedResults((18.54274117, 1.0625)))
        self.assertEqual(
            [18.543, 1.063],
            [item["value"] for item in data.get_weighted("Latitude").value()])

    def test_the_weighted_values_are_the_engines_own(self):
        data = SwigData(FakeElement(), WeightedResults((1, 2)), "192.0.2.1")
        data._set_values = {
            "accuracyradius": AspectPropertyValue(no_value_message="set"),
            "ip": AspectPropertyValue(value="set"),
            "added": AspectPropertyValue(value="set")}
        self.assertEqual("set", data.get("ip").value())
        self.assertEqual(
            [{"value": 1, "weighting": 0.75}, {"value": 2, "weighting": 0.25}],
            data.get_weighted("AccuracyRadius").value())
        self.assertEqual(
            [{"value": "192.0.2.1", "weighting": 1.0}],
            data.get_weighted("ip").value())
        with self.assertRaisesRegex(Exception, "Property added not found"):
            data.get_weighted("added")

    def test_an_excluded_property_raises_as_get_does(self):
        element = FakeElement()
        element.restricted_property_keys = {"isproxy"}
        data = SwigData(element, WeightedResults((1, 2)))
        for read in (data.get, data.get_weighted):
            with self.assertRaisesRegex(
                    Exception, "Property AccuracyRadius was excluded"):
                read("AccuracyRadius")
        data.close()
        with self.assertRaisesRegex(Exception, RESULTS_CLOSED):
            data.get_weighted("IsProxy")


if __name__ == "__main__":
    unittest.main()
