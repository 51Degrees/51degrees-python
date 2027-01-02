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

"""A programmatic update, which the application asks for itself. The data
update service's update_data_file checks for new data now, and its
update_from_memory is the only way an application hands the engine data it
already has. Both need the engine's data file, so the engine has one whether
or not automatic updates, the update on start-up, or the file system watcher
are on."""

import calendar
import datetime
import functools
import http.server
import os
import shutil
import struct
import tempfile
import threading
import unittest
from email.utils import formatdate
from unittest import mock

import requests

from fiftyone_ipintelligence_onpremise.ipintelligence_datafile import IpIntelligenceDataFile
from fiftyone_pipeline_engines.datafile_update_service import     DataFileUpdateService, UpdateStatus
from fiftyone_ipintelligence_onpremise.IpIntelligenceEngineModule import EngineIpiSwig
from fiftyone_ipintelligence_onpremise.ipintelligence_onpremise_pipelinebuilder import     IpIntelligenceOnPremisePipelineBuilder

from .constants import TestConstants

data_file = TestConstants.get_data_file_path()


@unittest.skipUnless(
    os.path.isfile(data_file),
    "No IP intelligence data file found at '%s'. Run ci/fetch-assets.ps1 "
    "or set the _51DEGREES_IPI_PATH environment variable." % data_file)
class ProgrammaticUpdateTests(unittest.TestCase):
    """!
    An update the application asks for, with no automatic update of any kind.
    """

    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.path = os.path.join(folder, os.path.basename(data_file))
        # The update from memory writes the new data to the data file.
        shutil.copyfile(data_file, self.path)
        self.service = DataFileUpdateService()
        self.pipeline = IpIntelligenceOnPremisePipelineBuilder(
            data_file_path=self.path,
            usage_sharing=False,
            auto_update=False,
            update_on_start=False,
            file_system_watcher=False,
            data_file_update_service=self.service).build()
        self.addCleanup(self.pipeline.close)
        self.element = self.pipeline.get_element("ip")

    def test_the_engine_has_a_data_file_with_no_automatic_update(self):
        kept = self.element.data_file
        self.assertIsNotNone(kept)
        self.assertFalse(kept.auto_update)
        self.assertFalse(kept.update_on_start)
        self.assertFalse(kept.file_system_watcher)
        self.assertTrue(kept.registered)
        # The random part of the polling interval is up to 10 minutes.
        self.assertEqual(600, kept.update_time_maximum_randomisation)

    def test_an_update_from_memory_refreshes_the_engine(self):
        with open(data_file, "rb") as new_data:
            data = new_data.read()
        self.assertEqual(
            UpdateStatus.AUTO_UPDATE_SUCCESS,
            self.service.update_from_memory(self.element.data_file, data))
        with self.pipeline.create_flowdata() as flowdata:
            flowdata.evidence.add("query.client-ip", "8.8.8.8")
            flowdata.process()
            self.assertEqual({}, flowdata.errors)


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


ONE_DAY = datetime.timedelta(days=1)


def date_in(path):
    """The place of the published date in the header of the data file, and
    the date. The header holds the year in two bytes, the month, and the
    day."""
    published = EngineIpiSwig.getPublishedTimeFromFile(path)
    date = (published.getYear(), published.getMonth(), published.getDay())
    with open(path, "rb") as file:
        return file.read(512).index(struct.pack("<hBB", *date)), date


def make_older(path):
    """Dates the data file a year earlier."""
    place, (year, month, day) = date_in(path)
    with open(path, "r+b") as file:
        file.seek(place)
        file.write(struct.pack("<hBB", year - 1, month, min(day, 28)))


@unittest.skipUnless(
    os.path.isfile(data_file),
    "No IP intelligence data file found at '%s'. Run ci/fetch-assets.ps1 "
    "or set the _51DEGREES_IPI_PATH environment variable." % data_file)
