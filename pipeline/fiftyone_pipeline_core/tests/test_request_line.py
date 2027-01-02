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

"""The request line the web integration hands over in server.http-request,
being the method, the path and the query string, each exactly as the
request line held them, as web-integration.md lines 100 to 114 ask."""

import unittest

from flask import Flask, request

from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipeline import Pipeline
from fiftyone_pipeline_core.web import webevidence


def view_of(path, **environ):
    """The request view webevidence gives for a request for the path, with
    the WSGI environment values given."""
    app = Flask(__name__)
    with app.test_request_context(path, environ_overrides=environ):
        return webevidence(request)["server.http-request"]


class RequestLineTests(unittest.TestCase):

    def test_all_three_values_are_given(self):
        view = view_of("/page?campaign=a")

        self.assertEqual("GET", view["server.request-method"])
        self.assertEqual("/page", view["server.request-path"])
        self.assertEqual("campaign=a", view["server.request-query"])

    def test_the_query_is_empty_when_there_is_none(self):
        view = view_of("/page")

        self.assertEqual("", view["server.request-query"])

    def test_the_values_are_as_the_request_line_held_them(self):
        view = view_of(
            "/a/b/~user", RAW_URI="/a%2Fb/%7Euser?b=2&a=%20one+two&a=3",
            QUERY_STRING="b=2&a=%20one+two&a=3")

        self.assertEqual("/a%2Fb/%7Euser", view["server.request-path"])
        self.assertEqual(
            "b=2&a=%20one+two&a=3", view["server.request-query"])

    def test_a_fragment_is_not_part_of_the_query(self):
        view = view_of("/page", RAW_URI="/page?a=1#part")

        self.assertEqual("a=1", view["server.request-query"])

    def test_the_query_string_is_taken_whole_with_no_request_line(self):
        # A server that does not say what the request line was gives the
        # query string undecoded, as WSGI does.
        view = view_of(
            "/page?b=2&a=%20one", RAW_URI="", REQUEST_URI="")

        self.assertEqual("b=2&a=%20one", view["server.request-query"])

    def test_the_path_is_left_out_with_no_request_line(self):
        # The path WSGI gives has been decoded, so it is not the one that was
        # sent. The rest of the view is as it is with the request line.
        for path in ("/a%2Fb", "/a%20b", "/a/b"):
            with self.subTest(path=path):
                given = dict(view_of(path + "?c=%20"))
                self.assertEqual(path, given.pop("server.request-path"))
                self.assertEqual(given, dict(view_of(
                    path + "?c=%20", RAW_URI="", REQUEST_URI="")))

    def test_a_target_in_absolute_form_is_read_by_its_parts(self):
        # Each target, with its host, path and query. The path and the query
        # are as they were sent, and an empty path is a slash.
        for target, host, path, query in (
                ("http://a.example/p%2Fq?r=%20", "a.example", "/p%2Fq",
                 "r=%20"),
                ("http://a.example:8080/p?r=1", "a.example:8080", "/p", "r=1"),
                ("http://a.example", "a.example", "/", ""),
                ("http://a.example?r=1", "a.example", "/", "r=1"),
                ("http://[2001:db8::1]:81/p", "[2001:db8::1]:81", "/p", ""),
                ("http://u:p@a.example/p", "a.example", "/p", ""),
                ("HTTP://A.example/p", "A.example", "/p", ""),
                ("http://a.example/p?u=http://b.example/", "a.example", "/p",
                 "u=http://b.example/")):
            for name in ("RAW_URI", "REQUEST_URI"):
                for header in ("a.example", "other.example"):
                    with self.subTest(target=target, name=name, host=header):
                        view = view_of("/", **{
                            "RAW_URI": "", "REQUEST_URI": "",
                            name: target, "HTTP_HOST": header})

                        self.assertEqual(host, view["header.host"])
                        self.assertEqual(path, view["server.request-path"])
                        self.assertEqual(query, view["server.request-query"])

    def test_the_host_is_the_header_for_any_other_target(self):
        for target, path in (
                ("/p", "/p"), ("//a.example/p", "//a.example/p"),
                ("/p?u=http://a.example/", "/p"), ("*", "*"),
                ("file:///p", "/p")):
            with self.subTest(target=target):
                view = view_of(
                    "/", RAW_URI=target, HTTP_HOST="other.example:8080")

                self.assertEqual("other.example:8080", view["header.host"])
                self.assertEqual(path, view["server.request-path"])

    def test_an_http_target_with_no_host_gives_an_empty_one(self):
        for target in ("http:///p", "https:///p", "HTTP:///p",
                       "http://user@/p"):
            with self.subTest(target=target):
                view = view_of(
                    "/", RAW_URI=target, HTTP_HOST="other.example:8080")

                self.assertEqual("", view["header.host"])
                self.assertEqual("/p", view["server.request-path"])

    def test_an_http_target_with_no_authority_gives_an_empty_host(self):
        for target, path, query in (
                ("http:/a", "/a", ""), ("http:a", "a", ""),
                ("HTTP:/a", "/a", ""), ("https:/a?b=%20", "/a", "b=%20"),
                ("http:", "/", ""), ("http://", "/", "")):
            for name in ("RAW_URI", "REQUEST_URI"):
                with self.subTest(target=target, name=name):
                    view = view_of("/", **{
                        "RAW_URI": "", "REQUEST_URI": "", name: target,
                        "HTTP_HOST": "a.example"})

                    self.assertEqual("", view["header.host"])
                    self.assertEqual(path, view["server.request-path"])
                    self.assertEqual(query, view["server.request-query"])

    def test_the_host_is_that_of_the_target_with_no_host_header(self):
        app = Flask(__name__)
        with app.test_request_context(
                "/p", environ_overrides={"RAW_URI": "http://a.example/p"}):
            del request.environ["HTTP_HOST"]
            evidence = webevidence(request)

        self.assertEqual("a.example", evidence["header.host"])
        self.assertEqual(
            "a.example", evidence["server.http-request"]["header.host"])


