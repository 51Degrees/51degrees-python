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

"""The request leaves out the evidence the specification lists, compared
without regard to letter case, and carries the rest. See
https://github.com/51Degrees/specifications/blob/3e83bc71b118402bc37299dd5de10366f23b1d05/pipeline-specification/pipeline-elements/cloud-request-engine.md#processing"""

import json
import unittest
import warnings

from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.constants import Constants as CoreConstants
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_core.web import webevidence
from flask import Flask, request
from requests import Response


def reply(body):
    response = Response()
    response.status_code = 200
    response._content = json.dumps(body).encode("utf-8")
    return response


class StandIn(object):
    """Answers discovery with the accepted evidence given, and keeps the
    body of each data request."""

    def __init__(self, evidence_keys):
        self.evidence_keys = evidence_keys
        self.data_requests = []

    def request(self, type, url, content, origin):
        if "accessibleProperties" in url:
            return reply({"Products": {}})
        if url.endswith("evidencekeys"):
            return reply(self.evidence_keys)
        self.data_requests.append(dict(content or {}))
        return reply({"device": {"ismobile": True}})


class Accepting(FlowElement):
    """Accepts the keys it is given, and does nothing."""

    def __init__(self, *keys):
        super(Accepting, self).__init__()
        self.datakey = "accepting"
        self.keys = list(keys)

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter(self.keys)

    def process_internal(self, flowdata):
        pass


