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

"""The scheme webevidence gives, and the headers an element adds to Vary."""

import unittest

from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_core.web import json_response, webevidence
from flask import Flask, request
from werkzeug.middleware.proxy_fix import ProxyFix


class Unlisted(BasicListEvidenceKeyFilter):
    """Accepts two headers and lists one of them."""

    unlisted_vary = ("header.x-second", "header.x-not-accepted")

    def filter_evidence_key(self, key):
        return super(Unlisted, self).filter_evidence_key(key) or \
            key.lower() == "header.x-second"


class UnlistedElement(FlowElement):

    datakey = "unlisted"

    def get_evidence_key_filter(self):
        return Unlisted(["header.x-first"])

    def process_internal(self, flowdata):
        pass


class WebSchemeTests(unittest.TestCase):

    def test_the_scheme_is_that_of_the_connection(self):
        for scheme, other in (("http", "https"), ("https", "http")):
            with Flask(__name__).test_request_context(
                    "/", base_url=scheme + "://example.com",
                    headers={"X-Forwarded-Proto": other,
                             "Forwarded": "proto=" + other}):
                evidence = webevidence(request)
            for source in (evidence, evidence["server.http-request"]):
                self.assertEqual(scheme, source["server.request-scheme"])
                self.assertEqual(scheme, source["header.protocol"])

    def test_the_scheme_is_the_one_the_server_gave_before_proxy_fix(self):
        for scheme, other in (("http", "https"), ("https", "http")):
            app = Flask(__name__)
            app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1)
            seen = []
            app.add_url_rule(
                "/", view_func=lambda: seen.append(webevidence(request)) or "")
            app.test_client().get(
                "/", base_url=scheme + "://example.com",
                headers={"X-Forwarded-Proto": other})
            app.test_client().get("/", base_url=scheme + "://example.com")
            for evidence, protocol in zip(seen, (other, scheme)):
                for source in (evidence, evidence["server.http-request"]):
                    self.assertEqual(scheme, source["server.request-scheme"])
                    self.assertEqual(protocol, source["header.protocol"])
            self.assertEqual(2, len(seen))

    def test_vary_names_an_accepted_header_the_filter_does_not_list(self):
        pipeline = PipelineBuilder(
            {"use_setheader_properties": False}).add(UnlistedElement()).build()
        with Flask(__name__).test_request_context("/json"):
            named = json_response(
                pipeline, request).headers["Vary"].split(", ")
        self.assertIn("X-First", named)
        self.assertIn("X-Second", named)
        self.assertNotIn("X-Not-Accepted", named)
        self.assertNotIn("Cookie", named)

    def test_vary_names_what_the_filter_lists(self):
        class Listed(UnlistedElement):
            def get_evidence_key_filter(self):
                return BasicListEvidenceKeyFilter(["cookie.first"])

        pipeline = PipelineBuilder(
            {"use_setheader_properties": False}).add(Listed()).build()
        with Flask(__name__).test_request_context("/json"):
            named = json_response(
                pipeline, request).headers["Vary"].split(", ")
        self.assertEqual(["Cookie", "Host"], named)


if __name__ == "__main__":
    unittest.main()
