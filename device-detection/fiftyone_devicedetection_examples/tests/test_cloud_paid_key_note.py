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
Runs the cloud examples that ask for properties only a paid resource key
returns against a stand-in for the cloud service. With a key that cannot
return them, as a free key or a paid key set up without them, each example
must print the paid key note once, ending with its own tagged contact link,
and end normally. With a key that returns them, it must print no note. The
stand-in answers as the cloud service does, so these tests need no key and
no network.
"""

import ast
import html
import http.server
import importlib.util
import io
import json
import os
import re
import runpy
import threading
import unittest
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest import mock

import json5

from fiftyone_pipeline_core.logger import Logger

from fiftyone_devicedetection_examples.example_utils import ExampleUtils
from fiftyone_devicedetection_examples.cloud import configurator_console
from fiftyone_devicedetection_examples.cloud import gettingstarted_console
from fiftyone_devicedetection_examples.cloud.gettingstarted_web import (
    app as gettingstarted_web)
from fiftyone_devicedetection_examples.cloud.useragentclienthints_web import (
    app as useragentclienthints_web)

# The failure to match example is a script that does its work when it is
# imported, so it is only ever run, never imported.
FAILURE_TO_MATCH = "fiftyone_devicedetection_examples.cloud.failuretomatch"

# The properties a free resource key returns, as the cloud service names
# them, with their types. These are the device detection properties in the
# free Cloud V5 product.
FREE_PROPERTIES = {
    "IsMobile": "Boolean",
    "DeviceType": "String",
}

# The properties only a paid resource key returns.
PAID_PROPERTIES = {
    "PlatformName": "String",
    "PlatformVersion": "String",
    "BrowserName": "String",
    "BrowserVersion": "String",
    "HardwareVendor": "String",
    "HardwareName": "Array",
    "PlatformVendor": "String",
    "BrowserVendor": "String",
    "ScreenPixelsWidth": "Int32",
    "ScreenPixelsHeight": "Int32",
    "DeviceId": "String",
}

# The values the stand-in gives each property.
VALUES = {
    "ismobile": True,
    "platformname": "Android",
    "platformversion": "9.0",
    "browsername": "Samsung Browser",
    "browserversion": "10.1",
    "hardwarevendor": "Samsung",
    "hardwarename": ["Galaxy S9"],
    "devicetype": "SmartPhone",
    "platformvendor": "Google",
    "browservendor": "Samsung",
    "screenpixelswidth": 1440,
    "screenpixelsheight": 2960,
    "deviceid": "17595-131215-132535-18092",
}

# Some of the evidence keys the cloud service accepts.
EVIDENCE_KEYS = [
    "header.user-agent", "header.sec-ch-ua", "header.sec-ch-ua-mobile",
    "header.sec-ch-ua-platform", "header.sec-ch-ua-platform-version"]

# Any resource key, as the stand-in does not check it.
RESOURCE_KEY = "stand-in-key"

# A contact link as the UTM convention asks: exactly five parameters in
# this order, the last two being lowercase slugs, the term at most 60
# characters.
CONTACT_LINK = re.compile(
    r"https://51degrees\.com/contact-us\?utm_source=code&utm_medium=example"
    r"&utm_campaign=51degrees-python&utm_content=([a-z0-9][a-z0-9._-]*)"
    r"&utm_term=([a-z0-9][a-z0-9._-]{0,59})")

# The start of each example's utm_content, which ends with its file name.
CONTENT = ("fiftyone_devicedetection_examples-src-"
           "fiftyone_devicedetection_examples-cloud-")


class StandInHandler(http.server.BaseHTTPRequestHandler):
    """Answers the accessible properties, evidence keys and results requests
    as the cloud service does for a key that carries the server's
    properties, and anything else with 404."""

    def do_GET(self):
        self.reply()

    def do_POST(self):
        # The body is read before answering, so the client is not cut off
        # while it is still sending.
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.reply()

    def reply(self):
        properties = self.server.properties
        path = self.path.split("?", 1)[0].lower()
        if path.endswith("/accessibleproperties"):
            self.answer(200, {"Products": {"device": {
                "DataTier": "CloudV5Basic",
                "Properties": [
                    {"Name": name, "Type": kind, "Category": "Device"}
                    for name, kind in properties.items()]}}})
        elif path.endswith("/evidencekeys"):
            self.answer(200, EVIDENCE_KEYS)
        elif path.endswith(".json"):
            self.answer(200, {
                "device": {name.lower(): VALUES[name.lower()]
                           for name in properties},
                "javascriptProperties": []})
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
def stand_in_cloud(properties):
    """A stand-in for the cloud service, on a free port of this machine, for
    a key that carries properties, and the cloud endpoint, the resource key
    and nothing else among the examples' settings in the environment."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StandInHandler)
    server.properties = properties
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with mock.patch.dict(os.environ):
            os.environ.pop(ExampleUtils.LICENSE_KEY_ENV_VAR, None)
            os.environ[ExampleUtils.RESOURCE_KEY_ENV_VAR] = RESOURCE_KEY
            os.environ[ExampleUtils.CLOUD_ENDPOINT_ENV_VAR] = (
                f"http://127.0.0.1:{server.server_address[1]}/api/v4/")
            yield server
    finally:
        server.shutdown()
        server.server_close()


