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


"""The JavaScript Builder accepts the four evidence keys its specification
lists and no other, and the script's parameters carry only the query values
that a FlowElement in the pipeline accepts. See
https://github.com/51Degrees/specifications/blob/3e83bc71b118402bc37299dd5de10366f23b1d05/pipeline-specification/pipeline-elements/javascript-builder.md#accepted-evidence
"""

import json
import re
import unittest
from unittest import mock

from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.javascriptbuilder import JavascriptBuilderElement
from fiftyone_pipeline_core.jsonbundler import JSONBundlerElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_core.sequenceelement import SequenceElement

PARAMETERS = re.compile(
    r"var renderedParameters = function\(\) \{ return (\{.*\}); \};")


class Accepting(FlowElement):
    """Accepts the keys it is given, and does nothing."""

    def __init__(self, *keys):
        super(Accepting, self).__init__()
        self.datakey = "accepting"
        self.keys = list(keys)

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter(self.keys)

    def process_internal(self, flowdata):
        pass


class AcceptedEvidenceTests(unittest.TestCase):

    def test_the_builder_accepts_its_four_keys_and_no_other(self):
        builder = JavascriptBuilderElement({})
        for key in ("header.host", "header.protocol",
                    "query.fod-js-object-name",
                    "query.fod-js-enable-cookies"):
            self.assertTrue(builder.filter_evidence_key(key), key)
            self.assertTrue(builder.filter_evidence_key(key.upper()), key)
        for key in ("query.field", "query.51D_field", "query.user-agent",
                    "query.session-id", "query.sequence", "query.fod-js",
                    "header.user-agent", "header.cookie",
                    "cookie.51D_field"):
            self.assertFalse(builder.filter_evidence_key(key), key)

    def test_the_parameters_are_the_query_values_the_pipeline_accepts(self):
        pipeline = PipelineBuilder({"javascript_builder_settings": {
            "endpoint": "/json", "minify": False}}) \
            .add(Accepting("query.accepted", "header.x-field")).build()
        self.addCleanup(pipeline.close)
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add_from_dict({
            "header.host": "example.com",
            "header.x-field": "a-header",
            "Query.Accepted": "kept",
            "query.field": "left-out",
            "query.51D_field": "left-out",
            "query.fod-js-object-name": "named",
            "query.session-id": "abc-123",
            "query.sequence": "1"})
        flowdata.process()
        script = flowdata.javascriptbuilder.javascript
        self.assertEqual(
            {"Accepted": "kept", "fod-js-object-name": "named"},
            json.loads(PARAMETERS.search(script).group(1)))
        self.assertNotIn("left-out", script)

    def test_an_element_can_read_query_evidence_it_does_not_accept(self):
        """The script does not carry it, with a callback URL or without."""

        class Reading(Accepting):

            def process_internal(self, flowdata):
                self.read = [flowdata.evidence.get(key) for key in (
                    "query.campaign", "Query.Campaign", "cookie.campaign")]

        for settings in ({"endpoint": "/json", "minify": False},
                         {"minify": False}):
            with self.subTest(settings):
                reading = Reading()
                pipeline = PipelineBuilder(
                    {"javascript_builder_settings": settings}) \
                    .add(reading).build()
                self.addCleanup(pipeline.close)
                flowdata = pipeline.create_flowdata()
                flowdata.evidence.add_from_dict({
                    "header.host": "example.com",
                    "query.campaign": "winter",
                    "cookie.campaign": "summer"})
                flowdata.process()
                self.assertEqual(["winter", "winter", None], reading.read)
                self.assertFalse(pipeline.get_evidence_key_filter()
                                 .filter_evidence_key("query.campaign"))
                self.assertNotIn(
                    "winter", flowdata.javascriptbuilder.javascript)
                self.assertEqual({"cookie.campaign": "summer"},
                                 flowdata.evidence.get_unaccepted())

    def test_an_element_that_is_not_a_flow_element_processes(self):
        """A class of its own needs no keeps_evidence_key method."""

        class Plain:
            datakey = "plain"
            exclude_from_messages = False
            properties = {}

            def __init__(self):
                self.pipelines = []
                self.read = []

            def on_registration(self, pipeline):
                pass

            def get_properties(self):
                return {}

            def filter_evidence_key(self, key):
                return False

            def process(self, flowdata):
                self.read.append(flowdata.evidence.get("query.campaign"))

            def close(self):
                pass

        class NoneForUnknownNames(Plain):

            def __getattr__(self, name):
                return None

        for element in (Plain(), NoneForUnknownNames()):
            with self.subTest(type(element).__name__):
                pipeline = PipelineBuilder().add(element).build()
                self.addCleanup(pipeline.close)
                flowdata = pipeline.create_flowdata()
                flowdata.evidence.add_from_dict({
                    "query.campaign": "winter", "cookie.campaign": "summer"})
                flowdata.process()
                self.assertEqual(["winter"], element.read)
                self.assertEqual({"cookie.campaign": "summer"},
                                 flowdata.evidence.get_unaccepted())

    def test_a_pipeline_asks_only_the_elements_that_can_keep_evidence(self):

        class Keeping(Accepting):

            def keeps_evidence_key(self, key):
                return key == "cookie.by-class"

        class KeepingFromInit(Accepting):

            def __init__(self):
                super().__init__()
                self.keeps_evidence_key = lambda key: key == "cookie.by-init"

        elements = [Accepting(), Keeping(), KeepingFromInit()]
        for index, element in enumerate(elements):
            element.datakey = "element%d" % index
        builder = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False})
        for element in elements:
            builder.add(element)
        with mock.patch.object(
                FlowElement, "keeps_evidence_key", autospec=True,
                return_value=False) as base:
            pipeline = builder.build()
            self.addCleanup(pipeline.close)
            self.assertTrue(pipeline.keeps_evidence_key("cookie.by-class"))
            self.assertTrue(pipeline.keeps_evidence_key("cookie.by-init"))
            self.assertFalse(pipeline.keeps_evidence_key("cookie.other"))
            base.assert_not_called()

    def parameters(self, pipeline):
        """The parameters of the script made for a request with
        query.field."""
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("query.field", "a-value")
        flowdata.process()
        return json.loads(PARAMETERS.search(
            flowdata.javascriptbuilder.javascript).group(1))

    def test_a_parameter_is_accepted_by_an_element_anywhere(self):
        for place, expected in (
                ("before", {"field": "a-value"}),
                ("after", {"field": "a-value"}),
                ("nowhere", {})):
            with self.subTest(place):
                builder = PipelineBuilder({
                    "add_javascript_builder": False,
                    "use_setheader_properties": False})
                builder.add(SequenceElement())
                if place == "before":
                    builder.add(Accepting("query.field"))
                builder.add(JSONBundlerElement())
                builder.add(JavascriptBuilderElement(
                    {"endpoint": "/json", "minify": False}))
                if place == "after":
                    builder.add(Accepting("query.field"))
                pipeline = builder.build()
                self.addCleanup(pipeline.close)
                self.assertEqual(expected, self.parameters(pipeline))

    def test_the_parameters_follow_the_keys_accepted_after_a_refresh(self):
        """An engine's keys can change when it refreshes, and each script
        follows the keys accepted at that time."""
        engine = Accepting("query.other")
        pipeline = PipelineBuilder({"javascript_builder_settings": {
            "endpoint": "/json", "minify": False}}).add(engine).build()
        self.addCleanup(pipeline.close)
        for key, expected in (
                ("query.other", {}),
                ("query.field", {"field": "a-value"}),
                ("query.other", {})):
            engine.keys = [key]
            self.assertEqual(expected, self.parameters(pipeline), key)


if __name__ == "__main__":
    unittest.main()
