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

"""An engine built from the bytes of a data file, with the data argument and
no path, gives results, and takes new data from the data update service as an
engine built from a file does. The free Lite data file is read into
memory for each test."""

import functools
import http.server
import struct
import threading
import unittest

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines.datafile_update_service import \
    DataFileUpdateService, UpdateStatus
from fiftyone_devicedetection_onpremise.DeviceDetectionHashEngineModule import \
    EngineHashSwig
from fiftyone_devicedetection_onpremise.devicedetection_onpremise import \
    DeviceDetectionOnPremise

data_file = "../../cxx/data/device-detection/51Degrees-LiteV4.1.hash"


def read_data():
    """The bytes of the data file, and the same dated a year earlier. The
    header holds the year in two bytes, the month, and the day."""
    with open(data_file, "rb") as file:
        newer = file.read()
    published = EngineHashSwig.getPublishedTimeFromFile(data_file)
    year, month, day = (
        published.getYear(), published.getMonth(), published.getDay())
    place = newer[:512].index(struct.pack("<hBB", year, month, day))
    older = bytearray(newer)
    struct.pack_into("<hBB", older, place, year - 1, month, min(day, 28))
    return newer, bytes(older), year


class StandIn(http.server.BaseHTTPRequestHandler):
    """Stands in for the data update service, and answers with the data."""

    def __init__(self, data, *args):
        self.data = data
        super().__init__(*args)

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.data)))
        self.end_headers()
        self.wfile.write(self.data)


class DataInMemoryTests(unittest.TestCase):

    def setUp(self):
        self.newer, self.older, self.year = read_data()
        self.service = DataFileUpdateService()

    def build(self, data, **options):
        self.element = DeviceDetectionOnPremise(data=data, **options)
        self.pipeline = PipelineBuilder({
            "add_javascript_builder": False,
            "data_file_update_service": self.service
        }).add(self.element).build()
        self.addCleanup(self.pipeline.close)

    def serve(self, data):
        """Starts the stand-in and gives its URL."""
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(StandIn, data))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:%d/data" % server.server_address[1]

    def assertGivesAResult(self, year):
        self.assertEqual(
            year, self.element.engine.getPublishedTime().getYear())
        with self.pipeline.create_flowdata() as flowdata:
            flowdata.evidence.add("header.user-agent",
        "Mozilla/5.0 (iPhone; CPU iPhone OS 11_2 like Mac OS X) "
        "AppleWebKit/604.4.7 (KHTML, like Gecko) Mobile/15C114")
            flowdata.process()
            value = flowdata.device.ismobile
            self.assertTrue(value.has_value())
            self.assertTrue(value.value())

    def test_the_engine_gives_a_result(self):
        self.build(self.newer)
        self.assertGivesAResult(self.year)

    def test_each_performance_profile_gives_a_result(self):
        for profile in ("LowMemory", "MaxPerformance", "Balanced",
                        "BalancedTemp", "HighPerformance"):
            with self.subTest(profile):
                self.build(self.newer, performance_profile=profile)
                self.assertGivesAResult(self.year)

    def test_an_update_from_memory_gives_the_engine_new_data(self):
        self.build(self.older)
        self.assertGivesAResult(self.year - 1)
        self.assertEqual(
            UpdateStatus.AUTO_UPDATE_SUCCESS,
            self.service.update_from_memory(
                self.element.data_file, self.newer))
        self.assertGivesAResult(self.year)

    def test_a_download_gives_the_engine_new_data(self):
        self.build(self.older, data_update_url=self.serve(self.newer))
        self.assertTrue(
            self.service.update_data_file(self.element.data_file))
        self.assertGivesAResult(self.year)

    def test_the_update_on_start_up_gives_the_engine_new_data(self):
        self.build(
            self.older, data_update_url=self.serve(self.newer),
            update_on_start=True)
        self.assertGivesAResult(self.year)

    def test_with_no_url_there_is_nothing_to_update_from(self):
        self.build(self.newer)
        self.assertFalse(
            self.service.update_data_file(self.element.data_file))

    def test_the_file_system_watcher_has_no_file_to_watch(self):
        self.build(self.newer, file_system_watcher=True)
        self.assertFalse(self.element.data_file.file_system_watcher)
        self.assertGivesAResult(self.year)


if __name__ == "__main__":
    unittest.main()
