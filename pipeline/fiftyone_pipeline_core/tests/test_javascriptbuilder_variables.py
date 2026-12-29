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

import json
import unittest
from unittest import mock

from parameterized import parameterized

from fiftyone_pipeline_core import javascriptbuilder
from fiftyone_pipeline_core.constants import Constants
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder

from .classes.acceptseverykeyelement import AcceptsEveryKeyElement
from .classes.memorylogger import MemoryLogger


class _CapturedAll:
    """Records the variables of every render and renders nothing."""

    def __init__(self):
        self.variables = []

    def render(self, template, variables):
        self.variables.append(dict(variables))
        return ""


def _render_with_hosts(hosts):
    """Renders once for each host given, all through the same element, with
    the host taken from the request's evidence. Returns the variables of
    each render and the errors the pipeline logged."""

    logger = MemoryLogger("error")
    pipeline = PipelineBuilder({"javascript_builder_settings": {
        "minify": False, "endpoint": "/json"}}).add_logger(logger).build()
    captured = _CapturedAll()
    with mock.patch.object(
            javascriptbuilder.chevron, "render", captured.render):
        for host in hosts:
            flowdata = pipeline.create_flowdata()
            flowdata.evidence.add("header.host", host)
            flowdata.process()
    errors = [
        entry["message"] for entry in logger.memory_log
        if entry["level"] == "error"]
    return captured.variables, errors


class _Captured:
    """Records the variables of the last render and renders nothing."""

    def __init__(self):
        self.variables = None

    def render(self, template, variables):
        self.variables = dict(variables)
        return ""


def _render_variables(evidence, settings=None):
    js_settings = {"minify": False, "endpoint": "/json"}
    js_settings.update(settings or {})
    # The parameters carry only the query values an element accepts.
    pipeline = PipelineBuilder(
        {"javascript_builder_settings": js_settings}) \
        .add(AcceptsEveryKeyElement()).build()
    flowdata = pipeline.create_flowdata()
    for key, value in evidence.items():
        flowdata.evidence.add(key, value)
    captured = _Captured()
    with mock.patch.object(
            javascriptbuilder.chevron, "render", captured.render):
        flowdata.process()
    return captured.variables


