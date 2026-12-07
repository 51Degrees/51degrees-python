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
must give the paid key note once, ending with its own tagged contact link,
and end normally. With a key that returns them, it must give no note. The
stand-in answers as the cloud service does, so these tests need no key and
no network.
"""

import html
import http.server
import json
import os
import re
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from fiftyone_pipeline_core.logger import Logger

from fiftyone_ipintelligence_examples.example_utils import ExampleUtils
from fiftyone_ipintelligence_examples.cloud import countries_console
from fiftyone_ipintelligence_examples.cloud import getallproperties_console
from fiftyone_ipintelligence_examples.cloud import gettingstarted_console
from fiftyone_ipintelligence_examples.cloud import mixed_console
from fiftyone_ipintelligence_examples.cloud.gettingstarted_web import (
    app as web)

# The properties a free resource key returns, by product, as the cloud
# service names them, each with its type and the value the stand-in gives.
# These are the IP intelligence and device detection properties in the free
# Cloud V5 product.
FREE = {
    "ip": {
        "Country": ("String", "China"),
    },
    "device": {
        "IsMobile": ("Boolean", True),
        "DeviceType": ("String", "SmartPhone"),
    },
}

# The properties only a paid resource key returns, by product.
PAID = {
    "ip": {
        "RegisteredName": ("String", "Example Networks"),
        "RegisteredOwner": ("String", "Example Owner"),
        "RegisteredCountry": ("String", "GB"),
        "IpRangeStart": ("IpAddress", "1.3.32.0"),
        "IpRangeEnd": ("IpAddress", "1.3.32.255"),
        "CountryCode": ("String", "CN"),
        "CountryCode3": ("String", "CHN"),
        "Region": ("String", "Asia"),
        "State": ("String", "Guangdong"),
        "Town": ("String", "Guangzhou"),
        "Latitude": ("Double", 23.1),
        "Longitude": ("Double", 113.3),
        "Areas": ("String", "POINT(113.3 23.1)"),
        "AccuracyRadiusMin": ("Int32", 1000),
        "TimeZoneOffset": ("Int32", 480),
    },
    "device": {
        "PlatformName": ("String", "iOS"),
        "PlatformVersion": ("String", "14.6"),
        "BrowserName": ("String", "Mobile Safari"),
        "BrowserVersion": ("String", "14.0"),
        "HardwareVendor": ("String", "Apple"),
    },
    "countrynamestranslated": {
        "CountryNamesGeographicalTranslated": (
            "WeightedString", [{"value": "Chine", "rawweighting": 65535}]),
        "CountryCodesGeographicalAll": ("Array", ["CN", "FR"]),
        "CountryNamesGeographicalAllTranslated": (
            "Array", ["Chine", "France"]),
        "SortingCultureUsed": ("String", "fr-FR"),
    },
}

# Every evidence key the examples give.
EVIDENCE_KEYS = [
    "query.client-ip", "query.client-ip-51d", "server.client-ip",
    "header.user-agent", "header.accept-language"]

# Any resource key, as the stand-in does not check it.
RESOURCE_KEY = "stand-in-key"

# A contact link as the UTM convention asks: exactly five parameters in
# this order, the last two being lowercase slugs, the term at most 60
# characters.
CONTACT_LINK = re.compile(
    r"https://51degrees\.com/contact-us\?utm_source=code&utm_medium=example"
    r"&utm_campaign=51degrees-python&utm_content=([a-z0-9][a-z0-9._-]*)"
    r"&utm_term=([a-z0-9][a-z0-9._-]{0,59})")

# The start of each example's utm_content, which ends with its file's path
# below the cloud folder.
CONTENT = ("fiftyone_ipintelligence_examples-src-"
           "fiftyone_ipintelligence_examples-cloud-")


def merge(*keys):
    """The properties of several keys put together, by product."""
    products = {}
    for key in keys:
        for product, properties in key.items():
            products.setdefault(product, {}).update(properties)
    return products


class StandInHandler(http.server.BaseHTTPRequestHandler):
    """Answers the accessible properties, evidence keys and results requests
    as the cloud service does for a key that carries the server's
    products, and anything else with 404."""

    def do_GET(self):
        self.reply()

    def do_POST(self):
        # The body is read before answering, so the client is not cut off
        # while it is still sending.
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.reply()

    def reply(self):
        products = self.server.products
        path = self.path.split("?", 1)[0].lower()
        if path.endswith("/accessibleproperties"):
            self.answer(200, {"Products": {
                product: {
                    "DataTier": "CloudV5Basic",
                    "Properties": [
                        {"Name": name, "Type": kind, "Category": ""}
                        for name, (kind, _) in properties.items()]}
                for product, properties in products.items()}})
        elif path.endswith("/evidencekeys"):
            self.answer(200, EVIDENCE_KEYS)
        elif path.endswith(".json"):
            # A hidden property is offered but has no value in the results,
            # as for a key that is not entitled to it.
            results = {
                product: {name.lower(): value
                          for name, (_, value) in properties.items()
                          if (product, name) not in self.server.hidden}
                for product, properties in products.items()}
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
def stand_in_cloud(products, hidden=()):
    """A stand-in for the cloud service, on a free port of this machine, for
    a key that carries products, with the cloud endpoint and the resource
    key in the environment. Each (product, property) pair in hidden is
    offered by the key but has no value in the results."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StandInHandler)
    server.products = products
    server.hidden = set(hidden)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with mock.patch.dict(os.environ):
            os.environ.pop(ExampleUtils.LICENSE_KEY_ENV_VAR, None)
            os.environ[ExampleUtils.CLOUD_RESOURCE_KEY_ENV_VAR] = RESOURCE_KEY
            os.environ[ExampleUtils.CLOUD_ENDPOINT_ENV_VAR] = (
                f"http://127.0.0.1:{server.server_address[1]}/api/v4/")
            yield server
    finally:
        server.shutdown()
        server.server_close()


