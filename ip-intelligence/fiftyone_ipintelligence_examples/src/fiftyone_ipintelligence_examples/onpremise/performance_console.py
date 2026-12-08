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
# This example measures the performance of the on-premise IP intelligence
# engine. It processes the IP addresses from the evidence file supplied in
# the data repository and reports the number of IP lookups
# performed per second.
#
# Requesting fewer properties reduces processing time. If you do not specify
# any properties then all properties are returned. See the documentation for
# more detail on performance options:
# https://51degrees.com/documentation/_features__performance_options.html?utm_source=code&utm_medium=example&utm_campaign=51degrees-python&utm_content=fiftyone_ipintelligence_examples-src-fiftyone_ipintelligence_examples-onpremise-performance_console.py&utm_term=top
#
# The records are shared among threads, by default one for each processor
# the process may run on, and every thread uses the one pipeline. So there
# is one engine and one copy of the data file in memory, whatever the number
# of threads. On a free-threaded build of Python the threads run at the same
# time. With the global interpreter lock, as on the standard builds, they
# take turns and more threads do not give more lookups a second. A Flow Data
# cannot be used by two threads at once, so each thread creates its own for
# each record.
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

# The IP intelligence properties used to measure performance. Restricting the
# work to a single component keeps the benchmark focused on lookup speed.
PERFORMANCE_PROPERTY = "registeredcountry"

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

# The number of records processed before timing starts, so that any lazy
# initialization is not included in the timed run.
WARM_UP_RECORDS = 100

# The exit code when the data file loaded is not of a tier --allowed_tiers
# names, in which case nothing is measured.
TIER_NOT_ALLOWED_EXIT_CODE = 2


class TierNotAllowedError(Exception):
    """!
    Raised when the tier of the data set loaded is not one of those the
    benchmark was told it may measure.
    """


def _build_pipeline(data_file, performance_profile, logger=None):
    builder = IpIntelligencePipelineBuilder(
        data_file_path = data_file,
        performance_profile = performance_profile,
        # Usage sharing is off for this example. In production turn it on,
        # because the requests shared improve the data every user gets.
        usage_sharing = False,
        auto_update = False,
        # Auto update is disabled, so the data file can be used in place
        # rather than through a temporary copy of a potentially very large
        # file.
        create_temp_data_copy = False,
        licence_keys = "")
    if logger is not None:
        builder.add_logger(logger)
    return builder.build()


def _process_record(pipeline, record):
    # The FlowData is closed when the function returns, which releases the
    # results of the lookup straight away.
    with pipeline.create_flowdata() as data:
        data.evidence.add_from_dict(record)
        data.process()
        value = ExampleUtils.get_value(data.ip, PERFORMANCE_PROPERTY)
        return value is not None and value.has_value()


def _time_lookups(pipeline, shares):

    """!
    Process each share of the records on a thread of its own, all with the
    one pipeline, and return the seconds from the moment every thread is
    ready until the last one finishes.
    """

    # The clock starts in the barrier's action, which runs once every thread
    # is ready and before any of them goes on.
    start = []
    ready = threading.Barrier(
        len(shares) + 1, action=lambda: start.append(time.perf_counter()))
    errors = []

    def process_share(records):
        ready.wait()
        try:
            for record in records:
                _process_record(pipeline, record)
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=process_share, args=(share,))
               for share in shares]
    for thread in threads:
        thread.start()
    ready.wait()
    for thread in threads:
        thread.join()
    elapsed = time.perf_counter() - start[0]
    if errors:
        raise errors[0]
    return elapsed


class PerformanceConsole():
    def run(self, data_file, evidence, logger, output, threads=None,
            performance_profile="MaxPerformance", allowed_tiers=None):

        """!
        Time how long it takes to process the supplied list of evidence
        records, shared among the threads, with one pipeline. When
        allowed_tiers is given and the tier of the data set loaded is not
        in it, raise TierNotAllowedError and measure nothing.
        """

        if threads is None:
            threads = ExampleUtils.usable_processors()
        threads = max(1, threads)

        # Each thread gets every threads-th record, so the shares differ by
        # one record at most, and no thread is started with none.
        shares = [evidence[index::threads] for index in range(threads)]
        shares = [share for share in shares if share]
        count = len(evidence)

        with _build_pipeline(
                data_file, performance_profile, logger) as pipeline:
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
            for record in evidence[:WARM_UP_RECORDS]:
                _process_record(pipeline, record)
            elapsed = _time_lookups(pipeline, shares)

        per_second = count / elapsed if elapsed > 0 else 0
        ms_per_lookup = (elapsed / count) * 1000 if count > 0 else 0

        output(f"Processed {count} IP addresses on {len(shares)} "
               f"thread(s) with one pipeline")
        output(f"Total time: {elapsed:.3f} seconds")
        output(f"IP lookups per second: {per_second:.0f}")
        output(f"Time per IP lookup (ms): {ms_per_lookup:.4f}")

        return {
            "DetectionsPerSecond": per_second,
            "MsPerDetection": ms_per_lookup,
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
    ap.add_argument("-n", "--record_limit", type=int, default=5000,
        help="Maximum number of evidence records to process")
    ap.add_argument("-t", "--threads", type=int, default=None,
        help="Number of threads (defaults to the number of processors "
             "this process may run on)")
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
