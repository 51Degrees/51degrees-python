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
# One pipeline, and so one copy of the data file, is shared by a thread for
# each processor. The engine lets go of the global interpreter lock while it
# looks up an address, so other threads run while one is in the native
# lookup. The rest of the work on a Flow Data is Python, which runs on one
# thread at a time. A Flow Data cannot be used by two threads at once, so
# each thread creates its own for each address.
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

# The IP intelligence property the benchmark reads. Only this property is
# looked up, which keeps the benchmark focused on lookup speed. The free ASN
# data file does not have it, so with that file every property is looked up.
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

# What the benchmark prints, and the exit code it ends with, when it is told
# to measure only a paid data file and the data file loaded is a free one.
FREE_DATA_FILE_REFUSED = (
    "The data file loaded is a free one, and only the Enterprise data file "
    "may be measured, so nothing was measured.")
FREE_DATA_FILE_EXIT_CODE = 2


class FreeDataFileError(Exception):
    """!
    Raised when the benchmark must measure only a paid data file and the
    data set loaded is from a free one.
    """


# The number of records processed before timing starts, so that any lazy
# initialization is not included in the timed run.
WARM_UP_RECORDS = 100


def _build_pipeline(data_file, performance_profile, logger=None):
    properties = [PERFORMANCE_PROPERTY] \
        if ExampleUtils.has_property_at(data_file, PERFORMANCE_PROPERTY) \
        else None
    builder = IpIntelligencePipelineBuilder(
        data_file_path = data_file,
        performance_profile = performance_profile,
        restricted_properties = properties,
        # Usage sharing is off for this example. In production turn it on,
        # because the requests shared improve the data every user gets.
        usage_sharing = False,
        auto_update = False,
        # Auto update is disabled, so the data file can be used in place
        # rather than through a temporary copy of a potentially very large
        # file.
        create_temp_data_copy = False,
        licence_keys = "",
        # The JavaScript the pipeline would otherwise build for each Flow
        # Data is not timed, as it is not part of a lookup.
        settings = {"add_javascript_builder": False})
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
            performance_profile="MaxPerformance", paid_data_file_only=False):

        """!
        Time how long it takes to process the supplied list of evidence
        records, shared among the threads, with one pipeline. With
        paid_data_file_only, raise FreeDataFileError rather than measure
        when the data set loaded is from a free data file.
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
            # The tier is read from the data set the engine loaded, so a
            # free file under a paid file's name is still refused.
            if paid_data_file_only and ExampleUtils.is_free_data_file(
                    pipeline.flow_elements_list["ip"]):
                raise FreeDataFileError(FREE_DATA_FILE_REFUSED)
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
    ap.add_argument("--paid_data_file_only", action="store_true",
        help="Measure nothing, and end with an error, when the data file is "
             "a free one")
    args = ap.parse_args(argv)

    # By default the free ASN data file is used, which is far smaller than the
    # Lite file and is downloaded when it is missing.
    data_file = args.data_file or ExampleUtils.find_file(ASN_DATAFILE_NAME)
    evidence_file = args.evidence_file or ExampleUtils.find_file(EVIDENCE_FILE_NAME)

    logger = Logger(min_level="info")

    if data_file and evidence_file:
        evidence = load_evidence(evidence_file, args.record_limit)
        try:
            results = PerformanceConsole().run(
                data_file, evidence, logger, print,
                threads=args.threads,
                performance_profile=args.performance_profile,
                paid_data_file_only=args.paid_data_file_only)
        except FreeDataFileError as e:
            print(e)
            sys.exit(FREE_DATA_FILE_EXIT_CODE)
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