def run_console(example):
    """Runs a console example's class and returns what it wrote."""
    printed = []
    example().run(RESOURCE_KEY, Logger(min_level="error"), printed.append)
    return "\n".join(printed)


def run_web():
    """Builds the web example's pipeline and returns its page."""
    pipeline = web.build_pipeline(RESOURCE_KEY)
    try:
        page = web.app.test_client().get("/?client-ip=1.3.32.31")
        return page.get_data(as_text=True)
    finally:
        pipeline.close()


def web_note(missing, contact_us):
    """The note as the web example's page shows it, with each link as a
    link."""
    return ExampleUtils.get_paid_key_note_html(missing, contact_us)


# Each example, how it is run, the properties its note names, and how the
# note is shown.
EXAMPLES = [
    (gettingstarted_console,
     lambda: run_console(gettingstarted_console.GettingStartedConsole),
     [name for name in gettingstarted_console.OUTPUT_PROPERTIES
      if name not in FREE["ip"]],
     ExampleUtils.get_paid_key_note),
    (mixed_console,
     lambda: run_console(mixed_console.MixedConsole),
     ["PlatformName", "PlatformVersion", "BrowserName", "BrowserVersion",
      "HardwareVendor", "CountryCode", "RegisteredName", "RegisteredOwner",
      "RegisteredCountry", "Latitude", "Longitude"],
     ExampleUtils.get_paid_key_note),
    (countries_console,
     lambda: run_console(countries_console.CountriesConsole),
     countries_console.TRANSLATED_PROPERTIES,
     lambda missing, contact_us: ExampleUtils.get_paid_key_note(
         missing, contact_us, pro_only=False)),
    (web, run_web, ["Registered Name", "Registered Country"], web_note),
]


def file_slug(module):
    """The example's file below the cloud folder, as utm_content ends."""
    path = Path(module.__file__)
    parts = path.parts[path.parts.index("cloud") + 1:]
    return "-".join(parts)


class PaidKeyNoteTests(unittest.TestCase):

    def test_each_contact_link_is_tagged_with_its_file(self):
        for module, _, _, _ in EXAMPLES:
            with self.subTest(module.__name__):
                match = CONTACT_LINK.fullmatch(module.CONTACT_US)
                self.assertIsNotNone(match, module.CONTACT_US)
                self.assertEqual(CONTENT + file_slug(module), match.group(1))
                self.assertEqual("paid-resource-key", match.group(2))

    def test_a_key_without_the_paid_properties_gets_the_note_once(self):
        for module, run, missing, shown in EXAMPLES:
            with self.subTest(module.__name__), stand_in_cloud(FREE):
                output = run()
                note = shown(missing, module.CONTACT_US)
                self.assertEqual(1, output.count(note), output)
                self.assertNotIn("Traceback", output)

    def test_a_key_with_the_paid_properties_gets_no_note(self):
        for module, run, _, _ in EXAMPLES:
            with self.subTest(module.__name__), \
                    stand_in_cloud(merge(FREE, PAID)):
                output = run()
                # Every note ends with the example's contact link, which a
                # page shows escaped.
                self.assertNotIn(module.CONTACT_US, output)
                self.assertNotIn(html.escape(module.CONTACT_US), output)
                self.assertNotIn("Traceback", output)


def without(products, product, name):
    """The products with one property of one product left out."""
    trimmed = {p: dict(properties) for p, properties in products.items()}
    trimmed[product].pop(name, None)
    return trimmed


