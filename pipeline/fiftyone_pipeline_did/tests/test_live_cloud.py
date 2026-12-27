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

"""Checks live_cloud.py, which every test folder that reads a setting from
the environment holds a copy of. These need no resource key.
"""

import http.server
import json
import os
import threading
import unittest
from pathlib import Path
from unittest import mock

from . import live_cloud

# Every folder that holds a copy of live_cloud.py, from the root of the
# repository.
COPIES = (
    "device-detection/fiftyone_devicedetection_cloud/tests",
    "device-detection/fiftyone_devicedetection_examples/tests",
    "ip-intelligence/fiftyone_ipintelligence_examples/tests",
    "ip-intelligence/fiftyone_ipintelligence_onpremise/tests",
    "location/tests",
    "pipeline/fiftyone_pipeline_cloudrequestengine/examples/tests",
    "pipeline/fiftyone_pipeline_cloudrequestengine/tests",
    "pipeline/fiftyone_pipeline_did/tests",
)

NAMES = (
    "_51DEGREES_RESOURCE_KEY", "_51DEGREES_RESOURCE_KEY_BESPOKE",
    "_51DEGREES_RESOURCE_KEY_BASIC", "_51DEGREES_RESOURCE_KEY_51DID",
    "_51DEGREES_LICENSE_KEY")


class ReadTests(unittest.TestCase):

    def setUp(self):
        # Each test starts with none of the names set, and what it sets is
        # put back afterwards.
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in NAMES:
            os.environ.pop(name, None)

    def test_resource_key_is_found(self):
        os.environ["_51DEGREES_RESOURCE_KEY_BESPOKE"] = "new-key"
        self.assertEqual("new-key", live_cloud.find_resource_key())

    def test_an_answer_without_a_51did_names_the_variable(self):
        os.environ["_51DEGREES_RESOURCE_KEY_51DID"] = "new-key"
        message = live_cloud.answered_without(
            "a 51Did", None, "the FODid product",
            ("_51DEGREES_RESOURCE_KEY_51DID",))
        self.assertTrue(message.startswith(
            "The resource key in _51DEGREES_RESOURCE_KEY_51DID got an "
            "answer"), message)
        self.assertIn("no reason given", message)
        self.assertIn("the FODid product", message)
        self.assertNotIn("new-key", message)

    def test_an_answer_without_a_value_names_the_default_variable(self):
        os.environ["_51DEGREES_RESOURCE_KEY_BESPOKE"] = "new-key"
        message = live_cloud.answered_without(
            "a country", "Stand-in reason", "the location product")
        self.assertIn("_51DEGREES_RESOURCE_KEY_BESPOKE", message)
        self.assertIn("Stand-in reason", message)
        self.assertNotIn("new-key", message)

    def test_resource_key_is_read_from_one_name(self):
        self.assertEqual(
            ("_51DEGREES_RESOURCE_KEY_BESPOKE",),
            live_cloud.RESOURCE_KEY_NAMES)
        os.environ["_51DEGREES_RESOURCE_KEY"] = "example-key"
        self.assertIsNone(live_cloud.find_resource_key())

    def test_examples_are_given_the_key_under_the_name_they_read(self):
        self.assertEqual(
            "_51DEGREES_RESOURCE_KEY", live_cloud.RESOURCE_KEY_VARIABLE)

    def test_no_resource_key_gives_none(self):
        self.assertIsNone(live_cloud.find_resource_key())

    def test_a_variable_is_read(self):
        os.environ["_51DEGREES_LICENSE_KEY"] = "new-licence"
        self.assertEqual(
            "new-licence",
            live_cloud.read_environment("_51DEGREES_LICENSE_KEY"))

    def test_an_unset_variable_gives_none(self):
        self.assertIsNone(
            live_cloud.read_environment("_51DEGREES_LICENSE_KEY"))

    def test_a_variable_set_to_nothing_counts_as_set(self):
        os.environ["_51DEGREES_LICENSE_KEY"] = ""
        self.assertTrue(live_cloud.is_set("_51DEGREES_LICENSE_KEY"))

    def test_an_unset_variable_is_not_set(self):
        self.assertFalse(live_cloud.is_set("_51DEGREES_LICENSE_KEY"))


