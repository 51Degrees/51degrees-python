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
Many threads look up User-Agents against one engine while another thread
refreshes the engine's data from its file, and every result must be the one
a single thread gives. On a free-threaded build of Python the threads run
at the same time. The check runs in a new interpreter, so a crash fails the
test rather than ending the test run.
"""

import json
import os
import subprocess
import sys
import unittest

DATA_FILE = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "device-detection", "51Degrees-LiteV4.1.hash")

EVIDENCE_FILE = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "device-detection", "20000 Evidence Records.yml")

# The seconds the threads look up and refresh for at least.
SECONDS = 5

# The refreshes that must finish while the threads look up. The threads go
# on after SECONDS until this many have finished, so a runner where a
# refresh takes longer still checks the same number of them.
REFRESHES = 5

# The seconds after which the refresh thread starts no more refreshes, and
# the test fails if fewer than REFRESHES have finished. On a Linux host,
# with the threads on 128 processors or on 1, a refresh finished every 0.05
# to 1.03 seconds under the lookups, so this allows a refresh to take 60
# seconds, about 58 times the slowest of those.
LIMIT_SECONDS = 300

# The threads that look up.
THREADS = 16

# The User-Agents looked up, taken from the evidence file.
USER_AGENTS = 2000

# The milliseconds between refreshes.
REFRESH_INTERVAL_MS = 50

CHECK = "\n".join([
    "import json, sys, threading, time",
    "from fiftyone_devicedetection_onpremise"
    ".devicedetection_onpremise_pipelinebuilder import \\",
    "    DeviceDetectionOnPremisePipelineBuilder",
    "PROPERTIES = ['ismobile', 'platformname', 'platformversion',",
    "              'browsername', 'browserversion']",
    "pipeline = DeviceDetectionOnPremisePipelineBuilder(",
    "    data_file_path=sys.argv[1], licence_keys='', auto_update=False,",
    "    usage_sharing=False, create_temp_data_copy=False,",
    "    restricted_properties=PROPERTIES,",
    "    settings={'add_javascript_builder': False}).build()",
    "prefix = 'header.user-agent: '",
    "with open(sys.argv[2], encoding='utf-8') as lines:",
    "    user_agents = [line[len(prefix):].strip() for line in lines",
    "                   if line.startswith(prefix)][:%d]" % USER_AGENTS,
    "def lookup(user_agent):",
    "    with pipeline.create_flowdata() as flowdata:",
    "        flowdata.evidence.add('header.user-agent', user_agent)",
    "        flowdata.process()",
    "        device = flowdata.device",
    "        return tuple(",
    "            repr(device[name].value()) if device[name].has_value()",
    "            else None for name in PROPERTIES)",
    "expected = [lookup(user_agent) for user_agent in user_agents]",
    "began = time.time()",
    "least = began + %d" % SECONDS,
    "limit = began + %d" % LIMIT_SECONDS,
    "lookups, wrong, refreshes, errors = [0], [0], [0], []",
    "done = threading.Event()",
    "def work(start):",
    "    index = start",
    "    while not done.is_set():",
    "        i = index % len(user_agents)",
    "        try:",
    "            if lookup(user_agents[i]) != expected[i]:",
    "                wrong[0] += 1",
    "        except Exception as error:",
    "            errors.append(repr(error))",
    "        lookups[0] += 1",
    "        index += %d" % THREADS,
    "def refresh():",
    "    engine = pipeline.get_element('device').engine",
    "    try:",
    "        while time.time() < limit and (",
    "                refreshes[0] < %d or time.time() < least):" % REFRESHES,
    "            engine.refreshData()",
    "            refreshes[0] += 1",
    "            time.sleep(%f)" % (REFRESH_INTERVAL_MS / 1000),
    "    except Exception as error:",
    "        errors.append(repr(error))",
    "    finally:",
    "        done.set()",
    "threads = [threading.Thread(target=work, args=(start,))",
    "           for start in range(%d)]" % THREADS,
    "threads.append(threading.Thread(target=refresh))",
    "for thread in threads:",
    "    thread.start()",
    "for thread in threads:",
    "    thread.join()",
    "print(json.dumps({'lookups': lookups[0], 'refreshes': refreshes[0],",
    "    'wrong': wrong[0], 'errors': errors[:3],",
    "    'seconds': round(time.time() - began, 1)}))",
])


@unittest.skipUnless(
    os.path.exists(EVIDENCE_FILE),
    "the evidence file is not in cxx/data/device-detection")
class ThreadsLookupsAndRefreshesTests(unittest.TestCase):

    def test_every_result_is_the_single_thread_result(self):
        result = subprocess.run(
            [sys.executable, "-c", CHECK, DATA_FILE, EVIDENCE_FILE],
            capture_output=True, text=True, timeout=600)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        counts = json.loads(result.stdout)
        self.assertEqual([], counts["errors"])
        self.assertEqual(0, counts["wrong"], counts)
        self.assertGreater(counts["lookups"], 0, counts)
        self.assertGreaterEqual(
            counts["refreshes"], REFRESHES,
            "%d refreshes had not finished by the %d second limit: %s" % (
                REFRESHES, LIMIT_SECONDS, counts))


if __name__ == "__main__":
    unittest.main()