METHOD, PATH, QUERY = (
    "server.request-method", "server.request-path", "server.request-query")


class AcceptingElement(FlowElement):
    """Accepts the keys given and keeps what the evidence holds for each of
    the request line's keys while it processes."""

    def __init__(self, *keys):
        super(AcceptingElement, self).__init__()
        self.datakey = "accepting"
        self.keys = keys
        self.found = None

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter(list(self.keys))

    def process_internal(self, flowdata):
        self.found = {
            key: flowdata.evidence.get(key) for key in (METHOD, PATH, QUERY)}


class RequestLineEvidenceTests(unittest.TestCase):
    """An element that accepts a part of the request line reads it from
    Evidence, and a part no element accepts is not added."""

    def process(self, keys, added=(), **environ):
        element = AcceptingElement(*keys)
        app = Flask(__name__)
        with app.test_request_context(
                "/page?a=%201", method="PUT", environ_overrides=environ):
            evidence = webevidence(request)
        evidence.update(added)
        flowdata = Pipeline([element]).create_flowdata()
        flowdata.evidence.add_from_dict(evidence)
        flowdata.process()
        self.assertEqual(
            {key: value for key, value in element.found.items()
             if value is not None},
            dict(flowdata.evidence.get_all()))
        return element.found

    def test_the_parts_an_element_accepts_are_evidence(self):
        self.assertEqual(
            {METHOD: "PUT", PATH: "/page", QUERY: "a=%201"},
            self.process((METHOD, PATH, QUERY)))

    def test_a_part_no_element_accepts_is_not_added(self):
        self.assertEqual(
            {METHOD: "PUT", PATH: None, QUERY: None}, self.process((METHOD,)))
        self.assertEqual(
            {METHOD: None, PATH: None, QUERY: None}, self.process(()))

    def test_no_part_is_added_without_the_path(self):
        self.assertEqual(
            {METHOD: None, PATH: None, QUERY: None},
            self.process((METHOD, PATH, QUERY), RAW_URI="", REQUEST_URI=""))

    def test_parts_the_caller_added_are_not_mixed_with_the_request(self):
        self.assertEqual(
            {METHOD: None, PATH: "/own", QUERY: None},
            self.process((METHOD, PATH, QUERY), {PATH: "/own"}))
