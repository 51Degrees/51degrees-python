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
Runs the mixed cloud console example against a stand-in for the cloud
service. With a key that cannot return the properties only a paid resource
key returns, as a free key or a paid key set up without them, the example
must print the paid key note once, ending with its own tagged contact link,
and end normally. With a key that returns them, it must print no note. The
stand-in answers as the cloud service does, so these tests need no key and
no network.
"""

import http.server
import io
import json
import os
import re
import threading
import unittest
from contextlib import contextmanager, redirect_stdout
from unittest import mock

from fiftyone_pipeline_core.logger import Logger

from fiftyone_pipeline_examples.cloud.mixed import gettingstarted_console
from fiftyone_pipeline_examples.cloud.mixed.gettingstarted_web import (
    app as web)
from fiftyone_pipeline_examples.example_utils import ExampleUtils

EXAMPLE = gettingstarted_console.GettingStartedConsole

# The properties a free resource key returns, by section. These are the
# device detection and IP intelligence properties in the free Cloud V5
# product.
FREE = {
    "device": ["ismobile", "devicetype"],
    "ip": ["country"],
}

# Every property the example shows, by section, which a paid key set up
# with them returns.
EVERY = {
    "device": [name for _, name in EXAMPLE.DEVICE_PROPERTIES],
    "ip": [name for _, name in EXAMPLE.IP_PROPERTIES],
}

def without(sections, section, name):
    """The sections with one property of one section left out."""
    return {s: [n for n in names if not (s == section and n == name)]
            for s, names in sections.items()}


# The labels a free key cannot return, as the note names them, in the order
# the example shows them.
MISSING = [
    label for label, name in EXAMPLE.DEVICE_PROPERTIES + EXAMPLE.IP_PROPERTIES
    if name not in FREE["device"] + FREE["ip"]]

# Some of the evidence keys the cloud service accepts.
EVIDENCE_KEYS = ["header.user-agent", "query.client-ip"]

# Any resource key, as the stand-in does not check it.
RESOURCE_KEY = "stand-in-key"

# The contact link as the UTM convention asks: exactly five parameters
# in this order.
CONTACT_LINK = re.compile(
    r"https://51degrees\.com/contact-us\?utm_source=code&utm_medium=example"
    r"&utm_campaign=51degrees-python&utm_content=([a-z0-9][a-z0-9._-]*)"
    r"&utm_term=([a-z0-9][a-z0-9._-]{0,59})")


class StandInHandler(http.server.BaseHTTPRequestHandler):
    """Answers the accessible properties, evidence keys and results requests
    as the cloud service does for a key that carries the server's
    properties, giving each one a value, and anything else with 404."""

    def do_GET(self):
        self.reply()

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.reply()

    def reply(self):
        sections = self.server.sections
        path = self.path.split("?", 1)[0].lower()
        if path.endswith("/accessibleproperties"):
            self.answer(200, {"Products": {
                section: {
                    "DataTier": "CloudV5Basic",
                    "Properties": [
                        {"Name": name, "Type": "String", "Category": ""}
                        for name in names]}
                for section, names in sections.items()}})
        elif path.endswith("/evidencekeys"):
            self.answer(200, EVIDENCE_KEYS)
        elif path.endswith(".json"):
            results = {section: {name: f"value of {name}" for name in names}
                       for section, names in sections.items()}
            results["javascriptProperties"] = []
            self.answer(200, results)
        else:
            self.answer(404, {"errors": ["Not found."]})

    def answer(self, status, body):
        content = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, format, *args):
        pass


@contextmanager
def stand_in_cloud(sections):
    """A stand-in for the cloud service, on a free port of this machine, for
    a key that carries the properties in sections."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StandInHandler)
    server.sections = sections
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/api/v4/"
    finally:
        server.shutdown()
        server.server_close()


def run_example(sections):
    """Runs the example's main with a resource key and the stand-in as its
    cloud service, and returns what it printed."""
    printed = io.StringIO()
    with stand_in_cloud(sections) as endpoint, mock.patch.dict(os.environ), \
            redirect_stdout(printed):
        for name in (ExampleUtils.LICENSE_KEY_ENV_VAR,
                     ExampleUtils.CLOUD_REQUEST_ORIGIN_ENV_VAR):
            os.environ.pop(name, None)
        os.environ[ExampleUtils.RESOURCE_KEY_ENV_VAR] = RESOURCE_KEY
        os.environ[ExampleUtils.CLOUD_ENDPOINT_ENV_VAR] = endpoint
        gettingstarted_console.main([])
    return printed.getvalue()


