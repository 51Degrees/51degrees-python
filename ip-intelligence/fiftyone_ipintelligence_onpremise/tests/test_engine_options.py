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

"""The options an engine is built with. temp_directory is the folder for the
temporary copies of the data file, verify_if_modified_since decides whether an
update sends the date of the data in use, and a name the engine doesn't know
is logged."""

import functools
import http.server
import inspect
import os
import re
import shutil
import tempfile
import threading
import unittest

from fiftyone_pipeline_core.logger import Logger
from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines.datafile_update_service import \
    DataFileUpdateService
from fiftyone_ipintelligence_onpremise.ipintelligence_onpremise import \
    IpIntelligenceOnPremise
from fiftyone_ipintelligence_onpremise.ipintelligence_onpremise_pipelinebuilder import \
    IpIntelligenceOnPremisePipelineBuilder

from .constants import TestConstants

data_file = TestConstants.get_asn_data_file_path()


class ListLogger(Logger):
    """Keeps the messages logged."""

    def __init__(self):
        super().__init__("warning")
        self.messages = []

    def log_internal(self, level, log):
        self.messages.append((level, log["message"]))


class StandIn(http.server.BaseHTTPRequestHandler):
    """Stands in for the data update service. It records each request's
    If-Modified-Since header and answers that there is nothing newer."""

    def __init__(self, sent, *args):
        self.sent = sent
        super().__init__(*args)

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.sent.append(self.headers.get("If-Modified-Since"))
        self.send_response(304)
        self.end_headers()


class EngineOptionsTests(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.path = os.path.join(self.folder, "data.ipi")
        shutil.copyfile(data_file, self.path)
        self.logger = ListLogger()

    def build(self, **options):
        element = IpIntelligenceOnPremise(data_file_path=self.path, **options)
        pipeline = PipelineBuilder({"add_javascript_builder": False}).add(
            element).add_logger(self.logger).build()
        self.addCleanup(pipeline.close)
        return element

    def folder_of_the_copy(self, element):
        copy = element.engine.getDataFileTempPath()
        self.assertTrue(os.path.isfile(copy), copy)
        return os.path.realpath(os.path.dirname(copy))

    def test_the_temporary_copy_is_in_the_folder_given(self):
        folder = os.path.join(self.folder, "copies")
        os.mkdir(folder)
        element = self.build(temp_directory=folder)
        self.assertEqual(
            os.path.realpath(folder), self.folder_of_the_copy(element))
        self.assertEqual(folder, element.data_file.temp_directory)

    def test_with_no_folder_the_copy_is_in_the_working_directory(self):
        element = self.build()
        self.assertEqual(
            os.path.realpath(os.getcwd()), self.folder_of_the_copy(element))
        self.assertEqual(
            tempfile.gettempdir(), element.data_file.temp_directory)

    def test_a_folder_that_is_not_there_is_refused(self):
        folder = os.path.join(self.folder, "not-there")
        with self.assertRaises(Exception) as raised:
            self.build(temp_directory=folder)
        self.assertEqual(
            "There is no folder at " + folder, str(raised.exception))

    def date_sent(self, **options):
        sent = []
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(StandIn, sent))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        element = self.build(
            data_update_url="http://127.0.0.1:%d/data" %
            server.server_address[1], **options)
        DataFileUpdateService().update_data_file(element.data_file)
        self.assertEqual(1, len(sent))
        return sent[0]

    def test_an_update_sends_the_date_of_the_data_in_use(self):
        self.assertIsNotNone(self.date_sent())

    def test_an_update_sends_no_date_when_that_is_off(self):
        self.assertIsNone(self.date_sent(verify_if_modified_since=False))

    def test_a_name_the_engine_does_not_know_is_logged(self):
        self.build(create_temp_copy=False, a_made_up_option=1)
        self.assertEqual(
            [("warning",
              "The on-premise IP intelligence engine has no option named " + name +
              ", so it does nothing.")
             for name in ("a_made_up_option", "create_temp_copy")],
            self.logger.messages)

    def test_the_names_the_pipeline_builder_takes_are_not_logged(self):
        builder = IpIntelligenceOnPremisePipelineBuilder(
            {"javascript_builder_settings": {"minify": False}},
            usage_sharing=False, data_file_path=self.path,
            verify_md5=True, suppress_process_exceptions=True,
            a_made_up_option=1)
        builder.add_logger(self.logger)
        self.addCleanup(builder.build().close)
        self.assertEqual(
            ["a_made_up_option"],
            [re.search(r"named (\w+)", message).group(1)
             for _, message in self.logger.messages])

    def test_every_name_the_pipeline_builder_reads_is_listed(self):
        from fiftyone_ipintelligence_onpremise.constants import PIPELINE_OPTIONS
        read = re.findall(
            r'settings(?:\[|\.get\(\s*)"(\w+)"',
            inspect.getsource(PipelineBuilder.__init__))
        self.assertIn("add_javascript_builder", read)
        self.assertEqual(set(), set(read) - set(PIPELINE_OPTIONS))


if __name__ == "__main__":
    unittest.main()