class KeyLacksPropertyTests(unittest.TestCase):
    """A key that is set but does not include a property a test reads fails
    the test, naming the property, its product and the variable, never the
    key."""

    KEY = "stand-in-key-value"

    def setUp(self):
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in NAMES + ("_51DEGREES_RESOURCE_KEY_51DID",
                             live_cloud.CLOUD_ENDPOINT_VARIABLE):
            os.environ.pop(name, None)
        live_cloud.forget_accessible_properties()
        self.addCleanup(live_cloud.forget_accessible_properties)

    def carrying(self, carried):
        patch = mock.patch.object(
            live_cloud, "accessible_properties", return_value=carried)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_message_names_the_variable_property_and_product(self):
        os.environ["_51DEGREES_RESOURCE_KEY_BESPOKE"] = self.KEY
        message = live_cloud.lacks_property("IsMobile", "device")
        self.assertTrue(message.startswith(
            "The resource key in _51DEGREES_RESOURCE_KEY_BESPOKE does not "
            "include the property IsMobile (product device)"), message)
        self.assertNotIn(self.KEY, message)

    def test_the_message_names_the_variable_the_key_is_read_from(self):
        names = ("_51DEGREES_RESOURCE_KEY_51DID",)
        os.environ["_51DEGREES_RESOURCE_KEY_51DID"] = self.KEY
        message = live_cloud.lacks_property("IdProbGlobal", "fodid", names)
        self.assertIn("_51DEGREES_RESOURCE_KEY_51DID", message)
        self.assertNotIn(self.KEY, message)

    def test_no_key_gives_nothing_to_fail_with(self):
        self.carrying({})
        self.assertIsNone(live_cloud.missing_from_key({"device": ("IsMobile",)}))

    def test_a_key_with_the_property_gives_nothing_to_fail_with(self):
        os.environ["_51DEGREES_RESOURCE_KEY_BESPOKE"] = self.KEY
        self.carrying({"device": {"ismobile", "deviceid"}})
        self.assertIsNone(live_cloud.missing_from_key(
            {"Device": ("IsMobile", "DeviceId")}))

    def test_a_key_without_the_property_names_it(self):
        os.environ["_51DEGREES_RESOURCE_KEY_BESPOKE"] = self.KEY
        self.carrying({"device": {"ismobile"}})
        self.assertEqual(
            live_cloud.lacks_property("DeviceId", "device"),
            live_cloud.missing_from_key({"device": ("IsMobile", "DeviceId")}))

    def test_a_key_without_the_product_names_the_property(self):
        os.environ["_51DEGREES_RESOURCE_KEY_BESPOKE"] = self.KEY
        self.carrying({"ip": {"registeredname"}})
        self.assertEqual(
            live_cloud.lacks_property("IsMobile", "device"),
            live_cloud.missing_from_key({"device": ("IsMobile",)}))

    def test_a_key_without_the_product_names_it(self):
        os.environ["_51DEGREES_RESOURCE_KEY_BESPOKE"] = self.KEY
        self.carrying({"ip": {"registeredname"}})
        message = live_cloud.missing_from_key({"device": ()})
        self.assertEqual(live_cloud.lacks_product("device"), message)
        self.assertIn("_51DEGREES_RESOURCE_KEY_BESPOKE", message)

    def test_any_one_of_a_choice_will_do(self):
        os.environ["_51DEGREES_RESOURCE_KEY_BESPOKE"] = self.KEY
        self.carrying({"ip": {"countrycode", "iprangeend"}})
        self.assertIsNone(live_cloud.missing_from_key(
            {"ip": (("Country", "CountryCode"),
                    ("IpRangeStart", "IpRangeEnd"))}))

    def test_a_choice_none_of_which_is_carried_names_each(self):
        os.environ["_51DEGREES_RESOURCE_KEY_BESPOKE"] = self.KEY
        self.carrying({"ip": {"registeredname"}})
        message = live_cloud.missing_from_key(
            {"ip": ("RegisteredName", ("Country", "CountryCode"))})
        self.assertTrue(message.startswith(
            "The resource key in _51DEGREES_RESOURCE_KEY_BESPOKE does not "
            "include the property Country or CountryCode (product ip)"),
            message)

    def test_an_unreadable_list_gives_nothing_to_fail_with(self):
        os.environ["_51DEGREES_RESOURCE_KEY_BESPOKE"] = self.KEY
        self.carrying(None)
        self.assertIsNone(live_cloud.missing_from_key({"device": ("IsMobile",)}))

    def test_the_endpoint_variable_names_the_service(self):
        self.assertEqual(
            live_cloud.DEFAULT_CLOUD_ENDPOINT, live_cloud.cloud_endpoint())
        os.environ[live_cloud.CLOUD_ENDPOINT_VARIABLE] = "http://host/api/v4"
        self.assertEqual("http://host/api/v4/", live_cloud.cloud_endpoint())


