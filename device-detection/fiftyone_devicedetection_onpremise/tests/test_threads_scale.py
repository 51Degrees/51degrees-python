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
On a free-threaded build of Python with the GIL off, lookups on several
threads sharing one engine run at the same time. Lookups on 4 threads are
compared with the same lookups in 4 processes, which share nothing, and
nothing here is timed by the clock on the wall:
- how often a thread stops to wait during its lookups, as a share of how often
  it does where the lookups take turns with a lock, which finds a lock that
  lookups hold for much of their time
- the CPU time a lookup takes, which finds threads that spin while they wait,
  or that slow each other down
The GIL is checked on its own, as the threads can take turns with it between
batches of lookups, where nothing is counted.
Each thread and each process has a processor of its own, of one NUMA node
where the host has several. The checks are skipped where they show nothing: a
build with the GIL, fewer than 4 usable processors, no NUMA node with 4
usable processors on a host with several, a CPU quota below 4, or no way to
pin the processors.
"""

import glob
import json
import os
import statistics
import subprocess
import sys
import sysconfig
import unittest

import pytest

DATA_FILE = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "device-detection", "51Degrees-LiteV4.1.hash")

# The threads, and the processes they are compared with.
THREADS = 4

# The lookups each thread and each process does in a round, the lookups in a
# batch, and the rounds. Threads and processes take turns, so that both see the
# same work beside them.
LOOKUPS = 500
BATCH = 10
ROUNDS = 5

# The most often the threads may stop to wait, as a share of how often they do
# where a lock is held for each whole lookup. Both are counted in the same run,
# so a slow or busy host changes both. Some waits are expected: the engine's
# cache has locks that are held for a moment, and a thread waits where the one
# that holds such a lock loses its processor. On 4 processors with Python 3.14t
# the lookups had 0.1% of the waits of that lock, alone and with 3 busy
# processes on each processor. Lookups that hold a lock for half of their time
# had 75% alone and 15% with the busy processes. One held for a tenth of the
# time had 1 to 2%, and is not found.
# On 3.13t threads wait for the interpreter's own locks, so it shows nothing
# about the lookups there.
MAXIMUM_WAITS = 0.05

# The most CPU time a lookup may take on a thread, as a multiple of the CPU
# time it takes in a process. It was at most 1.32 in over 200 runs on 3.14t,
# and at most 1.47 in 160 runs on 3.13t. On the ubuntu-latest runner it was
# from 0.88 to 1.14 on 3.14t, and from 1.13 to 1.23 on 3.13t.
MAXIMUM_CPU_TIME = 1.9

FREE_THREADED = sysconfig.get_config_var("Py_GIL_DISABLED") == 1

# Prints whether the GIL is on after loading the module, whether the host
# counts waits, the waits in 1,000 lookups on threads in each round, the same
# where the lookups take turns with a lock, and the CPU time of a lookup on a
# thread as a multiple of that in a process. The arguments are the data file,
# the processors, the three numbers above, and for one of the processes its
# place in the list of processors.
CHECK = """
import gc, json, os, resource, statistics, subprocess, sys, threading, time
from fiftyone_devicedetection_onpremise\\
    .devicedetection_onpremise_pipelinebuilder import \\
    DeviceDetectionOnPremisePipelineBuilder

processors = [int(p) for p in sys.argv[2].split(",")]
lookups, batch, rounds = (int(a) for a in sys.argv[3:6])
pipeline = DeviceDetectionOnPremisePipelineBuilder(
    data_file_path=sys.argv[1], licence_keys="", auto_update=False,
    usage_sharing=False, create_temp_data_copy=False,
    restricted_properties=["ismobile"],
    settings={"add_javascript_builder": False}).build()
user_agent = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 "
              "Safari/537.36")

# The collector stops every thread while it runs, which is not a wait of the
# lookups, so it runs between the rounds only.
gc.disable()

