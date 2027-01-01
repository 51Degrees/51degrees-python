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


"""The page's script carries the query values an element in the pipeline
accepts, and each round of the page still brings the server the browser test
answers, the 51D_ values and the Human Confidence values the page posts. See
https://github.com/51Degrees/specifications/blob/3e83bc71b118402bc37299dd5de10366f23b1d05/pipeline-specification/pipeline-elements/javascript-builder.md#process
"""

import json
import re
import unittest
import urllib.parse
import warnings
from unittest import mock

import requests
from requests import Response

from fiftyone_pipeline_cloudrequestengine.cloudrequestengine import \
    CloudRequestEngine
from fiftyone_pipeline_cloudrequestengine.humanconfidence import \
    HumanConfidenceTransactions
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.flowelement import FlowElement
from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

from . import test_server_route_pass_through as route

API = "https://cloud.example.test/api/v4/"
SEALED = "a-made-up-sealed-value"
PARAMETERS = re.compile(
    r"var renderedParameters = function\(\) \{ return (\{.*\}); \};")
# What a server knows of the visitor, given in the script's address.
SUPPLIED = {"client-ip": route.VISITOR_IP, "ja4": route.VISITOR_JA4,
            "h2": route.VISITOR_H2}


def script_parameters(text):
    """The parameters a served script holds, as the values of the form body
    it posts. The script encodes nothing again."""
    return {
        urllib.parse.unquote_plus(name): urllib.parse.unquote_plus(value)
        for name, value in json.loads(
            PARAMETERS.search(text).group(1)).items()}


class StandIn:
    """Answers discovery, listing the keys below, and keeps the body of each
    data request."""

    EVIDENCE_KEYS = [
        "header.user-agent", "query.user-agent", "query.client-ip",
        "query.ja4", "query.h2", "query.humanconfidence",
        "query.transaction"]

    def __init__(self):
        self.data_requests = []
        # Fails the request for the evidence keys.
        self.down = False

    def request(self, type, url, content, origin):
        if "accessibleProperties" in url:
            answer = {"Products": {}}
        elif url.endswith("evidencekeys"):
            if self.down:
                raise requests.exceptions.ConnectionError(
                    "The stand-in service did not answer")
            answer = self.EVIDENCE_KEYS
        else:
            self.data_requests.append(dict(content or {}))
            answer = {"device": {}}
        response = mock.Mock(spec=Response)
        response.status_code = 200
        response.text = json.dumps(answer)
        response.content = response.text.encode("utf-8")
        response.json = lambda: answer
        response.headers = {}
        response.url = url
        return response


class AcceptsMark(FlowElement):
    """Accepts query.mark, and does nothing."""

    def __init__(self):
        super(AcceptsMark, self).__init__()
        self.datakey = "acceptsmark"

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter(["query.mark"])

    def process_internal(self, flowdata):
        pass


class Recording(Logger):
    """Keeps the warnings and the errors logged."""

    def __init__(self):
        super(Recording, self).__init__("warning")
        self.logged = []

    def log_internal(self, level, log):
        self.logged.append((level, log["message"]))


class ScriptParametersTests(unittest.TestCase):

    def test_the_page_keeps_its_values_on_every_round(self):
        cloud = StandIn()
        transactions = HumanConfidenceTransactions()
        client = route.make_app(CloudRequestEngine({
            "resource_key": "resource_key", "license_key": "TESTLICENSEKEY",
            "cloud_endpoint": API, "http_client": cloud,
            "human_confidence_transactions": transactions}), False)
        page = transactions.issue()
        transaction = urllib.parse.parse_qs(urllib.parse.urlparse(
            page.script_url(API, "resource_key")).query)["transaction"][0]
        agent = {"User-Agent": route.CHROME}

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            script = client.get(
                "/51Degrees.core.js?" + urllib.parse.urlencode(dict(
                    SUPPLIED, field="left-out",
                    **{"51D_field": "a-51d-value"})),
                headers=agent)
        text = script.get_data(as_text=True)
        self.assertNotIn("left-out", text)
        parameters = script_parameters(text)
        expected = dict(SUPPLIED, **{"51D_field": "a-51d-value"})
        self.assertEqual(expected, parameters)
        session_id = route.SESSION_ID.search(text).group(1)

        # The script posts its parameters, the answers it has stored, the
        # values the page gives it, and the session id and sequence. The page
        # gives the sealed result once.
        client.set_cookie(route.COOKIE_NAME, route.COOKIE_VALUE)
        for number in (1, 2, 3):
            form = dict(parameters)
            form[route.ANSWER_NAME] = route.ANSWER_VALUE
            form["session-id"] = session_id
            form["sequence"] = str(number)
            if number == 2:
                form["humanconfidence"] = SEALED
                form["humanconfidencepage"] = page.id
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                answer = client.post("/json", headers=agent, data=form)
            self.assertEqual(200, answer.status_code)
            self.assertEqual(number + 1, len(cloud.data_requests))
            sent = cloud.data_requests[-1]
            for name, value in expected.items():
                self.assertEqual(value, sent.get(name), name)
            self.assertEqual(route.ANSWER_VALUE, sent[route.ANSWER_NAME])
            self.assertEqual(route.COOKIE_VALUE, sent[route.COOKIE_NAME])
            self.assertEqual(session_id, sent["session-id"])
            self.assertEqual(number + 1, int(sent["sequence"]))
            self.assertEqual(
                SEALED if number == 2 else None, sent.get("humanconfidence"))
            self.assertEqual(
                transaction if number == 2 else None, sent.get("transaction"))
            self.assertNotIn("humanconfidencepage", sent)

    def test_a_script_made_before_the_list_is_known_holds_no_listed_value(
            self):
        """Until the keys the cloud service lists are known, no element
        accepts the values that only that list names, so a script made then
        holds none of them, and one warning says so. The builder's own keys
        and those another element accepts are still parameters. A script
        made once the list is known holds them all."""
        cloud = StandIn()
        cloud.down = True
        logger = Recording()
        others = {"fod-js-object-name": "named", "mark": "kept"}

        def script():
            flowdata = pipeline.create_flowdata()
            flowdata.evidence.add("header.user-agent", route.CHROME)
            for name, value in dict(
                    SUPPLIED, field="left-out", **others).items():
                flowdata.evidence.add("query." + name, value)
            flowdata.process()
            return flowdata.javascriptbuilder.javascript

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            pipeline = PipelineBuilder({
                "javascript_builder_settings": {
                    "endpoint": "/json", "minify": False},
                "suppress_process_exceptions": True,
            }).add(CloudRequestEngine({
                "resource_key": "resource_key", "cloud_endpoint": API,
                "http_client": cloud})).add(AcceptsMark()) \
                .add_logger(logger).build()
            self.addCleanup(pipeline.close)
            # The build logs that the engine could not get its lists.
            del logger.logged[:]
            first = script()
            logged = [message for level, message in logger.logged
                      if level == "warning"]
            # The next request fetches the list, and the one after it finds
            # it known.
            cloud.down = False
            script()
            del logger.logged[:]
            later = script()
        self.assertEqual(others, script_parameters(first))
        self.assertEqual([
            "The evidence accepted by cloud could not be read, so the "
            "JavaScript has no parameters that only it accepts."], logged)
        self.assertEqual(
            dict(SUPPLIED, **others), script_parameters(later))
        self.assertEqual([], logger.logged)


if __name__ == "__main__":
    unittest.main()
