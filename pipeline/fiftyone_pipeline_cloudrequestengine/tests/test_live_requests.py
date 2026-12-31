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

"""Checks the time live_cloud.py gives the live tests: how long a request
waits, and that the service's name is looked for again when it isn't found.
Nothing here calls the cloud service or waits.
"""

import socket
import unittest
from unittest import mock

import requests

from fiftyone_pipeline_cloudrequestengine.requestclient import RequestClient

from . import live_cloud

URL = "https://cloud.example/api/v4/evidencekeys"


def name_error():
    """What requests raises where a host's name isn't found."""
    try:
        try:
            raise socket.gaierror(8, "nodename nor servname provided")
        except socket.gaierror as error:
            raise OSError("Failed to resolve") from error
    except OSError as error:
        caught = requests.exceptions.ConnectionError(error)
        caught.__context__ = error
        return caught


class LiveRequestsTests(unittest.TestCase):

    def send(self, *answers):
        """Sends one request with the time live tests have. The answers are
        what each attempt gives or raises."""
        self.pauses = []
        patient = live_cloud.with_time_for_the_live_cloud(
            RequestClient.request, self.pauses.append)
        with mock.patch("requests.request", side_effect=answers) as sent:
            self.sent = sent
            return patient(RequestClient(), "GET", URL, None, None, 2)

    def test_a_request_has_the_live_time(self):
        self.assertEqual("answer", self.send("answer"))
        self.assertEqual(
            live_cloud.LIVE_TIMEOUT_SECONDS,
            self.sent.call_args.kwargs["timeout"])
        self.assertEqual([], self.pauses)

    def test_a_name_that_is_not_found_is_looked_for_again(self):
        self.assertEqual(
            "answer", self.send(name_error(), name_error(), "answer"))
        self.assertEqual([live_cloud.NAME_PAUSE_SECONDS] * 2, self.pauses)

    def test_a_name_that_stays_missing_fails(self):
        with self.assertRaises(requests.exceptions.ConnectionError):
            self.send(*[name_error()] * live_cloud.NAME_ATTEMPTS)
        self.assertEqual(live_cloud.NAME_ATTEMPTS, self.sent.call_count)

    def test_another_failure_is_not_tried_again(self):
        for failure in (requests.exceptions.ReadTimeout("timed out"),
                        requests.exceptions.ConnectionError("refused")):
            with self.subTest(failure=type(failure).__name__):
                with self.assertRaises(type(failure)):
                    self.send(failure, "answer")
                self.assertEqual(1, self.sent.call_count)

    def test_other_tests_keep_the_client_as_it_is(self):
        before = RequestClient.request
        with live_cloud.live_client():
            self.assertIsNot(before, RequestClient.request)
        self.assertIs(before, RequestClient.request)


if __name__ == "__main__":
    unittest.main()