class PaidKeyEdgeTests(unittest.TestCase):

    def test_a_key_missing_only_a_paid_property_gets_the_note(self):
        # RegisteredName needs a paid resource key though the old hard-coded
        # list counted it free, so a key that returns everything but it still
        # gets the note.
        with stand_in_cloud(without(merge(FREE, PAID), "ip", "RegisteredName")):
            output = run_console(
                gettingstarted_console.GettingStartedConsole)
        note = ExampleUtils.get_paid_key_note(
            ["RegisteredName"], gettingstarted_console.CONTACT_US)
        self.assertEqual(1, output.count(note), output)
        self.assertNotIn("Traceback", output)

    def test_a_key_missing_only_paid_device_properties_gets_the_paid_key_note(self):
        # HardwareVendor is in every paid resource key, so the mixed example
        # names no Pro or Bespoke key when it is the only one missing.
        with stand_in_cloud(
                without(merge(FREE, PAID), "device", "HardwareVendor")):
            output = run_console(mixed_console.MixedConsole)
        note = ExampleUtils.get_paid_key_note(
            ["HardwareVendor"], mixed_console.CONTACT_US, pro_only=False)
        self.assertEqual(1, output.count(note), output)
        self.assertNotIn("Pro and Bespoke", output)
        self.assertNotIn("Traceback", output)

    def test_a_key_missing_only_an_essentials_property_names_no_pro_key(self):
        # Town is in every paid resource key, so a key that returns everything
        # but it is told to get any paid key and not a Pro or Bespoke one.
        with stand_in_cloud(without(merge(FREE, PAID), "ip", "Town")):
            output = run_console(
                gettingstarted_console.GettingStartedConsole)
        note = ExampleUtils.get_paid_key_note(
            ["Town"], gettingstarted_console.CONTACT_US, pro_only=False)
        self.assertEqual(1, output.count(note), output)
        self.assertNotIn("Pro and Bespoke", output)
        self.assertNotIn("Traceback", output)

    def test_get_all_properties_missing_only_an_essentials_property(self):
        # The same gap in the example that shows every property.
        with stand_in_cloud(merge(FREE, PAID), hidden=[("ip", "Town")]):
            output = run_console(
                getallproperties_console.GetAllPropertiesConsole)
        note = ExampleUtils.get_paid_key_note(
            ["Town"], getallproperties_console.CONTACT_US, pro_only=False)
        self.assertEqual(1, output.count(note), output)
        self.assertNotIn("Pro and Bespoke", output)
        self.assertNotIn("Traceback", output)

    def test_get_all_properties_missing_a_pro_only_property(self):
        # RegisteredName is only in the Pro and Bespoke resource keys, so the
        # note names them, even when an Essentials property is missing too.
        with stand_in_cloud(merge(FREE, PAID),
                            hidden=[("ip", "RegisteredName"), ("ip", "Town")]):
            output = run_console(
                getallproperties_console.GetAllPropertiesConsole)
        note = ExampleUtils.get_paid_key_note(
            ["RegisteredName", "Town"], getallproperties_console.CONTACT_US,
            pro_only=True)
        self.assertEqual(1, output.count(note), output)
        self.assertNotIn("Traceback", output)

    def test_a_key_missing_only_a_free_property_gets_no_note(self):
        # Country is free, so a key that returns everything but it needs no
        # paid resource key and gets no note.
        with stand_in_cloud(without(merge(FREE, PAID), "ip", "Country")):
            output = run_console(
                gettingstarted_console.GettingStartedConsole)
        self.assertNotIn(gettingstarted_console.CONTACT_US, output)
        self.assertNotIn("Traceback", output)


class PaidKeyHelperTests(unittest.TestCase):

    def test_the_note_says_to_create_a_new_key_and_contact_us(self):
        self.assertEqual(
            "Some of these properties are not in your Resource Key, and a "
            "Resource Key's properties cannot be changed after it is created. "
            "Create a new Resource Key that includes the ones you need at "
            + ExampleUtils.CONFIGURE + "\n"
            "Several of them are only in the Pro and Bespoke Resource Keys, "
            "so contact us about one at https://example.test/",
            ExampleUtils.get_paid_key_note(
                ["RegisteredName", "Town"], "https://example.test/"))

    def test_the_paid_key_note_names_no_tier_beyond_a_paid_key(self):
        self.assertEqual(
            "Some of these properties need a paid Resource Key. A Resource "
            "Key's properties are chosen when it is created and cannot be "
            "changed, so create a new Resource Key that includes them at "
            + ExampleUtils.CONFIGURE + "\n"
            "A paid Resource Key needs a paid License Key. If you do not have "
            "one, contact us at https://example.test/",
            ExampleUtils.get_paid_key_note(
                ["Town"], "https://example.test/", pro_only=False))

    def test_only_a_pro_only_property_calls_for_a_pro_key(self):
        self.assertFalse(ExampleUtils.needs_pro_key(["Town"]))
        self.assertFalse(ExampleUtils.needs_pro_key(
            ["Town", "Latitude", "CountryCode3", "TimeZoneOffset"]))
        self.assertTrue(ExampleUtils.needs_pro_key(["RegisteredName"]))
        self.assertTrue(ExampleUtils.needs_pro_key(["Town", "CountryCode"]))
        self.assertFalse(ExampleUtils.needs_pro_key([]))

    def test_the_note_never_says_to_add_to_an_existing_key(self):
        note = ExampleUtils.get_paid_key_note(
            ["RegisteredName"], "https://example.test/")
        self.assertNotIn("configuration page", note)
        self.assertNotIn("add it", note)
        self.assertNotIn("add them", note)
        self.assertTrue(note.endswith("https://example.test/"))


if __name__ == "__main__":
    unittest.main()
