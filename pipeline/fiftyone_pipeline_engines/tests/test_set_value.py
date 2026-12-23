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
Aspect Data answers every read of a value a sharing Flow Element set, in
place of the value it would read, including a property the engine does not
have and one left out of its restricted properties.
"""

import unittest

from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

from fiftyone_pipeline_engines.aspectdata_dictionary import \
    AspectDataDictionary
from fiftyone_pipeline_engines.basic_dictionary_cache import \
    BasicDictionaryCache
from fiftyone_pipeline_engines.engine import Engine


class DeviceEngine(Engine):

    def __init__(self):
        super(DeviceEngine, self).__init__()
        self.datakey = "device"
        self.properties = {
            "iscrawler": {"name": "IsCrawler", "type": "bool"},
            "ismobile": {"name": "IsMobile", "type": "bool"}}

    def process_internal(self, flowdata):
        flowdata.set_element_data(AspectDataDictionary(self, {
            "IsCrawler": AspectPropertyValue(value=False),
            "IsMobile": AspectPropertyValue(value=False)}))


class CrawlerElement(FlowElement):

    def __init__(self, name="IsCrawler"):
        super(CrawlerElement, self).__init__()
        self.datakey = "crawler"
        self.shared_data_keys = ("device",)
        self.name = name

    def process_internal(self, flowdata):
        flowdata.set_value(
            "device", self.name, AspectPropertyValue(value=True))


def device_data(engine, element):
    pipeline = PipelineBuilder({"add_javascript_builder": False,
                                "use_setheader_properties": False}) \
        .add(engine).add(element).build()
    flowdata = pipeline.create_flowdata()
    flowdata.process()
    return flowdata.device


class AspectDataSetValueTests(unittest.TestCase):

    def assert_true_everywhere(self, data, name):
        self.assertTrue(data.get(name).value())
        self.assertTrue(data.get(name.upper()).value())
        self.assertTrue(getattr(data, name).value())
        self.assertTrue(data[name].value())

    def test_aspect_data_answers_with_the_set_value(self):
        data = device_data(DeviceEngine(), CrawlerElement())
        self.assert_true_everywhere(data, "iscrawler")
        self.assertFalse(data.ismobile.value())

    def test_the_dictionary_and_contents_give_the_set_value(self):
        data = device_data(DeviceEngine(), CrawlerElement())
        self.assertTrue(data.as_dictionary()["iscrawler"].value())
        self.assertTrue(data.contents["iscrawler"].value())
        self.assertFalse(data.as_dictionary()["ismobile"].value())

    def test_a_property_the_engine_lacks_answers_with_the_set_value(self):
        data = device_data(DeviceEngine(), CrawlerElement("NotHeld"))
        self.assert_true_everywhere(data, "notheld")

    def test_a_restricted_out_property_answers_with_the_set_value(self):
        engine = DeviceEngine()
        engine.set_restricted_properties(["IsMobile"])
        data = device_data(engine, CrawlerElement())
        self.assert_true_everywhere(data, "iscrawler")
        with self.assertRaises(Exception):
            data.get("other")


class SignalledCrawlerElement(CrawlerElement):
    """Sets IsCrawler only for a request whose evidence asks for it."""

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter(["query.crawler"])

    def process_internal(self, flowdata):
        if flowdata.evidence.get("query.crawler"):
            super(SignalledCrawlerElement, self).process_internal(flowdata)


class Recorder(Logger):

    def __init__(self):
        super(Recorder, self).__init__(min_level="warning")
        self.warnings = []

    def log_internal(self, level, log):
        if level == "warning":
            self.warnings.append(log["message"])


class CachedEngineTests(unittest.TestCase):
    """An engine whose data another element writes uses no cache, as the
    caching page of the pipeline specification says."""

    def process(self, pipeline, crawler):
        flowdata = pipeline.create_flowdata()
        if crawler:
            flowdata.evidence.add("query.crawler", "1")
        flowdata.process()
        return flowdata.device

    def test_a_shared_engine_neither_reads_nor_writes_its_cache(self):
        engine = DeviceEngine()
        cache = BasicDictionaryCache()
        engine.set_cache(cache)
        logger = Recorder()
        pipeline = PipelineBuilder({"add_javascript_builder": False,
                                    "use_setheader_properties": False}) \
            .add(engine).add(SignalledCrawlerElement()) \
            .add_logger(logger).build()

        first = self.process(pipeline, crawler=True)
        second = self.process(pipeline, crawler=False)

        self.assertTrue(first.iscrawler.value())
        self.assertFalse(second.iscrawler.value())
        self.assertIsNot(first, second)
        self.assertEqual({}, cache.cache)
        self.assertEqual(1, len(logger.warnings))
        self.assertIn("'device'", logger.warnings[0])

    def test_an_assigned_cache_is_not_used_either(self):
        engine = DeviceEngine()
        engine.cache = BasicDictionaryCache()
        pipeline = PipelineBuilder({"add_javascript_builder": False,
                                    "use_setheader_properties": False}) \
            .add(engine).add(SignalledCrawlerElement()).build()

        self.assertTrue(self.process(pipeline, crawler=True).iscrawler.value())
        self.assertFalse(
            self.process(pipeline, crawler=False).iscrawler.value())
        self.assertEqual({}, engine.cache.cache)

    def test_an_engine_no_other_element_writes_still_uses_its_cache(self):
        engine = DeviceEngine()
        cache = BasicDictionaryCache()
        engine.set_cache(cache)
        pipeline = PipelineBuilder({"add_javascript_builder": False,
                                    "use_setheader_properties": False}) \
            .add(engine).build()

        first = self.process(pipeline, crawler=False)
        second = self.process(pipeline, crawler=False)

        self.assertIs(first, second)
        self.assertEqual(1, len(cache.cache))


if __name__ == "__main__":
    unittest.main()
