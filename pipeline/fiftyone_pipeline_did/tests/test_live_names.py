# *********************************************************************
# This Original Work is copyright of 51 Degrees Mobile Experts Limited.
# Copyright 2027 51 Degrees Mobile Experts Limited, Davidson House,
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

"""Checks live_names.py, against a server on this machine. These need no
resource key.
"""

import asyncio
import socket
import unittest
import urllib.error
import urllib.request
from unittest import mock

from owid import Crypto

from fiftyone_pipeline_did import DidClient, DidClientError

from . import live_names, test_did_client_live, test_did_tier_live
from .envelope import signed_fod_id
from .live_cloud import NAME_ATTEMPTS, NAME_PAUSE_SECONDS
from .redirect_servers import RedirectServers

HOST = "cloud.example"


class NameLookup:
    """A getaddrinfo that doesn't find HOST the first ``misses`` times, and
    then gives this machine for it."""

    def __init__(self, misses):
        self.misses = misses
        self.lookups = 0
        self._getaddrinfo = socket.getaddrinfo

    def __call__(self, host, *args, **kwargs):
        if host != HOST:
            return self._getaddrinfo(host, *args, **kwargs)
        self.lookups += 1
        if self.lookups <= self.misses:
            raise socket.gaierror(socket.EAI_NONAME, "name not known")
        return self._getaddrinfo("127.0.0.1", *args, **kwargs)


class LiveNamesTests(unittest.TestCase):

    def setUp(self):
        servers = RedirectServers(302)
        servers.__enter__()
        self.addCleanup(servers.__exit__)
        self.servers = servers
        self.url = servers.second_url.replace("127.0.0.1", HOST)
        self.pauses = []
        # A proxy in the environment would be asked for the name instead.
        environment = mock.patch.dict("os.environ", {"no_proxy": HOST})
        environment.start()
        self.addCleanup(environment.stop)

    def find_after(self, misses):
        """Loses the name for that many lookups, with the live tests' patch
        in place, and returns the lookup."""
        lookup = NameLookup(misses)
        patch = mock.patch.object(
            socket, "getaddrinfo",
            live_names.looked_up_again(lookup, sleep=self.pauses.append))
        patch.start()
        self.addCleanup(patch.stop)
        return lookup

    def test_urllib_gets_its_answer_once_the_name_is_back(self):
        lookup = self.find_after(NAME_ATTEMPTS - 1)
        with urllib.request.urlopen(self.url + "/a") as response:
            self.assertEqual(200, response.status)
        self.assertEqual(NAME_ATTEMPTS, lookup.lookups)
        self.assertEqual(
            [NAME_PAUSE_SECONDS] * (NAME_ATTEMPTS - 1), self.pauses)

    def test_did_client_gets_its_answer_once_the_name_is_back(self):
        lookup = self.find_after(1)
        client = DidClient("stand-in-key", endpoint=self.url + "/api/v4/")
        # The server's empty answer says nothing of the 51Did, so the client
        # raises. What counts here is that it got an answer.
        with self.assertRaises(DidClientError) as raised:
            asyncio.run(client.verify(signed_fod_id(Crypto.new())))
        self.assertEqual(200, raised.exception.status_code)
        self.assertEqual(2, lookup.lookups)
        self.assertEqual(1, len(self.servers.second_requests))

    def test_a_name_that_stays_lost_fails(self):
        lookup = self.find_after(NAME_ATTEMPTS)
        with self.assertRaises(urllib.error.URLError) as raised:
            urllib.request.urlopen(self.url + "/a")
        self.assertIsInstance(raised.exception.reason, socket.gaierror)
        self.assertEqual(NAME_ATTEMPTS, lookup.lookups)

    def test_the_lookup_is_replaced_and_put_back(self):
        lookup = NameLookup(0)
        with mock.patch.object(socket, "getaddrinfo", lookup):
            with live_names.patient_lookup():
                self.assertIsNot(lookup, socket.getaddrinfo)
                socket.getaddrinfo(HOST, 443)
            self.assertIs(lookup, socket.getaddrinfo)
        self.assertEqual(1, lookup.lookups)

    def test_the_live_tests_use_it(self):
        # A module's tests use the fixture because the module imports it, and
        # nothing else there names it.
        for module in (test_did_client_live, test_did_tier_live):
            with self.subTest(module=module.__name__):
                self.assertIs(
                    live_names.live_names, getattr(module, "live_names", None))

    def test_a_name_that_is_found_is_looked_up_once(self):
        lookup = self.find_after(0)
        with urllib.request.urlopen(self.url + "/a"):
            pass
        self.assertEqual(1, lookup.lookups)
        self.assertEqual([], self.pauses)


if __name__ == "__main__":
    unittest.main()
