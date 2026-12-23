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
have and one left out of its restricted properties. An engine whose data
another element writes takes only a cache that gives each request a copy of
its own.
"""

import abc
import threading
import unittest

from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core import pipeline as core_pipeline
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

from fiftyone_pipeline_engines.aspectdata_dictionary import \
    AspectDataDictionary
from fiftyone_pipeline_engines.basic_dictionary_cache import \
    BasicDictionaryCache
from fiftyone_pipeline_engines.engine import Engine
from fiftyone_pipeline_engines.lru_cache import LRUEngineCache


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


class CountingDeviceEngine(DeviceEngine):
    """Counts the requests it processes rather than serves from a cache."""

    def __init__(self):
        super(CountingDeviceEngine, self).__init__()
        self.processed = 0

    def process_internal(self, flowdata):
        self.processed += 1
        super(CountingDeviceEngine, self).process_internal(flowdata)


class CopyingCache(BasicDictionaryCache):
    """Stores a copy of each result and gives each request a copy of its
    own."""

    gives_copies = True

    @staticmethod
    def copy(data):
        return AspectDataDictionary(data.flow_element,
                                    dict(data.as_dictionary()))

    def get_cache_value(self, key):
        data = super(CopyingCache, self).get_cache_value(key)
        return None if data is None else self.copy(data)

    def set_cache_value(self, key, value):
        super(CopyingCache, self).set_cache_value(key, self.copy(value))


class ClassCacheEngine(DeviceEngine):
    """Holds its cache as a class attribute, which an instance's own
    cache then replaces."""

    cache = None


class ClassCachedEngine(DeviceEngine):

    cache = BasicDictionaryCache()


class PausingPipelines(list):
    """The pipelines of an engine. Reading them through, as a check of a
    cache does, tells the test so and waits a short time for it to go on,
    so another thread can build a pipeline between the check and the
    store."""

    def __init__(self):
        super(PausingPipelines, self).__init__()
        self.read = threading.Event()
        self.go_on = threading.Event()

    def __iter__(self):
        items = list(super(PausingPipelines, self).__iter__())
        for item in items:
            yield item
        self.read.set()
        self.go_on.wait(WAIT_SECONDS)


# How long a check of a cache waits for the other thread of the race test.
WAIT_SECONDS = 1


class Checked(abc.ABC):
    """An abstract base class, whose metaclass is ABCMeta."""


class CheckedEngine(DeviceEngine, Checked):
    pass


class ClassCacheGiver(FlowElement):
    """Gives a class a cache the second time a check asks whether this
    element reuses its data, which is the check a pipeline makes once its
    elements are registered."""

    def __init__(self, cls):
        super(ClassCacheGiver, self).__init__()
        self.datakey = "giver"
        self.cls = cls
        self.asked = 0

    def reuses_element_data(self):
        self.asked += 1
        if self.asked == 2:
            self.cls.cache = BasicDictionaryCache()
        return False


class GiverWriter(FlowElement):
    """Shares the giver's data, so a check asks the giver."""

    shared_data_keys = ("giver",)

    def __init__(self):
        super(GiverWriter, self).__init__()
        self.datakey = "giver-writer"


class SelfCaching(FlowElement):
    """Gives itself a cache while it is registered, which no check of a
    cache given sees, so the last check of the pipeline refuses it."""

    def __init__(self):
        super(SelfCaching, self).__init__()
        self.datakey = "selfcaching"

    def on_registration(self, pipeline):
        self.cache = BasicDictionaryCache()


class SelfCachingWriter(FlowElement):

    shared_data_keys = ("selfcaching",)

    def __init__(self):
        super(SelfCachingWriter, self).__init__()
        self.datakey = "selfcaching-writer"


class HookedLock(object):
    """The lock of the core, which runs a hook once, when a block that
    holds it ends with a ValueError, after the lock is let go."""

    def __init__(self, lock, hook):
        self.lock = lock
        self.hook = hook

    def __enter__(self):
        return self.lock.__enter__()

    def __exit__(self, kind, value, trace):
        result = self.lock.__exit__(kind, value, trace)
        if self.hook is not None and kind is ValueError:
            hook, self.hook = self.hook, None
            hook()
        return result


