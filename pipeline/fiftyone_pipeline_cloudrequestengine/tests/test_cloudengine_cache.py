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
A cloud engine accepts no evidence, so there is no key to use in a cache of
its own. It accepts a cache it is given, so code that gives it one still
runs, keeps none and logs one warning saying so, and reads the response of
each request whatever it holds. The cache goes on the Cloud Request Engine
instead. So another element may write a cloud engine's data whatever cache
the engine was given.
"""

import json
import unittest

from fiftyone_pipeline_cloudrequestengine.cloudengine import CloudEngine
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.elementdata_dictionary import ElementDataDictionary
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines.basic_dictionary_cache import \
    BasicDictionaryCache

USER_AGENT = "header.user-agent"

# The logger a cloud engine warns through while it is in no pipeline.
MODULE_LOGGER = "fiftyone_pipeline_cloudrequestengine.cloudengine"


class DeviceWriter(FlowElement):
    """Shares the device data, so it may write it."""

    shared_data_keys = ("device",)

    def __init__(self):
        super(DeviceWriter, self).__init__()
        self.datakey = "writer"


class RecordingCache(BasicDictionaryCache):
    """Records every read and write made of it."""

    def __init__(self):
        super(RecordingCache, self).__init__()
        self.calls = []

    def get_cache_value(self, key):
        self.calls.append(("get", key))
        return super(RecordingCache, self).get_cache_value(key)

    def set_cache_value(self, key, value):
        self.calls.append(("set", key))
        super(RecordingCache, self).set_cache_value(key, value)


class RecordingLogger(Logger):
    """Keeps every entry the pipeline logs, as level and message."""

    def __init__(self):
        super(RecordingLogger, self).__init__("debug")
        self.logged = []

    def log_internal(self, level, log):
        self.logged.append((level, log["message"]))


class StandInRequestEngine(FlowElement):
    """Stands in for a Cloud Request Engine, answering each request with the
    User-Agent it carries as the value of the device section."""

    def __init__(self):
        super(StandInRequestEngine, self).__init__()
        self.datakey = "cloud"
        self.flow_element_properties = {
            "device": {"value": {"name": "value", "type": "String"}}}

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter([USER_AGENT])

    def process_internal(self, flowdata):
        answer = {"device": {"value": flowdata.evidence.get(USER_AGENT)}}
        flowdata.set_element_data(ElementDataDictionary(
            self, {"cloud": json.dumps(answer)}))


class CloudEngineCacheTests(unittest.TestCase):

    @staticmethod
    def device_engine():
        engine = CloudEngine()
        engine.datakey = "device"
        return engine

    def pipeline_with(self, engine, logger=None):
        builder = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False})
        if logger is not None:
            builder.add_logger(logger)
        pipeline = builder.add(StandInRequestEngine()).add(engine).build()
        self.addCleanup(pipeline.close)
        return pipeline

    @staticmethod
    def values_of(pipeline, user_agents=("first", "second", "first")):
        values = []
        for user_agent in user_agents:
            data = pipeline.create_flowdata()
            data.evidence.add(USER_AGENT, user_agent)
            data.process()
            values.append(data.device.value.value())
        return values

    def assert_names_the_engine(self, message):
        self.assertIn("CloudEngine ('device')", message)
        self.assertIn("Cloud Request Engine", message)

    def test_a_cache_given_before_a_pipeline_is_ignored_with_one_warning(self):
        engine = self.device_engine()
        cache = RecordingCache()

        with self.assertLogs(MODULE_LOGGER, "WARNING") as logged:
            engine.set_cache(cache)
            engine.set_cache(cache)
        self.assertEqual(1, len(logged.records))
        self.assert_names_the_engine(logged.records[0].getMessage())
        self.assertFalse(hasattr(engine, "cache"))

        logger = RecordingLogger()
        pipeline = self.pipeline_with(engine, logger)
        with self.assertNoLogs(MODULE_LOGGER, "WARNING"):
            self.assertEqual(
                ["first", "second", "first"], self.values_of(pipeline))
        self.assertEqual([], cache.calls)
        self.assertEqual(
            [], [entry for entry in logger.logged
                 if "given a cache" in entry[1]])

    def test_a_cache_given_in_a_pipeline_is_ignored_with_one_warning(self):
        """The warning goes to the pipeline's logger, once, and is not
        logged again as requests are processed."""

        engine = self.device_engine()
        logger = RecordingLogger()
        pipeline = self.pipeline_with(engine, logger)
        cache = RecordingCache()

        with self.assertNoLogs(MODULE_LOGGER, "WARNING"):
            engine.set_cache(cache)
            engine.set_cache(RecordingCache())
            values = self.values_of(pipeline)

        warned = [message for level, message in logger.logged
                  if "given a cache" in message]
        self.assertEqual(1, len(warned), logger.logged)
        self.assert_names_the_engine(warned[0])
        self.assertIn(("warning", warned[0]), logger.logged)
        self.assertEqual(["first", "second", "first"], values)
        self.assertEqual([], cache.calls)
        self.assertFalse(hasattr(engine, "cache"))

    def test_a_cloud_engine_reads_each_response_whatever_it_holds(self):
        engine = self.device_engine()
        # A cache assigned to the engine directly, bypassing set_cache.
        engine.cache = RecordingCache()
        pipeline = self.pipeline_with(engine)

        self.assertEqual(
            ["first", "second", "first"], self.values_of(pipeline))
        self.assertEqual([], engine.cache.calls)

    def test_an_element_may_write_the_data_of_a_cloud_engine_given_a_cache(
            self):
        """A cloud engine never reads a cache, so it gives each request data
        of its own, and an element may write that data whatever cache the
        engine was given, before the pipeline is built or after."""

        before = self.device_engine()
        before.cache = RecordingCache()
        self.assertFalse(before.reuses_element_data())
        builder = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False})
        pipeline = builder.add(StandInRequestEngine()).add(before) \
            .add(DeviceWriter()).build()
        self.addCleanup(pipeline.close)
        before.cache = RecordingCache()
        self.assertEqual(
            ["first", "second", "first"], self.values_of(pipeline))
        self.assertEqual([], before.cache.calls)


if __name__ == "__main__":
    unittest.main()
