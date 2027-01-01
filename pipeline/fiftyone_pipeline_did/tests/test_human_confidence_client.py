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

"""The Human Confidence class library redeems a sealed result with one
request to hc/redeem and reports each Redemption outcome, as the Human
Confidence page of the pipeline specification asks. The tests run against
a stand-in HTTP server on a local port."""

import asyncio
import json
import logging
import os
import threading
import unittest
import urllib.error
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from fiftyone_pipeline_did import (
    DEFAULT_ENDPOINT,
    DidArgumentError,
    DidClientError,
    DidNotSupportedError,
    HumanConfidenceClient,
    HumanConfidenceSource,
    HumanConfidenceValue,
    RedeemStatus,
)

from .redirect_servers import RedirectServers

LICENCE = "HCLIBRARYLICENCE0123456789"
SEALED = "sealed-result-abcdefghij"
TRANSACTION = "transaction-klmnopqrst"
SECRETS = (LICENCE, SEALED, TRANSACTION)


def run(coroutine):
    return asyncio.run(coroutine)


class StandIn:
    """A stand-in HTTP server on a local port. It answers every request
    with ``status`` and ``body``, and keeps each request as its method,
    path and form."""

    def __init__(self, status=200, body="{}"):
        self.status = status
        self.body = body
        self.requests = []
        stand_in = self

        class Handler(BaseHTTPRequestHandler):

            def answer(self):
                length = int(self.headers.get("Content-Length") or 0)
                data = self.rfile.read(length).decode("ascii") \
                    if length else ""
                stand_in.requests.append(
                    (self.command, self.path, urllib.parse.parse_qs(
                        data, keep_blank_values=True)))
                body = stand_in.body.encode("utf-8")
                self.send_response(stand_in.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = answer

            def log_message(self, *args):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.endpoint = "http://127.0.0.1:{0}/api/v4/".format(
            self._server.server_address[1])

    def __enter__(self):
        threading.Thread(target=self._server.serve_forever,
                         daemon=True).start()
        return self

    def __exit__(self, *args):
        self._server.shutdown()
        self._server.server_close()
        return False


def answer(status, **members):
    return json.dumps(dict(status=status, **members))


class HumanConfidenceClientTests(unittest.TestCase):

    def redeem(self, stand_in, transaction=TRANSACTION):
        client = HumanConfidenceClient(LICENCE, stand_in.endpoint)
        return run(client.redeem(SEALED, transaction))

    def test_one_post_to_hc_redeem_with_every_input_in_the_body(self):
        with StandIn(body=answer("success", humanConfidence="High",
                                 humanConfidenceSource="Active")) as server:
            self.redeem(server)
        self.assertEqual(1, len(server.requests))
        method, path, form = server.requests[0]
        self.assertEqual("POST", method)
        self.assertEqual("/api/v4/hc/redeem", path)
        self.assertEqual({"sealedResult": [SEALED],
                          "transaction": [TRANSACTION],
                          "license": [LICENCE]}, form)

    def test_no_transaction_sends_an_empty_one(self):
        with StandIn(body=answer("success", humanConfidence="Low",
                                 humanConfidenceSource="Passive")) as server:
            self.redeem(server, transaction=None)
        self.assertEqual([""], server.requests[0][2]["transaction"])

    def test_success_gives_the_value_and_the_source(self):
        for value in ("High", "Medium", "Low"):
            for source in ("Passive", "Active"):
                with self.subTest(value=value, source=source):
                    with StandIn(body=answer(
                            "success", humanConfidence=value,
                            humanConfidenceSource=source,
                            verifiedAt="2026-11-29T10:00:00Z",
                            secondsSinceVerified=2)) as server:
                        result = self.redeem(server)
                    self.assertIs(RedeemStatus.SUCCESS, result.status)
                    self.assertEqual(value, result.human_confidence.value)
                    self.assertEqual(source,
                                     result.human_confidence_source.value)
                    self.assertEqual(2, result.seconds_since_verified)
                    self.assertIsNotNone(result.verified_at)

    def test_each_other_outcome_gives_medium_and_no_source(self):
        for status in ("expired", "replayed", "unreadable", "unconfirmed"):
            with self.subTest(status=status):
                with StandIn(body=answer(
                        status, humanConfidence="Medium",
                        humanConfidenceSource="Active")) as server:
                    result = self.redeem(server)
                self.assertIs(RedeemStatus(status), result.status)
                self.assertIs(HumanConfidenceValue.MEDIUM,
                              result.human_confidence)
                self.assertIsNone(result.human_confidence_source)

    def test_a_503_is_unconfirmed_whatever_its_body(self):
        for body in (answer("success", humanConfidence="High",
                            humanConfidenceSource="Active"),
                     "Service Unavailable", ""):
            with self.subTest(body=body):
                with StandIn(503, body) as server:
                    result = self.redeem(server)
                self.assertIs(RedeemStatus.UNCONFIRMED, result.status)
                self.assertEqual(503, result.status_code)
                self.assertIs(HumanConfidenceValue.MEDIUM,
                              result.human_confidence)
                self.assertIsNone(result.human_confidence_source)
                # One request, never repeated.
                self.assertEqual(1, len(server.requests))

    def test_a_200_without_a_status_is_unreadable(self):
        for body in ("not json", "[]", '"success"',
                     json.dumps({"humanConfidence": "High",
                                 "humanConfidenceSource": "Active"}),
                     json.dumps({"status": 1, "humanConfidence": "High"})):
            with self.subTest(body=body):
                with StandIn(200, body) as server:
                    result = self.redeem(server)
                self.assertIs(RedeemStatus.UNREADABLE, result.status)
                self.assertIs(HumanConfidenceValue.MEDIUM,
                              result.human_confidence)
                self.assertIsNone(result.human_confidence_source)

    def test_a_status_word_not_known_is_unreadable(self):
        with StandIn(body=answer("redeemed", humanConfidence="High",
                                 humanConfidenceSource="Active")) as server:
            result = self.redeem(server)
        self.assertIs(RedeemStatus.UNREADABLE, result.status)
        self.assertEqual("redeemed", result.status_raw)
        self.assertIs(HumanConfidenceValue.MEDIUM, result.human_confidence)

    def test_success_with_a_word_not_known_is_unreadable_with_medium(self):
        for value, source in (("Unknown", "Active"), ("High", "Sealed"),
                              ("Low", None), (None, "Passive"),
                              ("Unknown", "Sealed")):
            members = {"humanConfidence": value,
                       "humanConfidenceSource": source}
            with self.subTest(**members):
                with StandIn(body=answer("success", **members)) as server:
                    result = self.redeem(server)
                self.assertIs(RedeemStatus.UNREADABLE, result.status)
                self.assertEqual("success", result.status_raw)
                self.assertIs(HumanConfidenceValue.MEDIUM,
                              result.human_confidence)
                self.assertEqual(value, result.human_confidence_raw)
                self.assertIsNone(result.human_confidence_source)

    def test_another_status_code_raises_without_the_values(self):
        echo = "Echo " + " ".join(SECRETS)
        cases = ((400, json.dumps({"errors": [echo]}), DidArgumentError),
                 (404, echo, DidNotSupportedError),
                 (500, echo, DidClientError),
                 (401, echo, DidClientError))
        for status, body, error in cases:
            with self.subTest(status=status):
                with StandIn(status, body) as server:
                    with self.assertRaises(error) as raised:
                        self.redeem(server)
                self.assertEqual(status, raised.exception.status_code)
                self.assertEqual(1, len(server.requests))
                for secret in SECRETS:
                    self.assertNotIn(secret, str(raised.exception))
                    self.assertNotIn(secret, raised.exception.body or "")

    def test_each_key_of_several_is_hidden_in_any_letter_case(self):
        for status in (400, 404, 500):
            with self.subTest(status=status):
                with StandIn(status, "Refused secondkey2") as server:
                    client = HumanConfidenceClient(
                        "FIRSTKEY1|SECONDKEY2", server.endpoint)
                    with self.assertRaises(DidClientError) as raised:
                        run(client.redeem(SEALED, TRANSACTION))
                self.assertIn("Refused (hidden)", str(raised.exception))

    def test_a_request_that_does_not_complete_raises(self):
        with StandIn() as server:
            endpoint = server.endpoint
        # The server has stopped, so nothing answers on its port.
        client = HumanConfidenceClient(LICENCE, endpoint, timeout=5)
        with self.assertRaises(OSError) as raised:
            run(client.redeem(SEALED, TRANSACTION))
        for secret in SECRETS:
            self.assertNotIn(secret, str(raised.exception))

    def test_a_redirect_is_a_failure_and_is_not_followed(self):
        for status in (302, 307):
            with self.subTest(status=status):
                with RedirectServers(status) as servers:
                    endpoint = servers.first_url + "/api/v4/"
                    client = HumanConfidenceClient(LICENCE, endpoint)
                    with self.assertRaises(DidClientError) as raised:
                        run(client.redeem(SEALED, TRANSACTION))
                    self.assertEqual([], servers.second_requests)
                message = str(raised.exception)
                self.assertIn(endpoint + "hc/redeem", message)
                self.assertIn(str(status), message)
                self.assertEqual(status, raised.exception.status_code)
                for secret in SECRETS:
                    self.assertNotIn(secret, message)

    def test_nothing_is_logged_with_the_values(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            # One record of the test's own, as assertLogs needs one.
            logging.getLogger(__name__).debug("start")
            with StandIn(500, "Echo " + " ".join(SECRETS)) as server:
                with self.assertRaises(DidClientError):
                    self.redeem(server)
        for line in logs.output:
            for secret in SECRETS:
                self.assertNotIn(secret, line)

    def test_the_endpoint_comes_from_the_environment_then_the_default(self):
        with mock.patch.dict(os.environ, {
                "_51DEGREES_CLOUD_ENDPOINT": "https://hc.example/api/v4"}):
            self.assertEqual("https://hc.example/api/v4/",
                             HumanConfidenceClient(LICENCE).endpoint)
        with mock.patch.dict(os.environ):
            os.environ.pop("_51DEGREES_CLOUD_ENDPOINT", None)
            self.assertEqual(DEFAULT_ENDPOINT,
                             HumanConfidenceClient(LICENCE).endpoint)

    def test_a_license_key_is_required(self):
        for license_key in (None, "", "  "):
            with self.subTest(license_key=license_key):
                with self.assertRaises(ValueError):
                    HumanConfidenceClient(license_key)

    def test_the_license_key_is_named_license_key(self):
        client = HumanConfidenceClient(
            license_key=LICENCE, endpoint="https://hc.example/api/v4")
        self.assertEqual("https://hc.example/api/v4/", client.endpoint)
        with self.assertRaises(TypeError):
            HumanConfidenceClient(licence_key=LICENCE)

    def test_the_source_values(self):
        self.assertEqual(["Passive", "Active"],
                         [member.value for member in HumanConfidenceSource])

    def test_an_error_of_the_callers_transport_has_no_value_in_its_message(
            self):
        async def send(request):
            raise own

        text = "cannot send " + " ".join(SECRETS)
        own = OSError(5, text)
        own.sent = text
        own.__cause__ = cause = ValueError("no route")
        client = HumanConfidenceClient(LICENCE, transport=send)
        with self.assertRaises(OSError) as raised:
            run(client.redeem(SEALED, TRANSACTION))
        self.assertIs(own, raised.exception)
        self.assertEqual(
            (5, "cannot send (hidden) (hidden) (hidden)"), own.args)
        self.assertEqual(
            "[Errno 5] cannot send (hidden) (hidden) (hidden)", str(own))
        self.assertEqual(text, own.sent)
        self.assertIs(cause, own.__cause__)


if __name__ == "__main__":
    unittest.main()
