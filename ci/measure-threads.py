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

# Measures whether lookups on several threads that share one engine wait for
# each other, on a free-threaded build of Python 3.14 or later. Run it by hand
# before a release, once for each package, and put what it prints in a comment
# on the release pull request:
#
#   python measure-threads.py device-detection
#   python measure-threads.py ip-intelligence
#
# It isn't a test of the build, because what it counts depends on the
# processors. Threads on two sockets wait more often with nothing wrong, and a
# virtual machine doesn't show which ones it has. So run it on Linux, on a
# machine that isn't virtual and has little else to do. It uses four cores of
# one socket.
#
# The package has to be installed, with the data file in cxx/data. Four
# threads do the lookups, and so do four processes, which share nothing. It
# prints:
#
# - how often the threads stopped to wait in 1,000 lookups. It was 0 to 4 with
#   nothing wrong. With a lock for every fourth lookup it was 97 or more, and
#   for every other one 291 or more.
# - the CPU time of a lookup on the threads, in times that of a process. The
#   second lowest of the rounds counts, because other work on the machine can
#   only add to it. It was at most 1.36 with nothing wrong, and at least 1.72
#   where the threads spin until they get a lock for every other lookup.
#
# These are from 28 runs with nothing wrong and 24 with a lock added, on one
# busy machine.
#
# It exits with 0 where nothing needs a look, with 1 where one of them or the
# GIL does, and with 2 where it couldn't measure or the machine is a virtual
# one. A lock that is held for a small part of a lookup is not found.

import gc
import json
import os
import platform
import statistics
import subprocess
import sys
import sysconfig
import threading
import time
import traceback

try:
    import resource
except ImportError:
    # Windows has none. main() says what this needs.
    resource = None

# The threads, and the processes they are compared with.
THREADS = 4

# The lookups each thread and each process does in a round, the lookups in a
# batch, and the rounds. Threads and processes take turns, so that both see the
# same work beside them.
LOOKUPS = 500
BATCH = 10
ROUNDS = 5

# What needs a look, between the figures above.
MOST_WAITS = 50
MOST_CPU_TIME = 1.55

# The least that the lock and the spinning threads must show. Below it the
# threads hardly ran at the same time, so nothing could be found.
LEAST_LOCK_WAITS = 100
LEAST_SPIN_CPU_TIME = 2

# Ends a run that hangs, in seconds. A whole run takes about half a minute.
TIME_LIMIT = 1800

# The argument of one of the processes, before its processor.
PROCESS = "--process"

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "..", "cxx", "data")


def device_detection():
    """A function that does one lookup of a User-Agent."""
    from fiftyone_devicedetection_onpremise \
        .devicedetection_onpremise_pipelinebuilder import \
        DeviceDetectionOnPremisePipelineBuilder
    pipeline = DeviceDetectionOnPremisePipelineBuilder(
        data_file_path=os.path.join(
            DATA, "device-detection", "51Degrees-LiteV4.1.hash"),
        licence_keys="", auto_update=False, usage_sharing=False,
        create_temp_data_copy=False, restricted_properties=["ismobile"],
        settings={"add_javascript_builder": False}).build()
    user_agent = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 "
                  "Safari/537.36")

    def lookup():
        with pipeline.create_flowdata() as flowdata:
            flowdata.evidence.add("header.user-agent", user_agent)
            flowdata.process()
            flowdata.device.ismobile.has_value()
    return lookup


def ip_intelligence():
    """A function that does one lookup of an IP address."""
    from fiftyone_ipintelligence_onpremise \
        .ipintelligence_onpremise_pipelinebuilder import \
        IpIntelligenceOnPremisePipelineBuilder
    pipeline = IpIntelligenceOnPremisePipelineBuilder(
        data_file_path=os.path.join(
            DATA, "ip-intelligence", "51Degrees-IPIV4AsnIpiV41.ipi"),
        licence_keys="", auto_update=False, usage_sharing=False,
        create_temp_data_copy=False, restricted_properties=["asnname"],
        settings={"add_javascript_builder": False}).build()

    def lookup():
        with pipeline.create_flowdata() as flowdata:
            flowdata.evidence.add("server.client-ip", "185.28.167.78")
            flowdata.process()
            flowdata.ip.asnname.has_value()
    return lookup


PACKAGES = {"device-detection": device_detection,
            "ip-intelligence": ip_intelligence}


class SpinLock:
    """A lock that a thread asks for again and again until it gets it."""

    def __init__(self):
        self.lock = threading.Lock()

    def __enter__(self):
        while not self.lock.acquire(blocking=False):
            pass

    def __exit__(self, *_):
        self.lock.release()


def stop(message):
    """Say why nothing was measured, and exit with 2."""
    print(message, file=sys.stderr, flush=True)
    os._exit(2)


def waits():
    """
    The times this thread gave up its processor to wait for something. A
    thread whose processor is taken for other work is not counted.
    """
    return resource.getrusage(resource.RUSAGE_THREAD).ru_nvcsw


def on_threads(lookup, processors, most_cpu_time=float("inf"), lock=None,
               every=1):
    """
    One thread on each processor does lookups, every so many of them with the
    lock. Gives the lookups done, their CPU time, and the waits.
    """
    waited, cpu_times, batches = [], [], []

    def next_batch():
        # Runs on one thread each time they meet, before any goes on.
        if (len(batches) * BATCH < LOOKUPS and
                sum(cpu_times) < most_cpu_time * len(processors)):
            batches.append(True)
        else:
            meeting.finished = True

    meeting = threading.Barrier(len(processors), next_batch)
    meeting.finished = False

    def work(processor):
        os.sched_setaffinity(0, [processor])
        while True:
            # The threads meet before each batch, so that they do it together.
            # The meeting itself is not measured.
            meeting.wait()
            if meeting.finished:
                return
            first_waits, first_cpu_time = waits(), time.thread_time()
            try:
                for i in range(BATCH):
                    if lock is None or i % every:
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
    threads = [threading.Thread(target=work, args=(processor,))
               for processor in processors]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if meeting.broken:
        stop("a lookup failed")
    return len(waited) * BATCH, sum(cpu_times), sum(waited)


