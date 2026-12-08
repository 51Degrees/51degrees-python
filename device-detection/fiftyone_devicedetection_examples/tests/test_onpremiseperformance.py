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

"""!
Runs the on-premise performance example as a person runs it, with python -m,
once with no arguments and otherwise with its -d, -e, -j and -t options, on
the free Lite data file and a short file of evidence records so that it
takes seconds. It runs in a process of its own here, as a person runs it.
Checks too that it measures the same work as the .NET and Java performance
examples, being the engine alone with the performance graph and IsMobile,
every record with all of its evidence, and 4 threads by default.
"""

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest

from fiftyone_devicedetection_examples.example_utils import ExampleUtils
from fiftyone_devicedetection_examples.onpremise import performance
from fiftyone_devicedetection_shared.example_constants import \
    EVIDENCE_FILE_NAME, LITE_DATAFILE_NAME

MODULE = "fiftyone_devicedetection_examples.onpremise.performance"

# The threads the example is told to use, which differ from its default so
# that the option is seen to work.
THREADS = 3

# The records each thread is given when the example runs normally, enough
# to time detection without making the test slow.
RECORDS_PER_THREAD = 10

# Stops a run that never finishes. A run takes seconds, so this does not
# limit how fast the example has to be.
HANG_TIMEOUT_SECONDS = 300

# The settings a fresh clone does not have, left out of the run with no
# arguments.
SETTINGS = ("_51DEGREES_DD_PATH", "_51DEGREES_LICENSE_KEY")

# The example prints its counts on a line starting with this, followed by a
# dictionary of them.
RESULTS_PREFIX = "Results "


def counts(output):
    """The counts of mobile, other and unknown records the example printed,
    or None when it printed none."""
    for line in output.splitlines():
        if line.startswith(RESULTS_PREFIX):
            return ast.literal_eval(line[len(RESULTS_PREFIX):])
    return None


