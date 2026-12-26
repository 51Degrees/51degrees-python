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

"""The device data answers a value a sharing Flow Element set in place of
the one it would read from the native results, without asking them, and
once the results are closed raises for it as for every other property."""

import unittest

from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue

from fiftyone_devicedetection_onpremise.swig_data import SwigData


class Value:

    def __init__(self, value):
        self.value = value

    def hasValue(self):
        return True

    def getValue(self):
        return self.value


class RecordingResults:
    """Stands in for the native results and records what each read asks
    for."""

    def __init__(self):
        self.asked = []

    def getValueAsBool(self, target):
        self.asked.append(target)
        return Value(False)


class FakeElement:
    datakey = "device"
    properties = {
        "iscrawler": {"name": "IsCrawler", "type": "bool"},
        "ismobile": {"name": "IsMobile", "type": "bool"}}
    property_indexes = {"iscrawler": 0, "ismobile": 1}


class SwigDataSetValueTests(unittest.TestCase):

    def test_every_read_gives_the_set_value_without_the_results(self):
        results = RecordingResults()
        data = SwigData(FakeElement(), results)
        self.assertTrue(
            data.set_value("IsCrawler", AspectPropertyValue(value=True)))

        self.assertTrue(data.get("IsCrawler").value())
        self.assertTrue(data.get("iscrawler").value())
        self.assertTrue(data.iscrawler.value())
        self.assertTrue(data["IsCrawler"].value())
        self.assertEqual([], results.asked)

        self.assertFalse(data.ismobile.value())
        self.assertEqual([1], results.asked)

    def test_once_closed_the_set_value_raises_as_every_property_does(self):
        data = SwigData(FakeElement(), RecordingResults())
        data.set_value("IsCrawler", AspectPropertyValue(value=True))
        data.close()

        raised = []
        for read in (lambda: data.get("IsMobile"),
                     lambda: data.get("IsCrawler"),
                     lambda: data.iscrawler,
                     lambda: data["IsCrawler"]):
            with self.assertRaises(Exception) as caught:
                read()
            raised.append(str(caught.exception))
        self.assertEqual(1, len(set(raised)), raised)


if __name__ == "__main__":
    unittest.main()
