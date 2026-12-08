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
# Provides an example of processing a YAML file containing evidence for device detection.
# There are 20,000 examples in the supplied file of evidence representing HTTP Headers,
# and the User-Agent of each is used.
#
# We create a device detection pipeline to read the data and output the time taken and information about about the detection.
# 
# Requesting properties from a single component
# reduces detection time compared with requesting properties from multiple components. If you
# don't specify any properties to detect, then all properties are detected.
#
# The User-Agents are shared among threads, by default one for each
# processor the process may run on, and every thread uses the one pipeline.
# So there is one engine and one copy of the data file in memory, whatever
# the number of threads. On a free-threaded build of Python the threads run
# at the same time. With the global interpreter lock, as on the standard
# builds, they take turns and more threads do not give more detections a
# second. A Flow Data cannot be used by two threads at once, so each thread
# creates its own for each User-Agent.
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

import argparse
import json
import sys
import threading
import time

from fiftyone_devicedetection_examples.example_utils import ExampleUtils
# This example goes through the user agents of 20000 evidence records and processes them, returning the time and information about the matches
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

# The number of User-Agents detected before timing starts, so that any lazy
# initialization is not included in the timed run.
WARM_UP_USER_AGENTS = 100


def build_pipeline(data_file):
    return DeviceDetectionOnPremisePipelineBuilder(
        data_file_path=data_file,
        licence_keys="",
        performance_profile='MaxPerformance',
        add_javascript_builder=False,
        restricted_properties=["ismobile"],
        usage_sharing=False,
        auto_update=False).build()


def process_user_agent(pipeline, user_agent):

    # First we create the flowdata using the pipeline. Closing it, which the
    # with statement does when the function returns, releases the results of
    # the detection straight away.
    with pipeline.create_flowdata() as flowdata:

        # Here we add the user agent as evidence
        flowdata.evidence.add("header.user-agent", user_agent)

        # We process the flowdata to get the results
        flowdata.process()

        # To check whether the User-Agent is a mobile device we look at the ismobile
        # property inside the Device Detection Engine

        # first we check if this has a meaningful result

        if flowdata.device.ismobile.has_value():
            return flowdata.device.ismobile.value()
        else:
            return None


def process_user_agent_list(pipeline, user_agent_list, results):
    for user_agent in user_agent_list:
        result = process_user_agent(pipeline, user_agent)
        if result is None:
            results["unknown"] += 1
        elif result:
            results["mobile"] += 1
        else:
            results["notmobile"] += 1


def run(pipeline, user_agents, threads):

    """!
    Detect every User-Agent, shared among the threads, with the one
    pipeline. Returns the seconds from the moment every thread is ready
    until the last one finishes, and the counts of each thread.
    """

    # Give each thread every threads-th User-Agent, so that every one is
    # processed whether or not the count divides by the number of threads.
    split_lists = [user_agents[x::threads] for x in range(threads)]
    results = [{"mobile": 0, "notmobile": 0, "unknown": 0}
               for _ in split_lists]
    # The clock starts in the barrier's action, which runs once every thread
    # is ready and before any of them goes on.
    start = []
    ready = threading.Barrier(
        threads + 1, action=lambda: start.append(time.perf_counter()))
    errors = []

    def process(user_agent_list, counts):
        ready.wait()
        try:
            process_user_agent_list(pipeline, user_agent_list, counts)
        except Exception as e:
            errors.append(e)

    workers = [threading.Thread(target=process, args=(split, counts))
               for split, counts in zip(split_lists, results)]
    for worker in workers:
        worker.start()
    ready.wait()
    for worker in workers:
        worker.join()
    total = time.perf_counter() - start[0]
    if errors:
        raise errors[0]

    return {"time": total, "result": results}


def main(argv):
    ap = argparse.ArgumentParser(description='Run detection benchmark.')
    ap.add_argument('-d', '--data_file', default='', help='Path to data file')
    ap.add_argument('-e', '--evidence_file', default='', help='Path to the YAML evidence file')
    ap.add_argument('-j', '--json_output', default='', help='Output results in JSON format')
    ap.add_argument('--allowed_tiers', default=None,
                    help='Comma separated data file tiers that may be '
                         'measured, such as TAC,Enterprise. With another '
                         'tier nothing is measured and the exit code is 2')
    ap.add_argument('-t', '--threads', type=int, default=None,
                    help='Number of threads (defaults to the number of '
                         'processors this process may run on)')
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

    # First we read the user agent of each of the 20000 evidence records as a list
    user_agents = ExampleUtils.read_user_agents(args.evidence_file)

    number_of_user_agents = len(user_agents)

    print("Processing " + str(number_of_user_agents) + " user agents")

    # One thread for each processor this process may run on, but never
    # more threads than User-Agents.
    threads = args.threads if args.threads is not None \
        else ExampleUtils.usable_processors()
    threads = max(1, min(threads, number_of_user_agents))

    print("Using " + str(threads) + " threads")

    # The pipeline is closed at the end of the with block, which releases
    # the native data it holds.
    with build_pipeline(args.data_file) as pipeline:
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

        for user_agent in user_agents[:WARM_UP_USER_AGENTS]:
            process_user_agent(pipeline, user_agent)

        real = run(pipeline, user_agents, threads)

        is_lite = ExampleUtils.is_lite_data_file(engine)

    real_time = real["time"]

    print("Total time (seconds): " + str(real_time) + " seconds")
    print("Time per user agent (ms): " + str((real_time / number_of_user_agents) * 1000))

    if args.json_output != "":
        results = {
            "DetectionsPerSecond": 1.0 / (real_time / number_of_user_agents),
            "MsPerDetection": real_time * 1000 / number_of_user_agents
        }
        with open(args.json_output, "w") as file:
            print(json.dumps(results), file = file)

    final_result = {
        "mobile": 0,
        "notmobile": 0,
        "unknown": 0
    }

    for result in real["result"]:
        final_result["unknown"] += result["unknown"]
        final_result["mobile"] += result["mobile"]
        final_result["notmobile"] += result["notmobile"]

    print("Results", final_result)

    # Say what the Enterprise data file adds when the benchmark ran on the
    # free Lite data file.
    if is_lite:
        print(ExampleUtils.get_enterprise_offer(CONTACT_US))

    ExampleUtils.print_find_out_more(FIND_OUT_MORE)


if __name__ == "__main__":
    main(sys.argv[1:])
