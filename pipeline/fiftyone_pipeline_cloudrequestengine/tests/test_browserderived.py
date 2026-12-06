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
Tests for the browserderived cloud engine.

The cloud service chooses the names of the browser tests, which are the
JavaScript properties of browserderived and come with HumanConfidence.
There is more than one JavaScript property here and every name is made up,
so code that knows one name fails.

The client script is run in Node, where classes/browser_tests_harness.js
gives it a minimal stand in for a browser. Without Node that part is
skipped, except in CI where the test fails, as every GitHub hosted runner
has Node.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from urllib.parse import parse_qsl

from fiftyone_pipeline_cloudrequestengine.browserderived import \
    BrowserDerivedCloud
from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

from .classes.mockrequestclient import MockRequestClient

HARNESS = os.path.join(os.path.dirname(__file__), "classes",
                       "browser_tests_harness.js")

# Accessible properties under made-up names. Two are browser tests typed
# JavaScript and one is a label typed String.
PRODUCTS = {
    "device": {"Properties": [{"Name": "IsMobile", "Type": "Boolean"}]},
    "browserderived": {"Properties": [
        {"Name": "Q7Hx2b", "Type": "JavaScript"},
        {"Name": "K2Mz9P", "Type": "JavaScript"},
        {"Name": "W4tLabel", "Type": "String"}]},
}

# Both tests are in the first answer only. Each one stores an answer under
# a made-up 51D_ name.
FIRST = {
    "device": {"ismobile": False},
    "browserderived": {
        "q7hx2b": 'document.cookie = "51D_Q7Hx2b=" + "first";',
        "k2mz9p": 'document.cookie = "51D_K2Mz9P=" + "second";',
        "w4tlabel": "plain text"},
}
LATER = {"device": {"ismobile": False}, "browserderived": {}}


class StandInCloud(MockRequestClient):
    """Gives PRODUCTS to the accessible properties request, FIRST to the
    first data request and LATER to the rest. Keeps what each carried."""

    def __init__(self, products=PRODUCTS):
        super(StandInCloud, self).__init__()
        self.products = products
        self.forms = []

    def request(self, type, url, content, originHeader):
        response = super(StandInCloud, self).request(
            type, url, content, originHeader)
        if "accessibleProperties" in url:
            response.text = json.dumps({"Products": self.products})
        elif "resource_key.json" in url:
            self.forms.append(dict(content or {}))
            response.text = json.dumps(FIRST if len(self.forms) == 1
                                       else LATER)
        return response


class RecordingLogger(Logger):
    """Keeps every message the pipeline logs."""

    def __init__(self):
        super(RecordingLogger, self).__init__("debug")
        self.logs = []

    def log_internal(self, level, log):
        self.logs.append(log["message"])


def pipeline_with(client, logger=None):
    engine = CloudRequestEngine({
        "resource_key": "resource_key", "http_client": client})
    builder = PipelineBuilder({
        "javascript_builder_settings": {"endpoint": "/json"},
    })
    if logger is not None:
        builder.add_logger(logger)
    return builder.add(engine).add(BrowserDerivedCloud()).build()


def process(pipeline, evidence=()):
    data = pipeline.create_flowdata()
    data.evidence.add("header.user-agent", "Mozilla/5.0")
    # The host the client script calls back to, as a web request gives it.
    data.evidence.add("header.host", "publisher.example")
    for key, value in evidence:
        data.evidence.add(key, value)
    data.process()
    return data


class BrowserDerivedCloudTests(unittest.TestCase):

    def test_each_javascript_property_reaches_the_flowdata_and_is_listed(
            self):
        pipeline = pipeline_with(StandInCloud())
        self.addCleanup(pipeline.close)
        data = process(pipeline)
        browser = data.get("browserderived")
        self.assertIn("51D_Q7Hx2b", browser.get("q7hx2b").value())
        self.assertIn("51D_K2Mz9P", browser.get("k2mz9p").value())
        listed = data.get("jsonbundler").get("json")["javascriptProperties"]
        self.assertIn("browserderived.q7hx2b", listed)
        self.assertIn("browserderived.k2mz9p", listed)
        self.assertNotIn("browserderived.w4tlabel", listed)

    def test_a_key_without_the_product_logs_no_warning(self):
        products = {"device": PRODUCTS["device"]}
        logger = RecordingLogger()
        pipeline = pipeline_with(StandInCloud(products), logger)
        self.addCleanup(pipeline.close)
        process(pipeline)
        self.assertEqual([], [log for log in logger.logs
                              if "browserderived" in log])

    def test_both_tests_run_in_the_client_script_and_answer_next(self):
        client = StandInCloud()
        pipeline = pipeline_with(client)
        self.addCleanup(pipeline.close)
        data = process(pipeline)
        if shutil.which("node") is None:
            if os.environ.get("CI"):
                self.fail("Node is not on the path in CI, so the client "
                          "script cannot run")
            self.skipTest("Node is not on the path, so the client script "
                          "is not run")
        script = data.get("javascriptbuilder").get("javascript")
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "rendered.js")
            with open(path, "w", encoding="utf-8") as file:
                file.write(script)
            output = subprocess.run(["node", HARNESS, path], check=True,
                                    capture_output=True, text=True).stdout
        run = json.loads(output)
        self.assertIsNone(run["error"], output)
        self.assertTrue(run["completed"], output)
        self.assertEqual(1, len(run["requests"]), output)
        posted = dict(parse_qsl(run["requests"][0]["body"]))
        self.assertEqual("first", posted.get("51D_Q7Hx2b"))
        self.assertEqual("second", posted.get("51D_K2Mz9P"))
        process(pipeline, [("query." + name, value)
                           for name, value in posted.items()])
        self.assertEqual(2, len(client.forms))
        last = {key.lower(): value for key, value in client.forms[1].items()}
        self.assertEqual("first", last.get("51d_q7hx2b"))
        self.assertEqual("second", last.get("51d_k2mz9p"))
