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
Requests on several threads share the usage sharing tracker. On a
free-threaded build of Python, with no global interpreter lock, its cache
must not be changed from two threads at once, because that can crash the
process.
The check runs in a new interpreter, so a crash fails the test rather than
ending the test run.
"""

import subprocess
import sys
import sysconfig
import unittest

FREE_THREADED = sysconfig.get_config_var("Py_GIL_DISABLED") == 1

# Many threads add new evidence to one small tracker, so the cache is full
# and drops entries all the time.
CHECK = "\n".join([
    "import threading",
    "from fiftyone_pipeline_engines_fiftyone.share_usage_tracker import \\",
    "    ShareUsageTracker",
    "tracker = ShareUsageTracker(size=10, interval=0)",
    "def work(thread):",
    "    for index in range(50000):",
    "        key = str(thread) + '-' + str(index % 50)",
    "        if tracker.track(key):",
    "            tracker.set_cache_value(key)",
    "threads = [threading.Thread(target=work, args=(thread,))",
    "           for thread in range(16)]",
    "for thread in threads:",
    "    thread.start()",
    "for thread in threads:",
    "    thread.join()",
    "assert len(tracker.cache) <= 10, len(tracker.cache)",
    "print('done')",
])


@unittest.skipUnless(FREE_THREADED, "Python is not a free-threaded build")
class TrackerThreadsTests(unittest.TestCase):

    def test_threads_share_one_tracker(self):
        result = subprocess.run(
            [sys.executable, "-X", "gil=0", "-c", CHECK],
            capture_output=True, text=True, timeout=300)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        self.assertEqual("done", result.stdout.strip())


if __name__ == "__main__":
    unittest.main()
