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
How the usage sharing element writes an Evidence value that was changed, as
the Processing section of the usage sharing element specification says,
including its invalid character and length rules.
"""

import re
import unittest
import xml.etree.ElementTree as ElementTree
from unittest import mock

from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines_fiftyone import share_usage
from fiftyone_pipeline_engines_fiftyone.share_usage import (
    SHARE_USAGE_MAX_EVIDENCE_LENGTH, ShareUsage, ShareUsageData)

BS = chr(92)


class ShareUsageRecordTests(unittest.TestCase):

    def record(self, value, key="header.user-agent", session_id="session",
               client_ip=""):
        element = ShareUsage(requested_package_size=1000)
        self.addCleanup(element.close)
        element.constant_xml = "<Version>test</Version>"
        data = ShareUsageData()
        data.session_id = session_id
        data.client_ip = client_ip
        data.sequence = 1
        data.try_add(key, value)
        element.add_to_share_usage(data)
        return element.share_data[0]

    def test_session_id_is_written_so_the_record_parses(self):
        session_id = 'a<b&c"d' + chr(0x1f)
        device = ElementTree.fromstring(
            self.record("Mozilla/5.0", session_id=session_id))
        session = device.find("SessionId")
        self.assertEqual('a<b&c"d' + BS + "x001f", session.text)
        # The escaped and truncated attributes are for Evidence entries,
        # and the record gives these elements none.
        self.assertEqual({}, session.attrib)

    def test_client_ip_is_written_so_the_record_parses(self):
        device = ElementTree.fromstring(
            self.record("Mozilla/5.0", client_ip="203.0.113.5<&"))
        self.assertEqual("203.0.113.5<&", device.find("ClientIP").text)
        self.assertEqual({}, device.find("ClientIP").attrib)

    def test_a_long_session_id_is_cut_without_an_attribute(self):
        device = ElementTree.fromstring(
            self.record("Mozilla/5.0", session_id="s" * 10001))
        self.assertEqual("s" * 10000, device.find("SessionId").text)
        self.assertEqual({}, device.find("SessionId").attrib)

    def test_name_attribute_is_written_so_the_record_parses(self):
        device = ElementTree.fromstring(
            self.record("a value", key='query.a"b<c&d'))
        self.assertEqual('a"b<c&d', device.find("query").get("Name"))
        self.assertEqual("a value", device.find("query").text)

    def test_entry_whose_element_name_is_not_an_xml_name_is_left_out(self):
        for key in ("a<b.field", "a b.field", "1st.field", "<bare>"):
            xml = self.record("a value", key=key)
            device = ElementTree.fromstring(xml)
            self.assertNotIn("a value", xml, key)
            self.assertEqual("session", device.find("SessionId").text, key)

    def test_date_sent_is_utc_to_the_second(self):
        device = ElementTree.fromstring(self.record("Mozilla/5.0"))
        self.assertRegex(
            device.find("DateSent").text,
            re.compile(r"\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\Z"))

    def test_a_whole_message(self):
        """Two records in one message. The first carries the values that do
        not change, and the second leaves them out."""

        # The element looks the address up on a thread of its own, so the
        # lookup has to end while it is replaced.
        with mock.patch.object(
                share_usage, "host_address", lambda: "192.0.2.1"):
            element = ShareUsage(requested_package_size=1000)
            self.addCleanup(element.close)
            self.assertTrue(element._server_ip_found.wait(60))
        element.process_id = "8f1f3a0e-6b1c-4c1e-9d6b-0c6f6f3f7a55"
        with mock.patch.multiple(
                share_usage,
                version=lambda name: "4.6.3",
                fiftyone_packages=lambda elements: [
                    ("fiftyone_pipeline_core", "4.6.3")]), \
                mock.patch.multiple(
                    share_usage.platform,
                    system=lambda: "Linux", release=lambda: "6.8",
                    python_version=lambda: "3.14.0"):
            pipeline = PipelineBuilder({
                "add_javascript_builder": False,
                "use_setheader_properties": False}).add(element).build()
            for number, agent in ((1, "Mozilla/5.0 <&"), (2, "curl/8.0")):
                data = ShareUsageData()
                data.pipeline = pipeline
                data.session_id = "session"
                data.sequence = number
                data.client_ip = "203.0.113.5"
                data.try_add("header.user-agent", agent)
                element.add_to_share_usage(data)
        message = re.sub(
            r"<DateSent>[^<]*</DateSent>",
            "<DateSent>2027-01-04T09:00:00</DateSent>",
            share_usage.devices_message(element.share_data))
        self.assertEqual(
            "<Devices>"
            "<Device>"
            "<ProcessId>8f1f3a0e-6b1c-4c1e-9d6b-0c6f6f3f7a55</ProcessId>"
            "<Version>4.6.3</Version>"
            "<Product>Pipeline</Product>"
            "<FlowElement>fiftyone_pipeline_engines_fiftyone.share_usage"
            ".ShareUsage</FlowElement>"
            '<Package Name="fiftyone_pipeline_core">4.6.3</Package>'
            "<Language>Python</Language>"
            "<LanguageVersion>3.14.0</LanguageVersion>"
            "<ServerIP>192.0.2.1</ServerIP>"
            "<Platform>Linux 6.8</Platform>"
            "<SessionId>session</SessionId>"
            "<Sequence>1</Sequence>"
            "<ClientIP>203.0.113.5</ClientIP>"
            "<DateSent>2027-01-04T09:00:00</DateSent>"
            '<header Name="user-agent">Mozilla/5.0 &lt;&amp;</header>'
            "</Device>"
            "<Device>"
            "<ProcessId>8f1f3a0e-6b1c-4c1e-9d6b-0c6f6f3f7a55</ProcessId>"
            "<SessionId>session</SessionId>"
            "<Sequence>2</Sequence>"
            "<ClientIP>203.0.113.5</ClientIP>"
            "<DateSent>2027-01-04T09:00:00</DateSent>"
            '<header Name="user-agent">curl/8.0</header>'
            "</Device>"
            "</Devices>",
            message)

    def test_registered_to_too_many_pipelines_logs_a_warning(self):
        logged = []

        class Recorder(Logger):
            def log_internal(self, level, log):
                logged.append(level)

        element = ShareUsage(requested_package_size=1000)
        self.addCleanup(element.close)
        pipelines = []
        for _ in range(2):
            builder = PipelineBuilder({"add_javascript_builder": False,
                                       "use_setheader_properties": False})
            builder.add_logger(Recorder("debug"))
            pipelines.append(builder.build())
        element.pipelines = pipelines
        self.assertEqual([], element.get_flow_elements())
        self.assertEqual(["warning", "warning"], logged)

    def test_limit_is_ten_thousand(self):
        self.assertEqual(10000, SHARE_USAGE_MAX_EVIDENCE_LENGTH)

    def test_unchanged_value_has_no_attributes(self):
        xml = self.record("Mozilla/5.0")
        self.assertIn('<header Name="user-agent">Mozilla/5.0</header>', xml)

    def test_invalid_character_is_written_as_hex_and_marked_escaped(self):
        xml = self.record("a" + chr(0x1f) + "b")
        self.assertIn(
            '<header Name="user-agent" escaped="true">a' + BS + 'x001fb</header>',
            xml)

    def test_other_invalid_characters(self):
        for code, text in ((0x0, "0000"), (0x8, "0008"), (0xb, "000b"),
                           (0xc, "000c"), (0xe, "000e"), (0xd800, "d800"),
                           (0xdfff, "dfff"), (0xfffe, "fffe"),
                           (0xffff, "ffff")):
            xml = self.record("x" + chr(code) + "y")
            self.assertIn("x" + BS + "x" + text + "y", xml, hex(code))
            self.assertIn(' escaped="true"', xml, hex(code))

    def test_characters_xml_allows_are_kept(self):
        value = "t" + chr(9) + chr(10) + chr(13) + chr(0x18c) + chr(0xfffd)
        xml = self.record(value)
        self.assertIn(">" + value + "<", xml)
        self.assertNotIn("escaped", xml)

    def test_markup_characters_are_still_entities(self):
        xml = self.record("a&b<c>d\"e'")
        self.assertIn(">a&amp;b&lt;c&gt;d&quot;e&apos;<", xml)
        self.assertNotIn("escaped", xml)

    def test_value_of_the_limit_is_not_truncated(self):
        xml = self.record("a" * 10000)
        self.assertIn(">" + "a" * 10000 + "<", xml)
        self.assertNotIn("truncated", xml)

    def test_longer_value_is_cut_and_marked_truncated(self):
        xml = self.record("a" * 10001)
        self.assertIn(
            ' truncated="true">' + "a" * 10000 + "</header>", xml)

    def test_length_is_counted_before_markup_characters_are_written(self):
        xml = self.record("&" * 10000)
        self.assertNotIn("truncated", xml)

    def test_escapes_do_not_count_towards_the_limit(self):
        xml = self.record(chr(1) + "a" * 9999)
        self.assertIn(' escaped="true"', xml)
        self.assertNotIn("truncated", xml)
        self.assertIn(chr(92) + "x0001" + "a" * 9999 + "<", xml)

    def test_character_outside_the_basic_plane_is_never_split(self):
        emoji = chr(0x1f600)
        xml = self.record("a" * 9999 + emoji + "tail")
        self.assertIn(
            ' truncated="true">' + "a" * 9999 + emoji + "</header>", xml)
        xml = self.record("a" * 9998 + emoji + emoji + "z")
        self.assertIn(
            ' truncated="true">' + "a" * 9998 + emoji + emoji + "</header>",
            xml)
        self.assertNotIn("escaped", xml)

    def test_invalid_character_in_a_long_value_sets_both(self):
        xml = self.record(chr(1) + "a" * 10000)
        self.assertIn(' escaped="true"', xml)
        self.assertIn(' truncated="true"', xml)

    def test_changed_value_is_written_without_cdata_or_bad_schema(self):
        xml = self.record("a" + chr(1) + "b")
        self.assertNotIn("CDATA", xml)
        self.assertNotIn("BadSchema", xml)
        self.assertNotIn("replaced", xml)


if __name__ == "__main__":
    unittest.main()
