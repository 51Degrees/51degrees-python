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
One LRUEngineCache is shared by every request an engine processes, and a
web server processes requests on several threads at once. A least recently
used cache changes its order on every read, so the cache lets one thread at
a time read or write it.
"""

import sys
import threading
import time
import unittest

from cachetools import LRUCache

from fiftyone_pipeline_engines.lru_cache import LRUEngineCache

# How many threads share the cache, and how many reads and writes each makes.
THREADS = 8
OPERATIONS_PER_THREAD = 3000

# The cache holds fewer entries than the keys used, so writes keep removing
# the least recently used entry while other threads read.
CACHE_SIZE = 8
KEYS = 32

# How long each call to the recording cache below pauses, so that two
# threads the cache does not hold apart are inside it at once.
PAUSE_SECONDS = 0.001
CALLS_PER_THREAD = 10

# How often, in seconds, the interpreter lets another thread run, made short
# while the threads run so that their reads and writes interleave closely.
SWITCH_INTERVAL_SECONDS = 1e-6


def value_of(key):
    return "value of " + str(key)


class OverlapRecordingCache(LRUCache):
    """An LRUCache that records the most threads inside its get and its
    __setitem__ at once, pausing in each."""

    def __init__(self, maxsize):
        super().__init__(maxsize)
        self.inside = 0
        self.most_inside = 0
        self.counting = threading.Lock()

    def enter(self):
        with self.counting:
            self.inside += 1
            self.most_inside = max(self.most_inside, self.inside)
        time.sleep(PAUSE_SECONDS)

    def leave(self):
        with self.counting:
            self.inside -= 1

    def get(self, key, default=None):
        self.enter()
        try:
            return super().get(key, default)
        finally:
            self.leave()

    def __setitem__(self, key, value):
        self.enter()
        try:
            super().__setitem__(key, value)
        finally:
            self.leave()


def run_threads(work):
    """Runs work on THREADS threads at once, started together. Gives every
    exception a thread raised."""

    start = threading.Barrier(THREADS)
    errors = []

    def run(number):
        start.wait()
        try:
            work(number)
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=run, args=(number,))
               for number in range(THREADS)]
    interval = sys.getswitchinterval()
    sys.setswitchinterval(SWITCH_INTERVAL_SECONDS)
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        sys.setswitchinterval(interval)
    return errors


class LRUEngineCacheThreadTests(unittest.TestCase):

    def test_one_thread_at_a_time_reads_or_writes_the_cache(self):
        cache = LRUEngineCache(CACHE_SIZE)
        recording = OverlapRecordingCache(CACHE_SIZE)
        cache.cache = recording

        def work(number):
            for call in range(CALLS_PER_THREAD):
                key = (number + call) % KEYS
                cache.set_cache_value(key, value_of(key))
                cache.get_cache_value(key)

        self.assertEqual([], run_threads(work))
        self.assertEqual(1, recording.most_inside)

    def test_threads_hammering_one_cache_read_back_what_was_written(self):
        cache = LRUEngineCache(CACHE_SIZE)
        wrong = []

        def work(number):
            for operation in range(OPERATIONS_PER_THREAD):
                key = (number * 7 + operation) % KEYS
                if operation % 2 == 0:
                    cache.set_cache_value(key, value_of(key))
                else:
                    found = cache.get_cache_value(key)
                    if found is not None and found != value_of(key):
                        wrong.append((key, found))

        self.assertEqual([], run_threads(work))
        self.assertEqual([], wrong)
        self.assertLessEqual(len(cache.cache), CACHE_SIZE)

        # The cache still works as a least recently used cache afterwards.
        for key in range(KEYS):
            cache.set_cache_value(key, value_of(key))
        self.assertEqual(CACHE_SIZE, len(cache.cache))
        self.assertEqual(value_of(KEYS - 1), cache.get_cache_value(KEYS - 1))
        self.assertIsNone(cache.get_cache_value(0))


class OwnCacheEngineCache(LRUEngineCache):
    """A subclass that sets its cache itself and does not call the
    constructor of LRUEngineCache."""

    def __init__(self, cache):
        self.cache = cache


class SubclassWithoutConstructorTests(unittest.TestCase):

    def test_a_subclass_that_skips_the_constructor_reads_and_writes(self):
        cache = OwnCacheEngineCache(LRUCache(maxsize=CACHE_SIZE))
        cache.set_cache_value(1, value_of(1))
        self.assertEqual(value_of(1), cache.get_cache_value(1))
        self.assertIsNone(cache.get_cache_value(2))

    def test_its_threads_share_one_lock_made_on_first_use(self):
        recording = OverlapRecordingCache(CACHE_SIZE)
        cache = OwnCacheEngineCache(recording)

        def work(number):
            for call in range(CALLS_PER_THREAD):
                key = (number + call) % KEYS
                cache.set_cache_value(key, value_of(key))
                cache.get_cache_value(key)

        self.assertEqual([], run_threads(work))
        self.assertEqual(1, recording.most_inside)


if __name__ == "__main__":
    unittest.main()
