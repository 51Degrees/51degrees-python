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
Threads look up IP addresses in parallel with one engine. The native lookup
runs without the global interpreter lock, so each thread's Flow Data gives
the same results as one thread gives, during a refresh as well, and lookups
on several threads together run faster than on one thread.
"""

import os
import random
import threading
import time
import unittest

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_ipintelligence_onpremise.ipintelligence_onpremise import \
    IpIntelligenceOnPremise
from fiftyone_ipintelligence_onpremise.IpIntelligenceEngineModule import \
    EngineIpiSwig, EvidenceIpiSwig

from .constants import TestConstants

data_file = TestConstants.get_data_file_path()

# The evidence file in the data repository, which is part of the cxx
# submodule, so it is there whenever the native code is.
EVIDENCE_FILE = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "ip-intelligence", "evidence.yml")

# The key the evidence file gives each address under.
CLIENT_IP = "server.client-ip"

# The addresses each test looks up.
ADDRESSES = 500

# The threads that look up the addresses at the same time as each other.
THREADS = 4

# The refreshes made while the threads look up addresses.
REFRESHES = 3

# The pause after each pass over the evidence while a refresh runs.
PAUSE_SECONDS = 0.001

# How long the counting thread counts alone, to find its rate.
COUNTING_SECONDS = 0.2

# The least share of its rate alone the counting thread must reach while an
# engine is built. A build that keeps the global interpreter lock lets it
# count only until the build starts, which measured under 0.05. Sharing one
# processor with the build would still give it about half.
MINIMUM_SHARE_DURING_A_BUILD = 0.25

# The least gain each thread after the first must bring to the measurement.
SPEED_UP_FOR_EACH_THREAD = 0.1

# The most threads the measurement uses, as CI runners have four processors.
MEASURED_THREADS_MAXIMUM = 4

# How many times each thread of the measurement looks up every address.
MEASURED_PASSES = 10

# Each measurement is made this many times and the fastest round is kept, so
# that a pause caused by something else on the machine lowers neither figure.
MEASURED_ROUNDS = 3


def read_addresses():
    """The first ADDRESSES addresses of the evidence file. A record gives
    its address on a line of its own, so the file is read as text, as the
    tests do not depend on a YAML package."""
    prefix = CLIENT_IP + ":"
    addresses = []
    with open(EVIDENCE_FILE, encoding="utf-8") as file:
        for line in file:
            if line.startswith(prefix):
                addresses.append(line[len(prefix):].strip())
                if len(addresses) == ADDRESSES:
                    break
    return addresses


def usable_processors():
    """The processors this process may run on."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


def cpu_quota():
    """The processors' worth of time a container's quota allows this
    process, from cgroup v2 cpu.max or the v1 CFS quota, or None when there
    is no quota or no cgroup file to read."""
    try:
        with open("/sys/fs/cgroup/cpu.max", encoding="ascii") as file:
            quota, period = file.read().split()[:2]
        return None if quota == "max" else int(quota) / int(period)
    except (OSError, ValueError):
        pass
    try:
        with open("/sys/fs/cgroup/cpu/cpu.cfs_quota_us",
                  encoding="ascii") as file:
            quota = int(file.read())
        with open("/sys/fs/cgroup/cpu/cpu.cfs_period_us",
                  encoding="ascii") as file:
            period = int(file.read())
        return None if quota <= 0 else quota / period
    except (OSError, ValueError):
        return None


def counted_while(call):
    """How many times a counting thread counted while call ran on this
    thread."""
    stop = threading.Event()
    count = [0]

    def keep_counting():
        while not stop.is_set():
            count[0] += 1

    counter = threading.Thread(target=keep_counting)
    counter.start()
    try:
        # The count is read just before and just after the call, so the
        # difference is what the counting thread did during it.
        before = count[0]
        call()
        after = count[0]
    finally:
        stop.set()
        counter.join()
    return after - before


