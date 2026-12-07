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
A refresh from memory reads the data without the global interpreter lock, so
the engine holds the buffer until the call returns. A thread that tries to resize
the bytearray meanwhile gets BufferError, rather than freeing the memory
the native code is reading.
"""

import os
import sys
import threading
import unittest

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_devicedetection_onpremise.devicedetection_onpremise import \
    DeviceDetectionOnPremise

# The free Lite data file, which ci/fetch-assets.ps1 links in beside its
# link in the data repository.
data_file = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "device-detection", "51Degrees-LiteV4.1.hash")

# Longer than any call here, so the interpreter never makes this thread give
# up the global interpreter lock. The resizing thread can then only run
# while a call has let the lock go itself.
SWITCH_INTERVAL_SECONDS = 600

# The pause after each resize, which lets this thread take the lock back
# when the call returns.
PAUSE_SECONDS = 0.0005


def resizes_during(call, data):
    """Calls call while another thread tries again and again to grow the
    bytearray data by a byte, and returns how many tries were refused and
    how many succeeded while the call ran."""
    go = threading.Event()
    done = threading.Event()
    counts = {"refused": 0, "resized": 0}

    def resize():
        go.wait()
        while not done.is_set():
            try:
                data.append(0)
            except BufferError:
                counts["refused"] += 1
            else:
                del data[-1]
                counts["resized"] += 1
            done.wait(PAUSE_SECONDS)

    resizer = threading.Thread(target=resize)
    interval = sys.getswitchinterval()
    sys.setswitchinterval(SWITCH_INTERVAL_SECONDS)
    try:
        resizer.start()
        # The resizing thread waits for the lock from here, and gets it only
        # once the call lets it go. Done is set before this thread lets the
        # lock go again, so every try is made during the call.
        go.set()
        try:
            call()
        finally:
            done.set()
        resizer.join()
    finally:
        sys.setswitchinterval(interval)
    return counts


@unittest.skipUnless(
    os.path.isfile(data_file),
    "The free Lite data file is not in cxx/data. Run ci/fetch-assets.ps1.")
class DataInMemoryIsHeldTests(unittest.TestCase):

    def setUp(self):
        with open(data_file, "rb") as file:
            self.data = bytearray(file.read())

    def check(self, counts):
        self.assertGreater(counts["refused"], 0, counts)
        self.assertEqual(0, counts["resized"], counts)

    def test_a_refresh_holds_the_data_it_reads(self):
        element = DeviceDetectionOnPremise(
            data_file_path=data_file, licence_keys="", auto_update=False,
            performance_profile="MaxPerformance")
        built = PipelineBuilder(
            {"add_javascript_builder": False}).add(element).build()
        self.addCleanup(built.close)

        self.check(resizes_during(
            lambda: element.engine.refreshDataFromMemory(self.data),
            self.data))


if __name__ == "__main__":
    unittest.main()