def lookup():
    with pipeline.create_flowdata() as flowdata:
        flowdata.evidence.add("header.user-agent", user_agent)
        flowdata.process()
        flowdata.device.ismobile.has_value()

def waits():
    # The times this thread gave up its processor to wait for something. A
    # thread whose processor is taken for other work is not counted.
    return resource.getrusage(resource.RUSAGE_THREAD).ru_nvcsw

def on_threads(indexes, most_cpu_time=float("inf"), lock=None):
    waited, cpu_times, batches = [], [], []

    def next_batch():
        # Runs on one thread each time they meet, before any goes on.
        if (len(batches) * batch < lookups and
                sum(cpu_times) < most_cpu_time * len(indexes)):
            batches.append(True)
        else:
            meeting.finished = True

    meeting = threading.Barrier(len(indexes), next_batch)
    meeting.finished = False

    def work(index):
        os.sched_setaffinity(0, [processors[index]])
        while True:
            # The threads meet before each batch, so that they do it together
            # on a busy host too. The meeting itself is not measured.
            meeting.wait()
            if meeting.finished:
                return
            first_waits, first_cpu_time = waits(), time.thread_time()
            try:
                for _ in range(batch):
                    if lock is None:
                        lookup()
                    else:
                        with lock:
                            lookup()
            except BaseException:
                meeting.abort()
                raise
            waited.append(waits() - first_waits)
            cpu_times.append(time.thread_time() - first_cpu_time)

    gc.collect()
    threads = [threading.Thread(target=work, args=(i,)) for i in indexes]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if meeting.broken:
        sys.exit("a lookup failed")
    return len(waited) * batch, sum(cpu_times), waited

if len(sys.argv) > 6:
    # One of the processes, which does a round for each line it is sent.
    for line in sys.stdin:
        print(json.dumps(on_threads([int(sys.argv[6])])[:2]), flush=True)
    sys.exit()

