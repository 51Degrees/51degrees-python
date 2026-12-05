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
FREE = {
    "ip": {
        "RegisteredName": ("String", "Example Networks"),
        "RegisteredOwner": ("String", "Example Owner"),
        "RegisteredCountry": ("String", "GB"),
    },
    "device": {
        "IsMobile": ("Boolean", True),
        "PlatformName": ("String", "iOS"),
        "PlatformVersion": ("String", "14.6"),
        "BrowserName": ("String", "Mobile Safari"),
        "BrowserVersion": ("String", "14.0"),
        "DeviceType": ("String", "SmartPhone"),
    },
}

# The properties only a paid resource key returns, by product.
PAID = {
    "ip": {
        "IpRangeStart": ("IpAddress", "1.3.32.0"),
        "IpRangeEnd": ("IpAddress", "1.3.32.255"),
        "Country": ("String", "China"),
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
                    "DataTier": "CloudV4Free",
                    "Properties": [
                        {"Name": name, "Type": kind, "Category": ""}
                        for name, (kind, _) in properties.items()]}
                for product, properties in products.items()}})
        elif path.endswith("/evidencekeys"):
            self.answer(200, EVIDENCE_KEYS)
        elif path.endswith(".json"):
            results = {
                product: {name.lower(): value
                          for name, (_, value) in properties.items()}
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
def stand_in_cloud(products):
    """A stand-in for the cloud service, on a free port of this machine, for
    a key that carries products, with the cloud endpoint and the resource
    key in the environment."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StandInHandler)
    server.products = products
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
    """The note as the web example's page shows it, with the link as a
    link."""
    link = html.escape(contact_us)
    return html.escape(
        ExampleUtils.get_paid_key_note(missing, contact_us)).replace(
            link, f'<a href="{link}">{link}</a>')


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
     ["HardwareVendor", "Country", "CountryCode", "Latitude", "Longitude"],
     ExampleUtils.get_paid_key_note),
    (getallproperties_console,
     lambda: run_console(getallproperties_console.GetAllPropertiesConsole),
     ["Country", "Town"],
     ExampleUtils.get_paid_key_note),
    (countries_console,
     lambda: run_console(countries_console.CountriesConsole),
     countries_console.TRANSLATED_PROPERTIES,
     ExampleUtils.get_paid_key_note),
    (web, run_web, ["Country"], web_note),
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
                self.assertNotIn("paid Resource Key", output)
                self.assertNotIn("Traceback", output)


def without(key, product, name):
    """The properties of key without one of them."""
    products = {section: dict(properties)
                for section, properties in key.items()}
    del products[product][name]
    return products


class FreePropertyMissingTests(unittest.TestCase):
    """A key set up without a free property must not be told that the
    property needs a paid key."""

    def test_a_missing_free_property_is_not_named_in_the_note(self):
        key = without(FREE, "ip", "RegisteredName")
        for module, run, missing, shown in EXAMPLES[:2]:
            with self.subTest(module.__name__), stand_in_cloud(key):
                output = run()
                self.assertEqual(
                    1, output.count(shown(missing, module.CONTACT_US)),
                    output)
                note = output[output.index("paid Resource Key"):]
                self.assertNotIn("RegisteredName", note)

    def test_a_key_missing_only_a_free_property_gets_no_note(self):
        key = without(merge(FREE, PAID), "ip", "RegisteredName")
        for module, run, _, _ in EXAMPLES[:2]:
            with self.subTest(module.__name__), stand_in_cloud(key):
                output = run()
                self.assertNotIn("paid Resource Key", output)
                self.assertIn("RegisteredName", output)


class PaidKeyHelperTests(unittest.TestCase):

    def test_names_one_property_as_it(self):
        self.assertEqual(
            "This property needs a paid Resource Key: Country. If yours is "
            "paid, add it on the configuration page. If it is free, contact "
            "us about a paid one at https://example.test/",
            ExampleUtils.get_paid_key_note(
                ["Country"], "https://example.test/"))

    def test_names_several_properties_once_each_as_them(self):
        self.assertEqual(
            "These properties need a paid Resource Key: Country, Town. If "
            "yours is paid, add them on the configuration page. If it is "
            "free, contact us about a paid one at https://example.test/",
            ExampleUtils.get_paid_key_note(
                ["Country", "Town", "Country"], "https://example.test/"))


if __name__ == "__main__":
    unittest.main()
