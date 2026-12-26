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

"""
A point in time is written to JSON as ISO 8601 text, as the other Pipeline
languages write it, so the JavaScript builder and the web integration can
write the JSON. The value read from the data keeps its type.
"""

import json
import unittest
from datetime import date, datetime, timedelta, timezone

from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue
from fiftyone_pipeline_core.elementdata_dictionary import ElementDataDictionary
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

SIGNED = datetime(2025, 1, 1, tzinfo=timezone.utc)
HALF_SECOND = SIGNED + timedelta(microseconds=500000)
NAIVE = datetime(2025, 1, 1, 12, 30)


class TimesElement(FlowElement):

    def __init__(self):
        super(TimesElement, self).__init__()
        self.datakey = "times"
        self.properties = {
            "signed": {"name": "Signed", "type": "datetime"},
            "half": {"name": "Half", "type": "datetime"},
            "naive": {"name": "Naive", "type": "datetime"},
            "day": {"name": "Day", "type": "date"},
            "list": {"name": "List", "type": "array"},
            "records": {"name": "Records", "type": "array"}}

    def process_internal(self, flowdata):
        flowdata.set_element_data(ElementDataDictionary(self, {
            "Signed": AspectPropertyValue(value=SIGNED),
            "Half": AspectPropertyValue(value=HALF_SECOND),
            "Naive": NAIVE,
            "Day": AspectPropertyValue(value=date(2025, 1, 2)),
            "List": AspectPropertyValue(value=[SIGNED]),
            "Records": [{"When": AspectPropertyValue(value=SIGNED)}]}))


def process():
    pipeline = PipelineBuilder().add(TimesElement()).build()
    flowdata = pipeline.create_flowdata()
    flowdata.process()
    pipeline.close()
    return flowdata


class JsonBundlerDateTimeTests(unittest.TestCase):

    def test_a_point_in_time_is_iso_8601_text(self):
        written = process().jsonbundler.json["times"]
        self.assertEqual("2025-01-01T00:00:00+00:00", written["signed"])
        self.assertEqual("2025-01-01T00:00:00.5+00:00", written["half"])
        self.assertEqual("2025-01-01T12:30:00", written["naive"])
        self.assertEqual("2025-01-02", written["day"])
        self.assertEqual(["2025-01-01T00:00:00+00:00"], written["list"])
        self.assertEqual([{"when": "2025-01-01T00:00:00+00:00"}],
                         written["records"])

    def test_the_javascript_builder_writes_the_json(self):
        flowdata = process()
        self.assertIn("2025-01-01T00:00:00+00:00",
                      flowdata.javascriptbuilder.javascript)
        json.dumps(flowdata.jsonbundler.json)

    def test_the_value_read_from_the_data_keeps_its_type(self):
        self.assertEqual(SIGNED, process().times.signed.value())


if __name__ == "__main__":
    unittest.main()