class OnPremisePerformanceTests(unittest.TestCase):

    def setUp(self):
        self.data_file = ExampleUtils.find_file(LITE_DATAFILE_NAME)
        self.evidence_file = ExampleUtils.find_file(EVIDENCE_FILE_NAME)
        self.assertIsNotNone(
            self.data_file, f"{LITE_DATAFILE_NAME} was not found")
        self.assertIsNotNone(
            self.evidence_file, f"{EVIDENCE_FILE_NAME} was not found")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def run_example(self, count, threads=THREADS):
        """Runs the example on the first count records of the free evidence
        file and returns what it printed and the path of the JSON results it
        wrote. threads None leaves the -t option out."""
        source = open(self.evidence_file, encoding="utf-8").read()
        records = source.split("---\n")
        records = [record for record in records if record.strip()]
        self.assertGreaterEqual(len(records), count)
        evidence = os.path.join(self.folder, "evidence.yml")
        with open(evidence, "w", encoding="utf-8") as target:
            for record in records[:count]:
                target.write("---\n" + record)
        results = os.path.join(self.folder, "results.json")

        command = [sys.executable, "-m", MODULE,
                   "-d", self.data_file, "-e", evidence, "-j", results]
        if threads is not None:
            command += ["-t", str(threads)]
        finished = subprocess.run(
            command, capture_output=True, text=True,
            timeout=HANG_TIMEOUT_SECONDS)

        output = finished.stdout + finished.stderr
        self.assertEqual(0, finished.returncode, output)
        return output, results

    def test_runs_with_its_options(self):
        count = THREADS * RECORDS_PER_THREAD

        output, results = self.run_example(count)

        self.assertIn(f"Processing {count} evidence records", output)
        self.assertIn(f"Using {THREADS} threads", output)
        # The data file is named from the data set the engine loaded.
        self.assertIn(
            "Using a Lite data file created ", output)
        self.assertIn(
            " from location " + os.path.abspath(self.data_file), output)
        with open(results, encoding="utf-8") as file:
            timings = json.load(file)
        self.assertGreater(timings["DetectionsPerSecond"], 0)
        self.assertGreater(timings["MsPerDetection"], 0)
        self.assertGreater(timings["WallClockDetectionsPerSecond"], 0)
        self.assertEqual(THREADS, timings["Threads"])
        # The published rate is the threads times the detections over the
        # sum of each thread's seconds, so it is the inverse of the time per
        # detection.
        self.assertAlmostEqual(
            1000 / timings["MsPerDetection"],
            timings["DetectionsPerSecond"], delta=1e-6 *
            timings["DetectionsPerSecond"])
        self.assertEqual(THREADS, output.count("Thread: "), output)
        self.assertIn("Warming up", output)
        self.assertEqual(count, sum((counts(output) or {}).values()), output)
        self.assertIn(
            ExampleUtils.get_enterprise_offer(performance.CONTACT_US), output)

    def test_uses_4_threads_by_default(self):
        output, results = self.run_example(
            4 * RECORDS_PER_THREAD, threads=None)

        self.assertIn("Using 4 threads", output)
        with open(results, encoding="utf-8") as file:
            self.assertEqual(4, json.load(file)["Threads"])

    def test_runs_with_no_arguments(self):
        # As someone runs it from a fresh clone, so it finds the free Lite
        # file and the free file of evidence records for itself.
        environment = {name: value for name, value in os.environ.items()
                       if name not in SETTINGS}
        finished = subprocess.run(
            [sys.executable, "-m", MODULE],
            capture_output=True, text=True, env=environment,
            timeout=HANG_TIMEOUT_SECONDS)

        output = finished.stdout + finished.stderr
        self.assertEqual(0, finished.returncode, output)
        count = len(performance.read_evidence(self.evidence_file))
        self.assertGreater(count, 0)
        self.assertIn(f"Processing {count} evidence records", output)
        self.assertEqual(count, sum((counts(output) or {}).values()), output)
        self.assertIn(
            ExampleUtils.get_enterprise_offer(performance.CONTACT_US), output)
        self.assertIn("Find out more:", output)

    def test_refuses_a_tier_it_is_not_allowed_to_measure(self):
        # The tier comes from the data set loaded, so the free Lite file is
        # refused whatever it is called, and nothing is measured.
        finished = subprocess.run(
            [sys.executable, "-m", MODULE, "-d", self.data_file,
             "-e", self.evidence_file, "-t", str(THREADS),
             "--allowed_tiers", "TAC,Enterprise"],
            capture_output=True, text=True, timeout=HANG_TIMEOUT_SECONDS)

        output = finished.stdout + finished.stderr
        self.assertEqual(
            performance.TIER_NOT_ALLOWED_EXIT_CODE, finished.returncode,
            output)
        self.assertIn(
            "The data file loaded is of the Lite tier, which is not one of "
            "TAC, Enterprise, so nothing was measured.", output)
        self.assertIsNone(counts(output), output)

    def test_measures_a_tier_it_is_allowed_to_measure(self):
        finished = subprocess.run(
            [sys.executable, "-m", MODULE, "-d", self.data_file,
             "-e", self.evidence_file, "-t", str(THREADS),
             "--allowed_tiers", "Lite"],
            capture_output=True, text=True, timeout=HANG_TIMEOUT_SECONDS)

        output = finished.stdout + finished.stderr
        self.assertEqual(0, finished.returncode, output)
        self.assertIsNotNone(counts(output), output)

    def test_runs_with_fewer_records_than_threads(self):
        output, _ = self.run_example(1)

        self.assertIn("Using 1 threads", output)
        self.assertEqual(1, sum((counts(output) or {}).values()), output)

    def test_counts_every_record_when_they_do_not_divide_evenly(self):
        count = THREADS + 1

        output, _ = self.run_example(count)

        self.assertIn(f"Processing {count} evidence records", output)
        self.assertEqual(count, sum((counts(output) or {}).values()), output)

    def test_the_pipeline_is_the_engine_alone(self):
        with performance.build_pipeline(self.data_file, 2) as pipeline:
            self.assertEqual(
                ["device"],
                [element.datakey for element in pipeline.flow_elements])
            engine = pipeline.get_element("device")
            self.assertTrue(engine.config.getUsePerformanceGraph())
            self.assertFalse(engine.config.getUsePredictiveGraph())
            self.assertEqual(2, engine.config.getConcurrency())
            # IsMobile is the one property of the data file named, beside
            # the match metrics every result has.
            properties = engine.get_properties()
            self.assertIn("ismobile", properties)
            self.assertNotIn("platformname", properties)
            self.assertNotIn("browsername", properties)


class ReadEvidenceTests(unittest.TestCase):
    """How the example reads the evidence records. These need no data
    file."""

    def read(self, text):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "evidence.yml")
        with open(path, "w", encoding="utf-8") as file:
            file.write(text)
        return performance.read_evidence(path)

    def test_gives_all_the_evidence_of_each_record_in_order(self):
        self.assertEqual(
            [{"header.user-agent": "First/1.0 (a; b)",
              "header.sec-ch-ua-mobile": "?0"},
             {"header.user-agent": "Second/2.0"}],
            self.read(
                "---\n"
                "header.user-agent: First/1.0 (a; b)\n"
                "header.sec-ch-ua-mobile: '?0'\n"
                "---\n"
                "header.user-agent: Second/2.0\n"))

    def test_keeps_a_record_with_no_user_agent(self):
        self.assertEqual(
            [{"header.sec-ch-ua-mobile": "?1"}],
            self.read("---\nheader.sec-ch-ua-mobile: '?1'\n"))

    def test_keeps_each_value_as_the_text_in_the_file(self):
        self.assertEqual(
            [{"header.sec-ch-ua-platform-version": "10.0",
              "header.sec-ch-ua-mobile": "true"}],
            self.read(
                "---\n"
                "header.sec-ch-ua-platform-version: 10.0\n"
                "header.sec-ch-ua-mobile: true\n"))

    def test_leaves_out_entries_and_records_with_no_value(self):
        self.assertEqual(
            [{"header.user-agent": "Only/1.0"}],
            self.read(
                "---\n"
                "header.sec-ch-ua: \n"
                "header.user-agent: Only/1.0\n"
                "---\n"
                "--- {}\n"))

    def test_no_records_gives_an_empty_list(self):
        self.assertEqual([], self.read(""))


if __name__ == "__main__":
    unittest.main()
