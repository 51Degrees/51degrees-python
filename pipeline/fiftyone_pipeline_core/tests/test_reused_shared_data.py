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
A Pipeline is not built where a Flow Element writes into the Element Data of
another Flow Element that gives one instance of its data to more than one
request, as an engine with a results cache does. The caching page of the
pipeline specification says so. A Pipeline here has no parallel groups, so
every Flow Element is checked at the top level, before the elements are
registered and again once they all are.
"""

import threading
import unittest

from fiftyone_pipeline_core.elementdata_dictionary import \
    ElementDataDictionary
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipeline import Pipeline, shared_data_lock
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder


class Provider(FlowElement):
    """Adds data under its key, and says whether it gives one instance of
    that data to more than one request."""

    def __init__(self, datakey="first", reuses=True):
        super(Provider, self).__init__()
        self.datakey = datakey
        self.reuses = reuses
        self.registered = False

    def reuses_element_data(self):
        return self.reuses

    def on_registration(self, pipeline):
        self.registered = True

    def process_internal(self, flowdata):
        flowdata.set_element_data(ElementDataDictionary(
            self, {"value": "provided"}))


class Sharer(FlowElement):
    """Shares the data under the keys given."""

    def __init__(self, datakey, shares):
        super(Sharer, self).__init__()
        self.datakey = datakey
        self.shared_data_keys = shares
        self.registered = False

    def on_registration(self, pipeline):
        self.registered = True


class CopyingCache(object):
    """A cache that says it gives each request a copy of its own."""

    gives_copies = True


class HeldCache(Provider):
    """Holds a results cache as its cache attribute and does not override
    reuses_element_data, as an engine from a release before the method
    does."""

    def __init__(self, cache=None):
        super(HeldCache, self).__init__(reuses=False)
        del self.reuses
        if cache is not None:
            self.cache = cache

    reuses_element_data = FlowElement.reuses_element_data


class CachedWhileRegistering(HeldCache):
    """Is given its cache, and registers a data file, while it is added to
    the Pipeline."""

    def __init__(self):
        super(CachedWhileRegistering, self).__init__()
        self.data_file = DataFile()

    def on_registration(self, pipeline):
        super(CachedWhileRegistering, self).on_registration(pipeline)
        pipeline.data_file_update_service.register_data_file(self.data_file)
        self.cache = object()


class DataFile(object):
    registered = False


class UpdateService(object):
    """Records the data files registered and unregistered."""

    def __init__(self):
        self.unregistered = []

    def register_pipeline(self, pipeline):
        pass

    def register_data_file(self, data_file):
        data_file.registered = True

    def unregister_data_file(self, data_file):
        data_file.registered = False
        self.unregistered.append(data_file)


class Plain(object):
    """A Flow Element that does not subclass FlowElement."""

    exclude_from_messages = False

    def __init__(self, datakey="plain", cache=None, shares=()):
        self.datakey = datakey
        self.pipelines = []
        self.shared_data_keys = shares
        if cache is not None:
            self.cache = cache

    def on_registration(self, pipeline):
        pass


# The elements build_from_configuration made, in the order it closed them.
CLOSED = []


class ConfiguredCache(HeldCache):

    def __init__(self):
        super(ConfiguredCache, self).__init__(cache=object())

    def close(self):
        CLOSED.append(type(self).__name__)


class ConfiguredSharer(Sharer):

    def __init__(self):
        super(ConfiguredSharer, self).__init__("second", ("first",))

    def close(self):
        CLOSED.append(type(self).__name__)


class OlderEngine(FlowElement):
    """Takes a cache through set_cache and cannot refuse one given once the
    Pipeline is built, as an engine from a release before the refusal."""

    def __init__(self, datakey="first"):
        super(OlderEngine, self).__init__()
        self.datakey = datakey

    def set_cache(self, cache):
        self.cache = cache


class RefusingEngine(OlderEngine):
    """Says it refuses a cache given once the Pipeline is built."""

    refuses_later_cache = True


class Writer(FlowElement):
    """Sets 'value' in the 'first' data while it processes, whether or not
    it shares that data."""

    def __init__(self, shares=()):
        super(Writer, self).__init__()
        self.datakey = "writer"
        if shares:
            self.shared_data_keys = shares

    def process_internal(self, flowdata):
        flowdata.set_value("first", "value", "written")


class ClassWriter(Writer):
    """Writer whose shared data keys are a class attribute."""


class FailsToRegister(FlowElement):

    def __init__(self):
        super(FailsToRegister, self).__init__()
        self.datakey = "fails"

    def on_registration(self, pipeline):
        raise ValueError("refused while registering")


class SameKey(FlowElement):
    """Has the data key 'first' as well, and sets 'value' in that data."""

    def __init__(self):
        super(SameKey, self).__init__()
        self.datakey = "first"

    def process_internal(self, flowdata):
        flowdata.set_value("first", "value", "written")


class HeldTwice(Provider):
    """Holds its data under a second key as well."""

    def element_data_keys(self):
        return (self.datakey, "first-response")


class HeldUnnamed(Provider):
    """Puts its data under a second key as well, without naming that key in
    element_data_keys, as a Cloud Request Engine of an earlier release does
    with cloud-response."""

    def process_internal(self, flowdata):
        super(HeldUnnamed, self).process_internal(flowdata)
        flowdata.data["first-response"] = flowdata.data["first"]


class ResponseWriter(FlowElement):
    """Shares first-response and sets 'value' in it."""

    def __init__(self):
        super(ResponseWriter, self).__init__()
        self.datakey = "writer"
        self.shared_data_keys = ("first-response",)

    def process_internal(self, flowdata):
        flowdata.set_value("first-response", "value", "written")


class Keyless(FlowElement):
    """Has no data key, and holds a dict of its own as cache."""

    def __init__(self, cache=None):
        super(Keyless, self).__init__()
        if cache is not None:
            self.cache = cache


class KeylessProvider(FlowElement):
    """Has no data key, and adds data with one value."""

    def process_internal(self, flowdata):
        flowdata.set_element_data(ElementDataDictionary(
            self, {"value": "provided"}))


class DirectWriter(FlowElement):
    """Writes the data under the empty key directly, sharing nothing."""

    def __init__(self):
        super(DirectWriter, self).__init__()
        self.datakey = "direct"

    def process_internal(self, flowdata):
        flowdata.data[""].contents["value"] = "written"


class PlainHolder(Plain):
    """Does not subclass FlowElement, gives itself a cache while it is
    registered, and has hold_cache but no release_cache."""

    def on_registration(self, pipeline):
        self.cache = object()

    def hold_cache(self):
        return True


class LockChecker(FlowElement):
    """Records whether another thread can take the lock while this element
    is registered."""

    def __init__(self):
        super(LockChecker, self).__init__()
        self.datakey = "checker"
        self.taken = None

    def on_registration(self, pipeline):
        result = []
        thread = threading.Thread(target=lambda: result.append(
            shared_data_lock.acquire(timeout=1) and
            (shared_data_lock.release() or True)))
        thread.start()
        thread.join()
        self.taken = result == [True]


class KeptService(UpdateService):
    """Keeps the pipeline it was last given."""

    pipeline = "earlier"

    def register_pipeline(self, pipeline):
        self.pipeline = pipeline


def build(*elements):
    builder = PipelineBuilder({"add_javascript_builder": False,
                               "use_setheader_properties": False})
    for element in elements:
        builder.add(element)
    return builder.build()


class ReusedSharedDataTests(unittest.TestCase):

    def test_a_flow_element_gives_each_request_its_own_data_by_default(self):
        self.assertFalse(FlowElement().reuses_element_data())

    def test_building_refuses_a_writer_of_reused_data(self):
        with self.assertRaises(ValueError) as raised:
            build(Provider(), Sharer("second", ("first",)))
        message = str(raised.exception)
        self.assertIn("Provider", message)
        self.assertIn("'first'", message)
        self.assertIn("Sharer", message)
        self.assertIn("'second'", message)

    def test_a_pipeline_made_directly_refuses_it_too(self):
        with self.assertRaises(ValueError):
            Pipeline([Provider(), Sharer("second", ("first",))])

    def test_the_writer_may_come_first_and_name_the_key_in_any_case(self):
        with self.assertRaises(ValueError):
            build(Sharer("second", "FIRST"), Provider())

    def test_no_element_is_registered_when_the_pipeline_is_refused(self):
        provider = Provider()
        sharer = Sharer("second", ("first",))
        with self.assertRaises(ValueError):
            build(provider, sharer)
        self.assertFalse(provider.registered)
        self.assertFalse(sharer.registered)
        self.assertEqual([], provider.pipelines)
        self.assertEqual([], sharer.pipelines)

    def test_data_given_to_each_request_may_be_written(self):
        pipeline = build(Provider(reuses=False), Sharer("second", ("first",)))
        self.assertEqual(2, len(pipeline.flow_elements))

    def test_reused_data_that_no_element_writes_is_built(self):
        pipeline = build(Provider(), Sharer("second", ("other",)))
        self.assertEqual(2, len(pipeline.flow_elements))

    def test_an_element_holding_a_cache_reuses_its_data_by_default(self):
        self.assertTrue(HeldCache(object()).reuses_element_data())
        self.assertFalse(HeldCache(CopyingCache()).reuses_element_data())
        self.assertFalse(HeldCache().reuses_element_data())

    def test_a_cache_held_without_overriding_the_method_is_refused(self):
        with self.assertRaises(ValueError):
            build(HeldCache(object()), Sharer("second", ("first",)))
        pipeline = build(HeldCache(CopyingCache()),
                         Sharer("second", ("first",)))
        self.assertEqual(2, len(pipeline.flow_elements))

    def test_a_cache_given_while_registering_refuses_the_pipeline(self):
        cached = CachedWhileRegistering()
        sharer = Sharer("second", ("first",))
        service = UpdateService()
        with self.assertRaises(ValueError):
            Pipeline([cached, sharer], data_file_update_service=service)
        self.assertEqual([], cached.pipelines)
        self.assertEqual([], sharer.pipelines)
        self.assertEqual([cached.data_file], service.unregistered)
        self.assertFalse(cached.data_file.registered)

    def test_an_element_that_does_not_subclass_flow_element_is_built(self):
        pipeline = build(Plain(), Sharer("second", ("plain",)))
        self.assertEqual(2, len(pipeline.flow_elements))
        with self.assertRaises(ValueError) as raised:
            build(Plain(cache=object()), Plain("other", shares=("plain",)))
        self.assertIn("Plain", str(raised.exception))

    def test_a_configured_pipeline_is_refused_and_its_elements_closed(self):
        del CLOSED[:]
        config = {"PipelineOptions": {"Elements": [
            {"elementName": "ConfiguredCache", "elementPath": __name__},
            {"elementName": "ConfiguredSharer", "elementPath": __name__}]}}
        with self.assertRaises(ValueError):
            PipelineBuilder().build_from_configuration(config)
        self.assertEqual(["ConfiguredCache", "ConfiguredSharer"], CLOSED)

    def test_an_engine_that_cannot_refuse_a_later_cache_is_refused(self):
        older = OlderEngine()
        with self.assertRaises(ValueError) as raised:
            build(older, Sharer("second", ("first",)))
        self.assertIn("OlderEngine", str(raised.exception))
        self.assertIn("Sharer", str(raised.exception))
        self.assertEqual([], older.pipelines)

    def test_such_an_engine_is_built_where_no_element_writes_its_data(self):
        older = OlderEngine()
        pipeline = build(older, Sharer("second", ("other",)))
        self.assertEqual(2, len(pipeline.flow_elements))
        # It takes a cache given once the Pipeline is built, which is why a
        # Pipeline where another element writes its data is not built.
        cache = object()
        older.set_cache(cache)
        self.assertIs(cache, older.cache)

    def test_an_engine_that_refuses_a_later_cache_is_built(self):
        pipeline = build(RefusingEngine(), Sharer("second", ("first",)))
        self.assertEqual(2, len(pipeline.flow_elements))

    def test_shared_data_keys_given_after_building_share_nothing(self):
        provider = Provider()
        writer = Writer()
        pipeline = build(provider, writer)
        writer.shared_data_keys = ("first",)
        flowdata = pipeline.create_flowdata()
        with self.assertRaises(Exception) as raised:
            flowdata.process()
        self.assertIn("neither provides nor shares", str(raised.exception))
        self.assertEqual("provided", flowdata.get("first").get("value"))

    def test_class_shared_data_keys_changed_after_building_share_nothing(
            self):
        pipeline = build(Provider(), ClassWriter())
        ClassWriter.shared_data_keys = ("first",)
        try:
            flowdata = pipeline.create_flowdata()
            with self.assertRaises(Exception):
                flowdata.process()
            self.assertEqual("provided", flowdata.get("first").get("value"))
        finally:
            del ClassWriter.shared_data_keys

    def test_keys_shared_at_building_are_still_written(self):
        writer = Writer(shares=("first",))
        pipeline = build(Provider(reuses=False), writer)
        writer.shared_data_keys = ()
        flowdata = pipeline.create_flowdata()
        flowdata.process()
        self.assertEqual("written", flowdata.get("first").get("value"))

    def test_a_refusal_while_registering_is_undone(self):
        first = CachedWhileRegistering()
        first.on_registration = lambda pipeline: \
            pipeline.data_file_update_service.register_data_file(
                first.data_file)
        service = UpdateService()
        with self.assertRaises(ValueError):
            Pipeline([first, FailsToRegister()],
                     data_file_update_service=service)
        self.assertEqual([], first.pipelines)
        self.assertEqual([first.data_file], service.unregistered)

    def test_an_element_with_the_same_data_key_is_refused(self):
        with self.assertRaises(ValueError) as raised:
            build(Provider(), SameKey())
        self.assertIn("SameKey", str(raised.exception))

    def test_the_same_data_key_is_built_where_the_data_is_not_reused(self):
        pipeline = build(Provider(reuses=False), SameKey())
        self.assertEqual(2, len(pipeline.flow_elements))

    def test_a_flow_element_holds_its_data_under_its_data_key(self):
        element = Provider()
        self.assertEqual(("first",), element.element_data_keys())

    def test_a_writer_of_a_second_key_the_data_is_held_under_is_refused(
            self):
        with self.assertRaises(ValueError):
            build(HeldTwice(), Sharer("second", ("FIRST-RESPONSE",)))

    def test_data_is_kept_under_the_data_key_the_pipeline_was_built_with(
            self):
        provider = Provider(datakey="other", reuses=False)
        writer = Writer(shares=("first",))
        pipeline = build(provider, writer)
        provider.datakey = "first"
        flowdata = pipeline.create_flowdata()
        flowdata.process()
        self.assertEqual("provided", flowdata.get("other").get("value"))
        self.assertNotIn("first", flowdata.data)

    def test_a_refused_pipeline_leaves_the_service_as_it_was(self):
        service = KeptService()
        with self.assertRaises(ValueError):
            Pipeline([CachedWhileRegistering(), Sharer("second", ("first",))],
                     data_file_update_service=service)
        self.assertEqual("earlier", service.pipeline)

    def test_data_under_a_key_no_element_names_is_not_opened(self):
        provider = HeldUnnamed()
        pipeline = build(provider, ResponseWriter())
        flowdata = pipeline.create_flowdata()
        with self.assertRaises(Exception) as raised:
            flowdata.process()
        self.assertIn("neither provides nor shares", str(raised.exception))
        self.assertEqual("provided", flowdata.get("first").get("value"))

    def test_elements_with_no_data_key_are_built(self):
        pipeline = build(Keyless(cache={}), Keyless())
        self.assertEqual(2, len(pipeline.flow_elements))
        pipeline = build(OlderEngine(datakey=""), Keyless())
        self.assertEqual(2, len(pipeline.flow_elements))

    def test_data_under_an_empty_key_is_finished_with_its_element(self):
        pipeline = build(KeylessProvider(), DirectWriter())
        flowdata = pipeline.create_flowdata()
        with self.assertRaises(Exception) as raised:
            flowdata.process()
        self.assertIn("finished processing", str(raised.exception))
        self.assertEqual("provided", flowdata.data[""].get("value"))

    def test_an_element_with_no_release_cache_is_refused_cleanly(self):
        holder = PlainHolder()
        sharer = Sharer("second", ("plain",))
        with self.assertRaises(ValueError):
            build(holder, sharer)
        self.assertEqual([], holder.pipelines)
        self.assertEqual([], sharer.pipelines)

    def test_the_lock_is_not_held_while_an_element_registers(self):
        checker = LockChecker()
        build(Provider(), checker)
        self.assertTrue(checker.taken)


if __name__ == "__main__":
    unittest.main()