def topology(processor, name):
    path = "/sys/devices/system/cpu/cpu%d/topology/%s" % (processor, name)
    with open(path) as file:
        return int(file.read())


def cores_of_one_socket():
    """THREADS usable processors, each a core of its own, in one socket."""
    sockets = {}
    for processor in sorted(os.sched_getaffinity(0)):
        cores = sockets.setdefault(
            topology(processor, "physical_package_id"), {})
        cores.setdefault(topology(processor, "core_id"), processor)
    most = max(sockets.values(), key=len)
    if len(most) < THREADS:
        stop("no socket has %d usable cores" % THREADS)
    return list(most.values())[:THREADS]


def virtual():
    """Whether the machine says that it is a virtual one, which x86 does."""
    with open("/proc/cpuinfo") as file:
        return any(line.startswith("flags") and " hypervisor" in line
                   for line in file)


def measure(package):
    lookup = PACKAGES[package]()
    processors = cores_of_one_socket()
    processes = [subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), package, PROCESS,
         str(processor)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        for processor in processors]

    def in_processes():
        for process in processes:
            process.stdin.write("round\n")
            process.stdin.flush()
        results = [json.loads(process.stdout.readline())
                   for process in processes]
        return [sum(column) for column in zip(*results)]

    # The first round of each reads the data in, so it is not measured.
    on_threads(lookup, processors)
    in_processes()
    waited, lock_waited, cpu_times, spin_cpu_times = [], [], [], []
    lock, spin_lock = threading.Lock(), SpinLock()
    for _ in range(ROUNDS):
        done, cpu_time = in_processes()
        in_process = cpu_time / done
        # Threads that take 10 times as long have shown enough.
        most = 10 * in_process * LOOKUPS
        done, cpu_time, count = on_threads(lookup, processors, most)
        waited.append(1000 * count / done)
        cpu_times.append(cpu_time / done / in_process)
        done, _, count = on_threads(lookup, processors, lock=lock, every=2)
        lock_waited.append(1000 * count / done)
        done, cpu_time, _ = on_threads(
            lookup, processors, most, lock=spin_lock)
        spin_cpu_times.append(cpu_time / done / in_process)
    for process in processes:
        process.stdin.close()
        process.wait()

    def rounds(figures, form, one=statistics.median):
        return "%s (rounds: %s)" % (
            form % one(figures),
            ", ".join(form % figure for figure in figures))

    print("%s, Python %s, processors %s" % (
        package, sys.version.split()[0],
        ", ".join(str(processor) for processor in processors)))
    print("Waits in 1,000 lookups: " + rounds(waited, "%.1f"))
    print("  with a lock for every other lookup: "
          + rounds(lock_waited, "%.1f"))
    print("CPU time of a lookup, in times that of a process: "
          + rounds(cpu_times, "%.2f", lambda figures: sorted(figures)[1]))
    print("  where the threads spin for each lookup: "
          + rounds(spin_cpu_times, "%.2f"))
    looks = []
    if statistics.median(waited) > MOST_WAITS:
        looks.append("the threads wait for each other")
    if sorted(cpu_times)[1] > MOST_CPU_TIME:
        looks.append("the threads spin, or slow each other down")
    # Before the rest, because with the GIL on the threads take turns, which
    # looks like a busy machine.
    if sys._is_gil_enabled():
        print("NEEDS A LOOK: the GIL is on")
        return 1
    if virtual():
        print("This is a virtual machine, so these figures don't count.")
        return 2
    if statistics.median(lock_waited) < LEAST_LOCK_WAITS or \
            statistics.median(spin_cpu_times) < LEAST_SPIN_CPU_TIME:
        print("The machine is too busy to show anything, so run this again "
              "when it isn't.")
        return 2
    if platform.machine() not in ("x86_64", "AMD64"):
        print("Whether this machine is a virtual one isn't known here. If it "
              "is, these figures don't count.")
    print("NEEDS A LOOK: " + "; ".join(looks) if looks else
          "Nothing needs a look.")
    return 1 if looks else 0


def main():
    arguments = sys.argv[1:]
    is_process = len(arguments) == 3 and arguments[1] == PROCESS
    if not (len(arguments) == 1 or is_process) or arguments[0] not in PACKAGES:
        stop("usage: python measure-threads.py "
             + "|".join(sorted(PACKAGES)))
    if not sys.platform.startswith("linux"):
        stop("this counts the waits of a thread, which only Linux gives")
    if sysconfig.get_config_var("Py_GIL_DISABLED") != 1 or \
            sys.version_info < (3, 14):
        stop("this needs a free-threaded build of Python 3.14 or later")
    if sys.flags.gil is not None:
        stop("PYTHON_GIL and -X gil set the GIL whatever the package does, so "
             "run this without them")
    # The collector stops every thread while it runs, which is not a wait of
    # the lookups, so it runs between the rounds only.
    gc.disable()
    if is_process:
        # Does a round for each line it is sent.
        lookup = PACKAGES[arguments[0]]()
        for _ in sys.stdin:
            print(json.dumps(on_threads(lookup, [int(arguments[2])])[:2]),
                  flush=True)
        return 0
    limit = threading.Timer(
        TIME_LIMIT, stop, ["stopped after %d seconds" % TIME_LIMIT])
    limit.daemon = True
    limit.start()
    return measure(arguments[0])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(2)