class EvidenceLeftOutTests(unittest.TestCase):

    def send(self, evidence, accepted=("header.user-agent",), elements=(),
             settings=None):
        """Process evidence through a pipeline whose engine accepts the keys
        given and whose other elements are those given, and give back the
        body of the data request."""

        cloud = StandIn(list(accepted))
        builder = PipelineBuilder(settings or {
            "add_javascript_builder": False,
            "use_setheader_properties": False})
        for element in elements:
            builder.add(element)
        pipeline = builder.add(CloudRequestEngine({
            "resource_key": "resource_key", "http_client": cloud})).build()
        self.addCleanup(pipeline.close)
        data = pipeline.create_flowdata()
        data.evidence.add_from_dict(evidence)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            data.process()
        self.assertEqual(1, len(cloud.data_requests), dict(data.errors))
        return cloud.data_requests[0]

    def assert_sent(self, expected, key, name, accepted=()):
        with self.subTest(key=key, accepted=accepted):
            sent = self.send({"header.user-agent": "ua", key: "value"},
                             ("header.user-agent",) + tuple(accepted))
            self.assertEqual("ua", sent["user-agent"])
            self.assertEqual(expected, sent.get(name) == "value", sent)

    def test_the_cookie_header_is_left_out(self):
        self.assert_sent(False, "header.cookie", "cookie")
        self.assert_sent(False, "Header.COOKIE", "COOKIE")
        self.assert_sent(False, "header.cookie", "cookie", ["header.cookie"])
        self.assert_sent(False, "server.header.cookie", "header.cookie")

    def test_only_51d_cookies_are_sent(self):
        self.assert_sent(False, "cookie.session", "session")
        self.assert_sent(False, "Cookie.session", "session")
        self.assert_sent(
            False, "cookie.session", "session", ["cookie.session"])
        self.assert_sent(True, "cookie.51D_ProfileIds", "51D_ProfileIds")
        self.assert_sent(True, "COOKIE.51d_bt7", "51d_bt7")

    def test_the_path_and_the_query_string_are_left_out(self):
        for name in ("request-path", "request-query"):
            self.assert_sent(False, "server." + name, name)
            self.assert_sent(
                False, "server." + name, name, ["server." + name])
            self.assert_sent(False, "query." + name, name, ["query." + name])
            self.assert_sent(False, name, name)
            self.assert_sent(False, "Server." + name.upper(), name.upper())
            self.assert_sent(True, "header.my-" + name, "my-" + name)
        self.assert_sent(True, "server.request-method", "request-method")

    def test_the_email_and_its_salt_are_sent_only_where_accepted(self):
        for name in ("id.email", "id.salt"):
            for prefix in ("query.", "header.", "server."):
                self.assert_sent(False, prefix + name, name)
                self.assert_sent(True, prefix + name, name, [prefix + name])
            self.assert_sent(False, name, name.partition(".")[2],
                             ["query." + name])
            self.assert_sent(True, name, name.partition(".")[2], [name])
            self.assert_sent(False, "header." + name, name, ["query." + name])
            self.assert_sent(True, "Query." + name.upper(), name.upper(),
                             ["query." + name])
        self.assert_sent(True, "header.id.usage", "id.usage")

    def test_a_parameter_is_sent_where_accepted_or_named_51d(self):
        self.assert_sent(False, "query.password", "password")
        self.assert_sent(False, "Query.password", "password")
        for name in ("client-ip", "ja4", "h2", "session-id", "sequence",
                     "tac", "transaction"):
            self.assert_sent(False, "query." + name, name)
            self.assert_sent(True, "query." + name, name, ["query." + name])
        self.assert_sent(True, "query.tac", "tac", ["query.tac"])
        self.assert_sent(True, "query.51D_BT7", "51D_BT7")

    def test_a_header_the_service_does_not_list_is_sent(self):
        self.assert_sent(True, "header.x-test", "x-test")
        self.assert_sent(True, "session.visits", "visits")

    def test_a_key_any_element_accepts_is_accepted(self):
        sent = self.send(
            {"query.session-id": "s", "query.id.email": "e",
             "query.other": "o"},
            elements=[Accepting("query.session-id", "query.id.email")])
        self.assertEqual("s", sent["session-id"])
        self.assertEqual("e", sent["id.email"])
        self.assertNotIn("other", sent)

    def test_the_javascript_builder_accepts_what_its_specification_lists(
            self):
        """The builder's filter passes every parameter, so that it can send
        them back to the callback, and that does not count here."""

        sent = self.send(
            {"query.fod-js-object-name": "fod", "query.password": "p",
             "query.id.email": "e", "query.51D_BT7": "b"},
            settings={"add_javascript_builder": True})
        self.assertEqual("fod", sent["fod-js-object-name"])
        self.assertEqual("b", sent["51D_BT7"])
        self.assertNotIn("password", sent)
        self.assertNotIn("id.email", sent)

    def test_what_is_never_passed_on_is_left_out(self):
        for key in CoreConstants.EVIDENCE_NEVER_PASSED_ON:
            name = key.partition(".")[2]
            self.assert_sent(False, key, name)
            self.assert_sent(False, key, name, [key])
            self.assert_sent(False, key.upper(), name.upper(), [key])
        self.assert_sent(True, "query.my-host", "my-host", ["query.my-host"])

    def test_the_headers_that_hold_credentials_are_left_out(self):
        for name in ("authorization", "proxy-authorization"):
            key = "header." + name
            self.assert_sent(False, key, name)
            self.assert_sent(False, key, name, [key])
            self.assert_sent(False, key.upper(), name.upper(), [key])
            self.assert_sent(False, "server." + key, key, ["server." + key])
            self.assert_sent(True, "header.x-" + name, "x-" + name)
            with self.subTest(key=key, accepted="another element"):
                self.assertNotIn(name, self.send(
                    {key: "value"}, elements=[Accepting(key)]))

    def test_the_referer_is_sent_without_its_query_string(self):
        page = "https://example.com/a"
        for key, accepted, expected in (
                ("header.referer", (), page),
                ("header.referer", ("header.referer",), page),
                ("Header.REFERER", (), page),
                ("query.referer", ("query.referer",), page + "?q=1?r=2")):
            with self.subTest(key=key, accepted=accepted):
                sent = self.send(
                    {key: page + "?q=1?r=2"},
                    ("header.user-agent",) + accepted)
                self.assertEqual(expected, sent[key.partition(".")[2]])

    def test_only_the_method_of_the_request_line_is_sent(self):
        sent = self.send(
            {"header.request-method": "GET", "server.request-method": "POST"},
            ["header.request-method", "server.request-method"])
        self.assertEqual("POST", sent["request-method"])
        self.assert_sent(False, "Header.Request-Method", "Request-Method",
                         ["header.request-method"])
        self.assert_sent(
            True, "header.x.request-method", "x.request-method")

    def test_how_the_request_arrived_is_sent_only_to_a_service_that_lists_it(
            self):
        for key in ("server.request-scheme", "header.forwarded",
                    "header.x-origin-proto", "header.x-forwarded-proto"):
            name = key.partition(".")[2]
            self.assert_sent(False, key, name)
            self.assert_sent(False, key.upper(), name.upper())
            self.assert_sent(True, key, name, [key])
            with self.subTest(key=key, accepted="another element"):
                self.assertNotIn(name, self.send(
                    {key: "value"}, elements=[Accepting(key)]))

    def test_the_headers_are_sent_whatever_the_parameters_are(self):
        """Each request has parameters or form fields named as a header or a
        part of the request line, which the service lists and an element
        accepts. The service gets what the request itself carried."""

        never = sorted(CoreConstants.EVIDENCE_NEVER_PASSED_ON)
        names = [key.partition(".")[2] for key in never]
        signed = {"Signature": "s", "Signature-Input": "i"}
        fields = {"host": "other.example", "signature": "x",
                  "signature-input": "y"}
        cases = (
            ("GET", {"host": "other.example"}, {}, {}),
            ("GET", {"HOST": "other.example"}, {}, {}),
            ("GET", {"signature": "x"}, {}, {}),
            ("GET", {"signature-input": "y"}, {}, {}),
            ("GET", {"signature-agent": "z"}, {}, {}),
            ("GET", {"protocol": "ftp"}, {}, {}),
            ("GET", fields, {}, signed),
            ("POST", {}, fields, {}),
            ("POST", {"request-method": "GET"}, {}, {}),
            ("POST", {}, {}, {"Request-Method": "GET"}))
        app = Flask(__name__)
        for method, query, form, headers in cases:
            with self.subTest(
                    method=method, query=query, form=form, headers=headers):
                with app.test_request_context(
                        "/page", method=method, query_string=query,
                        data=form, headers=dict(headers, Host="site.example")):
                    evidence = webevidence(request)
                evidence["server.request-method"] = method
                own = Accepting(*never, "header.request-method")
                sent = self.send(
                    evidence, never + ["header.host"], elements=[own])
                expected = {"host": "site.example", "protocol": "http",
                            "request-method": method}
                expected.update(
                    {name.lower(): value for name, value in headers.items()
                     if name != "Request-Method"})
                self.assertEqual(expected, {
                    name.lower(): value for name, value in sent.items()
                    if name.lower() in names})

    def test_an_element_still_gets_its_own_parameter(self):
        seen = []

        class Reading(Accepting):
            def process_internal(self, flowdata):
                seen.append(flowdata.evidence.get("query.host"))

        sent = self.send({"query.host": "h", "header.host": "site.example"},
                         elements=[Reading("query.host")])
        self.assertEqual(["h"], seen)
        self.assertEqual("site.example", sent["host"])

    def test_a_key_left_out_takes_no_precedence(self):
        sent = self.send({
            "query.x-test": "parameter", "header.x-test": "header",
            "cookie.other": "cookie", "server.other": "server"})
        self.assertEqual("header", sent["x-test"])
        self.assertEqual("server", sent["other"])

    def test_the_request_made_for_a_web_request(self):
        """A web request posting a form, through a pipeline with the elements
        the builder adds, and with the live service's keys for the request
        line, gives a request with none of what is left out."""

        app = Flask(__name__)
        with app.test_request_context(
                "/account/name?password=p&51D_BT7=b&user-agent=q",
                method="POST", data={"posted": "f", "51D_Posted": "g"},
                headers={"Cookie": "session=s; 51D_ProfileIds=1",
                         "X-Test": "a header"}):
            evidence = webevidence(request)
        sent = self.send(evidence, (
            "header.user-agent", "query.user-agent", "server.request-method",
            "server.request-path", "server.request-query"),
            settings={"add_javascript_builder": True})
        self.assertEqual("b", sent["51D_BT7"])
        self.assertEqual("g", sent["51D_Posted"])
        self.assertEqual("1", sent["51D_ProfileIds"])
        self.assertEqual("1", str(sent["sequence"]))
        self.assertTrue(sent["session-id"])
        self.assertEqual("q", sent["user-agent"])
        self.assertEqual("a header", sent["x-test"])
        for name in ("cookie", "session", "password", "posted",
                     "request-path", "request-query"):
            self.assertNotIn(name, sent)


if __name__ == "__main__":
    unittest.main()
