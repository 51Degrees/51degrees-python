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
Many threads process evidence through one default pipeline, with the
JSON bundler, the JavaScript builder, the set headers element and usage
sharing, and every thread's JSON, JavaScript and response headers must be
the ones a single thread gives for the same evidence. This runs the caches
those elements keep from many threads at once. Usage sharing posts to a
server in the test process, never to a real endpoint. On a free-threaded
build of Python the GIL must stay off, so that the threads run at the same
time. The check runs in a new interpreter, so a crash fails the test rather
than ending the test run.
"""

import os
import subprocess
import sys
import sysconfig
import unittest

DATA_FILE = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "device-detection", "51Degrees-LiteV4.1.hash")

EVIDENCE_FILE = os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "cxx", "data",
    "device-detection", "20000 Evidence Records.yml")

# The seconds the threads process for.
SECONDS = 5

# The threads that process.
THREADS = 8

# The evidence records used, taken from the evidence file.
RECORDS = 500

CHECK = "\n".join([
    "import http.server, json, sys, threading, time",
    "from fiftyone_devicedetection_onpremise"
    ".devicedetection_onpremise_pipelinebuilder import \\",
    "    DeviceDetectionOnPremisePipelineBuilder",
    "from fiftyone_pipeline_engines_fiftyone.share_usage import ShareUsage",
    "posts = [0]",
    "class Accept(http.server.BaseHTTPRequestHandler):",
    "    def do_POST(self):",
    "        self.rfile.read(int(self.headers.get('Content-Length', 0)))",
    "        posts[0] += 1",
    "        self.send_response(200)",
    "        self.end_headers()",
    "    def log_message(self, *args):",
    "        pass",
    "server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Accept)",
    "threading.Thread(target=server.serve_forever, daemon=True).start()",
    "pipeline = DeviceDetectionOnPremisePipelineBuilder(",
    "    data_file_path=sys.argv[1], licence_keys='', auto_update=False,",
    "    usage_sharing=False, create_temp_data_copy=False).add(ShareUsage(",
    "    endpoint='http://127.0.0.1:%d/' % server.server_address[1],",
    "    requested_package_size=10)).build()",
    "records, record = [], None",
    "with open(sys.argv[2], encoding='utf-8') as lines:",
    "    for line in lines:",
    "        line = line.rstrip('\\n')",
    "        if line == '---':",
    "            record = {}",
    "            records.append(record)",
    "        elif ': ' in line and record is not None:",
    "            key, value = line.split(': ', 1)",
    "            if value.startswith(\"'\") and value.endswith(\"'\"):",
    "                value = value[1:-1].replace(\"''\", \"'\")",
    "            record[key] = value",
    "records = records[:%d]" % RECORDS,
    "def outputs(record):",
    "    with pipeline.create_flowdata() as flowdata:",
    "        flowdata.evidence.add_from_dict(dict(",
    "            record, **{'query.session-id': 'abc-123',",
    "                       'query.sequence': '1'}))",
    "        flowdata.process()",
    "        return (json.dumps(flowdata.jsonbundler.json, sort_keys=True),",
    "                flowdata.javascriptbuilder.javascript,",
    "                sorted(flowdata['set-headers']",
    "                       ['responseheaderdictionary'].items()))",
    "expected = [outputs(record) for record in records]",
    "stop = time.time() + %d" % SECONDS,
    "lookups, wrong, errors = [0], [0], []",
    "def work(start):",
    "    index = start",
    "    while time.time() < stop:",
    "        i = index % len(records)",
    "        try:",
    "            if outputs(records[i]) != expected[i]:",
    "                wrong[0] += 1",
    "        except Exception as error:",
    "            errors.append(repr(error))",
    "        lookups[0] += 1",
    "        index += %d" % THREADS,
    "threads = [threading.Thread(target=work, args=(start,))",
    "           for start in range(%d)]" % THREADS,
    "for thread in threads:",
    "    thread.start()",
    "for thread in threads:",
    "    thread.join()",
    "waited = time.time() + 10",
    "while posts[0] == 0 and time.time() < waited:",
    "    time.sleep(0.1)",
    "headers = sum(1 for output in expected if output[2])",
    "print(getattr(sys, '_is_gil_enabled', lambda: True)())",
    "print(lookups[0] > 0, headers > 0, posts[0] > 0, wrong[0], errors[:3])",
])

FREE_THREADED = sysconfig.get_config_var("Py_GIL_DISABLED") == 1


@unittest.skipUnless(
    os.path.exists(EVIDENCE_FILE),
    "the evidence file is not in cxx/data/device-detection")
class ThreadsDefaultPipelineTests(unittest.TestCase):

    def test_every_output_is_the_single_thread_output(self):
        result = subprocess.run(
            [sys.executable, "-c", CHECK, DATA_FILE, EVIDENCE_FILE],
            capture_output=True, text=True, timeout=600)
        self.assertEqual(0, result.returncode, result.stderr[-2000:])
        gil, outputs = result.stdout.strip().split("\n")
        if FREE_THREADED:
            self.assertEqual("False", gil, "the GIL was on after the run")
        self.assertEqual("True True True 0 []", outputs)


if __name__ == "__main__":
    unittest.main()