class AccessiblePropertiesTests(unittest.TestCase):
    """The key's properties are read from the cloud's accessibleproperties
    answer, here given by a stand-in."""

    ANSWER = {"Products": {
        "device": {"DataTier": "Stand-in", "Properties": [
            {"Name": "HardwareName", "Type": "Array"}]},
        "Location": {"Properties": [{"Name": "Country"}]},
        "ip": {}}}

    def setUp(self):
        live_cloud.forget_accessible_properties()
        self.addCleanup(live_cloud.forget_accessible_properties)
        self.paths = []
        answer = json.dumps(self.ANSWER).encode("utf-8")
        paths = self.paths

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                paths.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            def log_message(self, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.endpoint = "http://127.0.0.1:{0}/api/v4/".format(
            server.server_address[1])

    def test_the_products_and_properties_are_read_in_lower_case(self):
        self.assertEqual(
            {"device": {"hardwarename"}, "location": {"country"}, "ip": set()},
            live_cloud.accessible_properties(self.endpoint, "a key/+"))
        self.assertEqual(
            ["/api/v4/accessibleproperties?resource=a%20key%2F%2B"],
            self.paths)

    def test_the_service_is_asked_once_for_each_key(self):
        live_cloud.accessible_properties(self.endpoint, "one")
        live_cloud.accessible_properties(self.endpoint, "one")
        self.assertEqual(1, len(self.paths))

    def test_an_answer_that_could_not_be_read_is_asked_for_again(self):
        endpoint = "http://127.0.0.1:9/api/v4/"
        self.assertIsNone(live_cloud.accessible_properties(endpoint, "one"))
        with mock.patch.object(
                live_cloud.urllib.request, "urlopen",
                side_effect=OSError("refused")) as urlopen:
            self.assertIsNone(
                live_cloud.accessible_properties(endpoint, "one"))
        urlopen.assert_called_once()

    def test_a_service_that_cannot_be_reached_gives_none(self):
        # Port 9 is the discard port, which nothing on the host listens on.
        self.assertIsNone(live_cloud.accessible_properties(
            "http://127.0.0.1:9/api/v4/", "a key"))


class CopiesTests(unittest.TestCase):

    def test_every_copy_is_the_same_file(self):
        # One copy is tested here, so the others have to be that file.
        root = Path(__file__).resolve().parents[3]
        if not (root / "ci" / "packages.json").is_file():
            self.skipTest("not run from a checkout of the repository")
        expected = Path(__file__).with_name("live_cloud.py").read_bytes()
        for folder in COPIES:
            with self.subTest(folder=folder):
                copy = root / folder / "live_cloud.py"
                self.assertTrue(copy.is_file(), str(copy))
                self.assertEqual(expected, copy.read_bytes())


if __name__ == "__main__":
    unittest.main()
