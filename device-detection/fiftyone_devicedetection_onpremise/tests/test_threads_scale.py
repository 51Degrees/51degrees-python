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
threads sharing one engine run at the same time, so 4 threads give clearly
more lookups a second than 1. The check runs in a new interpreter pinned to
4 processors of one NUMA node where the host has several, because threads
spread over several nodes scale far less. It is skipped where the
measurement cannot be sound: a build with the GIL, the GIL turned on when
the module loads, fewer than 4 usable processors, no NUMA node with 4 usable
processors on a host with several, a CPU quota below 4, or no way to pin
the processors.
"""

import glob
import os
import subprocess
import sys
import sysconfig
import unittest

DATA_FILE = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "device-detection", "51Degrees-LiteV4.1.hash")

# The threads compared with one thread.
THREADS = 4

# The lookups on 4 threads must be at least this many times those on one.
# Below what 4 threads on one NUMA node give with the GIL off, so a slower
# runner still passes. Python 3.13t scales less than 3.14t on the same
# native code, as its interpreter does more work on objects the threads
# share. On the 4 processors of ubuntu-latest, 3.13t gave 1.61 to 1.66
# times for Device Detection and 1.45 to 1.67 for IP Intelligence in runs
# 48313124582, 48326393515 and 48536897554. 3.14t gave 1.74 and 1.77 for
# Device Detection in runs 48567559275 and 49447014755, where the rates
# of the two runs were within 3% of each other, and at least 1.8 in the
# other 26 runs of the two packages from 48313124582 to 49447014755. With
# the GIL on it was 0.44 to 0.45, so 1.3 and 1.5 still find threads that
# wait for each other.
if sys.version_info >= (3, 14):
    MINIMUM_SPEED_UP = 1.5
else:
    MINIMUM_SPEED_UP = 1.3

# The seconds each measurement runs for.
SECONDS = 2.0

FREE_THREADED = sysconfig.get_config_var("Py_GIL_DISABLED") == 1

# Prints whether the GIL is on after loading the module, then the lookups a
# second on one thread and on THREADS threads, the best of 3 rounds each.
CHECK = "\n".join([
    "import os, sys, threading, time",
    "os.sched_setaffinity(0, [int(c) for c in sys.argv[2].split(',')])",
    "from fiftyone_devicedetection_onpremise"
    ".devicedetection_onpremise_pipelinebuilder import \\",
    "    DeviceDetectionOnPremisePipelineBuilder",
    "pipeline = DeviceDetectionOnPremisePipelineBuilder(",
    "    data_file_path=sys.argv[1], licence_keys='', auto_update=False,",
    "    usage_sharing=False, create_temp_data_copy=False,",
    "    restricted_properties=['ismobile'],",
    "    settings={'add_javascript_builder': False}).build()",
    "user_agent = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) '",
    "    'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36')",
    "def rate(threads):",
    "    counts = [0] * threads",
    "    stop = time.perf_counter() + %f" % SECONDS,
    "    def work(index):",
    "        while time.perf_counter() < stop:",
    "            with pipeline.create_flowdata() as flowdata:",
    "                flowdata.evidence.add('header.user-agent', user_agent)",
    "                flowdata.process()",
    "                flowdata.device.ismobile.has_value()",
    "            counts[index] += 1",
    "    workers = [threading.Thread(target=work, args=(i,))",
    "               for i in range(threads)]",
    "    for worker in workers:",
    "        worker.start()",
    "    for worker in workers:",
    "        worker.join()",
    "    return sum(counts) / %f" % SECONDS,
    "print(sys._is_gil_enabled())",
    "print(max(rate(1) for _ in range(3)))",
    "print(max(rate(%d) for _ in range(3)))" % THREADS,
])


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


@unittest.skipUnless(FREE_THREADED, "Python is not a free-threaded build")
@unittest.skipUnless(
    hasattr(os, "sched_setaffinity"), "processors cannot be pinned here")
class ThreadsScaleTests(unittest.TestCase):

    def test_threads_give_more_lookups_than_one(self):
        processors = usable_processors()
        if len(processors) < THREADS:
            self.skipTest("fewer than %d usable processors" % THREADS)
        quota = cpu_quota()
        if quota is not None and quota < THREADS:
            self.skipTest("the CPU quota is below %d processors" % THREADS)
        pinned = one_node_processors(processors)[:THREADS]
        if len(pinned) < THREADS:
            self.skipTest(
                "no NUMA node has %d usable processors" % THREADS)
        env = dict(os.environ)
        env.pop("PYTHON_GIL", None)
        result = subprocess.run(
            [sys.executable, "-c", CHECK, DATA_FILE,
             ",".join(str(p) for p in pinned)],
            env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        gil, one, many = result.stdout.split()
        if gil == "True":
            self.skipTest("the GIL is on after loading the module")
        speed_up = float(many) / float(one)
        self.assertGreaterEqual(
            speed_up, MINIMUM_SPEED_UP,
            "%d threads gave %.0f lookups a second and 1 gave %.0f" % (
                THREADS, float(many), float(one)))


if __name__ == "__main__":
    unittest.main()
