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
## @example onpremise/performance.py
#
# Measures how many detections a second one Device Detection engine gives,
# shared by several threads. It does the same work as the .NET performance
# example, so that the published figures compare. The Java example differs
# in one way, as each of its threads detects the same first 10,000 records,
# where here and in .NET every record is detected once, shared among the
# threads. Here:
# - the pipeline holds the Device Detection engine and no other element,
#   with the MaxPerformance profile, the performance graph alone, and only
#   the IsMobile property,
# - every record of the YAML evidence file is detected with all of its
#   evidence, the HTTP headers and the User-Agent Client Hints, and IsMobile
#   is read from each result,
# - the records are shared among 4 threads by default, each thread with its
#   own Flow Data for each record and all of them with the one pipeline,
# - one untimed pass over the records comes first, then the timed pass,
#   where each thread times its own share,
# - detections a second are the threads times the detections divided by
#   the sum of the seconds each thread took, as .NET and Java compute them.
#   The rate over the wall clock time is printed beside it.
#
# There is one engine and one copy of the data file in memory, whatever the
# number of threads. On a free-threaded build of Python the threads run at
# the same time. With the global interpreter lock, as on the standard
# builds, they take turns and more threads do not give more detections a
# second.
#
# Please review [performance options](/documentation/4.5/_device_detection__features__performance_options.html)
# and [hash dataset options](/documentation/4.5/_device_detection__hash.html#DeviceDetection_Hash_DataSetProduction_Performance)
# for more information about adjusting performance.
#
# This example is available in full on [GitHub](https://github.com/51Degrees/51degrees-python/blob/main/device-detection/fiftyone_devicedetection_examples/src/fiftyone_devicedetection_examples/onpremise/performance.py).
#
# @include{doc} example-require-datafile.txt
#
# Required PyPi Dependencies:
# - [fiftyone_devicedetection](https://pypi.org/project/fiftyone-devicedetection/)
# - [ruamel.yaml](https://pypi.org/project/ruamel.yaml/)

import argparse
import json
import sys
import threading
import time

from ruamel.yaml import YAML

from fiftyone_devicedetection_examples.example_utils import ExampleUtils
from fiftyone_devicedetection_onpremise.devicedetection_onpremise_pipelinebuilder import DeviceDetectionOnPremisePipelineBuilder
from fiftyone_devicedetection_shared.example_constants import EVIDENCE_FILE_NAME

# Where to ask for a copy of the Enterprise data file, tagged with this
# example.
CONTACT_US = "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-onpremise-performance.py&utm_term=enterprise-data-file"

# Where to go next, printed when the example ends.
FIND_OUT_MORE = [
    ("Device detection",
     "https://51degrees.com/device-detection?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-onpremise-performance.py&utm_term=find-out-more-device-detection"),
    ("Enterprise data file",
     "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_devicedetection_examples-src-fiftyone_devicedetection_examples-onpremise-performance.py&utm_term=find-out-more-enterprise-data-file"),
    ("Device detection for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/device-detection"),
    ("Device detection engine",
     "https://github.com/51Degrees/51degrees-cxx"),
]

# The exit code when the data file loaded is not of a tier --allowed_tiers
# names, in which case nothing is measured.
TIER_NOT_ALLOWED_EXIT_CODE = 2

# The threads the records are shared among, the number the .NET and Java
# performance examples use.
DEFAULT_THREADS = 4

# The property named to the engine and read from each result.
PERFORMANCE_PROPERTY = "IsMobile"


def build_pipeline(data_file, threads=DEFAULT_THREADS):
    """!
    A pipeline of the Device Detection engine alone, set up for speed.
    """
    return DeviceDetectionOnPremisePipelineBuilder(
        data_file_path=data_file,
        licence_keys="",
        performance_profile="MaxPerformance",
        restricted_properties=[PERFORMANCE_PROPERTY],
        # The performance graph alone, the graph the .NET and Java
        # performance examples measure.
        use_performance_graph=True,
        use_predictive_graph=False,
        # A hint for the number of threads that use the engine at once.
        concurrency=threads,
        # No JSON bundler, JavaScript builder, set headers or usage sharing
        # element, so the engine is the only element.
        add_javascript_builder=False,
        use_setheader_properties=False,
        usage_sharing=False,
        # The data file is used in place and never replaced.
        auto_update=False,
        file_system_watcher=False,
        create_temp_data_copy=False).build()


def read_evidence(evidence_file):
    """!
    Every record of the YAML evidence file, as a dictionary of evidence
    names to values. Each value is kept as the text in the file, and an
    entry with no value is left out.
    """
    records = []
    with open(evidence_file, encoding="utf-8") as file:
        for document in YAML(typ="base").load_all(file):
            if not document:
                continue
            record = {key: value for key, value in document.items()
                      if value is not None and value != ""}
            if record:
                records.append(record)
    return records


def process_record(pipeline, record):
    """!
    Detect one record and return its IsMobile value, or None when the
    result has none.
    """
    # Closing the Flow Data, which the with statement does, releases the
    # results of the detection straight away.
    with pipeline.create_flowdata() as flowdata:
        flowdata.evidence.add_from_dict(record)
        flowdata.process()
        ismobile = flowdata.device.ismobile
        return ismobile.value() if ismobile.has_value() else None


def process_share(pipeline, records, counts):
    for record in records:
        result = process_record(pipeline, record)
        if result is None:
            counts["unknown"] += 1
        elif result:
            counts["mobile"] += 1
        else:
            counts["notmobile"] += 1