def build(*elements):
    builder = PipelineBuilder({"add_javascript_builder": False,
                               "use_setheader_properties": False})
    for element in elements:
        builder.add(element)
    return builder.build()


def set_cache(engine, cache):
    engine.set_cache(cache)


def assign_cache(engine, cache):
    engine.cache = cache


class CachedEngineTests(unittest.TestCase):
    """An engine whose data another element writes takes no cache that
    gives one instance of its data to more than one request, as the caching
    page of the pipeline specification says. Building refuses such a
    pipeline, and the engine refuses such a cache once it is built."""

    def process(self, pipeline, crawler):
        flowdata = pipeline.create_flowdata()
        if crawler:
            flowdata.evidence.add("query.crawler", "1")
        flowdata.process()
        return flowdata.device

    def assert_names_both(self, error):
        message = str(error)
        self.assertIn("DeviceEngine", message)
        self.assertIn("'device'", message)
        self.assertIn("SignalledCrawlerElement", message)
        self.assertIn("'crawler'", message)

    def test_building_refuses_a_cached_engine_another_element_writes(self):
        for give in (set_cache, assign_cache):
            with self.subTest(give=give.__name__):
                engine = DeviceEngine()
                give(engine, BasicDictionaryCache())
                with self.assertRaises(ValueError) as raised:
                    build(engine, SignalledCrawlerElement())
                self.assert_names_both(raised.exception)

    def test_a_cache_given_after_building_is_refused(self):
        for give in (set_cache, assign_cache):
            with self.subTest(give=give.__name__):
                engine = DeviceEngine()
                pipeline = build(engine, SignalledCrawlerElement())
                with self.assertRaises(ValueError) as raised:
                    give(engine, BasicDictionaryCache())
                self.assert_names_both(raised.exception)
                self.assertFalse(hasattr(engine, "cache"))
                self.assertFalse(
                    self.process(pipeline, crawler=False).iscrawler.value())

    def test_the_lru_cache_is_refused_too(self):
        engine = DeviceEngine()
        build(engine, SignalledCrawlerElement())
        with self.assertRaises(ValueError):
            engine.set_cache(LRUEngineCache())

    def test_a_cache_that_gives_copies_is_accepted(self):
        for when in ("before", "after"):
            with self.subTest(given=when):
                engine = CountingDeviceEngine()
                cache = CopyingCache()
                if when == "before":
                    engine.set_cache(cache)
                pipeline = build(engine, SignalledCrawlerElement())
                if when == "after":
                    engine.set_cache(cache)

                first = self.process(pipeline, crawler=True)
                second = self.process(pipeline, crawler=False)
                third = self.process(pipeline, crawler=False)

                self.assertTrue(first.iscrawler.value())
                self.assertFalse(second.iscrawler.value())
                self.assertFalse(third.iscrawler.value())
                self.assertIsNot(first, second)
                self.assertIsNot(second, third)
                self.assertEqual(1, engine.processed)
                self.assertEqual(1, len(cache.cache))

    def test_removing_the_cache_after_building_is_accepted(self):
        for writer in (True, False):
            with self.subTest(writer=writer):
                engine = CountingDeviceEngine()
                engine.set_cache(CopyingCache() if writer
                                 else BasicDictionaryCache())
                pipeline = build(engine, SignalledCrawlerElement()) \
                    if writer else build(engine)
                engine.set_cache(None)
                self.assertIsNone(engine.cache)
                self.assertFalse(engine.reuses_element_data())

                first = self.process(pipeline, crawler=writer)
                second = self.process(pipeline, crawler=False)

                self.assertIsNot(first, second)
                self.assertEqual(writer, first.iscrawler.value())
                self.assertFalse(second.iscrawler.value())
                self.assertEqual(2, engine.processed)

    def test_a_refused_cache_leaves_the_one_the_engine_had(self):
        engine = DeviceEngine()
        cache = CopyingCache()
        engine.set_cache(cache)
        build(engine, SignalledCrawlerElement())
        for give in (set_cache, assign_cache):
            with self.subTest(give=give.__name__):
                with self.assertRaises(ValueError):
                    give(engine, BasicDictionaryCache())
                self.assertIs(cache, engine.cache)

    def test_every_pipeline_of_the_engine_is_checked_for_a_later_cache(self):
        engine = DeviceEngine()
        build(engine)
        build(engine, SignalledCrawlerElement())
        with self.assertRaises(ValueError):
            engine.set_cache(BasicDictionaryCache())

    def test_an_engine_no_other_element_writes_still_uses_its_cache(self):
        for when in ("before", "after"):
            with self.subTest(given=when):
                engine = CountingDeviceEngine()
                cache = BasicDictionaryCache()
                if when == "before":
                    engine.set_cache(cache)
                pipeline = build(engine)
                if when == "after":
                    engine.set_cache(cache)

                first = self.process(pipeline, crawler=False)
                second = self.process(pipeline, crawler=False)

                self.assertIs(first, second)
                self.assertEqual(1, engine.processed)
                self.assertEqual(1, len(cache.cache))

    def test_a_cache_given_to_a_subclass_with_a_class_cache_is_refused(
            self):
        for give in (set_cache, assign_cache):
            with self.subTest(give=give.__name__):
                engine = ClassCacheEngine()
                pipeline = build(engine, SignalledCrawlerElement())
                with self.assertRaises(ValueError):
                    give(engine, BasicDictionaryCache())
                self.assertIsNone(engine.cache)
                self.assertTrue(
                    self.process(pipeline, crawler=True).iscrawler.value())
                self.assertFalse(
                    self.process(pipeline, crawler=False).iscrawler.value())

    def test_a_class_cache_refuses_the_pipeline(self):
        with self.assertRaises(ValueError):
            build(ClassCachedEngine(), SignalledCrawlerElement())

    def test_an_engine_says_it_refuses_a_later_cache(self):
        self.assertTrue(Engine.refuses_later_cache)

    def test_a_cache_given_while_a_pipeline_is_built_is_refused(self):
        engine = DeviceEngine()
        engine.pipelines = PausingPipelines()
        outcome = {}

        def give():
            try:
                engine.set_cache(BasicDictionaryCache())
                outcome["cache"] = "kept"
            except ValueError:
                outcome["cache"] = "refused"

        giver = threading.Thread(target=give)
        giver.start()
        self.assertTrue(engine.pipelines.read.wait(WAIT_SECONDS * 5))
        try:
            build(engine, SignalledCrawlerElement())
            outcome["build"] = "built"
        except ValueError:
            outcome["build"] = "refused"
        engine.pipelines.go_on.set()
        giver.join(WAIT_SECONDS * 5)
        self.assertIn("refused", outcome.values(), outcome)

    def restore_class_caches(self):
        # A class cache a test gave is taken off again, whatever happened.
        for cls in (DeviceEngine, Engine, CheckedEngine, FlowElement):
            if "cache" in vars(cls):
                type.__delattr__(cls, "cache")
        type.__setattr__(ClassCacheEngine, "cache", None)

    def assert_requests_apart(self, pipeline):
        first = self.process(pipeline, crawler=True)
        second = self.process(pipeline, crawler=False)
        self.assertTrue(first.iscrawler.value())
        self.assertFalse(second.iscrawler.value())
        self.assertIsNot(first, second)

    def test_a_cache_given_to_a_class_after_building_does_not_reach_it(self):
        self.addCleanup(self.restore_class_caches)
        # The engine of ClassCacheEngine reads that class's cache, and the
        # DeviceEngine reads the cache of DeviceEngine, Engine or
        # FlowElement, until each is in a pipeline.
        engine = ClassCacheEngine()
        plain = DeviceEngine()
        pipelines = [build(engine, SignalledCrawlerElement()),
                     build(plain, SignalledCrawlerElement())]
        for cls in (ClassCacheEngine, DeviceEngine, Engine, FlowElement):
            with self.subTest(given_to=cls.__name__):
                cls.cache = BasicDictionaryCache()
                for pipeline in pipelines:
                    self.assert_requests_apart(pipeline)

    def test_a_class_cache_given_during_the_last_check_is_not_held(self):
        class Racy(DeviceEngine):
            pass

        engine = Racy()
        giver = ClassCacheGiver(Racy)
        try:
            pipeline = build(engine, SignalledCrawlerElement(), giver,
                             GiverWriter())
        except ValueError:
            pipeline = None
        self.assertEqual(2, giver.asked)
        if pipeline is not None:
            self.assertIsNone(engine.cache_in_use())
            self.assert_requests_apart(pipeline)

    def test_a_pipeline_built_as_another_is_refused_keeps_the_hold(self):
        class Shared(CountingDeviceEngine):
            pass

        engine = Shared()
        built = []
        lock = core_pipeline.shared_data_lock
        hooked = HookedLock(lock, lambda: built.append(
            build(engine, SignalledCrawlerElement())))
        core_pipeline.shared_data_lock = hooked
        try:
            with self.assertRaises(ValueError):
                build(engine, SelfCaching(), SelfCachingWriter())
        finally:
            core_pipeline.shared_data_lock = lock
        self.assertEqual(1, len(built))
        Shared.cache = BasicDictionaryCache()
        self.assertIsNone(engine.cache_in_use())
        self.assert_requests_apart(built[0])

    def test_a_cache_removed_after_building_leaves_no_cache(self):
        self.addCleanup(self.restore_class_caches)
        engine = CountingDeviceEngine()
        engine.set_cache(None)
        type.__setattr__(CountingDeviceEngine, "cache",
                         BasicDictionaryCache())
        self.addCleanup(type.__delattr__, CountingDeviceEngine, "cache")
        pipeline = build(engine, SignalledCrawlerElement())
        del engine.cache
        self.assert_requests_apart(pipeline)
        self.assertEqual(2, engine.processed)

    def test_a_class_cache_removed_after_building_leaves_no_cache(self):
        class Uncovering(ClassCachedEngine):
            cache = None

        engine = Uncovering()
        pipeline = build(engine, SignalledCrawlerElement())
        del Uncovering.cache
        self.assert_requests_apart(pipeline)

    def test_removing_the_cache_of_a_built_engine_leaves_it_none(self):
        engine = CountingDeviceEngine()
        engine.set_cache(CopyingCache())
        pipeline = build(engine, SignalledCrawlerElement())
        del engine.cache
        self.assertFalse(hasattr(engine, "cache"))
        self.process(pipeline, crawler=False)
        self.process(pipeline, crawler=False)
        self.assertEqual(2, engine.processed)

    def test_an_engine_in_no_pipeline_reads_a_class_cache_as_before(self):
        class Unbuilt(CountingDeviceEngine):
            cache = None

        engine = Unbuilt()
        cache = BasicDictionaryCache()
        Unbuilt.cache = cache
        self.assertIs(cache, engine.cache)
        pipeline = build(engine)
        self.process(pipeline, crawler=False)
        self.process(pipeline, crawler=False)
        self.assertEqual(1, engine.processed)

    def test_an_engine_combines_with_a_class_of_any_metaclass(self):
        class Meta(type):
            pass

        class Other(metaclass=Meta):
            pass

        class MetaEngine(DeviceEngine, Other):
            pass

        self.assertIsInstance(MetaEngine(), Other)
        self.assertIsInstance(CheckedEngine(), Checked)

    def test_a_data_key_changed_after_building_keeps_the_data_apart(self):
        engine = CountingDeviceEngine()
        engine.datakey = "other"
        engine.set_cache(BasicDictionaryCache())
        pipeline = build(engine, SignalledCrawlerElement())
        engine.datakey = "device"
        for crawler in (True, False):
            flowdata = pipeline.create_flowdata()
            if crawler:
                flowdata.evidence.add("query.crawler", "1")
            flowdata.process()
            self.assertFalse(flowdata.get("other").iscrawler.value())

    def test_another_pipeline_of_the_engine_is_checked_too(self):
        engine = DeviceEngine()
        engine.set_cache(BasicDictionaryCache())
        build(engine)
        with self.assertRaises(ValueError):
            build(engine, SignalledCrawlerElement())


if __name__ == "__main__":
    unittest.main()
