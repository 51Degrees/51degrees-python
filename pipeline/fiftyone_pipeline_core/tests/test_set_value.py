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
A Flow Element that shares another's Element Data sets named values in it
while it processes, through FlowData.set_value, as the thread safety page
of the specification allows. Data the element neither provides nor shares
is refused, and every Element Data is read only once processing has
finished.
"""

import unittest

from fiftyone_pipeline_core.elementdata import ElementData
from fiftyone_pipeline_core.elementdata_dictionary import \
    ElementDataDictionary
from fiftyone_pipeline_core.elementdata_pool import ElementDataPool
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

NOT_SHARED = (
    "Element data under key 'first' cannot be written, because the element "
    "now processing neither provides nor shares it.")

FINISHED = "finished processing"


class Provider(FlowElement):
    """Adds data under its key with one value, read as 'value'."""

    def __init__(self, datakey="first", make=None):
        super(Provider, self).__init__()
        self.datakey = datakey
        self.properties = {"value": {"name": "value", "type": "string"}}
        self.make = make or (lambda element: ElementDataDictionary(
            element, {"Value": "provided"}))

    def process_internal(self, flowdata):
        flowdata.set_element_data(self.make(self))


class Sharer(FlowElement):
    """Shares the data under the keys given, and runs action while it
    processes, keeping what it returns."""

    def __init__(self, datakey, shares, action):
        super(Sharer, self).__init__()
        self.datakey = datakey
        self.shared_data_keys = shares
        self.action = action
        self.results = []

    def process_internal(self, flowdata):
        self.results.append(self.action(flowdata))


class OwnGet(ElementData):
    """Reads its values in a get of its own that does not call the base
    class, as the Aspect Data of engines does."""

    def get(self, key):
        self._check_readable(key)
        return "own " + key.lower()


class OwnGetInternal(ElementData):
    """Reads its values in get_internal alone."""

    def get_internal(self, key):
        return "internal " + key


def build(*elements, **settings):
    builder = PipelineBuilder(dict({"add_javascript_builder": False,
                                    "use_setheader_properties": False},
                                   **settings))
    for element in elements:
        builder.add(element)
    return builder.build()


def process(*elements, **settings):
    flowdata = build(*elements, **settings).create_flowdata()
    flowdata.process()
    return flowdata


class SharedDataKeysTests(unittest.TestCase):

    def test_a_flow_element_shares_nothing_by_default(self):
        self.assertEqual((), tuple(FlowElement().shared_data_keys))

    def test_an_element_that_skips_the_base_constructor_shares_nothing(self):
        class Bare(FlowElement):
            def __init__(self):
                self.datakey = "bare"
                self.pipelines = []

        self.assertEqual((), tuple(Bare().shared_data_keys))


class SetValueTests(unittest.TestCase):

    def test_an_element_that_shares_earlier_data_sets_a_value_in_it(self):
        sharer = Sharer("second", ["FIRST"], lambda flowdata:
                        flowdata.set_value("First", "VALUE", "shared"))
        flowdata = process(Provider(), sharer)

        self.assertEqual([True], sharer.results)
        self.assertEqual({}, dict(flowdata.errors))
        self.assertEqual("shared", flowdata.get("first").get("value"))

    def test_an_element_that_does_not_share_the_data_is_refused(self):
        sharer = Sharer("second", ["third"], lambda flowdata:
                        flowdata.set_value("first", "value", "changed"))
        flowdata = process(Provider(), sharer,
                           suppress_process_exceptions=True)

        self.assertEqual(["second"], list(flowdata.errors))
        self.assertEqual(
            NOT_SHARED, str(flowdata.errors["second"].exception_instance))
        self.assertEqual("provided", flowdata.get("first").get("value"))

    def test_the_refusal_is_raised_without_suppression(self):
        sharer = Sharer("second", [], lambda flowdata:
                        flowdata.set_value("first", "value", "changed"))
        flowdata = build(Provider(), sharer).create_flowdata()
        with self.assertRaises(Exception) as caught:
            flowdata.process()
        self.assertEqual(NOT_SHARED, str(caught.exception))

    def test_setting_a_value_where_no_element_added_the_data_sets_nothing(
            self):
        sharer = Sharer("second", ["first"], lambda flowdata:
                        flowdata.set_value("first", "value", "shared"))
        flowdata = process(sharer)

        self.assertEqual([False], sharer.results)
        self.assertEqual({}, dict(flowdata.errors))
        self.assertNotIn("first", flowdata.data)

    def test_missing_data_sets_nothing_even_for_an_element_not_sharing_it(
            self):
        sharer = Sharer("second", [], lambda flowdata:
                        flowdata.set_value("first", "value", "shared"))
        flowdata = process(sharer)

        self.assertEqual([False], sharer.results)
        self.assertEqual({}, dict(flowdata.errors))

    def test_an_element_sets_a_value_in_the_data_it_provides(self):
        def add_then_set(flowdata):
            flowdata.set_element_data(
                ElementDataDictionary(element, {"value": "own"}))
            return flowdata.set_value("mine", "value", "set")

        element = Sharer("mine", [], add_then_set)
        flowdata = process(element)

        self.assertEqual([True], element.results)
        self.assertEqual("set", flowdata.get("mine").get("value"))

    def test_an_element_sets_a_value_in_data_it_added_itself(self):
        other = Provider("other")

        def add_then_set(flowdata):
            flowdata.set_element_data(
                ElementDataDictionary(other, {"value": "added"}))
            return flowdata.set_value("other", "value", "set")

        element = Sharer("adder", [], add_then_set)
        flowdata = process(element)

        self.assertEqual([True], element.results)
        self.assertEqual("set", flowdata.get("other").get("value"))

    def test_a_later_element_that_does_not_share_the_data_is_refused(self):
        sharer = Sharer("second", ["first"], lambda flowdata:
                        flowdata.set_value("first", "value", "shared"))
        late = Sharer("third", [], lambda flowdata:
                      flowdata.set_value("first", "value", "late"))
        flowdata = process(Provider(), sharer, late,
                           suppress_process_exceptions=True)

        self.assertEqual(["third"], list(flowdata.errors))
        self.assertEqual(
            NOT_SHARED, str(flowdata.errors["third"].exception_instance))
        self.assertEqual("shared", flowdata.get("first").get("value"))

    def test_the_caller_sets_a_value_before_processing(self):
        flowdata = build(Sharer("second", [], lambda flowdata: None)) \
            .create_flowdata()
        flowdata.set_element_data(
            ElementDataDictionary(Provider(), {"value": "given"}))

        self.assertTrue(flowdata.set_value("first", "value", "caller"))
        flowdata.process()
        self.assertEqual("caller", flowdata.get("first").get("value"))


class ReadOnlyTests(unittest.TestCase):

    def test_a_value_cannot_be_set_once_processing_has_finished(self):
        flowdata = process(Provider())
        with self.assertRaises(Exception) as caught:
            flowdata.set_value("first", "value", "late")
        self.assertIn(FINISHED, str(caught.exception))
        self.assertEqual("provided", flowdata.get("first").get("value"))

    def test_missing_data_is_refused_once_processing_has_finished(self):
        flowdata = process(Provider())
        with self.assertRaises(Exception) as caught:
            flowdata.set_value("absent", "value", "late")
        self.assertIn(FINISHED, str(caught.exception))

    def test_the_data_refuses_a_value_once_processing_has_finished(self):
        flowdata = process(Provider())
        data = flowdata.get("first")
        with self.assertRaises(Exception) as caught:
            data.set_value("value", "late")
        self.assertIn(FINISHED, str(caught.exception))
        self.assertEqual("provided", data.get("value"))

    def test_shared_data_is_finished_again_once_the_sharer_has_finished(
            self):
        kept = []

        def keep(flowdata):
            kept.append(flowdata.get("first"))
            return flowdata.set_value("first", "value", "shared")

        late = Sharer("third", [], lambda flowdata:
                      kept[0].set_value("value", "late"))
        flowdata = process(Provider(), Sharer("second", ["first"], keep),
                           late, suppress_process_exceptions=True)

        self.assertIn(FINISHED,
                      str(flowdata.errors["third"].exception_instance))
        self.assertEqual("shared", flowdata.get("first").get("value"))

    def test_a_shared_value_is_refused_after_a_sharer_that_raised(self):
        kept = []

        def keep_then_raise(flowdata):
            kept.append(flowdata.get("first"))
            raise Exception("raised while processing")

        flowdata = process(Provider(),
                           Sharer("second", ["first"], keep_then_raise),
                           suppress_process_exceptions=True)

        with self.assertRaises(Exception) as caught:
            kept[0].set_value("value", "late")
        self.assertIn(FINISHED, str(caught.exception))


class ReadPathTests(unittest.TestCase):

    def shared(self, make):
        sharer = Sharer("second", ["first"], lambda flowdata:
                        flowdata.set_value("first", "Value", "shared"))
        return process(Provider(make=make), sharer).get("first")

    def assert_answered(self, data):
        self.assertEqual("shared", data.get("value"))
        self.assertEqual("shared", data.get("VALUE"))
        self.assertEqual("shared", data.value)
        self.assertEqual("shared", data.Value)
        self.assertEqual("shared", data["value"])

    def test_dictionary_data_answers_every_read_with_the_set_value(self):
        data = self.shared(None)
        self.assert_answered(data)
        self.assertEqual({"value": "shared"}, data.as_dictionary())
        self.assertEqual({"value": "shared"}, data.contents)

    def test_a_value_the_data_lacks_is_in_its_dictionary_too(self):
        sharer = Sharer("second", ["first"], lambda flowdata:
                        flowdata.set_value("first", "Other", "shared"))
        data = process(Provider(), sharer).get("first")
        self.assertEqual({"value": "provided", "other": "shared"},
                         data.as_dictionary())
        self.assertEqual("shared", data.other)

    def test_data_with_a_get_of_its_own_answers_with_the_set_value(self):
        data = self.shared(OwnGet)
        self.assert_answered(data)
        self.assertEqual("own other", data.get("other"))

    def test_data_with_get_internal_alone_answers_with_the_set_value(self):
        data = self.shared(OwnGetInternal)
        self.assert_answered(data)
        self.assertEqual("internal other", data.get("other"))

    def test_the_json_builder_writes_the_set_value(self):
        sharer = Sharer("second", ["first"], lambda flowdata:
                        flowdata.set_value("first", "value", "shared"))
        pipeline = PipelineBuilder({}).add(Provider()).add(sharer).build()
        self.addCleanup(pipeline.close)
        flowdata = pipeline.create_flowdata()
        flowdata.process()

        self.assertEqual("shared",
                         flowdata.jsonbundler.json["first"]["value"])

    def test_a_value_set_in_data_from_a_pool_is_gone_when_it_is_reused(self):
        pool = ElementDataPool()
        data = ElementDataDictionary(Provider(), {"value": "provided"})
        data.set_value("value", "shared")
        pool.give_back(data)

        reused = pool.take()
        reused.contents["value"] = "next"
        self.assertEqual("next", reused.get("value"))


if __name__ == "__main__":
    unittest.main()
