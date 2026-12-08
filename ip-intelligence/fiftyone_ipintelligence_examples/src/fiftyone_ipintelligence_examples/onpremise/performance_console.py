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

## @example onpremise/performance_console.py
# @brief Performance Console Example - On-premise
#
# Measures how many IP lookups a second one IP Intelligence engine gives,
# shared by several threads. It does the same work as the .NET performance
# example, so that the published figures compare. The Java example differs
# in two ways, as each of its threads looks up the same first 10,000
# records, where here and in .NET every record is looked up once, shared
# among the threads, and it names only the property it reads. Here:
# - the pipeline holds the IP Intelligence engine and no other element,
#   with the MaxPerformance profile and only the RegisteredName and AsnName
#   properties,
# - each record of the YAML evidence file, up to 20,000, is looked up, and
#   RegisteredName is read from each result, or AsnName with the free ASN
#   data file, which has no RegisteredName,
# - the records are shared among 4 threads by default, each thread with its
#   own Flow Data for each record and all of them with the one pipeline,
# - one untimed pass over the records comes first, then the timed pass,
#   where each thread times its own share,
# - lookups a second are the threads times the lookups divided by the sum
#   of the seconds each thread took, as .NET and Java compute them. The
#   rate over the wall clock time is printed beside it.
#
# There is one engine and one copy of the data file in memory, whatever the
# number of threads. On a free-threaded build of Python the threads run at
# the same time. With the global interpreter lock, as on the standard
# builds, they take turns and more threads do not give more lookups a
# second.
#
# See the documentation for more detail on performance options:
# https://51degrees.com/documentation/_features__performance_options.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-performance_console.py&utm_term=top
#
# Required PyPi Dependencies:
# - fiftyone_ipintelligence
# - ruamel.yaml

import argparse
import json
import sys
import threading
import time

from ruamel.yaml import YAML

from fiftyone_ipintelligence.ipintelligence_pipelinebuilder import IpIntelligencePipelineBuilder
from fiftyone_ipintelligence_examples.example_utils import ExampleUtils
from fiftyone_pipeline_core.logger import Logger
from fiftyone_ipintelligence_shared.example_constants import ASN_DATAFILE_NAME
from fiftyone_ipintelligence_shared.example_constants import EVIDENCE_FILE_NAME

# The properties named to the engine. RegisteredName is read where the data
# file has it, as the Lite and Enterprise data files do, and AsnName with
# the free ASN data file.
PERFORMANCE_PROPERTIES = ["RegisteredName", "AsnName"]

# Where to ask for a copy of the Enterprise data file, tagged with this
# example.
CONTACT_US = "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-performance_console.py&utm_term=enterprise-data-file"

# Where to go next, printed when the example ends.
FIND_OUT_MORE = [
    ("IP intelligence",
     "https://51degrees.com/ip-intelligence?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-performance_console.py&utm_term=find-out-more-ip-intelligence"),
    ("Enterprise data file",
     "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-performance_console.py&utm_term=find-out-more-enterprise-data-file"),
    ("IP intelligence for Python",
     "https://github.com/51Degrees/51degrees-python/tree/main/ip-intelligence"),
    ("IP intelligence engine",
     "https://github.com/51Degrees/51degrees-cxx"),
]

# The threads the records are shared among, the number the .NET and Java
# performance examples use.
DEFAULT_THREADS = 4

# The most evidence records read from the evidence file.
DEFAULT_RECORD_LIMIT = 20000

# The exit code when the data file loaded is not of a tier --allowed_tiers
# names, in which case nothing is measured.
TIER_NOT_ALLOWED_EXIT_CODE = 2


class TierNotAllowedError(Exception):
    """!
    Raised when the tier of the data set loaded is not one of those the
    benchmark was told it may measure.
    """


