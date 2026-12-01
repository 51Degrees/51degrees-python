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
its own. It refuses one, and reads the response of each request whatever it
holds. The cache goes on the Cloud Request Engine instead.
"""

import json
import unittest

from fiftyone_pipeline_cloudrequestengine.cloudengine import CloudEngine
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.elementdata_dictionary import ElementDataDictionary
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines.basic_dictionary_cache import \
    BasicDictionaryCache

USER_AGENT = "header.user-agent"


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

    def test_a_cloud_engine_refuses_a_cache(self):
        with self.assertRaises(Exception) as context:
            self.device_engine().set_cache(BasicDictionaryCache())
        self.assertIn("Cloud Request Engine", str(context.exception))

    def test_a_cloud_engine_reads_each_response_whatever_it_holds(self):
        engine = self.device_engine()
        # set_cache refuses a cache, so the engine is given one directly.
        engine.cache = BasicDictionaryCache()
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False}) \
            .add(StandInRequestEngine()).add(engine).build()
        self.addCleanup(pipeline.close)

        values = []
        for user_agent in ("first", "second"):
            data = pipeline.create_flowdata()
            data.evidence.add(USER_AGENT, user_agent)
            data.process()
            values.append(data.device.value.value())

        self.assertEqual(["first", "second"], values)
        self.assertEqual({}, engine.cache.cache)


if __name__ == "__main__":
    unittest.main()