def run_getting_started():
    config = json5.loads(
        Path(gettingstarted_console.__file__).with_name(
            "gettingstarted_console.json").read_text(encoding="utf-8"))
    ExampleUtils.set_resource_key_in_config(config, RESOURCE_KEY)
    printed = []
    gettingstarted_console.GettingStartedConsole().run(
        config, Logger(min_level="error"), printed.append)
    return "\n".join(printed)


def run_configurator():
    printed = []
    configurator_console.ConfiguratorConsole().run(
        RESOURCE_KEY, Logger(min_level="error"), printed.append)
    return "\n".join(printed)


def run_failure_to_match():
    printed = io.StringIO()
    with redirect_stdout(printed):
        runpy.run_module(FAILURE_TO_MATCH, run_name="__main__")
    return printed.getvalue()


def contact_us(module_name):
    """The CONTACT_US link of an example, read from its file without
    running it."""
    path = importlib.util.find_spec(module_name).origin
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                getattr(target, "id", None) == "CONTACT_US"
                for target in node.targets):
            return path, ast.literal_eval(node.value)
    return path, None


# Each example, how it is run, and the properties its note names, in the
# order the example shows them.
EXAMPLES = [
    (gettingstarted_console.__name__, run_getting_started,
     ["Platform Name", "Platform Version", "Browser Name", "Browser Version",
      "Hardware Vendor", "Hardware Name"]),
    (configurator_console.__name__, run_configurator,
     ["HardwareVendor", "HardwareName"]),
    (FAILURE_TO_MATCH, run_failure_to_match, ["HardwareVendor"]),
]


class PaidKeyNoteTests(unittest.TestCase):

    def test_each_contact_link_is_tagged_with_its_file(self):
        for name, _, _ in EXAMPLES:
            with self.subTest(name):
                path, link = contact_us(name)
                match = CONTACT_LINK.fullmatch(link or "")
                self.assertIsNotNone(match, link)
                self.assertEqual(CONTENT + Path(path).name, match.group(1))
                self.assertEqual("paid-resource-key", match.group(2))

    def test_a_key_without_the_paid_properties_gets_the_note_once(self):
        for name, run, missing in EXAMPLES:
            with self.subTest(name), stand_in_cloud(FREE_PROPERTIES):
                output = run()
                note = ExampleUtils.get_paid_key_note(
                    missing, contact_us(name)[1])
                self.assertEqual(1, output.count(note), output)
                self.assertIn(note + "\n", output + "\n")
                self.assertIn("Find out more:", output)
                self.assertNotIn("Traceback", output)

    def test_a_key_with_the_paid_properties_gets_no_note(self):
        for name, run, _ in EXAMPLES:
            with self.subTest(name), stand_in_cloud(
                    {**FREE_PROPERTIES, **PAID_PROPERTIES}):
                output = run()
                self.assertNotIn("paid Resource Key", output)
                self.assertIn("Samsung", output)