def web_page(sections):
    """Builds the mixed web example's page with the stand-in as its cloud
    service, and returns it."""
    with stand_in_cloud(sections) as endpoint:
        pipeline = web.create_pipeline(
            Logger(min_level="error"), resource_key=RESOURCE_KEY,
            cloud_endpoint=endpoint)
        try:
            page = web.create_app(pipeline).test_client().get(
                "/", headers={"User-Agent": "Mozilla/5.0 (iPhone)"})
            return page.get_data(as_text=True)
        finally:
            pipeline.close()


class MixedConsolePaidKeyNoteTests(unittest.TestCase):

    def test_the_contact_link_is_tagged_with_its_file(self):
        match = CONTACT_LINK.fullmatch(EXAMPLE.CONTACT_US)
        self.assertIsNotNone(match, EXAMPLE.CONTACT_US)
        self.assertEqual(
            "fiftyone_pipeline_cloudrequestengine-examples-src-"
            "fiftyone_pipeline_examples-cloud-mixed-gettingstarted_console.py",
            match.group(1))
        self.assertEqual("paid-resource-key", match.group(2))

    def test_a_key_without_the_paid_properties_gets_the_note_once(self):
        output = run_example(FREE)
        note = ExampleUtils.get_paid_key_note(MISSING, EXAMPLE.CONTACT_US)
        self.assertEqual(1, output.count(note), output)
        self.assertIn(note + "\n", output)
        self.assertIn("Find out more:", output)
        self.assertNotIn("Traceback", output)

    def test_a_key_with_the_paid_properties_gets_no_note(self):
        output = run_example(EVERY)
        self.assertNotIn("paid Resource Key", output)
        self.assertIn("value of hardwarevendor", output)
        self.assertIn("Find out more:", output)

    def test_the_web_page_shows_the_note_once(self):
        page = web_page(FREE)
        missing = [
            label.rstrip(":")
            for label, name in web.DEVICE_PROPERTIES + [
                (label, name) for label, name, _ in web.IP_PROPERTIES]
            if name not in FREE["device"] + FREE["ip"]]
        note = ExampleUtils.get_paid_key_note_html(missing, web.CONTACT_US)
        self.assertEqual(1, page.count(note), page)
        self.assertIsNotNone(CONTACT_LINK.fullmatch(web.CONTACT_US))

    def test_the_web_page_with_the_paid_properties_shows_no_note(self):
        page = web_page({
            "device": [name for _, name in web.DEVICE_PROPERTIES],
            "ip": [name for _, name, _ in web.IP_PROPERTIES]})
        self.assertNotIn("paid Resource Key", page)

    def test_a_key_missing_only_a_paid_property_gets_the_note(self):
        # PlatformName needs a paid resource key though the old hard-coded
        # list left it out, so a key that returns everything but it still
        # gets the note.
        output = run_example(without(EVERY, "device", "platformname"))
        note = ExampleUtils.get_paid_key_note(
            ["Platform Name"], EXAMPLE.CONTACT_US)
        self.assertEqual(1, output.count(note), output)
        self.assertNotIn("Traceback", output)

    def test_a_key_missing_only_a_free_property_gets_no_note(self):
        # DeviceType is free, so a key that returns everything but it needs
        # no paid resource key and gets no note.
        output = run_example(without(EVERY, "device", "devicetype"))
        self.assertNotIn("paid Resource Key", output)
        self.assertIn("Find out more:", output)

    def test_the_note_says_to_create_a_new_key_and_contact_us(self):
        self.assertEqual(
            "Some of these properties need a paid Resource Key. A Resource "
            "Key's properties are chosen when it is created and cannot be "
            "changed, so create a new Resource Key that includes them at "
            + ExampleUtils.CONFIGURE + "\n"
            "A paid Resource Key needs a paid License Key. If you do not have "
            "one, contact us at https://example.test/",
            ExampleUtils.get_paid_key_note(["Town"], "https://example.test/"))

    def test_the_note_never_says_to_add_to_an_existing_key(self):
        note = ExampleUtils.get_paid_key_note(
            ["Town"], "https://example.test/")
        self.assertNotIn("configuration page", note)
        self.assertNotIn("add it", note)
        self.assertNotIn("add them", note)
        self.assertTrue(note.endswith("https://example.test/"))


if __name__ == "__main__":
    unittest.main()