def _build_pipeline(data_file, performance_profile, threads, logger=None):
    """!
    A pipeline of the IP Intelligence engine alone, set up for speed.
    """
    builder = IpIntelligencePipelineBuilder(
        data_file_path = data_file,
        performance_profile = performance_profile,
        restricted_properties = PERFORMANCE_PROPERTIES,
        # A hint for the number of threads that use the engine at once.
        concurrency = threads,
        # No JSON bundler, JavaScript builder, set headers or usage sharing
        # element, so the engine is the only element.
        add_javascript_builder = False,
        use_setheader_properties = False,
        # In production turn usage sharing on, because the requests shared
        # improve the data every user gets.
        usage_sharing = False,
        # The data file is used in place, rather than through a temporary
        # copy of a potentially very large file, and never replaced.
        auto_update = False,
        file_system_watcher = False,
        create_temp_data_copy = False,
        licence_keys = "")
    if logger is not None:
        builder.add_logger(logger)
    return builder.build()


def _process_record(pipeline, name):
    """!
    Returns a function that looks up one record and reads the named
    property from its result, returning whether it has a value.
    """
    def process(record):
        # The FlowData is closed when the function returns, which releases
        # the results of the lookup straight away.
        with pipeline.create_flowdata() as data:
            data.evidence.add_from_dict(record)
            data.process()
            value = data.ip.get(name)
            if value.has_value():
                value.value()
                return True
            return False
    return process


def _time_lookups(process, shares):

    """!
    Process each share of the records on a thread of its own, all with the
    one pipeline. Returns the seconds each thread took for its share, and
    the seconds from the moment every thread is ready until the last one
    finishes.
    """

    seconds = [0.0] * len(shares)
    # The wall clock starts in the barrier's action, which runs once every
    # thread is ready and before any of them goes on.
    start = []
    ready = threading.Barrier(
        len(shares) + 1, action=lambda: start.append(time.perf_counter()))
    errors = []

    def process_share(index):
        ready.wait()
        began = time.perf_counter()
        try:
            for record in shares[index]:
                process(record)
        except Exception as e:
            errors.append(e)
        seconds[index] = time.perf_counter() - began

    threads = [threading.Thread(target=process_share, args=(index,))
               for index in range(len(shares))]
    for thread in threads:
        thread.start()
    ready.wait()
    for thread in threads:
        thread.join()
    wall = time.perf_counter() - start[0]
    if errors:
        raise errors[0]
    return seconds, wall


class PerformanceConsole():
    def run(self, data_file, evidence, logger, output,
            threads=DEFAULT_THREADS, performance_profile="MaxPerformance",
            allowed_tiers=None):

        """!
        Time how long it takes to process the supplied list of evidence
        records, shared among the threads, with one pipeline. When
        allowed_tiers is given and the tier of the data set loaded is not
        in it, raise TierNotAllowedError and measure nothing.
        """

        threads = max(1, threads)

        # Each thread gets every threads-th record, so the shares differ by
        # one record at most, and no thread is started with none.
        shares = [evidence[index::threads] for index in range(threads)]
        shares = [share for share in shares if share]
        threads = len(shares)
        count = len(evidence)

        with _build_pipeline(
                data_file, performance_profile, threads, logger) as pipeline:
            ExampleUtils.check_data_file(pipeline, logger)
            output(ExampleUtils.describe_data_file(pipeline))
            # The tier is the one the loaded data set reports, so a file is
            # judged by its contents and not by its name.
            tier = ExampleUtils.get_data_file_tier(pipeline)
            if allowed_tiers is not None and tier not in allowed_tiers:
                raise TierNotAllowedError(
                    f"The data file loaded is of the {tier} tier, which is "
                    f"not one of {', '.join(allowed_tiers)}, so nothing was "
                    f"measured.")
            engine = pipeline.get_element("ip")
            name = "registeredname" \
                if ExampleUtils.has_property(engine, "RegisteredName") \
                else "asnname"
            process = _process_record(pipeline, name)
            output("Warming up")
            _time_lookups(process, shares)
            output(f"Running, reading {name}")
            seconds, wall = _time_lookups(process, shares)

        for share, elapsed in zip(shares, seconds):
            output(f"Thread: {len(share)} lookups, elapsed {elapsed:.3f} "
                   f"seconds, {len(share) / elapsed:.0f} lookups per second")
        thread_seconds = sum(seconds)
        per_second = threads * count / thread_seconds
        ms_per_lookup = thread_seconds * 1000 / (threads * count)
        wall_per_second = count / wall

        output(f"Processed {count} IP addresses on {threads} "
               f"thread(s) with one pipeline")
        output(f"Total time: {wall:.3f} seconds")
        output(f"IP lookups per second: {per_second:.0f}")
        output(f"Time per IP lookup (ms): {ms_per_lookup:.4f}")
        output(f"IP lookups per second over the wall clock time: "
               f"{wall_per_second:.0f}")

        return {
            "DetectionsPerSecond": per_second,
            "MsPerDetection": ms_per_lookup,
            "WallClockDetectionsPerSecond": wall_per_second,
            "Threads": threads,
        }