# The labels a free key cannot return, as each web page names them in its
# note, in the order the page shows them. Device Type is free, so it is not
# among them.
GETTINGSTARTED_WEB_LABELS = [
    "Hardware Vendor", "Hardware Name", "Platform Vendor", "Platform Name",
    "Platform Version", "Browser Vendor", "Browser Name", "Browser Version",
    "Screen width (pixels)", "Screen height (pixels)", "Device Id"]
USERAGENTCLIENTHINTS_WEB_LABELS = [
    "Hardware Vendor", "Hardware Name", "Platform Vendor", "Platform Name",
    "Platform Version", "Browser Vendor", "Browser Name", "Browser Version"]

# Each web example's module, the class that builds its pipeline and app,
# and the labels its note names for a free key.
WEB_EXAMPLES = [
    (gettingstarted_web, gettingstarted_web.GettingStartedWeb,
     GETTINGSTARTED_WEB_LABELS),
    (useragentclienthints_web,
     useragentclienthints_web.UserAgentClientHintsWeb,
     USERAGENTCLIENTHINTS_WEB_LABELS),
]

# A User-Agent for the web pages to detect.
USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 9; SAMSUNG SM-G960U) AppleWebKit/537.36 "
    "(KHTML, like Gecko) SamsungBrowser/10.1 Chrome/71.0.3578.99 Mobile "
    "Safari/537.36")


def set_pipeline(example, pipeline):
    """Sets the pipeline on a web example's class. None leaves the class
    with no pipeline."""
    if pipeline is not None:
        example.pipeline = pipeline
    elif "pipeline" in example.__dict__:
        del example.pipeline


def web_page(example):
    """Returns the example's page, built against the stand-in cloud.
    Restores the class's pipeline attribute, deleting it if there was none."""
    previous = example.__dict__.get("pipeline")
    example().build(RESOURCE_KEY, Logger(min_level="error"))
    try:
        page = example.app.test_client().get(
            "/", headers={"User-Agent": USER_AGENT})
        return page.get_data(as_text=True)
    finally:
        example.pipeline.close()
        set_pipeline(example, previous)


class WebPaidKeyNoteTests(unittest.TestCase):

    def test_each_contact_link_is_tagged_with_its_file(self):
        for module, _, _ in WEB_EXAMPLES:
            with self.subTest(module.__name__):
                match = CONTACT_LINK.fullmatch(module.CONTACT_US)
                self.assertIsNotNone(match, module.CONTACT_US)
                folder = Path(module.__file__).parent.name
                self.assertEqual(
                    f"{CONTENT}{folder}-app.py", match.group(1))
                self.assertEqual("paid-resource-key", match.group(2))

    def test_a_key_without_the_paid_properties_shows_the_note_once(self):
        for module, example, labels in WEB_EXAMPLES:
            with self.subTest(module.__name__), \
                    stand_in_cloud(FREE_PROPERTIES):
                page = web_page(example)
                note = ExampleUtils.get_paid_key_note_html(
                    labels, module.CONTACT_US)
                self.assertEqual(1, page.count(note), page)
                self.assertIn(f'<a href="{html.escape(module.CONTACT_US)}">',
                              page)

    def test_a_key_with_the_paid_properties_shows_no_note(self):
        for module, example, _ in WEB_EXAMPLES:
            with self.subTest(module.__name__), stand_in_cloud(
                    {**FREE_PROPERTIES, **PAID_PROPERTIES}):
                page = web_page(example)
                self.assertNotIn("paid Resource Key", page)
                self.assertIn("Samsung", page)

    def test_a_page_leaves_the_example_the_pipeline_it_had(self):
        # Later web tests use the pipeline on the class. A page built here
        # must not leave one pointing at a stand-in that has stopped.
        earlier = object()
        for module, example, _ in WEB_EXAMPLES:
            kept = example.__dict__.get("pipeline")
            try:
                for had in (earlier, None):
                    with self.subTest(module.__name__, had=had):
                        set_pipeline(example, had)
                        with stand_in_cloud(FREE_PROPERTIES):
                            web_page(example)
                        self.assertIs(had, example.__dict__.get("pipeline"))
            finally:
                set_pipeline(example, kept)


