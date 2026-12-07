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
Runs the cloud examples against a stand-in for the cloud service. With a
key that cannot return the country, the getting started example must print
the paid key note once, ending with its own tagged contact link, and the
web example must show it on its page, with the link as a link. With a key
that returns the country, neither gives the note. The stand-in answers as
the cloud service does, so these tests need no key and no network.
"""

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

EXAMPLES = Path(__file__).resolve().parent.parent / "examples" / "cloud"

# The genuinely free location properties a free resource key returns, each
# with the value the stand-in gives it. The country and the location
# JavaScript are in the free Cloud V5 product.
FREE = {"Country": "United Kingdom", "JavaScript": "// location snippet"}

# The paid location property the examples also show. The road needs a paid
# resource key.
PAID = {"Road": "Oxford Road"}

# A key that returns every property the examples show.
COMPLETE = {**FREE, **PAID}

# Some of the evidence keys the cloud service accepts.
EVIDENCE_KEYS = ["query.51D_Pos_latitude", "query.51D_Pos_longitude"]

# Any resource key, as the stand-in does not check it.
RESOURCE_KEY = "stand-in-key"

# A contact link as the UTM convention asks: exactly five parameters in
# this order.
CONTACT_LINK = re.compile(
    r"https://51degrees\.com/contact-us\?utm_source=code&utm_medium=example"
    r"&utm_campaign=51degrees-python&utm_content=([a-z0-9][a-z0-9._-]*)"
    r"&utm_term=([a-z0-9][a-z0-9._-]{0,59})")


class StandInHandler(http.server.BaseHTTPRequestHandler):
    """Answers the accessible properties, evidence keys and results requests
    as the cloud service does for a key that carries the server's location
    properties, and anything else with 404."""

    def do_GET(self):
        self.reply()

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.reply()

    def reply(self):
        properties = self.server.properties
        path = self.path.split("?", 1)[0].lower()
        if path.endswith("/accessibleproperties"):
            self.answer(200, {"Products": {"location": {
                "DataTier": "CloudV5Basic",
                "Properties": [
                    {"Name": name, "Type": "String", "Category": "Location"}
                    for name in properties]}}})
        elif path.endswith("/evidencekeys"):
            self.answer(200, EVIDENCE_KEYS)
        elif path.endswith(".json"):
            self.answer(200, {
                "location": {name.lower(): value
                             for name, value in properties.items()},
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
    a key that carries properties, with the cloud endpoint and the resource
    key in the environment."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), StandInHandler)
    server.properties = properties
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with mock.patch.dict(os.environ, {
                "_51DEGREES_RESOURCE_KEY": RESOURCE_KEY,
                "_51DEGREES_CLOUD_ENDPOINT":
                    f"http://127.0.0.1:{server.server_address[1]}/api/v4/"}):
            yield server
    finally:
        server.shutdown()
        server.server_close()


def run_getting_started(properties):
    """Runs the getting started example as a script and returns what it
    printed and its globals."""
    printed = io.StringIO()
    with stand_in_cloud(properties), redirect_stdout(printed):
        names = runpy.run_path(
            str(EXAMPLES / "gettingstarted.py"), run_name="__main__")
    return printed.getvalue(), names


def web_page(properties):
    """Loads the web example as a module and returns its page and the
    module."""
    with stand_in_cloud(properties):
        spec = importlib.util.spec_from_file_location(
            "location_cloud_web_paid_key", EXAMPLES / "web.py")
        module = importlib.util.module_from_spec(spec)
        with redirect_stdout(io.StringIO()):
            spec.loader.exec_module(module)
        try:
            page = module.app.test_client().get("/").get_data(as_text=True)
        finally:
            module.pipeline.close()
    return page, module


class LocationPaidKeyNoteTests(unittest.TestCase):

    def assert_tagged(self, link, file_name):
        match = CONTACT_LINK.fullmatch(link)
        self.assertIsNotNone(match, link)
        self.assertEqual(f"examples-cloud-{file_name}", match.group(1))
        self.assertEqual("paid-resource-key", match.group(2))

    def test_getting_started_with_a_free_key_notes_the_paid_property(self):
        output, names = run_getting_started(FREE)
        self.assert_tagged(names["CONTACT_US"], "gettingstarted.py")
        note = names["get_paid_key_note"](["Road"], names["CONTACT_US"])
        self.assertTrue(note.endswith(names["CONTACT_US"]))
        self.assertEqual(1, output.count(note), output)
        self.assertIn(note + "\n", output)
        self.assertIn("United Kingdom", output)
        self.assertIn("Find out more:", output)

    def test_getting_started_with_a_complete_key_gets_no_note(self):
        output, _ = run_getting_started(COMPLETE)
        self.assertNotIn("paid Resource Key", output)
        self.assertIn("United Kingdom", output)
        self.assertIn("Oxford Road", output)

    def test_getting_started_missing_only_a_free_property_gets_no_note(self):
        # The country is free, so a key that returns everything but it needs
        # no paid resource key and gets no note.
        output, _ = run_getting_started(
            {"JavaScript": "// location snippet", "Road": "Oxford Road"})
        self.assertNotIn("paid Resource Key", output)
        self.assertIn("Oxford Road", output)

    def test_web_with_a_free_key_shows_the_note_once(self):
        page, module = web_page(FREE)
        self.assert_tagged(module.CONTACT_US, "web.py")
        link = html.escape(module.CONTACT_US)
        note = module.get_paid_key_note_html(["Road"], module.CONTACT_US)
        self.assertIn(f"<a href=\"{link}\">{link}</a>", note)
        self.assertEqual(1, page.count(note), page)
        self.assertIn("Find out more", page)

    def test_web_with_a_complete_key_shows_no_note(self):
        page, _ = web_page(COMPLETE)
        self.assertNotIn("paid Resource Key", page)

    def test_the_note_says_to_create_a_new_key_and_contact_us(self):
        _, names = run_getting_started(COMPLETE)
        note = names["get_paid_key_note"](["Road"], "https://example.test/")
        self.assertTrue(note.startswith(
            "Some of these properties need a paid Resource Key. A Resource "
            "Key's properties are chosen when it is created and cannot be "
            "changed, so create a new Resource Key that includes them at "
            "https://51degrees.com/configure/"), note)
        self.assertIn(
            "\nA paid Resource Key needs a paid License Key. If you do not "
            "have one, contact us at https://example.test/", note)
        self.assertNotIn("configuration page", note)
        self.assertNotIn("add them", note)
        self.assertTrue(note.endswith("https://example.test/"))


if __name__ == "__main__":
    unittest.main()