def minimum_speed_up(threads):
    """The least the lookups on several threads must gain over one thread.
    While a lookup holds the global interpreter lock, the threads take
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
    "No IP intelligence data file found at '%s', or no evidence file at "
    "'%s'. Run ci/fetch-assets.ps1 or set the _51DEGREES_IPI_PATH "
    "environment variable, and check out the cxx submodule."
    % (data_file, EVIDENCE_FILE))
class LookupsOnThreadsTests(unittest.TestCase):

    def build(self, **settings):
        element = IpIntelligenceOnPremise(
            data_file_path=data_file, licence_keys="", auto_update=False,
            **settings)
        pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "use_setheader_properties": False}).add(element).build()
        self.addCleanup(pipeline.close)
        return element, pipeline

    def values(self, pipeline, names, address):
        """Each named property's value for the address, or the message
        that says why it has none."""
        with pipeline.create_flowdata() as flowdata:
            flowdata.evidence.add(CLIENT_IP, address)
            flowdata.process()
            values = {}
            for name in names:
                value = getattr(flowdata.ip, name)
                values[name] = value.value() if value.has_value() \
                    else value.no_value_message()
            return values

    def check_threads_match_one_thread(self, refresh=None):
        element, pipeline = self.build(performance_profile="MaxPerformance")
        names = [name.lower() for name in available_property_names(element)]
        addresses = read_addresses()
        self.assertEqual(ADDRESSES, len(addresses))
        expected = {address: self.values(pipeline, names, address)
                    for address in addresses}
        # The addresses give different values, so a thread that got another
        # address's values would not match.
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

        def look_up(seed):
            try:
                order = list(addresses)
                random.Random(seed).shuffle(order)
                # With a refresh, look up until it has finished, so the
                # lookups run on both sides of each one.
                while True:
                    for address in order:
                        actual = self.values(pipeline, names, address)
                        if actual != expected[address]:
                            mismatches.append((address, actual))
                    if refresh is None or refreshed.is_set():
                        return
                    # A pause after each pass lets the refreshing thread
                    # take the global interpreter lock, which threads that
                    # let it go for each lookup otherwise keep from it.
                    refreshed.wait(PAUSE_SECONDS)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=look_up, args=(seed,))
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

    def test_lookups_on_threads_run_in_parallel(self):
        # The measurement needs processors of its own, which only Linux lets
        # a process choose. Elsewhere the operating system decides where the
        # threads run, which the measurement cannot allow for, so it skips.
        # test_python_runs_during_an_engine_build shows the lock is let go on
        # every platform.
        if not hasattr(os, "sched_setaffinity"):
            self.skipTest("This platform cannot hold the threads to their "
                          "own processors")
        processors = usable_processors()
        if processors < 2:
            self.skipTest("One processor, so threads cannot run in parallel")
        threads = min(MEASURED_THREADS_MAXIMUM, processors)
        quota = cpu_quota()
        if quota is not None and quota < threads:
            self.skipTest(f"The container's CPU quota is {quota:.2f} "
                          f"processors, fewer than {threads} threads")
        # The measurement runs on as many processors as threads, as on a CI
        # runner. On a machine with many more, the operating system wakes a
        # thread waiting for the global interpreter lock on an idle
        # processor, which takes longer than a lookup, so threads that roam
        # over a large machine do not show the parallel work. The processors
        # are a run of the allowed ones, starting at a random multiple of the
        # thread count, so that two test runs on one large machine seldom
        # share them and a run seldom spans two groups of processors.
        allowed = sorted(os.sched_getaffinity(0))
        first = threads * random.randrange(len(allowed) // threads)
        os.sched_setaffinity(0, allowed[first:first + threads])
        self.addCleanup(os.sched_setaffinity, 0, allowed)

        # The engine reads the data file as it goes and every property is
        # named, so each lookup does all of its work in the native call.
        probe, _ = self.build(performance_profile="LowMemory")
        element, _ = self.build(
            performance_profile="LowMemory",
            restricted_properties=available_property_names(probe))
        engine = element.engine
        addresses = read_addresses()

        def evidence_for_a_thread():
            # Evidence is not safe to share between threads, so each thread
            # has its own.
            evidence = []
            for address in addresses:
                item = EvidenceIpiSwig()
                item.__setitem__("query.client-ip", address)
                evidence.append(item)
            return evidence

        def lookups_per_second(count):
            evidence = [evidence_for_a_thread() for _ in range(count)]
            start = threading.Barrier(count + 1)

            def look_up(items):
                start.wait()
                for _ in range(MEASURED_PASSES):
                    for item in items:
                        results = engine.process(item)
                        del results

            workers = [threading.Thread(target=look_up, args=(items,))
                       for items in evidence]
            for worker in workers:
                worker.start()
            start.wait()
            began = time.perf_counter()
            for worker in workers:
                worker.join()
            elapsed = time.perf_counter() - began
            return count * MEASURED_PASSES * len(addresses) / elapsed

        one = max(lookups_per_second(1) for _ in range(MEASURED_ROUNDS))
        several = max(
            lookups_per_second(threads) for _ in range(MEASURED_ROUNDS))
        speed_up = several / one
        print(f"{one:.0f} lookups a second on 1 thread, {several:.0f} on "
              f"{threads} threads, {speed_up:.2f} times as many")
        self.assertGreaterEqual(speed_up, minimum_speed_up(threads))


    def test_python_runs_during_an_engine_build(self):
        # Building an engine loads the data file in one native call. Another
        # thread counts in Python meanwhile, which it can only do while the
        # call has let go of the global interpreter lock. A call that kept
        # the lock would leave the count where it was. This does not depend
        # on how many processors there are.
        element, _ = self.build(performance_profile="MaxPerformance")
        engines = []

        def build():
            engines.append(EngineIpiSwig(
                data_file, element.config, element.properties_list))

        rate = counted_while(
            lambda: time.sleep(COUNTING_SECONDS)) / COUNTING_SECONDS
        began = time.perf_counter()
        counted = counted_while(build)
        elapsed = time.perf_counter() - began
        self.assertEqual(1, len(engines))
        engines.clear()
        share = counted / (rate * elapsed)
        print(f"Counted {counted} times during an engine build of "
              f"{elapsed:.3f} seconds, {share:.2f} of the rate alone")
        self.assertGreater(share, MINIMUM_SHARE_DURING_A_BUILD)

if __name__ == "__main__":
    unittest.main()