processes = [subprocess.Popen(
    [sys.executable, "-c", sys.orig_argv[2], *sys.argv[1:], str(i)],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    for i in range(len(processors))]

def in_processes():
    for process in processes:
        process.stdin.write("round\\n")
        process.stdin.flush()
    results = [json.loads(process.stdout.readline()) for process in processes]
    return [sum(column) for column in zip(*results)]

before = waits()
for _ in range(10):
    time.sleep(0.001)
counted = waits() - before >= 10

# The first round of each reads the data in, so it is not measured.
on_threads(range(len(processors)))
in_processes()
multiples, round_waits, lock_waits = [], [], []
lock = threading.Lock()
for _ in range(rounds):
    done, cpu_time = in_processes()
    in_process = cpu_time / done
    # Threads that take 10 times as long have shown enough.
    done, cpu_time, waited = on_threads(
        range(len(processors)), 10 * in_process * lookups)
    round_waits.append(1000 * sum(waited) / done)
    multiples.append(cpu_time / done / in_process)
    done, _, waited = on_threads(range(len(processors)), lock=lock)
    lock_waits.append(1000 * sum(waited) / done)
for process in processes:
    process.stdin.close()
    process.wait()
print(json.dumps({
    "gil": sys._is_gil_enabled(), "counted": counted,
    "waits": round_waits, "lock_waits": lock_waits,
    "cpu_time": statistics.median(multiples)}))
"""


def usable_processors():
    return sorted(os.sched_getaffinity(0))


def parse_cpu_list(text):
    """The processors in a list such as "0,8,16-23"."""
    processors = set()
    for part in text.strip().split(","):
        if "-" in part:
            first, last = part.split("-")
            processors.update(range(int(first), int(last) + 1))
        elif part:
            processors.add(int(part))
    return processors


def one_node_processors(processors):
    """
    The usable processors of the NUMA node that has the most of them, all
    usable processors where the host shows no nodes, or an empty list where
    the host shows nodes and none has THREADS usable processors.
    """
    best = None
    nodes = glob.glob("/sys/devices/system/node/node[0-9]*/cpulist")
    for path in sorted(nodes):
        try:
            with open(path) as file:
                node = parse_cpu_list(file.read())
        except (OSError, ValueError):
            continue
        usable = [p for p in processors if p in node]
        if best is None or len(usable) > len(best):
            best = usable
    if best is None:
        return processors
    return best if len(best) >= THREADS else []


def cpu_quota():
    """The processors the cgroup CPU quota allows, or None for no quota."""
    try:
        with open("/sys/fs/cgroup/cpu.max") as file:
            quota, period = file.read().split()
        return None if quota == "max" else int(quota) / int(period)
    except (OSError, ValueError):
        return None


@pytest.fixture(scope="module", autouse=True)
def print_measured(request):
    """Prints both measured values on every run, whether or not it passes."""
    yield
    measured = getattr(ThreadsScaleTests, "measured", None)
    reporter = request.config.pluginmanager.get_plugin("terminalreporter")
    capture = request.config.pluginmanager.get_plugin("capturemanager")
    if measured is None or reporter is None or capture is None:
        return
    with capture.global_and_fixture_disabled():
        reporter.write_line(
            "\n%s waits in 1,000 lookups on %d threads, by round, %s with a "
            "lock for each lookup, and %.2f times the CPU time of a lookup in "
            "a process" % (
                ", ".join("%.1f" % waits for waits in measured["waits"]),
                THREADS,
                ", ".join("%.1f" % waits for waits in measured["lock_waits"]),
                measured["cpu_time"]))


@unittest.skipUnless(FREE_THREADED, "Python is not a free-threaded build")
@unittest.skipUnless(
    hasattr(os, "sched_setaffinity"), "processors cannot be pinned here")
class ThreadsScaleTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        processors = usable_processors()
        if len(processors) < THREADS:
            raise unittest.SkipTest(
                "fewer than %d usable processors" % THREADS)
        quota = cpu_quota()
        if quota is not None and quota < THREADS:
            raise unittest.SkipTest(
                "the CPU quota is below %d processors" % THREADS)
        pinned = one_node_processors(processors)[:THREADS]
        if len(pinned) < THREADS:
            raise unittest.SkipTest(
                "no NUMA node has %d usable processors" % THREADS)
        env = dict(os.environ)
        env.pop("PYTHON_GIL", None)
        # The time limit only ends a run that hangs.
        result = subprocess.run(
            [sys.executable, "-c", CHECK, DATA_FILE,
             ",".join(str(p) for p in pinned), str(LOOKUPS), str(BATCH),
             str(ROUNDS)],
            env=env, capture_output=True, text=True, timeout=1800)
        if result.returncode != 0:
            raise AssertionError(result.stderr[-2000:])
        cls.measured = json.loads(result.stdout)

    def test_the_gil_is_off(self):
        self.assertFalse(self.measured["gil"])

    @unittest.skipIf(
        sys.version_info < (3, 14),
        "before Python 3.14 the interpreter itself makes threads wait")
    def test_threads_do_not_wait_for_each_other(self):
        if not self.measured["counted"]:
            self.skipTest("the host does not count the waits of a thread")
        self.assertLessEqual(
            statistics.median(self.measured["waits"]),
            MAXIMUM_WAITS * statistics.median(self.measured["lock_waits"]),
            "the waits in 1,000 lookups, against %d%% of the waits where a "
            "lock is held for each lookup" % (100 * MAXIMUM_WAITS))

    def test_a_lookup_takes_little_more_cpu_time_than_in_a_process(self):
        self.assertLessEqual(
            self.measured["cpu_time"], MAXIMUM_CPU_TIME,
            "the CPU time of a lookup on %d threads, as a multiple of that "
            "in %d processes" % (THREADS, THREADS))


if __name__ == "__main__":
    unittest.main()
