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
Threads detect devices in parallel with one engine. The native detection
runs without the global interpreter lock, so each thread's Flow Data gives
the same results as one thread gives, during a refresh as well, and
detections on several threads together run faster than on one thread.
"""

import os
import random
import threading
import time
import unittest

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_devicedetection_onpremise.devicedetection_onpremise import \
    DeviceDetectionOnPremise
from fiftyone_devicedetection_onpremise.DeviceDetectionHashEngineModule \
    import EvidenceDeviceDetectionSwig

# The free Lite data file and the free evidence file, which
# ci/fetch-assets.ps1 links in beside their links in the data repository.
DATA_FOLDER = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "device-detection")
data_file = os.path.join(DATA_FOLDER, "51Degrees-LiteV4.1.hash")
EVIDENCE_FILE = os.path.join(DATA_FOLDER, "20000 Evidence Records.yml")

# The key each record of the evidence file gives its User-Agent under.
USER_AGENT = "header.user-agent"

# The User-Agents each test detects.
USER_AGENTS = 500

# The threads that detect the User-Agents at the same time as each other.
THREADS = 4

# The refreshes made while the threads detect User-Agents.
REFRESHES = 1

# The least gain each thread after the first must bring to the measurement.
SPEED_UP_FOR_EACH_THREAD = 0.1

# The most threads the measurement uses, as CI runners have four processors.
MEASURED_THREADS_MAXIMUM = 4

# How many times each thread of the measurement detects every User-Agent.
MEASURED_PASSES = 4

# Each measurement is made this many times and the fastest round is kept, so
# that a pause caused by something else on the machine lowers neither figure.
MEASURED_ROUNDS = 3


def read_user_agents():
    """The first USER_AGENTS User-Agents of the evidence file. A record
    gives its User-Agent on a line of its own."""
    prefix = USER_AGENT + ":"
    user_agents = []
    with open(EVIDENCE_FILE, encoding="utf-8") as file:
        for line in file:
            if line[:len(prefix)].lower() == prefix:
                value = line[len(prefix):].strip()
                if len(value) > 1 and value[0] == value[-1] and \
                        value[0] in "'\"":
                    value = value[1:-1]
                if value:
                    user_agents.append(value)
                    if len(user_agents) == USER_AGENTS:
                        break
    return user_agents


def usable_processors():
    """The processors this process may run on."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


def minimum_speed_up(threads):
    """The least the detections on several threads must gain over one thread.
    While a detection holds the global interpreter lock, the threads take
    turns and measured half as fast as one thread. Without it, two threads
    measured at least 1.24 times as fast and four at least 2.2 times, each
    on a processor of its own. Each thread after the first must add a
    tenth, which leaves room for a busy or shared runner."""
    return 1 + (threads - 1) * SPEED_UP_FOR_EACH_THREAD


def available_property_names(element):
    """Every property the data file has values for."""
    properties = element.engine.getMetaData().getProperties()
    names = []
    for index in range(properties.getSize()):
        current = properties.getByIndex(index)
        if current.getAvailable():
            names.append(current.getName())
    return names


@unittest.skipUnless(
    os.path.isfile(data_file) and os.path.isfile(EVIDENCE_FILE),
    "The free Lite data file or evidence file is not in cxx/data. Run "
    "ci/fetch-assets.ps1.")
