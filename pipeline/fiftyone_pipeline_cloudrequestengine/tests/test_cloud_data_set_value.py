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
Cloud device data answers a value an element that shares it set, through
get, attribute access, [], as_dictionary() and contents alike, so every way
of reading it gives the same value.
"""

import json
import unittest

from fiftyone_pipeline_cloudrequestengine.clouddata import CloudData
from fiftyone_pipeline_cloudrequestengine.cloudengine import CloudEngine
from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue
from fiftyone_pipeline_core.elementdata_dictionary import ElementDataDictionary
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder


class FakeCloudRequestEngine(FlowElement):

    def __init__(self):
        super(FakeCloudRequestEngine, self).__init__()
        self.datakey = "cloud"
        self.flow_element_properties = {
            "device": {"IsCrawler": {"name": "IsCrawler", "type": "Bool"},
                       "IsMobile": {"name": "IsMobile", "type": "Bool"}}}

    def process_internal(self, flowdata):
        flowdata.set_element_data(ElementDataDictionary(self, {
            "cloud": json.dumps(
                {"device": {"iscrawler": False, "ismobile": False}})}))


class CrawlerElement(FlowElement):

    def __init__(self):
        super(CrawlerElement, self).__init__()
        self.datakey = "crawler"
        self.shared_data_keys = ("device",)

    def process_internal(self, flowdata):
        flowdata.set_value(
            "device", "IsCrawler", AspectPropertyValue(value=True))


def device_data():
    engine = CloudEngine()
    engine.datakey = "device"
    pipeline = PipelineBuilder() \
        .add(FakeCloudRequestEngine()).add(engine).add(CrawlerElement()) \
        .build()
    flowdata = pipeline.create_flowdata()
    flowdata.process()
    pipeline.close()
    return flowdata


class CloudDataSetValueTests(unittest.TestCase):

    def test_every_read_of_cloud_device_data_gives_the_set_value(self):
        flowdata = device_data()
        data = flowdata.device
        self.assertIsInstance(data, CloudData)
        self.assertTrue(data.get("IsCrawler").value())
        self.assertTrue(data.iscrawler.value())
        self.assertTrue(data["IsCrawler"].value())
        self.assertTrue(data.as_dictionary()["iscrawler"].value())
        self.assertTrue(data.contents["iscrawler"].value())
        self.assertFalse(data.as_dictionary()["ismobile"].value())
        self.assertIs(True, flowdata.jsonbundler.json["device"]["iscrawler"])


if __name__ == "__main__":
    unittest.main()