def run(pipeline, records, threads):
    """!
    Detect every record once, shared among the threads, with the one
    pipeline. Returns the seconds each thread took for its share, the
    seconds from the moment every thread is ready until the last one
    finishes, and the counts of each thread.
    """
    # Each thread gets every threads-th record, so the shares differ by one
    # record at most.
    shares = [records[index::threads] for index in range(threads)]
    counts = [{"mobile": 0, "notmobile": 0, "unknown": 0} for _ in shares]
    seconds = [0.0] * threads
    # The wall clock starts in the barrier's action, which runs once every
    # thread is ready and before any of them goes on.
    start = []
    ready = threading.Barrier(
        threads + 1, action=lambda: start.append(time.perf_counter()))
    errors = []

    def work(index):
        ready.wait()
        began = time.perf_counter()
        try:
            process_share(pipeline, shares[index], counts[index])
        except Exception as e:
            errors.append(e)
        seconds[index] = time.perf_counter() - began

    workers = [threading.Thread(target=work, args=(index,))
               for index in range(threads)]
    for worker in workers:
        worker.start()
    ready.wait()
    for worker in workers:
        worker.join()
    wall = time.perf_counter() - start[0]
    if errors:
        raise errors[0]
    return {"seconds": seconds, "wall": wall, "counts": counts,
            "shares": [len(share) for share in shares]}


def main(argv):
    ap = argparse.ArgumentParser(description='Run detection benchmark.')
    ap.add_argument('-d', '--data_file', default='', help='Path to data file')
    ap.add_argument('-e', '--evidence_file', default='', help='Path to the YAML evidence file')
    ap.add_argument('-j', '--json_output', default='', help='Output results in JSON format')
    ap.add_argument('--allowed_tiers', default=None,
                    help='Comma separated data file tiers that may be '
                         'measured, such as TAC,Enterprise. With another '
                         'tier nothing is measured and the exit code is 2')
    ap.add_argument('-t', '--threads', type=int, default=DEFAULT_THREADS,
                    help='Number of threads (default %(default)s)')
    args = ap.parse_args(argv)
    if args.data_file == "":
        args.data_file = ExampleUtils.find_file("51Degrees-LiteV4.1.hash")
    if args.evidence_file == "":
        args.evidence_file = ExampleUtils.find_file(EVIDENCE_FILE_NAME)

    # Without both files there is nothing to time, so say which is missing
    # and where it goes, and end.
    if args.data_file is None:
        print("Failed to find a device detection data file. Make sure the "
              "data submodule is there, by running "
              "`git submodule update --init --recursive`, and run this "
              "example again to download the file.")
    if args.evidence_file is None:
        print(ExampleUtils.get_missing_evidence_file_message(
            EVIDENCE_FILE_NAME, "with the -e option"))
    if args.data_file is None or args.evidence_file is None:
        ExampleUtils.print_find_out_more(FIND_OUT_MORE)
        return

    records = read_evidence(args.evidence_file)
    count = len(records)
    print(f"Processing {count} evidence records")

    # Never more threads than records, so that no thread has nothing to do.
    threads = max(1, min(args.threads, count))
    print(f"Using {threads} threads")

    # The pipeline is closed at the end of the with block, which releases
    # the native data it holds.
    with build_pipeline(args.data_file, threads) as pipeline:
        engine = pipeline.get_element("device")
        print(ExampleUtils.describe_data_file(engine))
        # The tier is the one the loaded data set reports, so a file is
        # judged by its contents and not by its name.
        tier = ExampleUtils.get_data_file_tier(engine)
        allowed_tiers = args.allowed_tiers.split(",") \
            if args.allowed_tiers else None
        if allowed_tiers is not None and tier not in allowed_tiers:
            print(f"The data file loaded is of the {tier} tier, which is not "
                  f"one of {', '.join(allowed_tiers)}, so nothing was "
                  f"measured.")
            sys.exit(TIER_NOT_ALLOWED_EXIT_CODE)

        print("Warming up")
        run(pipeline, records, threads)
        print("Running")
        timed = run(pipeline, records, threads)

        is_lite = ExampleUtils.is_lite_data_file(engine)

    for share, seconds in zip(timed["shares"], timed["seconds"]):
        print(f"Thread: {share} detections, elapsed {seconds:.3f} seconds, "
              f"{share / seconds:.0f} detections per second")

    thread_seconds = sum(timed["seconds"])
    per_second = threads * count / thread_seconds
    ms_per_detection = thread_seconds * 1000 / (threads * count)
    wall_per_second = count / timed["wall"]
    print(f"Overall: {count} detections on {threads} threads, "
          f"{ms_per_detection:.6f} ms per detection, "
          f"{per_second:.0f} detections per second")
    print(f"Wall clock: {timed['wall']:.3f} seconds, "
          f"{wall_per_second:.0f} detections per second")

    if args.json_output != "":
        results = {
            "DetectionsPerSecond": per_second,
            "MsPerDetection": ms_per_detection,
            "WallClockDetectionsPerSecond": wall_per_second,
            "Threads": threads
        }
        with open(args.json_output, "w") as file:
            print(json.dumps(results), file=file)

    final_result = {"mobile": 0, "notmobile": 0, "unknown": 0}
    for counts in timed["counts"]:
        for key in final_result:
            final_result[key] += counts[key]
    print("Results", final_result)

    # Say what the Enterprise data file adds when the benchmark ran on the
    # free Lite data file.
    if is_lite:
        print(ExampleUtils.get_enterprise_offer(CONTACT_US))

    ExampleUtils.print_find_out_more(FIND_OUT_MORE)


if __name__ == "__main__":
    main(sys.argv[1:])