class UpdateNowTests(unittest.TestCase):
    """!
    A check for new data the application asks for, with no automatic update
    of any kind and no license key. The engine is built from a copy of the
    data file dated a year earlier.
    """

    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.path = os.path.join(folder, os.path.basename(data_file))
        shutil.copyfile(data_file, self.path)
        self.newer = date_in(self.path)[1]
        make_older(self.path)
        self.older = date_in(self.path)[1]
        self.statuses = []
        self.sent = []

    def build(self, **options):
        self.service = DataFileUpdateService()
        self.service.on_complete(
            lambda status, kept: self.statuses.append(status))
        pipeline = IpIntelligenceOnPremisePipelineBuilder(
            data_file_path=self.path,
            usage_sharing=False,
            data_file_update_service=self.service,
            **dict({"auto_update": False}, **options)).build()
        self.addCleanup(pipeline.close)
        self.element = pipeline.get_element("ip")
        self.assertEqual(self.older, self.date_loaded())

    def serve(self):
        """Starts the stand-in and gives its URL."""
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(StandIn, self.sent))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:%d/data" % server.server_address[1]

    def sent_for(self, date):
        return formatdate(calendar.timegm(date + (0, 0, 0)), usegmt=True)

    def date_loaded(self):
        published = self.element.engine.getPublishedTime()
        return (published.getYear(), published.getMonth(),
                published.getDay())

    def update(self):
        return self.service.update_data_file(self.element.data_file)

    def put_newer_file(self):
        shutil.copyfile(data_file, self.path + ".new")
        os.replace(self.path + ".new", self.path)

    def assertFileInPlaceIsChecked(self):
        with mock.patch.object(requests, "get") as get:
            self.assertFalse(self.update())
            self.assertEqual(self.older, self.date_loaded())
            self.put_newer_file()
            self.assertTrue(self.update())
        get.assert_not_called()
        self.assertEqual(self.newer, self.date_loaded())
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_NOT_NEEDED,
             UpdateStatus.AUTO_UPDATE_SUCCESS], self.statuses)

    def test_with_no_key_the_file_in_place_is_checked(self):
        self.build()
        self.assertFileInPlaceIsChecked()
        self.assertEqual(
            "https://distributor.51degrees.com/api/v2/download?Type=IPIV41"
            "&Download=True",
            self.element.data_file.get_update_url())

    def test_which_urls_need_a_license_key(self):
        needs = functools.partial(IpIntelligenceDataFile._needs_license_key, None)
        url = "https://distributor.51degrees.com/api/v2/download"
        for given in (url, url + "?Type=a", url + "?LicenseKeys=",
                      url.replace("https", "HTTPS"), url.upper(),
                      url.replace(".com", ".com:443"),
                      url.replace("//", "//user@")):
            self.assertTrue(needs(given), given)
        for given in (url + "?licenseKeys=KEY", url + "?a=b&LICENSEKEYS=KEY",
                      url + "/", url.replace("https", "http"),
                      url.replace(".com", ".com:8443"),
                      url.replace(".com", ".com:port"),
                      url.replace(".com", ".com:0"),
                      url.replace(".com", ".com."),
                      "https://[bad/api/v2/download",
                      url.replace(".com", ".com.example.com"),
                      "https://example.com/?from=" + url):
            self.assertFalse(needs(given), given)

    def test_with_no_url_the_file_in_place_is_checked(self):
        for formatter in (True, False):
            with self.subTest(formatter=formatter):
                self.setUp()
                self.build(data_update_url=None,
                           data_update_use_url_formatter=formatter)
                self.assertFileInPlaceIsChecked()

    def test_an_engine_refreshed_from_memory_loads_the_file_in_place(self):
        self.build(download=False)
        self.assertFileInPlaceIsChecked()

    def test_the_date_published_is_none_when_no_data_is_loaded(self):
        self.build()
        kept = self.element.data_file
        self.assertEqual(self.older, kept.get_published_date().timetuple()[:3])
        with self.assertWarnsRegex(
                DeprecationWarning, "Use get_published_date") as warned:
            self.assertEqual(
                kept.get_published_date(), kept.get_date_published())
        self.assertEqual(__file__, warned.filename)
        self.element.close()
        self.assertIsNone(kept.get_published_date())
        with self.assertWarns(DeprecationWarning):
            self.assertIsNotNone(kept.get_date_published())

    def test_an_override_of_the_older_method_is_asked(self):
        self.build()
        kept = self.element.data_file
        kind = type(kept)

        class Older(kind):
            def get_date_published(self):
                return super(Older, self).get_date_published() - ONE_DAY

        loaded = kept.get_published_date()
        kept.__class__ = Older
        with self.assertWarns(DeprecationWarning):
            self.assertEqual(loaded - ONE_DAY, kept.get_published_date())

    def test_the_applications_own_url_needs_no_key(self):
        self.build(data_update_url=self.serve())
        self.put_newer_file()
        self.assertFalse(self.update())
        self.assertEqual([self.sent_for(self.older)], self.sent)
        self.assertEqual(self.older, self.date_loaded())
        self.assertEqual([UpdateStatus.AUTO_UPDATE_NOT_NEEDED], self.statuses)

    def test_the_update_on_start_up_sends_the_date_of_the_file(self):
        self.build(data_update_url=self.serve(), update_on_start=True)
        self.assertEqual([self.sent_for(self.older)], self.sent)


if __name__ == "__main__":
    unittest.main()
