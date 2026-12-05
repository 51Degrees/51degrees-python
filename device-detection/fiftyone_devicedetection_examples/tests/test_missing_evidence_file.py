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
Runs the offline processing and performance examples, as python -m runs
them, in a stand-in checkout where the file of evidence records is missing
and its download fails, because the data repository's script there
downloads nothing. Each must say plainly that the evidence file is missing
and where it goes, end normally with its Find out more section, and never
stop with a traceback. The Lite data file is given as an argument, and
nothing is downloaded.
"""

import os
import subprocess
import sys
import tempfile
import unittest

from fiftyone_devicedetection_examples.example_utils import ExampleUtils
from fiftyone_devicedetection_shared.example_constants import \
    EVIDENCE_FILE_NAME, LITE_DATAFILE_NAME

# Stops a run that never finishes.
HANG_TIMEOUT_SECONDS = 300

# The settings a fresh clone does not have.
SETTINGS = ("_51DEGREES_DD_PATH", "_51DEGREES_LICENSE_KEY")


class MissingEvidenceFileTests(unittest.TestCase):

    def setUp(self):
        self.data_file = ExampleUtils.find_file(LITE_DATAFILE_NAME)
        self.assertIsNotNone(
            self.data_file, f"{LITE_DATAFILE_NAME} was not found")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.checkout = folder.name
        data = os.path.join(self.checkout, "cxx", "data")
        os.makedirs(os.path.join(data, "device-detection"))
        # The evidence file's link, so the example tries to download it,
        # and scripts that download nothing, so the download fails.
        with open(os.path.join(data, "device-detection",
                               EVIDENCE_FILE_NAME + ".link"), "w",
                  encoding="utf-8"):
            pass
        for script in ("get-data-files.sh", "get-data-files.ps1"):
            with open(os.path.join(data, script), "w",
                      encoding="utf-8") as file:
                file.write("exit 1\n")

    def run_example(self, module, *arguments):
        environment = {name: value for name, value in os.environ.items()
                       if name not in SETTINGS}
        finished = subprocess.run(
            [sys.executable, "-m", module, *arguments],
            capture_output=True, text=True, env=environment,
            cwd=self.checkout, timeout=HANG_TIMEOUT_SECONDS, check=False)
        output = finished.stdout + finished.stderr
        self.assertEqual(0, finished.returncode, output)
        self.assertNotIn("Traceback", output)
        self.assertIn("Find out more:", output)
        self.assertFalse(os.path.exists(os.path.join(
            self.checkout, "cxx", "data", "device-detection",
            EVIDENCE_FILE_NAME)))
        return output

    def test_offline_processing_says_the_evidence_file_is_missing(self):
        output = self.run_example(
            "fiftyone_devicedetection_examples.onpremise.offlineprocessing",
            self.data_file)
        self.assertIn(ExampleUtils.get_missing_evidence_file_message(
            EVIDENCE_FILE_NAME, "as the second argument"), output)
        self.assertNotIn("Processing complete", output)

    def test_performance_says_the_evidence_file_is_missing(self):
        output = self.run_example(
            "fiftyone_devicedetection_examples.onpremise.performance",
            "-d", self.data_file)
        self.assertIn(ExampleUtils.get_missing_evidence_file_message(
            EVIDENCE_FILE_NAME, "with the -e option"), output)
        self.assertNotIn("Processing ", output)

    def test_the_message_says_where_the_file_goes(self):
        message = ExampleUtils.get_missing_evidence_file_message(
            EVIDENCE_FILE_NAME, "as the second argument")
        self.assertIn(f"'{EVIDENCE_FILE_NAME}' is missing", message)
        self.assertIn(ExampleUtils.DATA_FOLDER, message)


if __name__ == "__main__":
    unittest.main()