def load_evidence(evidence_file, record_limit):
    """!
    Read up to record_limit evidence records from the supplied YAML file.
    The loader returns a dict subclass, so each record is converted to a
    plain dict before use.
    """
    yaml = YAML(typ="safe")
    records = []
    with open(evidence_file, "r") as fin:
        for evidence in yaml.load_all(fin):
            if evidence is None:
                continue
            records.append(dict(evidence))
            if len(records) >= record_limit:
                break
    return records


def main(argv):
    ap = argparse.ArgumentParser(description="Run an IP intelligence benchmark.")
    ap.add_argument("-d", "--data_file", default=None,
        help="Path to the IP intelligence data file")
    ap.add_argument("-e", "--evidence_file", default=None,
        help="Path to the YAML evidence file")
    ap.add_argument("-j", "--json_output", default=None,
        help="Optional path to write JSON format results to")
    ap.add_argument("-n", "--record_limit", type=int,
        default=DEFAULT_RECORD_LIMIT,
        help="Maximum number of evidence records to process (default "
             "%(default)s)")
    ap.add_argument("-t", "--threads", type=int, default=DEFAULT_THREADS,
        help="Number of threads (default %(default)s)")
    ap.add_argument("-p", "--performance_profile", default="MaxPerformance",
        help="Performance profile, MaxPerformance by default")
    ap.add_argument("--allowed_tiers", default=None,
        help="Comma separated data file tiers that may be measured, such as "
             "IPIV4Enterprise. With another tier nothing is measured and the "
             "exit code is 2")
    args = ap.parse_args(argv)

    # By default the free ASN data file is used, which is far smaller than the
    # Lite file and is downloaded when it is missing.
    data_file = args.data_file or ExampleUtils.find_file(ASN_DATAFILE_NAME)
    evidence_file = args.evidence_file or ExampleUtils.find_file(EVIDENCE_FILE_NAME)

    logger = Logger(min_level="info")

    if data_file and evidence_file:
        evidence = load_evidence(evidence_file, args.record_limit)
        allowed_tiers = args.allowed_tiers.split(",") \
            if args.allowed_tiers else None
        try:
            results = PerformanceConsole().run(
                data_file, evidence, logger, print,
                threads=args.threads,
                performance_profile=args.performance_profile,
                allowed_tiers=allowed_tiers)
        except TierNotAllowedError as e:
            print(e)
            sys.exit(TIER_NOT_ALLOWED_EXIT_CODE)
        if args.json_output:
            with open(args.json_output, "w") as fout:
                json.dump(results, fout)
        if ExampleUtils.is_free_data_file_at(data_file):
            print("")
            print(ExampleUtils.get_enterprise_offer(CONTACT_US))
    else:
        logger.log("error",
            "Failed to find a data file or evidence file. Make sure the "
            "data submodule is there, by running "
            "`git submodule update --init --recursive`. To obtain an enterprise "
            "data file for testing, please contact us: "
            "https://51degrees.com/contact-us?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-performance_console.py&utm_term=data-file-required")

    ExampleUtils.print_find_out_more(FIND_OUT_MORE)

if __name__ == "__main__":
    main(sys.argv[1:])