class JavaScriptBuilderVariablesTests(unittest.TestCase):

    def test_parameters_are_url_encoded(self):
        """The script joins the rendered parameters into its request body
        as they are, so each key and value must already be encoded, as the
        .NET builder does. An unencoded '&' or '=' in a value would split
        it into extra body fields, and a space would not survive."""

        variables = _render_variables({
            "header.host": "example.com",
            "query.mark": "a b&c=d~e",
            "query.x y": "1",
        })

        parameters = json.loads(variables["_parameters"])
        self.assertEqual(
            {"mark": "a+b%26c%3Dd%7Ee", "x+y": "1"}, parameters)

    def test_parameters_are_written_without_spaces(self):
        """The .NET builder writes the parameters object with no spaces
        between the parts, so the rendered script is the same text."""

        variables = _render_variables({
            "header.host": "example.com",
            "query.a": "1",
            "query.b": "2",
        })

        self.assertEqual('{"a":"1","b":"2"}', variables["_parameters"])

    def test_parameters_leave_out_session_id_and_sequence(self):
        """Both are appended by the script itself, after it takes the record
        of a request's inputs."""

        variables = _render_variables({
            "header.host": "example.com",
            "query.session-id": "abc",
            "query.sequence": 1,
            "query.mark": "kept",
        })

        self.assertEqual(
            {"mark": "kept"}, json.loads(variables["_parameters"]))

    def test_parameters_leave_out_the_sealed_human_confidence(self):
        """A sealed result is never in the JavaScript Builder's output, nor
        is the page id it came with."""

        variables = _render_variables({
            "header.host": "example.com",
            "query.humanconfidence": "a-sealed-result",
            "query.HumanConfidencePage": "a-page-id",
            "query.mark": "kept",
        })

        self.assertEqual(
            {"mark": "kept"}, json.loads(variables["_parameters"]))
        self.assertNotIn("a-sealed-result", json.dumps(variables))
        self.assertNotIn("a-page-id", json.dumps(variables))

    def test_parameters_leave_out_what_is_never_passed_on(self):
        """The element accepts every key, and the script still has none of
        these. A longer name is another parameter."""

        evidence = {key: "left-out"
                    for key in Constants.EVIDENCE_NEVER_PASSED_ON}
        evidence.update({"QUERY.Host": "left-out", "query.my-host": "kept"})
        variables = _render_variables(evidence)

        self.assertEqual(
            {"my-host": "kept"}, json.loads(variables["_parameters"]))
        self.assertNotIn("left-out", json.dumps(variables))

    def test_url_carries_no_query_string(self):
        """The callback URL is the protocol, the host and the endpoint and
        nothing more, as in the .NET builder. The query values reach the
        callback in the request body, through the parameters. Adding them to
        the URL as well sent the session id and the sequence twice, and wrote
        header and server values, such as the host and the protocol, into
        the URL as if they were query values."""

        variables = _render_variables({
            "header.host": "example.com",
            "header.protocol": "https",
            "query.session-id": "abc",
            "query.sequence": 1,
            "query.mark": "kept",
        })

        self.assertEqual("https://example.com/json", variables["_url"])
        self.assertTrue(variables["_updateEnabled"])

    def test_url_has_one_slash_between_host_and_endpoint(self):
        """As in the .NET builder, a slash is added where neither the host
        nor the endpoint has one, and one is dropped where both do."""

        without = _render_variables(
            {"header.host": "example.com"}, {"endpoint": "json"})
        both = _render_variables(
            {}, {"host": "example.com/", "endpoint": "/json"})

        self.assertEqual("https://example.com/json", without["_url"])
        self.assertEqual("https://example.com/json", both["_url"])

    def test_parameter_name_holding_a_dot_is_kept_whole(self):
        variables = _render_variables(
            {"header.host": "example.com", "query.a.b": "1"})

        self.assertEqual(
            {"a.b": "1"}, json.loads(variables["_parameters"]))

    def test_url_keeps_a_query_string_given_in_the_endpoint(self):
        """A query string the integrator put in the endpoint setting is
        part of the endpoint and is kept as given."""

        variables = _render_variables(
            {"header.host": "example.com", "query.mark": "kept"},
            {"endpoint": "/json?tenant=1"})

        self.assertEqual(
            "https://example.com/json?tenant=1", variables["_url"])

    def test_refused_url_is_left_out_and_logged_once(self):
        """A host the check refuses gives a script with no callback, and the
        refusal is logged as an error the first time only, whatever the
        requests in between."""

        rendered, errors = _render_with_hosts(
            ["exa mple.com", "exa mple.com", "example.com", "exa mple.com"])

        for i, variables in enumerate(rendered):
            if i == 2:
                self.assertEqual(
                    "https://example.com/json", variables["_url"])
                self.assertTrue(variables["_updateEnabled"])
            else:
                self.assertNotIn("_url", variables)
                self.assertFalse(variables["_updateEnabled"])
        self.assertEqual(1, len(errors), errors)
        self.assertIn("'https://exa mple.com/json'", errors[0])

    @parameterized.expand([
        ("user:secret@example.com", "'https://***@example.com/json'"),
        ("a@b@example.com", "'https://***@example.com/json'"),
        ("u@[::1]:80x", "'https://***@[::1]:80x/json'"),
        ("user:pa/ss@example.com", "'https://***@example.com/json'"),
        ("user:pa?ss@example.com", "'https://***@example.com/json'"),
        ("exa mple.com/a@b", "'https://***@b/json'"),
    ])
    def test_refused_host_is_logged_without_its_user_information(
            self, host, logged):
        """The log never holds what comes before the last '@' of the host
        value. Each host has an element of its own because a refusal is
        logged once per element."""

        rendered, errors = _render_with_hosts([host])

        self.assertNotIn("_url", rendered[0])
        self.assertEqual(1, len(errors), errors)
        self.assertIn(logged, errors[0])
        self.assertNotIn("secret", errors[0])
        self.assertNotIn("'pa", errors[0])
        self.assertNotIn("pa/", errors[0])

    def test_refused_configured_host_is_logged_without_user_information(
            self):
        """A host from the settings is refused and logged the same way."""

        logger = MemoryLogger("error")
        pipeline = PipelineBuilder({"javascript_builder_settings": {
            "minify": False, "endpoint": "/json",
            "host": "user:secret@example.com"}}).add_logger(
                logger).build()
        captured = _CapturedAll()
        with mock.patch.object(
                javascriptbuilder.chevron, "render", captured.render):
            pipeline.create_flowdata().process()
        errors = [
            entry["message"] for entry in logger.memory_log
            if entry["level"] == "error"]

        self.assertNotIn("_url", captured.variables[0])
        self.assertEqual(1, len(errors), errors)
        self.assertIn("'https://***@example.com/json'", errors[0])
        self.assertNotIn("secret", errors[0])

    def test_refused_url_is_logged_on_one_line(self):
        """The URL is quoted and escaped in the log, so a line break in it
        cannot start a new log line."""

        _, errors = _render_with_hosts(["a\nb.com\r\u2028"])

        self.assertEqual(1, len(errors), errors)
        for c in "\n\r\u2028":
            self.assertNotIn(c, errors[0])
        self.assertIn("a\\nb.com\\r\\u2028", errors[0])

    def test_refused_protocol_from_the_request_is_left_out_and_logged_once(
            self):
        """A protocol from the request that is neither http nor https gives
        a script with no callback, and is logged once like any other URL
        that is not valid."""

        logger = MemoryLogger("error")
        pipeline = PipelineBuilder({"javascript_builder_settings": {
            "minify": False, "endpoint": "/json"}}).add_logger(logger).build()
        captured = _CapturedAll()
        with mock.patch.object(
                javascriptbuilder.chevron, "render", captured.render):
            for _ in range(2):
                flowdata = pipeline.create_flowdata()
                flowdata.evidence.add("header.host", "example.com")
                flowdata.evidence.add("header.protocol", "ftp")
                flowdata.process()
        errors = [
            entry["message"] for entry in logger.memory_log
            if entry["level"] == "error"]

        for variables in captured.variables:
            self.assertNotIn("_url", variables)
            self.assertFalse(variables["_updateEnabled"])
        self.assertEqual(1, len(errors), errors)
        self.assertIn("'ftp://example.com/json'", errors[0])

    def test_blank_host_gives_no_callback_and_is_not_logged(self):
        """A host made only of whitespace is not set, so the script has no
        callback and nothing is logged."""

        rendered, errors = _render_with_hosts(["  "])

        self.assertNotIn("_url", rendered[0])
        self.assertFalse(rendered[0]["_updateEnabled"])
        self.assertEqual([], errors)

    def test_host_from_the_request_is_written_as_checked(self):
        """A host from the request reaches the script as the check writes
        it, in lower case and with anything that could end the string the
        script holds it in percent-encoded."""

        rendered, _ = _render_with_hosts(["EXAMPLE.com/');alert(1);//"])

        self.assertEqual(
            "https://example.com/%27);alert(1);//json", rendered[0]["_url"])


class JavaScriptBuilderProtocolSettingTests(unittest.TestCase):

    @parameterized.expand([
        ("ftp",), ("ws",), ("javascript",), ("https ",), ("http\u017f",),
    ])
    def test_invalid_configured_protocol_is_refused(self, protocol):
        """A protocol in the settings is used for every request, so one the
        script cannot send its request with is refused when the builder is
        created."""

        with self.assertRaises(ValueError):
            javascriptbuilder.JavascriptBuilderElement({"protocol": protocol})

    @parameterized.expand([("http",), ("https",), ("HTTPS",)])
    def test_valid_configured_protocol_is_accepted(self, protocol):
        element = javascriptbuilder.JavascriptBuilderElement(
            {"protocol": protocol})
        self.assertEqual(protocol, element.settings["_protocol"])


if __name__ == "__main__":
    unittest.main()