class FakeValue:
    """A property value as the cloud engines give one."""

    def __init__(self, value=None, reason=None):
        self._value = value
        self._reason = reason

    def has_value(self):
        return self._value is not None

    def value(self):
        return self._value

    def no_value_message(self):
        return self._reason


class MissingProperty(Exception):
    """Raised for a property the element data does not hold."""


class FakeData:
    """Element data holding the values given, which raises for any other
    property, as cloud element data does."""

    def __init__(self, **values):
        self.values = values

    def get(self, name):
        if name not in self.values:
            raise MissingProperty(f"Property {name} not found in device")
        return self.values[name]


class PaidKeyHelperTests(unittest.TestCase):

    def test_the_note_says_to_create_a_new_key_and_contact_us(self):
        self.assertEqual(
            "Some of these properties need a paid Resource Key. A Resource "
            "Key's properties are chosen when it is created and cannot be "
            "changed, so create a new Resource Key that includes them at "
            + ExampleUtils.CONFIGURE + "\n"
            "A paid Resource Key needs a paid License Key. If you do not have "
            "one, contact us at https://example.test/",
            ExampleUtils.get_paid_key_note(
                ["HardwareVendor", "HardwareName"], "https://example.test/"))

    def test_the_note_never_says_to_add_to_an_existing_key(self):
        note = ExampleUtils.get_paid_key_note(
            ["HardwareVendor"], "https://example.test/")
        self.assertNotIn("configuration page", note)
        self.assertNotIn("add it", note)
        self.assertNotIn("add them", note)
        self.assertTrue(note.endswith("https://example.test/"))

    def test_needs_a_paid_key_for_a_paid_property_left_out(self):
        # PlatformName needs a paid resource key though the old hard-coded
        # list left it out, so a key that cannot return it needs a paid one.
        self.assertTrue(
            ExampleUtils.needs_paid_key(FakeData(), "platformname"))
        self.assertTrue(ExampleUtils.needs_paid_key(None, "platformname"))

    def test_needs_no_paid_key_for_a_free_property_left_out(self):
        # DeviceType is free, so a key that leaves it out needs no paid one.
        # The old hard-coded list counted DeviceType as paid, so this guards
        # the correction.
        self.assertFalse(
            ExampleUtils.needs_paid_key(FakeData(), "devicetype"))
        self.assertFalse(ExampleUtils.needs_paid_key(None, "ismobile"))

    def test_needs_a_paid_key_for_a_paid_feature(self):
        data = FakeData(x=FakeValue(reason=(
            "HardwareVendor is a paid feature. You need a licence key to "
            "retrieve data.")))
        self.assertTrue(ExampleUtils.needs_paid_key(data, "x"))

    def test_needs_no_paid_key_for_a_value_or_another_reason(self):
        self.assertFalse(ExampleUtils.needs_paid_key(
            FakeData(x=FakeValue("Samsung")), "x"))
        self.assertFalse(ExampleUtils.needs_paid_key(
            FakeData(x=FakeValue(reason="No matching profiles.")), "x"))


if __name__ == "__main__":
    unittest.main()