class DetectionsOnThreadsTests(unittest.TestCase):

    def build(self, **settings):
        element = DeviceDetectionOnPremise(
            data_file_path=data_file, licence_keys="", auto_update=False,
            **settings)
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False}).add(element).build()
        self.addCleanup(pipeline.close)
        return element, pipeline

    def values(self, pipeline, names, user_agent):
        """Each named property's value for the User-Agent, or the message
        that says why it has none."""
        with pipeline.create_flowdata() as flowdata:
            flowdata.evidence.add(USER_AGENT, user_agent)
            flowdata.process()
            values = {}
            for name in names:
                value = getattr(flowdata.device, name)
                values[name] = value.value() if value.has_value() \
                    else value.no_value_message()
            return values

    def check_threads_match_one_thread(self, refresh=None):
        element, pipeline = self.build(performance_profile="MaxPerformance")
        names = [name.lower() for name in available_property_names(element)]
        user_agents = read_user_agents()
        self.assertEqual(USER_AGENTS, len(user_agents))
        expected = {user_agent: self.values(pipeline, names, user_agent)
                    for user_agent in user_agents}
        # The User-Agents give different values, so a thread that got
        # another User-Agent's values would not match.
        self.assertGreater(
            len({repr(values) for values in expected.values()}), 1)

        refreshed = threading.Event()
        errors = []
        mismatches = []

        def refresh_repeatedly():
            try:
                for _ in range(REFRESHES):
                    refresh(element.engine)
            except Exception as e:
                errors.append(e)
            finally:
                refreshed.set()

        def detect(seed):
            try:
                order = list(user_agents)
                random.Random(seed).shuffle(order)
                # With a refresh, detect until it has finished, so the
                # detections run on both sides of each one.
                while True:
                    for user_agent in order:
                        actual = self.values(pipeline, names, user_agent)
                        if actual != expected[user_agent]:
                            mismatches.append((user_agent, actual))
                    if refresh is None or refreshed.is_set():
                        return
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=detect, args=(seed,))
                   for seed in range(THREADS)]
        if refresh is not None:
            threads.append(threading.Thread(target=refresh_repeatedly))
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual([], errors)
        self.assertEqual([], mismatches[:5])

    def test_each_thread_gets_the_results_one_thread_gets(self):
        self.check_threads_match_one_thread()

    def test_each_thread_gets_the_same_results_during_a_refresh(self):
        self.check_threads_match_one_thread(
            refresh=lambda engine: engine.refreshData())

    def test_detections_on_threads_run_in_parallel(self):
        processors = usable_processors()
        if processors < 2:
            self.skipTest("One processor, so threads cannot run in parallel")
        threads = min(MEASURED_THREADS_MAXIMUM, processors)
        # The measurement runs on as many processors as threads, as on a CI
        # runner. On a machine with many more, the operating system wakes a
        # thread waiting for the global interpreter lock on an idle
        # processor, which takes longer than a detection, so threads that
        # roam over a large machine do not show the parallel work.
        if hasattr(os, "sched_setaffinity"):
            allowed = os.sched_getaffinity(0)
            os.sched_setaffinity(0, sorted(allowed)[:threads])
            self.addCleanup(os.sched_setaffinity, 0, allowed)

        # The engine reads the data file as it goes and every property is
        # named, so each detection does all of its work in the native call.
        probe, _ = self.build(performance_profile="LowMemory")
        element, _ = self.build(
            performance_profile="LowMemory",
            restricted_properties=available_property_names(probe))
        engine = element.engine
        user_agents = read_user_agents()

        def evidence_for_a_thread():
            # Evidence is not safe to share between threads, so each thread
            # has its own.
            evidence = []
            for user_agent in user_agents:
                item = EvidenceDeviceDetectionSwig()
                item.__setitem__(USER_AGENT, user_agent)
                evidence.append(item)
            return evidence

        def detections_per_second(count):
            evidence = [evidence_for_a_thread() for _ in range(count)]
            start = threading.Barrier(count + 1)

            def detect(items):
                start.wait()
                for _ in range(MEASURED_PASSES):
                    for item in items:
                        results = engine.process(item)
                        del results

            workers = [threading.Thread(target=detect, args=(items,))
                       for items in evidence]
            for worker in workers:
                worker.start()
            start.wait()
            began = time.perf_counter()
            for worker in workers:
                worker.join()
            elapsed = time.perf_counter() - began
            return count * MEASURED_PASSES * len(user_agents) / elapsed

        one = max(detections_per_second(1) for _ in range(MEASURED_ROUNDS))
        several = max(
            detections_per_second(threads) for _ in range(MEASURED_ROUNDS))
        speed_up = several / one
        print(f"{one:.0f} detections a second on 1 thread, {several:.0f} on "
              f"{threads} threads, {speed_up:.2f} times as many")
        self.assertGreaterEqual(speed_up, minimum_speed_up(threads))


if __name__ == "__main__":
    unittest.main()
