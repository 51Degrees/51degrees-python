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

import datetime
import gzip
import hashlib
import http.server
import json
import os
import random
import shutil
import tempfile
import threading
import traceback
import unittest
from unittest import mock
from urllib.parse import parse_qsl, urlsplit

import requests

from fiftyone_pipeline_core.keymask import mask_licence_keys_in_text
from fiftyone_pipeline_engines import datafile_update_service
from fiftyone_pipeline_engines.datafile_update_service import DataFileUpdateService
from fiftyone_pipeline_engines.datafile_update_service import UpdateStatus

from .test_datafile_update_service import RecordingPipeline
from .test_datafile_update_service import ScheduledCheck

URL = "https://example.com/update"

# An update URL that carries a licence key, which no message may hold in
# full. Only its last four characters may be shown.
KEY = "ABCDEFGHIJKL"
KEYED_URL = "https://example.com/update?licenseKeys=" + KEY + "&Type=HashV41"
MASKED_URL = (
    "https://example.com/update?licenseKeys=********IJKL&Type=HashV41")


class FakeEngine:
    """Stands in for the flow element of a data file."""
    datakey = "fake"


class HttpDataFile:
    """Stands in for a data file that is kept in memory and updated over
    HTTP."""

    def __init__(self, path=None):
        self.flow_element = FakeEngine()
        self.identifier = "fake-data"
        self.update_on_start = False
        self.auto_update = False
        self.file_system_watcher = False
        self.updating = False
        self.verify_if_modified_since = True
        self.verify_md5 = False
        self.decompress = False
        self.download = False
        self.create_temp_copy = False
        self.polling_interval = 30
        self.update_time_maximum_randomisation = 0
        self.data = b"old"
        self.refreshed = []
        self.published = datetime.datetime(2026, 11, 3, 10, 30, 0)
        self.next_update = datetime.datetime(2026, 11, 3, 10, 30, 0)
        self.refresh_error = None
        self.url = URL
        if path is not None:
            self.path = path

    def get_update_url(self):
        return self.url

    def get_date_published(self):
        if isinstance(self.published, Exception):
            raise self.published
        return self.published

    def get_next_update(self):
        return self.next_update

    def refresh(self):
        if self.refresh_error:
            raise self.refresh_error
        self.refreshed.append(self.data)


class FileDataFile(HttpDataFile):
    """Stands in for a data file kept on disk, whose engine reads the file,
    or the data held in memory when download is false, as the on-premise
    data files do."""

    def __init__(self, path):
        super(FileDataFile, self).__init__(path)
        self.download = True

    def refresh(self):
        if self.refresh_error:
            raise self.refresh_error
        if self.download:
            with open(self.path, "rb") as file:
                self.data = file.read()
        self.refreshed.append(self.data)


def response(status, content=b"new"):
    reply = mock.Mock()
    reply.status_code = status
    reply.content = content
    reply.headers = {}
    return reply


# The entry an error from a row of the errors table is logged under, with
# the error, being the row's text and then its cause, after it, as .NET logs
# a DataUpdateException. The text is the one 51degrees-node writes.
CHECK_ERROR = "Error during check for data update. Error detail: "


def write_failed(path):
    """The errors table's warning for data from memory that could not be
    written to the data file at the path, up to the error that caused it."""
    return ("An error occurred when writing to '" + path + "'. The engine "
            "will be updated to use the new data but the file on disk will "
            "still contain old data. Error detail: ")


class UpdateServiceTestCase(unittest.TestCase):

    # The entry logged as an update from memory refreshes the engine.
    ATTEMPT = ("info",
               "Attempting to refresh Engine 'FakeEngine' with new data")

    def setUp(self):
        self.pipeline = RecordingPipeline()
        self.service = DataFileUpdateService(self.pipeline)
        # A refresh that fails is tried again without the pause, so the
        # tests of failures take no longer than the others.
        self.service.REFRESH_RETRY_PAUSE_SECONDS = 0
        self.statuses = []
        self.service.on_complete(
            lambda status, data_file: self.statuses.append(status))
        self.data_file = HttpDataFile()
        self.pending = []

    def get(self, reply):
        """Replaces the HTTP request and keeps the headers it was sent, and
        the URL each request was made to. A list of replies answers one
        request each, in order, and no more requests than it holds."""
        self.sent = []
        self.requested = []

        def fake_get(url, headers=None, **kwargs):
            self.sent.append(headers)
            self.requested.append(url)
            if isinstance(reply, list):
                return reply[len(self.sent) - 1]
            if isinstance(reply, Exception):
                raise reply
            return reply

        patch = mock.patch.object(requests, "get", fake_get)
        patch.start()
        self.addCleanup(patch.stop)

    def hold_timers(self):
        """Replaces the timers, which are kept in self.pending and never run."""
        timer = mock.patch.object(
            threading, "Timer",
            lambda interval, function, args=None: ScheduledCheck(
                self.pending, function, args or []))
        timer.start()
        self.addCleanup(timer.stop)

    def poll(self):
        """Runs the check update polling starts, on its own thread."""
        self.service.async_update_data_file(self.data_file).join()

    def assertCheckFails(self, status, message):
        """Runs a programmatic check that should fail, checks the error it
        raises and that the data file is no longer updating, and returns the
        error."""
        with self.assertRaises(Exception) as caught:
            self.service.update_data_file(self.data_file)
        error = caught.exception
        self.assertIsInstance(
            error, datafile_update_service.DataUpdateException)
        self.assertEqual(message, str(error))
        self.assertEqual(status, error.status)
        self.assertFalse(self.data_file.updating)
        return error

    def assertUpdateFromMemoryFails(self, status, message):
        """Runs an update from memory that should fail, checks the error it
        raises and that the data file is no longer updating, and returns the
        error."""
        with self.assertRaises(Exception) as caught:
            self.service.update_from_memory(self.data_file, b"fresh")
        error = caught.exception
        self.assertIsInstance(
            error, datafile_update_service.DataUpdateException)
        self.assertEqual(message, str(error))
        self.assertEqual(status, error.status)
        self.assertFalse(self.data_file.updating)
        return error

    def assertFailedWriteStillRefreshes(self):
        """Runs an update from memory of a data file kept on disk whose
        write fails, checks that the engine is refreshed from the bytes
        given, that nothing is reported and that the data file is left as it
        was, and returns the detail logged with the warning."""
        before = self.data_file.data
        status = self.service.update_from_memory(self.data_file, b"fresh")
        self.assertEqual(UpdateStatus.AUTO_UPDATE_SUCCESS, status)
        self.assertEqual([b"fresh"], self.data_file.refreshed)
        self.assertEqual([], self.statuses)
        self.assertTrue(self.data_file.download)
        self.assertEqual(before, self.data_file.data)
        self.assertFalse(self.data_file.updating)
        return self.assertWriteFailedWarning()

    def assertWriteFailedWarning(self):
        """Checks that the warning for a failed write, naming the data
        file's path, is logged at warning level before the attempt to
        refresh, and returns the detail of the error that caused it."""
        self.assertEqual(2, len(self.pipeline.logs), self.pipeline.logs)
        level, message = self.pipeline.logs[0]
        self.assertEqual("warning", level)
        warning = write_failed(self.data_file.path)
        self.assertTrue(message.startswith(warning), message)
        self.assertEqual(self.ATTEMPT, self.pipeline.logs[1])
        return message[len(warning):]


# If-Modified-Since is an HTTP date (RFC 9110 section 5.6.7), set to the
# date the data in use was published. The time a file was last changed says
# nothing about the data in it, so it is never sent.
class IfModifiedSinceTests(UpdateServiceTestCase):

    def testPublishedDateIsSentAsHttpDate(self):
        self.get(response(304))
        self.service.update_data_file(self.data_file)
        self.assertEqual(
            "Tue, 03 Nov 2026 10:30:00 GMT",
            self.sent[0]["If-Modified-Since"])

    def testNoHeaderWithoutAPublishedDate(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = os.path.join(folder, "data.dat")
        with open(path, "w") as file:
            file.write("x")
        for published in (None, Exception("no published date")):
            with self.subTest(published=published):
                self.data_file = HttpDataFile(path)
                self.data_file.published = published
                self.get(response(304))
                self.service.update_data_file(self.data_file)
                self.assertEqual([{}], self.sent)

    def testNoHeaderWhenDisabled(self):
        self.data_file.verify_if_modified_since = False
        self.get(response(304))
        self.service.update_data_file(self.data_file)
        self.assertNotIn("If-Modified-Since", self.sent[0])


# Polling does not start until after the time the data update is expected,
# then waits the random offset as well.
class UpdateExpectedTimeTests(UpdateServiceTestCase):

    def setUp(self):
        super(UpdateExpectedTimeTests, self).setUp()
        self.intervals = []
        timer = mock.patch.object(
            threading, "Timer",
            lambda interval, function, args=None: self.record(interval))
        timer.start()
        self.addCleanup(timer.stop)
        randomise = mock.patch.object(random, "randint", lambda a, b: 5)
        randomise.start()
        self.addCleanup(randomise.stop)
        self.data_file.auto_update = True

    def record(self, interval):
        self.intervals.append(interval)
        return ScheduledCheck([], None, [])

    @staticmethod
    def utc_now():
        return datetime.datetime.now(datetime.timezone.utc).replace(
            tzinfo=None)

    def testFirstCheckWaitsUntilExpectedTime(self):
        self.data_file.next_update = (
            self.utc_now() + datetime.timedelta(hours=2))
        self.service.register_data_file(self.data_file)
        self.assertEqual(1, len(self.intervals))
        self.assertAlmostEqual(7200 + 5, self.intervals[0], delta=10)

    def testPollingIntervalIsUsedOnceExpectedTimeHasPassed(self):
        self.data_file.next_update = (
            self.utc_now() - datetime.timedelta(hours=2))
        self.service.register_data_file(self.data_file)
        self.assertEqual([30 * 60 + 5], self.intervals)

    def testPlainDateOfTodayIsNotInTheFuture(self):
        self.data_file.next_update = datetime.date.today()
        self.service.register_data_file(self.data_file)
        self.assertEqual([30 * 60 + 5], self.intervals)


# An update from memory gives its result to its caller and reports nothing to
# the update complete callbacks, as the Reporting each check section of the
# data updates specification says. It returns success, or raises an error
# that is not logged, as the Errors section says. A data file kept on disk
# that cannot be written is logged as a warning, and the engine is still
# refreshed from the data.
class UpdateFromMemoryTests(UpdateServiceTestCase):

    # The errors table's message for a refresh from data held in memory,
    # which an update from memory gives whichever kind of data file it has.
    REFRESH_FAILED = ("An error occurred when applying a data update to "
                      "engine 'FakeEngine'.")

    def file_data_file(self):
        """A data file kept on disk, whose file holds the old data."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = os.path.join(folder, "data.dat")
        with open(path, "wb") as file:
            file.write(b"old")
        return FileDataFile(path)

    def testMemoryDataFileIsRefreshedFromTheBytes(self):
        status = self.service.update_from_memory(self.data_file, b"fresh")
        self.assertEqual(UpdateStatus.AUTO_UPDATE_SUCCESS, status)
        self.assertEqual(b"fresh", self.data_file.data)
        self.assertEqual([b"fresh"], self.data_file.refreshed)
        self.assertEqual([], self.statuses)
        self.assertEqual([self.ATTEMPT], self.pipeline.logs)

    def testAFailedRefreshRaisesAndIsNeitherReportedNorLogged(self):
        cause = ValueError("boom")
        self.data_file.refresh_error = cause
        error = self.assertUpdateFromMemoryFails(
            UpdateStatus.AUTO_UPDATE_REFRESH_FAILED, self.REFRESH_FAILED)
        self.assertIs(cause, error.__cause__)
        # The engine, and so the data file, keep the data they had.
        self.assertEqual(b"old", self.data_file.data)
        self.assertEqual([], self.data_file.refreshed)
        self.assertEqual([], self.statuses)
        self.assertEqual([self.ATTEMPT], self.pipeline.logs)

    def testFileDataFileIsWrittenThenRefreshed(self):
        self.data_file = self.file_data_file()
        status = self.service.update_from_memory(self.data_file, b"fresh")
        self.assertEqual(UpdateStatus.AUTO_UPDATE_SUCCESS, status)
        with open(self.data_file.path, "rb") as file:
            self.assertEqual(b"fresh", file.read())
        self.assertEqual([b"fresh"], self.data_file.refreshed)
        self.assertEqual([], self.statuses)
        self.assertEqual([self.ATTEMPT], self.pipeline.logs)

    def testTheWatcherLeavesAFileTheUpdateWrote(self):
        # The file an update from memory writes is the one it loads, so the
        # file system watcher's next look finds nothing new to load or to
        # report.
        self.data_file = self.file_data_file()
        self.data_file.file_system_watcher = True
        self.hold_timers()
        self.service.register_data_file(self.data_file)
        # Older than any time the update can write the file at, however
        # coarse the clock.
        older = os.stat(self.data_file.path).st_mtime - 10
        os.utime(self.data_file.path, (older, older))
        self.data_file.last_changed_time = older

        self.service.update_from_memory(self.data_file, b"fresh")
        self.service.track_local_data_file_changes(self.data_file)

        self.assertEqual([b"fresh"], self.data_file.refreshed)
        self.assertEqual([], self.statuses)

    def testAFailedRefreshOfAFileDataFileRaisesAndIsNeitherReportedNorLogged(
            self):
        self.data_file = self.file_data_file()
        cause = ValueError("boom")
        self.data_file.refresh_error = cause
        error = self.assertUpdateFromMemoryFails(
            UpdateStatus.AUTO_UPDATE_REFRESH_FAILED, self.REFRESH_FAILED)
        self.assertIs(cause, error.__cause__)
        self.assertEqual(b"old", self.data_file.data)
        self.assertEqual([], self.data_file.refreshed)
        self.assertEqual([], self.statuses)
        self.assertEqual([self.ATTEMPT], self.pipeline.logs)

    def missing_folder_data_file(self):
        """A data file kept on disk at a path that cannot be written,
        because its folder does not exist."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        return FileDataFile(os.path.join(folder, "missing", "data.dat"))

    # Data from memory that cannot be written to the data file still
    # reaches the engine, as the errors table's warning for that row says.
    def testAFailedWriteFromMemoryStillRefreshesTheEngine(self):
        self.data_file = self.missing_folder_data_file()
        with self.assertRaises(OSError) as written:
            with open(self.data_file.path, "wb"):
                pass
        detail = self.assertFailedWriteStillRefreshes()
        self.assertEqual(str(written.exception), detail)
        self.assertFalse(os.path.exists(self.data_file.path))

    # A temporary copy that cannot be written leaves the file on disk as it
    # was, and the engine still has the data.
    def testAFailedTemporaryCopyFromMemoryStillRefreshesTheEngine(self):
        self.data_file = self.file_data_file()
        self.data_file.create_temp_copy = True
        self.data_file.temp_directory = os.path.join(
            os.path.dirname(self.data_file.path), "missing")
        detail = self.assertFailedWriteStillRefreshes()
        # The error names the temporary copy, which is named after the
        # data file.
        self.assertIn(self.data_file.identifier, detail)
        with open(self.data_file.path, "rb") as file:
            self.assertEqual(b"old", file.read())

    # The engine that cannot use the data after a failed write keeps the
    # data it had, and the update raises as any failed refresh does.
    def testAFailedRefreshAfterAFailedWriteRaises(self):
        self.data_file = self.missing_folder_data_file()
        cause = ValueError("boom")
        self.data_file.refresh_error = cause
        error = self.assertUpdateFromMemoryFails(
            UpdateStatus.AUTO_UPDATE_REFRESH_FAILED, self.REFRESH_FAILED)
        self.assertIs(cause, error.__cause__)
        self.assertEqual([], self.data_file.refreshed)
        self.assertEqual([], self.statuses)
        self.assertTrue(self.data_file.download)
        self.assertEqual(b"old", self.data_file.data)
        self.assertWriteFailedWarning()
        self.assertFalse(os.path.exists(self.data_file.path))

    def testUnregisteredDataFileIsLeftAlone(self):
        self.service.unregister_data_file(self.data_file)
        self.service.update_from_memory(self.data_file, b"fresh")
        self.assertEqual([], self.data_file.refreshed)


# A programmatic check reports how it ended to the update complete
# callbacks, and a failure then passes to its caller as an error that is not
# logged, as the Programmatic update and Errors sections of the data updates
# specification say. Update polling logs the same failures, as LoggingTests
# shows.
class ProgrammaticCheckTests(UpdateServiceTestCase):

    def errors(self):
        return [message for level, message in self.pipeline.logs
                if level == "error"]

    def testASuccessfulCheckReturnsTrue(self):
        self.get(response(200))
        self.assertTrue(self.service.update_data_file(self.data_file))
        self.assertEqual([b"new"], self.data_file.refreshed)
        self.assertEqual([UpdateStatus.AUTO_UPDATE_SUCCESS], self.statuses)

    def testACheckThatFindsNothingNewReturnsFalse(self):
        self.get(response(304))
        self.assertFalse(self.service.update_data_file(self.data_file))
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_NOT_NEEDED], self.statuses)

    def testAFailedRefreshRaisesAndIsReportedButNotLogged(self):
        self.get(response(200))
        cause = ValueError("boom")
        self.data_file.refresh_error = cause
        # A refresh after a check names the ten tries made, as the row for
        # a refresh from the data file does.
        error = self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_REFRESH_FAILED,
            "An error occurred when applying a data update to engine "
            "'FakeEngine' after 10 tries.")
        self.assertIs(cause, error.__cause__)
        self.assertEqual([], self.data_file.refreshed)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_REFRESH_FAILED], self.statuses)
        self.assertEqual([], self.errors())

    def testAFailedDownloadRaisesAndIsReportedButNotLogged(self):
        mismatch = response(200)
        mismatch.headers = {"content-md5": "not the hash"}
        mismatch.iter_content = lambda size: [b"new"]
        failures = (
            ("403", response(403),
             UpdateStatus.AUTO_UPDATE_ERR_403_FORBIDDEN,
             "Access denied to data update service at '" + URL +
             "' for engine 'FakeEngine'"),
            ("429", response(429),
             UpdateStatus.AUTO_UPDATE_ERR_429_TOO_MANY_ATTEMPTS,
             "Too many requests to '" + URL + "' for engine 'FakeEngine'"),
            ("500", response(500),
             UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
             "HTTP status code '500' from data update service at '" + URL +
             "' for engine 'FakeEngine'"),
            ("no response", None,
             UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
             "No response from data update service at '" + URL +
             "' for engine 'FakeEngine'"),
            ("connection", requests.ConnectionError("boom"),
             UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
             "Error accessing data update service at '" + URL +
             "' for engine 'FakeEngine'"),
            ("integrity", mismatch,
             UpdateStatus.AUTO_UPDATE_ERR_MD5_VALIDATION_FAILED,
             "Integrity check failed. MD5 hash in HTTP response 'not the "
             "hash' for 'FakeEngine'data update does not match calculated "
             "hash for the downloaded file '" +
             hashlib.md5(b"new").hexdigest() + "'."))
        self.data_file.verify_md5 = True
        for name, reply, status, message in failures:
            with self.subTest(name):
                self.statuses.clear()
                self.pipeline.logs.clear()
                self.get(reply)
                self.assertCheckFails(status, message)
                self.assertEqual([status], self.statuses)
                self.assertEqual([], self.errors())
                self.assertEqual([], self.data_file.refreshed)

    def testAConnectionFailureCarriesTheRequestErrorAsItsCause(self):
        self.get(requests.ConnectionError("boom"))
        error = self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
            "Error accessing data update service at '" + URL +
            "' for engine 'FakeEngine'")
        self.assertIsInstance(error.__cause__, requests.ConnectionError)
        self.assertEqual("boom", str(error.__cause__))

    # Content that cannot be read is any other error, so it carries the last
    # row of the errors table, as it does when update polling logs it.
    def testContentThatCannotBeReadRaisesAsAnyOtherError(self):
        self.data_file.decompress = True
        self.get(response(200, gzip.compress(b"new")[:12]))
        error = self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_UNKNOWN_ERROR,
            "An unhandled error occurred while checking for automatic "
            "updates for engine 'FakeEngine'")
        self.assertIsNotNone(error.__cause__)
        self.assertEqual([], self.data_file.refreshed)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_UNKNOWN_ERROR], self.statuses)
        self.assertEqual([], self.errors())

    # An error with no row of its own is reported with the last row's
    # status, and the error itself passes to the caller.
    def testAnyOtherErrorIsReportedThenRaisedAsItIs(self):
        cause = ValueError("the update URL could not be made")

        def update_url():
            raise cause

        self.data_file.get_update_url = update_url
        with self.assertRaises(ValueError) as caught:
            self.service.update_data_file(self.data_file)
        self.assertIs(cause, caught.exception)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_UNKNOWN_ERROR], self.statuses)
        self.assertEqual([], self.errors())
        self.assertFalse(self.data_file.updating)


# The messages and levels are those of the .NET data update service, which
# the Errors table of the data updates specification follows. Update polling
# logs them, so each check here is a polled one.
class LoggingTests(UpdateServiceTestCase):

    def levels(self):
        return [level for level, message in self.pipeline.logs]

    def testSuccessfulUpdateLogsEachAction(self):
        self.get(response(200))
        self.service.update_data_file(self.data_file)
        self.assertEqual([
            ("info", "Checking for update"),
            ("info",
             "Checking for update from '" + URL + "' for Engine "
             "'FakeEngine'"),
            ("info",
             "Downloaded new data from '" + URL + "' for Engine "
             "'FakeEngine'"),
            ("info",
             "Attempting to refresh Engine 'FakeEngine' with new data"),
        ], self.pipeline.logs)

    def testNotModifiedIsInformationNotWarning(self):
        self.get(response(304))
        self.service.update_data_file(self.data_file)
        self.assertIn(
            ("info",
             "No data newer than Tue, 03 Nov 2026 10:30:00 GMT found at '"
             + URL + "' for Engine 'FakeEngine'"),
            self.pipeline.logs)
        for level in ("warn", "warning", "error"):
            self.assertNotIn(level, self.levels())

    def testTheErrorEntryIsWrittenExactly(self):
        # Written out in full, so a change to any character fails.
        self.get(response(403))
        self.poll()
        self.get(requests.ConnectionError("boom"))
        self.poll()
        errors = [message for level, message in self.pipeline.logs
                  if level == "error"]
        self.assertEqual(
            ["Error during check for data update. Error detail: Access "
             "denied to data update service at "
             "'https://example.com/update' for engine 'FakeEngine'",
             "Error during check for data update. Error detail: Error "
             "accessing data update service at "
             "'https://example.com/update' for engine 'FakeEngine'. "
             "Error detail: boom"],
            errors)

    def testRefusedDownloadIsError(self):
        self.get(response(403))
        self.poll()
        self.assertIn(
            ("error",
             CHECK_ERROR + "Access denied to data update service at '" +
             URL + "' for engine 'FakeEngine'"),
            self.pipeline.logs)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_ERR_403_FORBIDDEN], self.statuses)

    def testTooManyRequestsIsError(self):
        self.get(response(429))
        self.poll()
        self.assertIn(
            ("error",
             CHECK_ERROR + "Too many requests to '" + URL +
             "' for engine 'FakeEngine'"),
            self.pipeline.logs)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_ERR_429_TOO_MANY_ATTEMPTS],
            self.statuses)

    def testAnyOtherStatusNamesTheCode(self):
        self.data_file.auto_update = True
        self.hold_timers()
        self.get(response(500))
        self.poll()
        self.assertIn(
            ("error",
             CHECK_ERROR + "HTTP status code '500' from data update service "
             "at '" + URL + "' for engine 'FakeEngine'"),
            self.pipeline.logs)
        self.assertEqual([UpdateStatus.AUTO_UPDATE_HTTPS_ERR], self.statuses)

    def testConnectionFailureIsError(self):
        self.get(requests.ConnectionError("boom"))
        self.poll()
        self.assertIn(
            ("error",
             CHECK_ERROR + "Error accessing data update service at '" +
             URL + "' for engine 'FakeEngine'. Error detail: boom"),
            self.pipeline.logs)
        self.assertEqual([UpdateStatus.AUTO_UPDATE_HTTPS_ERR], self.statuses)

    def testFailedRefreshIsError(self):
        self.get(response(200))
        self.data_file.refresh_error = Exception("boom")
        self.poll()
        # A refresh after a check names the ten tries made, as the row for
        # a refresh from the data file does.
        self.assertIn(
            ("error",
             CHECK_ERROR + "An error occurred when applying a data update "
             "to engine 'FakeEngine' after 10 tries. Error detail: boom"),
            self.pipeline.logs)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_REFRESH_FAILED], self.statuses)

    def testIntegrityCheckFailureIsError(self):
        reply = response(200)
        reply.headers = {"content-md5": "not the hash"}
        reply.iter_content = lambda size: [b"new"]
        self.get(reply)
        self.data_file.verify_md5 = True
        self.poll()
        errors = [message for level, message in self.pipeline.logs
                  if level == "error"]
        self.assertEqual(1, len(errors), self.pipeline.logs)
        self.assertTrue(errors[0].startswith(
            CHECK_ERROR + "Integrity check failed. MD5 hash in HTTP response "
            "'not the hash' for 'FakeEngine'data update does not match "
            "calculated hash for the downloaded file '"), errors[0])
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_ERR_MD5_VALIDATION_FAILED],
            self.statuses)

    def testUpdateOnStartIsLogged(self):
        self.data_file.update_on_start = True
        self.data_file.updated_on_start = False
        self.get(response(304))
        self.service.register_data_file(self.data_file)
        self.assertIn(("info", "Updating on start-up"), self.pipeline.logs)

    def testFileSystemWatcherIsLogged(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        data_file = HttpDataFile(os.path.join(folder, "data.dat"))
        with open(data_file.path, "w") as file:
            file.write("x")
        data_file.file_system_watcher = True
        self.hold_timers()
        self.service.register_data_file(data_file)
        self.assertIn(
            ("info", "Creating file system watcher"), self.pipeline.logs)


# A data file kept on disk that cannot put the new file in place, and one
# with no temporary file path, carry .NET's message and status. A polled
# check logs the message and reports the status, and a programmatic check
# raises an error that carries both and is not logged. An update from memory
# logs the warning for a failed write, with the error as its detail, and
# still refreshes the engine from the data.
class FileReplacementTests(UpdateServiceTestCase):

    def setUp(self):
        super(FileReplacementTests, self).setUp()
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.path = os.path.join(self.folder, "data.dat")
        with open(self.path, "wb") as file:
            file.write(b"old")
        self.data_file = FileDataFile(self.path)
        self.data_file.create_temp_copy = True
        self.data_file.temp_directory = self.folder

    def fail_move(self):
        move = mock.patch.object(
            shutil, "move",
            mock.Mock(side_effect=OSError("in use")))
        move.start()
        self.addCleanup(move.stop)

    def testFailedCopyNamesThePath(self):
        self.fail_move()
        self.get(response(200, b"fresh"))
        self.poll()
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_NEW_FILE_CANT_RENAME], self.statuses)
        self.assertIn(
            ("error",
             CHECK_ERROR + "An error occurred when copying a data file to "
             "replace the existing one at '" + self.path +
             "'. Error detail: in use"),
            self.pipeline.logs)

    def testFailedCopyOnAProgrammaticCheckRaisesAnErrorNamingThePath(self):
        self.fail_move()
        self.get(response(200, b"fresh"))
        error = self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_NEW_FILE_CANT_RENAME,
            "An error occurred when copying a data file to replace the "
            "existing one at '" + self.path + "'.")
        self.assertEqual("in use", str(error.__cause__))
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_NEW_FILE_CANT_RENAME], self.statuses)
        self.assertEqual(
            [], [log for log in self.pipeline.logs if log[0] == "error"])

    def testFailedCopyFromMemoryStillRefreshesTheEngine(self):
        self.fail_move()
        self.assertEqual("in use", self.assertFailedWriteStillRefreshes())
        with open(self.path, "rb") as file:
            self.assertEqual(b"old", file.read())

    def testNoTemporaryPathIsReported(self):
        self.data_file.temp_directory = None
        self.get(response(200, b"fresh"))
        self.poll()
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_TEMP_PATH_NOT_SET], self.statuses)
        self.assertIn(
            ("error",
             CHECK_ERROR + "The data file '" + self.data_file.identifier +
             "' is checking for updates but does not have a temporary "
             "file path configured."),
            self.pipeline.logs)

    # With no error from the system, the detail is the errors table's
    # message for a data file with no temporary file path.
    def testNoTemporaryPathFromMemoryStillRefreshesTheEngine(self):
        self.data_file.temp_directory = None
        self.assertEqual(
            "The data file '" + self.data_file.identifier + "' is checking "
            "for updates but does not have a temporary file path "
            "configured.",
            self.assertFailedWriteStillRefreshes())
        with open(self.path, "rb") as file:
            self.assertEqual(b"old", file.read())


# A download is written to the data file's path and the engine then reads
# that file, so a write that failed leaves the engine with the data it had
# and the update ends there, as it does in .NET and 51degrees-node.
class DownloadedFileTests(UpdateServiceTestCase):

    def setUp(self):
        super(DownloadedFileTests, self).setUp()
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.path = os.path.join(self.folder, "data.dat")
        with open(self.path, "wb") as file:
            file.write(b"old")
        self.data_file = FileDataFile(self.path)

    def errors(self):
        return [message for level, message in self.pipeline.logs
                if level == "error"]

    def testADownloadedFileIsWrittenAndReadBackByTheEngine(self):
        self.get(response(200, b"new"))
        self.service.update_data_file(self.data_file)
        with open(self.path, "rb") as file:
            self.assertEqual(b"new", file.read())
        self.assertEqual([b"new"], self.data_file.refreshed)
        self.assertEqual([UpdateStatus.AUTO_UPDATE_SUCCESS], self.statuses)

    def testAFailedWriteEndsTheUpdateAndLeavesTheEngineAlone(self):
        self.data_file = FileDataFile(
            os.path.join(self.folder, "missing", "data.dat"))
        self.get(response(200, b"new"))
        self.poll()
        self.assertEqual([], self.data_file.refreshed)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_NEW_FILE_CANT_RENAME], self.statuses)
        self.assertTrue(
            [message for message in self.errors()
             if message.startswith(
                 CHECK_ERROR + "An error occurred when copying a data file "
                 "to replace the existing one at '" +
                 self.data_file.path + "'.")],
            self.pipeline.logs)

    def testAFailedTemporaryCopyIsAnyOtherError(self):
        self.data_file.create_temp_copy = True
        self.data_file.temp_directory = os.path.join(self.folder, "missing")
        self.get(response(200, b"new"))
        self.poll()
        self.assertEqual([], self.data_file.refreshed)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_UNKNOWN_ERROR], self.statuses)
        self.assertTrue(
            [message for message in self.errors()
             if message.startswith(
                 "An unhandled error occurred while checking for automatic "
                 "updates for engine 'FakeEngine'.")],
            self.pipeline.logs)
        with open(self.path, "rb") as file:
            self.assertEqual(b"old", file.read())


# Every check is reported to the update complete callbacks once it ends, and
# a check that needed no update is reported as not needed, as the Reporting
# each check section says and as .NET does. The watcher's checks are the
# changes it finds, as they are in .NET and 51degrees-node, so a look that
# finds the file untouched is not a check and is not reported.
class ReportingEachCheckTests(UpdateServiceTestCase):

    def testNotModifiedIsReportedAsNotNeeded(self):
        self.get(response(304))
        self.service.update_data_file(self.data_file)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_NOT_NEEDED], self.statuses)

    # A watched file nobody has written to is not an event, so the watcher
    # reports nothing, as the watchers of .NET and 51degrees-node do. Both
    # are told by the operating system, where this one looks every ten
    # seconds, so reporting each look would tell every callback that no
    # update was needed six times a minute for ever.
    def testAnUnchangedWatchedFileIsNotReported(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = os.path.join(folder, "data.dat")
        with open(path, "w") as file:
            file.write("x")
        data_file = HttpDataFile(path)
        data_file.last_changed_time = os.stat(path).st_mtime
        data_file.registered = True
        self.hold_timers()
        self.service.track_local_data_file_changes(data_file)
        self.service.track_local_data_file_changes(data_file)
        self.assertEqual([], self.statuses)
        self.assertEqual([], self.pipeline.logs)

    def testAWatcherEventWhilstUpdatingIsReportedAsInProgress(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = os.path.join(folder, "data.dat")
        with open(path, "w") as file:
            file.write("x")
        data_file = HttpDataFile(path)
        data_file.last_changed_time = os.stat(path).st_mtime - 10
        data_file.registered = True
        data_file.updating = True
        self.hold_timers()
        self.service.track_local_data_file_changes(data_file)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_IN_PROGRESS], self.statuses)


# No message holds a licence key in full, as the Logging section of the data
# updates specification and the License keys section of logging.md say.
# A callback that raises stops the callbacks after it, as data-updates.md
# says. On update polling its error is logged with .NET's message for any
# other error, with the error the callback raised attached, and on a
# programmatic check the error passes to the caller. Polling carries on.
class CallbackTests(UpdateServiceTestCase):

    # The error the callback raised is attached, as the errors table asks
    # and as .NET, Node.js and Go each write it.
    UNHANDLED = ("An unhandled error occurred while checking for automatic "
                 "updates for engine 'FakeEngine'. Error detail: "
                 "callback failed")

    def fail_first(self):
        def fails(status, data_file):
            raise RuntimeError("callback failed")

        self.service.on_complete_methods.insert(0, fails)

    def errors(self):
        return [message for level, message in self.pipeline.logs
                if level == "error"]

    def testACallbackErrorOnPollingIsLoggedAndStopsTheCallbacks(self):
        self.fail_first()
        self.data_file.auto_update = True
        self.hold_timers()
        self.get(response(304))
        self.service.async_update_data_file(self.data_file).join()
        self.assertEqual([], self.statuses)
        self.assertEqual(1, len(self.pending))
        self.assertEqual([self.UNHANDLED], self.errors())

    def testACallbackErrorOnAProgrammaticCheckPassesToTheCaller(self):
        self.fail_first()
        self.data_file.auto_update = True
        self.hold_timers()
        self.get(response(304))
        with self.assertRaises(RuntimeError) as caught:
            self.service.update_data_file(self.data_file)
        self.assertEqual("callback failed", str(caught.exception))
        self.assertEqual([], self.statuses)
        self.assertEqual(1, len(self.pending))
        self.assertEqual([], self.errors())
        self.assertFalse(self.data_file.updating)

    # An update from memory reports nothing to the callbacks, so one that
    # would raise is never called.
    def testAnUpdateFromMemoryCallsNoCallback(self):
        self.fail_first()
        status = self.service.update_from_memory(self.data_file, b"fresh")
        self.assertEqual(UpdateStatus.AUTO_UPDATE_SUCCESS, status)
        self.assertEqual([], self.statuses)
        self.assertEqual([], self.errors())

    def testAConnectionFailureKeepsPolling(self):
        self.data_file.auto_update = True
        self.hold_timers()
        self.get(requests.ConnectionError("boom"))
        with self.assertRaises(datafile_update_service.DataUpdateException):
            self.service.update_data_file(self.data_file)
        self.assertEqual([UpdateStatus.AUTO_UPDATE_HTTPS_ERR], self.statuses)
        self.assertEqual(1, len(self.pending))


class LicenceKeyTests(UpdateServiceTestCase):

    def setUp(self):
        super(LicenceKeyTests, self).setUp()
        self.data_file.url = KEYED_URL

    def assertNoKey(self):
        self.assertTrue(self.pipeline.logs)
        for level, message in self.pipeline.logs:
            self.assertNotIn(KEY[:8], message)

    def testSuccessfulUpdateShowsOnlyTheMaskedKey(self):
        self.get(response(200))
        self.service.update_data_file(self.data_file)
        self.assertNoKey()
        self.assertIn(
            ("info",
             "Checking for update from '" + MASKED_URL + "' for Engine "
             "'FakeEngine'"),
            self.pipeline.logs)
        self.assertIn(
            ("info",
             "Downloaded new data from '" + MASKED_URL + "' for Engine "
             "'FakeEngine'"),
            self.pipeline.logs)

    def testEachFailedAnswerShowsOnlyTheMaskedKey(self):
        for status in (304, 403, 429, 500):
            self.pipeline.logs.clear()
            self.get(response(status))
            self.poll()
            self.assertNoKey()
            self.assertTrue(any(MASKED_URL in message
                                for level, message in self.pipeline.logs),
                            status)

    def testFailedConnectionShowsOnlyTheMaskedKey(self):
        # The message of a failed request names the URL, masked.
        self.get(requests.ConnectionError("failed for url: " + KEYED_URL))
        self.poll()
        self.assertNoKey()
        self.assertIn(
            ("error",
             CHECK_ERROR + "Error accessing data update service at '" +
             MASKED_URL + "' for engine 'FakeEngine'. Error detail: "
             "failed for url: " + MASKED_URL),
            self.pipeline.logs)

    def testAFailedCheckRaisesOnlyTheMaskedKey(self):
        # The error a programmatic check raises, its cause and the traceback
        # written from them hold the key only masked, though the error of
        # the request itself names the URL in full.
        for name, reply, cause in (
                ("403", response(403), None),
                ("429", response(429), None),
                ("500", response(500), None),
                ("connection",
                 requests.ConnectionError("failed for url: " + KEYED_URL),
                 "failed for url: " + MASKED_URL)):
            with self.subTest(name):
                self.get(reply)
                with self.assertRaises(
                        datafile_update_service.DataUpdateException) as caught:
                    self.service.update_data_file(self.data_file)
                error = caught.exception
                written = "".join(traceback.format_exception(
                    type(error), error, error.__traceback__))
                self.assertNotIn(KEY[:8], written)
                self.assertIn(MASKED_URL, str(error))
                self.assertEqual(
                    cause,
                    None if error.__cause__ is None else str(error.__cause__))


# A missing MD5 header, content that is not compressed and content that
# cannot be read each end as the data updates specification says, and the
# checks carry on.
class ContentTests(UpdateServiceTestCase):

    def testMissingMd5HeaderIsWarnedAndTheUpdateCarriesOn(self):
        self.data_file.verify_md5 = True
        self.data_file.url = KEYED_URL
        self.get(response(200))
        self.service.update_data_file(self.data_file)
        self.assertEqual([b"new"], self.data_file.refreshed)
        self.assertEqual([UpdateStatus.AUTO_UPDATE_SUCCESS], self.statuses)
        self.assertIn(
            ("warning",
             "No MD5 hash included in data update response for '" +
             MASKED_URL + "'. Unable to verify data integrity"),
            self.pipeline.logs)

    def testCompressedContentIsDecompressed(self):
        self.data_file.decompress = True
        self.get(response(200, gzip.compress(b"new")))
        self.service.update_data_file(self.data_file)
        self.assertEqual([b"new"], self.data_file.refreshed)

    def testContentThatIsNotCompressedIsUsedAsItIs(self):
        self.data_file.decompress = True
        self.get(response(200, b"plain"))
        self.service.update_data_file(self.data_file)
        self.assertEqual([b"plain"], self.data_file.refreshed)
        self.assertEqual([UpdateStatus.AUTO_UPDATE_SUCCESS], self.statuses)

    def testCorruptCompressedContentIsAnErrorAndCheckedAgainLater(self):
        self.data_file.decompress = True
        self.data_file.auto_update = True
        self.hold_timers()
        self.get(response(200, gzip.compress(b"new")[:12]))
        self.poll()
        self.assertEqual([], self.data_file.refreshed)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_UNKNOWN_ERROR], self.statuses)
        errors = [message for level, message in self.pipeline.logs
                  if level == "error"]
        self.assertEqual(1, len(errors), self.pipeline.logs)
        self.assertTrue(errors[0].startswith(
            "An unhandled error occurred while checking for automatic "
            "updates for engine 'FakeEngine'. Error detail: "), errors[0])
        self.assertEqual(1, len(self.pending))

    def testFailedMd5CheckOnStartUpIsNotRepeatedAtOnce(self):
        reply = response(200)
        reply.headers = {"content-md5": "not the hash"}
        reply.iter_content = lambda size: [b"new"]
        self.data_file.verify_md5 = True
        self.data_file.update_on_start = True
        self.data_file.updated_on_start = False
        self.hold_timers()
        self.get(reply)
        self.service.register_data_file(self.data_file)
        self.assertEqual(1, len(self.sent))
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_ERR_MD5_VALIDATION_FAILED],
            self.statuses)


# The bytes a short download sends, and how many it promises.
SENT = b"x" * 100
PROMISED = 1000


class ShortDownloadHandler(http.server.BaseHTTPRequestHandler):
    """Answers 200 and closes the connection before the whole file has been
    sent, with the length given in Content-Length or in chunks."""

    protocol_version = "HTTP/1.1"
    chunked = False

    def do_GET(self):
        self.send_response(200)
        if self.chunked:
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            # One chunk, then the connection closes with no last chunk.
            self.wfile.write(b"%x\r\n" % len(SENT) + SENT + b"\r\n")
        else:
            self.send_header("Content-Length", str(PROMISED))
            self.end_headers()
            self.wfile.write(SENT)
        self.wfile.flush()
        self.close_connection = True

    def log_message(self, format, *args):
        pass


class ShortDownloadTests(unittest.TestCase):
    """A response that ends before the whole file arrived is reported as an
    error accessing the data update service, and the data in use is kept.
    Each check is a polled one, which logs the error."""

    def serve(self, chunked):
        handler = type(
            "Handler", (ShortDownloadHandler,), {"chunked": chunked})
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return "http://127.0.0.1:" + str(server.server_address[1]) + "/update"

    def check_short_download(self, chunked):
        pipeline = RecordingPipeline()
        service = DataFileUpdateService(pipeline)
        statuses = []
        service.on_complete(lambda status, data_file: statuses.append(status))
        data_file = HttpDataFile()
        data_file.verify_if_modified_since = False
        data_file.url = self.serve(chunked)

        service.async_update_data_file(data_file).join()

        self.assertEqual([UpdateStatus.AUTO_UPDATE_HTTPS_ERR], statuses)
        errors = [message for level, message in pipeline.logs
                  if level == "error"]
        self.assertTrue(
            any(message.startswith(
                CHECK_ERROR + "Error accessing data update service at '" +
                data_file.url + "' for engine 'FakeEngine'")
                for message in errors),
            errors)
        self.assertEqual(b"old", data_file.data)
        self.assertEqual([], data_file.refreshed)

    def testAResponseShorterThanItsContentLengthIsAnAccessError(self):
        self.check_short_download(chunked=False)

    def testTheLengthIsCheckedWhicheverHttpLibraryIsInstalled(self):
        # urllib3 before version 2 gives requests the bytes that arrived
        # with no error, so the service compares them with Content-Length
        # itself. A reply that holds fewer bytes stands in for that here.
        pipeline = RecordingPipeline()
        service = DataFileUpdateService(pipeline)
        statuses = []
        service.on_complete(lambda status, data_file: statuses.append(status))
        data_file = HttpDataFile()
        reply = response(200, SENT)
        reply.headers = {"content-length": str(PROMISED)}
        with mock.patch.object(requests, "get", lambda url, **kwargs: reply):
            service.async_update_data_file(data_file).join()

        self.assertEqual([UpdateStatus.AUTO_UPDATE_HTTPS_ERR], statuses)
        self.assertIn(
            ("error",
             CHECK_ERROR + "Error accessing data update service at '" + URL +
             "' for engine 'FakeEngine'. Error detail: The response ended "
             "after 100 of the 1000 bytes it gave as its Content-Length."),
            pipeline.logs)
        self.assertEqual(b"old", data_file.data)

    def testAResponseInAContentEncodingIsNotMeasured(self):
        # Content-Length counts the encoded bytes, and requests gives the
        # decoded ones, so the two are not compared.
        pipeline = RecordingPipeline()
        service = DataFileUpdateService(pipeline)
        data_file = HttpDataFile()
        reply = response(200, SENT)
        reply.headers = {
            "content-length": str(PROMISED), "content-encoding": "gzip"}
        with mock.patch.object(requests, "get", lambda url, **kwargs: reply):
            self.assertTrue(service.update_data_file(data_file))
        self.assertEqual(SENT, data_file.data)

    def testAChunkedResponseCutShortIsAnAccessError(self):
        self.check_short_download(chunked=True)


class PolledCheckErrorTests(UpdateServiceTestCase):
    """!
    data-updates.md lines 474 to 477 and the last row of the errors table.
    A failure in a check started by update polling MUST be caught and logged
    with the unhandled error message, then reported to onUpdateCallbacks as
    AUTO_UPDATE_UNKNOWN_ERROR, and MUST NOT stop later checks, so a later
    good data file is still applied.
    """

    def setUp(self):
        super().setUp()
        self.data_file.auto_update = True
        self.hold_timers()
        self.failures = 1

        def update_url():
            if self.failures > 0:
                self.failures -= 1
                raise ValueError("the update URL could not be made")
            return URL

        self.data_file.get_update_url = update_url

    def testAnErrorInAPolledCheckIsLoggedAndReported(self):
        self.poll()
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_UNKNOWN_ERROR], self.statuses)
        errors = [message for level, message in self.pipeline.logs
                  if level == "error"]
        self.assertEqual(1, len(errors), self.pipeline.logs)
        self.assertTrue(errors[0].startswith(
            "An unhandled error occurred while checking for automatic "
            "updates for engine 'FakeEngine'. Error detail: "), errors[0])
        self.assertIn("the update URL could not be made", errors[0])
        self.assertFalse(self.data_file.updating)

    def testTheNextPolledCheckStillAppliesAGoodFile(self):
        self.poll()
        self.assertEqual(1, len(self.pending))
        self.get(response(200))
        scheduled = self.pending.pop()
        scheduled.function(*scheduled.args).join()
        self.assertEqual([b"new"], self.data_file.refreshed)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_UNKNOWN_ERROR,
             UpdateStatus.AUTO_UPDATE_SUCCESS], self.statuses)


class StartUpCheckErrorTests(UpdateServiceTestCase):
    """!
    An error the errors table does not name, raised in the update on
    start-up. data-updates.md line 354 says every check MUST be reported
    to onUpdateCallbacks once it ends, "including the checks made by
    update polling, by the file watcher, by the update on start-up and by
    a programmatic call". Lines 477 to 478 say "A programmatic check, the
    update on start-up and an update from memory pass the error to their
    caller instead of logging it", and lines 475 to 476 say a failure
    "MUST NOT stop later checks for updates".

    So the check is reported as AUTO_UPDATE_UNKNOWN_ERROR, the error
    reaches the caller that registered the data file, nothing is logged,
    and the next check is still scheduled.
    """

    def setUp(self):
        super().setUp()
        self.data_file.update_on_start = True
        self.data_file.updated_on_start = False
        self.data_file.auto_update = True
        self.hold_timers()
        self.failure = ValueError("the update URL could not be made")

        def update_url():
            raise self.failure

        self.data_file.get_update_url = update_url

    def register(self):
        """Registers the data file, which makes the update on start-up,
        and returns the error it passed to this caller."""
        with self.assertRaises(ValueError) as caught:
            self.service.register_data_file(self.data_file)
        return caught.exception

    def testTheErrorIsReportedAndPassedToTheCaller(self):
        self.assertIs(self.failure, self.register())
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_UNKNOWN_ERROR], self.statuses)
        self.assertFalse(self.data_file.updating)

    def testTheErrorIsNotLogged(self):
        self.register()
        self.assertEqual(
            [], [message for level, message in self.pipeline.logs
                 if level == "error"])

    def testTheNextCheckIsScheduledAndStillAppliesAGoodFile(self):
        self.register()
        self.assertEqual(1, len(self.pending))
        self.get(response(200))
        self.data_file.get_update_url = lambda: URL
        scheduled = self.pending.pop()
        scheduled.function(*scheduled.args).join()
        self.assertEqual([b"new"], self.data_file.refreshed)
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_UNKNOWN_ERROR,
             UpdateStatus.AUTO_UPDATE_SUCCESS], self.statuses)


# An update on start-up that fails falls back to the local file, and fails
# when there is none, as the Update on start-up section of the data updates
# specification says. The caller then has the error of the update, which is
# reported and not logged.
class StartUpWithNoDataTests(UpdateServiceTestCase):

    MESSAGE = ("Access denied to data update service at '" + URL +
               "' for engine 'FakeEngine'")

    def setUp(self):
        super().setUp()
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.data_file = FileDataFile(os.path.join(folder, "data.dat"))
        self.data_file._needs_data_to_start = lambda: True
        self.data_file.update_on_start = True
        self.data_file.updated_on_start = False
        self.data_file.auto_update = True
        self.hold_timers()
        self.get(response(403))

    def errors(self):
        return [message for level, message in self.pipeline.logs
                if level == "error"]

    def assertCarriesOn(self):
        """Checks that the failure is logged and is not raised."""
        self.service.register_data_file(self.data_file)
        self.assertEqual([CHECK_ERROR + self.MESSAGE], self.errors())
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_ERR_403_FORBIDDEN], self.statuses)
        self.assertEqual(1, len(self.pending))

    def testTheErrorOfTheUpdateReachesTheCaller(self):
        # An engine with no data raises a RuntimeError, so code that catches
        # that one catches this.
        with self.assertRaises(RuntimeError) as caught:
            self.service.register_data_file(self.data_file)
        self.assertIsInstance(
            caught.exception, datafile_update_service.DataUpdateException)
        self.assertEqual(self.MESSAGE, str(caught.exception))
        self.assertEqual(
            UpdateStatus.AUTO_UPDATE_ERR_403_FORBIDDEN,
            caught.exception.status)
        self.assertEqual([], self.errors())
        # The check is reported once, and the next one is scheduled.
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_ERR_403_FORBIDDEN], self.statuses)
        self.assertEqual(1, len(self.pending))

    def testAFileInPlaceIsStartedFrom(self):
        with open(self.data_file.path, "wb") as file:
            file.write(b"old")
        self.assertCarriesOn()

    def testAnEngineThatCanStartWithNoDataCarriesOn(self):
        self.data_file._needs_data_to_start = lambda: False
        self.assertCarriesOn()

    def testALaterCheckThatFailsIsLogged(self):
        with self.assertRaises(RuntimeError):
            self.service.register_data_file(self.data_file)
        self.poll()
        self.assertEqual([CHECK_ERROR + self.MESSAGE], self.errors())


# The products the license key of the fake Distributor holds, in the order
# it offers them, and the data it serves for the second.
HELD_PRODUCTS = ("IPIV4Enterprise", "V4TAC")
TAC_DATA = b"tac data"

# What the Distributor says with the URIs it offers.
SEVERAL_PRODUCTS = (
    "There are multiple products associated with this license key. Please "
    "use the URI returned in the Location header.")

# The path of the update URL of the fake Distributor, and the path of the
# URIs it offers, which no request is to be made to.
UPDATE_PATH = "/api/v2/download"
OFFERED_PATH = "/offered"

# The path of the URL the fake Distributor gives in the Location header of
# an answer of status 300, when it is set to send one, and the data it
# serves there, which is that of the first product it offers. No request is
# to be made there either.
LOCATION_PATH = "/located"
FIRST_PRODUCT_DATA = b"first product data"

# The If-Modified-Since header of a request for the stand-in data files,
# which is their publication date.
SINCE = "Tue, 03 Nov 2026 10:30:00 GMT"


def offer(url, products=HELD_PRODUCTS):
    """The body of the answer of status 300 that offers each product, as the
    Distributor writes it. Each URI is on the host of the URL asked for but
    at another path, and has no key and no Download parameter, so it is not
    the request the data file update service is to make."""
    parts = urlsplit(url)
    there = parts.scheme + "://" + parts.netloc + OFFERED_PATH
    return json.dumps({
        "AvailableUris": [
            there + "?LicenceKeys=&Type=HashV41&Product=" + product
            for product in products],
        "Error": SEVERAL_PRODUCTS}).encode("utf-8")


def not_offered(product, url, offered="IPIV4Enterprise,V4TAC"):
    """The error for a check whose product is not one of those offered at
    the URL of the first request, which is written here with its key
    masked."""
    return ("Product '" + product + "' is not offered by data update "
            "service at '" + url + "' for engine 'FakeEngine'. Products "
            "offered: '" + offered + "'")


def requesting(product, url):
    """The entry logged before the request that names the product, which
    gives the URL of the first request, written here with its key masked."""
    return ("info",
            "Requesting product '" + product + "' from '" + url +
            "' for Engine 'FakeEngine'")


class FakeDistributorHandler(http.server.BaseHTTPRequestHandler):
    """Answers as the Distributor does for a license key that holds two
    products. A request that names no product is answered 300 with a URI
    for each product. A request that names a product after one that named
    none has to be that request again, at the same path with the same
    parameters and the same If-Modified-Since header, with the Product
    parameter added after them, or it is answered 400. A request that
    names a product when none before it named none is one made with a
    product configured, and has to name one product. A request that names
    a product is answered 200 with the data for V4TAC and 403 for any
    other product, or 300 again when the server is set to offer the
    products every time. A request to any other path, as one to a URI
    offered would be, is answered 404. The server keeps the path and the
    If-Modified-Since header of each request."""

    def do_GET(self):
        since = self.headers.get("If-Modified-Since")
        self.server.requests.append((self.path, since))
        parts = urlsplit(self.path)
        parameters = parse_qsl(parts.query, keep_blank_values=True)
        products = [value for name, value in parameters if name == "Product"]
        here = ("http://127.0.0.1:" + str(self.server.server_address[1]) +
                self.path)
        if parts.path == LOCATION_PATH:
            # Only a client that follows the Location header of an answer
            # of status 300 asks here, and it is served the first product.
            self.answer(200, FIRST_PRODUCT_DATA)
        elif parts.path != UPDATE_PATH:
            self.answer(404, b"")
        elif not products:
            self.server.first = (parameters, since)
            self.answer(300, offer(here), self.location())
        elif len(products) != 1:
            self.answer(400, b"")
        elif self.server.first is not None and (
                parameters[-1][0] != "Product" or
                self.server.first != (parameters[:-1], since)):
            self.answer(400, b"")
        elif self.server.several_again:
            self.answer(300, offer(here), self.location())
        elif products[0] == "V4TAC":
            self.answer(200, TAC_DATA)
        else:
            self.answer(403, json.dumps({
                "Error": "The license key provided does not contain the "
                         "requested product."}).encode("utf-8"))

    def location(self):
        """The Location header of an answer of status 300, when the server
        is set to send one, as the Distributor does. It gives a URL for the
        first product offered, which is not the product of the data file
        the tests use."""
        if not self.server.location:
            return None
        return ("http://127.0.0.1:" + str(self.server.server_address[1]) +
                LOCATION_PATH + "?LicenceKeys=&Type=HashV41&Product=" +
                HELD_PRODUCTS[0])

    def answer(self, status, body, location=None):
        self.send_response(status)
        if location is not None:
            self.send_header("Location", location)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


class ProductDataFile(HttpDataFile):
    """Stands in for the data file of an engine that names the product its
    data file is of, as the on-premise data files do."""

    def __init__(self, product):
        super(ProductDataFile, self).__init__()
        self.product = product

    def get_data_update_product(self):
        return self.product


class FakeDistributorTestCase(UpdateServiceTestCase):

    def serve(self):
        """Starts a fake Distributor and returns it."""
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), FakeDistributorHandler)
        server.requests = []
        server.first = None
        server.several_again = False
        server.location = False
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    # The parameters of the update URL of the fake Distributor, which name
    # the license key and the type and no product.
    QUERY = "LicenseKeys=" + KEY + "&Type=HashV41&Download=True"

    def update_url(self, server):
        """The update URL of the fake Distributor."""
        return ("http://127.0.0.1:" + str(server.server_address[1]) +
                UPDATE_PATH + "?" + self.QUERY)

    def assertNoKey(self, text):
        self.assertNotIn(KEY[:8], text)


# A license key can hold several products. A request that names none is
# then answered with status 300 and a URI for each product, as the License
# Keys with several products section of the data updates specification
# says. Only the name of the product is read from the answer. The first
# request is made again, to the same URL with the product of the data file
# in use named and with the same If-Modified-Since header, and no request
# is made to a URI offered. Another answer of status 300 is not followed.
# When none of the products offered is that of the data file the error
# names the product and the products offered. The two requests are one
# check, which is reported once. No message holds the license key in full.
class SeveralProductsTests(FakeDistributorTestCase):

    def several(self, product, *later):
        """Sets a data file of the product to be checked at the URL that
        carries a license key. The first request is answered 300 with the
        products offered, and each request after it with the next of the
        later replies."""
        self.data_file = ProductDataFile(product)
        self.data_file.url = KEYED_URL
        self.get([response(300, offer(KEYED_URL))] + list(later))

    def testTheFirstRequestIsMadeAgainWithTheProductNamed(self):
        server = self.serve()
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = self.update_url(server)

        self.assertTrue(self.service.update_data_file(self.data_file))

        self.assertEqual([TAC_DATA], self.data_file.refreshed)
        # The two requests are one check, which is reported once.
        self.assertEqual([UpdateStatus.AUTO_UPDATE_SUCCESS], self.statuses)
        # The first request is the one made for a key that holds one
        # product. The second is the same request, to the update URL and
        # with the same If-Modified-Since header, with the product added.
        self.assertEqual(
            [(UPDATE_PATH + "?" + self.QUERY, SINCE),
             (UPDATE_PATH + "?" + self.QUERY + "&Product=V4TAC", SINCE)],
            server.requests)

    def testNoRequestIsMadeToAUriOffered(self):
        server = self.serve()
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = self.update_url(server)

        self.service.update_data_file(self.data_file)

        self.assertEqual(2, len(server.requests), server.requests)
        for path, since in server.requests:
            self.assertEqual(UPDATE_PATH, urlsplit(path).path)

    def testTheLocationHeaderOfAnAnswerOfStatus300IsNotFollowed(self):
        # The Distributor gives the first URI it offers in a Location
        # header. A client that followed it would never see the answer of
        # status 300, and would be served the first product offered, which
        # is not the product of the data file in use.
        server = self.serve()
        server.location = True
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = self.update_url(server)

        self.assertTrue(self.service.update_data_file(self.data_file))

        self.assertEqual([TAC_DATA], self.data_file.refreshed)
        self.assertEqual(
            [(UPDATE_PATH + "?" + self.QUERY, SINCE),
             (UPDATE_PATH + "?" + self.QUERY + "&Product=V4TAC", SINCE)],
            server.requests)
        self.assertEqual([UpdateStatus.AUTO_UPDATE_SUCCESS], self.statuses)

    def testTheLocationHeaderOfASecondAnswerOfStatus300IsNotFollowed(self):
        server = self.serve()
        server.location = True
        server.several_again = True
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = self.update_url(server)

        self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
            "HTTP status code '300' from data update service at '" +
            mask_licence_keys_in_text(self.data_file.url) +
            "&Product=V4TAC' for engine 'FakeEngine'")

        self.assertEqual(2, len(server.requests), server.requests)
        for path, since in server.requests:
            self.assertEqual(UPDATE_PATH, urlsplit(path).path)
        self.assertEqual([], self.data_file.refreshed)

    def testAnotherAnswerOfStatus300IsNotFollowed(self):
        server = self.serve()
        server.several_again = True
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = self.update_url(server)

        # The answer to the second request ends the check, as an answer of
        # any other status does.
        self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
            "HTTP status code '300' from data update service at '" +
            mask_licence_keys_in_text(self.data_file.url) +
            "&Product=V4TAC' for engine 'FakeEngine'")

        self.assertEqual(
            [(UPDATE_PATH + "?" + self.QUERY, SINCE),
             (UPDATE_PATH + "?" + self.QUERY + "&Product=V4TAC", SINCE)],
            server.requests)
        self.assertEqual([UpdateStatus.AUTO_UPDATE_HTTPS_ERR], self.statuses)
        self.assertEqual([], self.data_file.refreshed)

    def testEachActionIsLoggedWithTheKeyMasked(self):
        self.several("V4TAC", response(200))

        self.service.update_data_file(self.data_file)

        for level, message in self.pipeline.logs:
            self.assertNoKey(message)
        self.assertEqual([
            ("info", "Checking for update"),
            ("info",
             "Checking for update from '" + MASKED_URL + "' for Engine "
             "'FakeEngine'"),
            requesting("V4TAC", MASKED_URL),
            ("info",
             "Downloaded new data from '" + MASKED_URL + "&Product=V4TAC' "
             "for Engine 'FakeEngine'"),
            ("info",
             "Attempting to refresh Engine 'FakeEngine' with new data"),
        ], self.pipeline.logs)

    def testTheProductIsMatchedWhateverItsCase(self):
        self.several("v4tac", response(200))

        self.assertTrue(self.service.update_data_file(self.data_file))

        # The product is named as the answer wrote it.
        self.assertEqual(
            [KEYED_URL, KEYED_URL + "&Product=V4TAC"], self.requested)
        self.assertIn(requesting("V4TAC", MASKED_URL), self.pipeline.logs)
        self.assertEqual([b"new"], self.data_file.refreshed)

    def testIfModifiedSinceIsSentWithBothRequests(self):
        self.several("V4TAC", response(304))

        self.assertFalse(self.service.update_data_file(self.data_file))

        self.assertEqual(
            [KEYED_URL, KEYED_URL + "&Product=V4TAC"], self.requested)
        self.assertEqual(
            [SINCE, SINCE],
            [headers["If-Modified-Since"] for headers in self.sent])
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_NOT_NEEDED], self.statuses)

    def testNeitherRequestHasIfModifiedSinceWhenDisabled(self):
        self.several("V4TAC", response(304))
        self.data_file.verify_if_modified_since = False

        self.service.update_data_file(self.data_file)

        self.assertEqual(2, len(self.sent))
        for headers in self.sent:
            self.assertNotIn("If-Modified-Since", headers)

    def testAUriThatNamesNoProductIsIgnored(self):
        self.data_file = ProductDataFile("V4TAC")
        self.get([
            response(300, json.dumps({"AvailableUris": [
                URL + "?Type=HashV41",
                7,
                URL + "?Type=HashV41&Product=V4TAC"]}).encode("utf-8")),
            response(200)])

        self.assertTrue(self.service.update_data_file(self.data_file))

        self.assertEqual([URL, URL + "?Product=V4TAC"], self.requested)

    def testAnAnswerOfStatus403ToTheSecondRequestIsAccessDenied(self):
        self.several("V4TAC", response(403))

        self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_ERR_403_FORBIDDEN,
            "Access denied to data update service at '" + MASKED_URL +
            "&Product=V4TAC' for engine 'FakeEngine'")

        self.assertEqual(2, len(self.sent))
        self.assertEqual(
            [UpdateStatus.AUTO_UPDATE_ERR_403_FORBIDDEN], self.statuses)

    def testAProductThatIsNotOfferedNamesTheProductsOffered(self):
        self.several("V4Enterprise")

        error = self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
            not_offered("V4Enterprise", MASKED_URL))

        self.assertNoKey("".join(traceback.format_exception(
            type(error), error, error.__traceback__)))
        self.assertEqual(1, len(self.sent))
        self.assertEqual([UpdateStatus.AUTO_UPDATE_HTTPS_ERR], self.statuses)
        self.assertEqual([], self.data_file.refreshed)

    def testTheErrorIsWrittenExactly(self):
        # Written out in full, so a change to any character fails.
        self.several("V4Enterprise")

        self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
            "Product 'V4Enterprise' is not offered by data update service "
            "at 'https://example.com/update?licenseKeys=********IJKL&"
            "Type=HashV41' for engine 'FakeEngine'. Products offered: "
            "'IPIV4Enterprise,V4TAC'")

    def testADataFileThatNamesNoProductNamesTheProductsOffered(self):
        # A data file that has no way to name its product, and one whose
        # engine has loaded no data file yet. The product in the error is
        # then empty.
        for name, data_file in (
                ("no name", HttpDataFile()),
                ("none loaded", ProductDataFile(None))):
            with self.subTest(name):
                self.statuses.clear()
                self.data_file = data_file
                self.data_file.url = KEYED_URL
                self.get(response(300, offer(KEYED_URL)))

                self.assertCheckFails(
                    UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
                    not_offered("", MASKED_URL))

                self.assertEqual(1, len(self.sent))
                self.assertEqual(
                    [UpdateStatus.AUTO_UPDATE_HTTPS_ERR], self.statuses)

    def testAPolledCheckLogsTheProductsOfferedWithTheKeyMasked(self):
        self.several("V4Enterprise")

        self.poll()

        for level, message in self.pipeline.logs:
            self.assertNoKey(message)
        self.assertEqual(
            [CHECK_ERROR + not_offered("V4Enterprise", MASKED_URL)],
            [message for level, message in self.pipeline.logs
             if level == "error"])
        self.assertEqual([UpdateStatus.AUTO_UPDATE_HTTPS_ERR], self.statuses)

    def testAnAnswerThatOffersNoProductIsReportedByItsStatus(self):
        # An answer of status 300 that is not JSON with a list of URIs, or
        # whose list names no product, as from a source that is not the
        # Distributor, ends the check as any other status does.
        self.data_file = ProductDataFile("V4TAC")
        for name, content in (
                ("not JSON", b"new"),
                ("not an object", json.dumps([1]).encode("utf-8")),
                ("no list", json.dumps({"Error": "no"}).encode("utf-8")),
                ("not a list", json.dumps(
                    {"AvailableUris": URL + "?Product=V4TAC"}
                ).encode("utf-8")),
                ("empty list",
                 json.dumps({"AvailableUris": []}).encode("utf-8")),
                ("no product", json.dumps(
                    {"AvailableUris": [URL + "?Type=HashV41"]}
                ).encode("utf-8"))):
            with self.subTest(name):
                self.get(response(300, content))
                self.assertCheckFails(
                    UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
                    "HTTP status code '300' from data update service at '" +
                    URL + "' for engine 'FakeEngine'")
                self.assertEqual(1, len(self.sent))

    def testAKeyThatHoldsOneProductIsAskedOnce(self):
        self.data_file = ProductDataFile("V4TAC")
        self.get(response(200))

        self.assertTrue(self.service.update_data_file(self.data_file))

        self.assertEqual(1, len(self.sent))
        self.assertEqual([b"new"], self.data_file.refreshed)

    def testAnEmptyProductInTheUrlGivesWayToTheProductNamed(self):
        for query, second in (
                ("?Product=", "?Product=V4TAC"),
                ("?Type=HashV41&product=", "?Type=HashV41&Product=V4TAC"),
                ("?Product=&a=%20b", "?a=%20b&Product=V4TAC"),
                ("?Product&a=b", "?a=b&Product=V4TAC")):
            with self.subTest(query):
                self.data_file = ProductDataFile("V4TAC")
                self.data_file.url = URL + query
                self.get([response(300, offer(URL)), response(200)])

                self.assertTrue(
                    self.service.update_data_file(self.data_file))

                # The first request is made to the URL as it is.
                self.assertEqual(
                    [URL + query, URL + second], self.requested)

    # A product is named in the update URL only when one is configured.
    # Every request is made to that URL, so with a product configured every
    # request names it, the first included, and no request is made again.
    # With none configured the first request has no Product parameter.

    def testWithNoProductConfiguredTheFirstRequestNamesNoProduct(self):
        server = self.serve()
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = self.update_url(server)

        self.service.update_data_file(self.data_file)

        path, since = server.requests[0]
        self.assertEqual(UPDATE_PATH + "?" + self.QUERY, path)
        # No parameter of the first request is Product, empty or not.
        self.assertEqual(
            [], [name for name, value in parse_qsl(
                urlsplit(path).query, keep_blank_values=True)
                if name.lower() == "product"])

    def testAConfiguredProductIsNamedInTheFirstRequest(self):
        server = self.serve()
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = self.update_url(server) + "&Product=V4TAC"

        self.assertTrue(self.service.update_data_file(self.data_file))

        # The one request names the product, so the products are not
        # offered and nothing is asked a second time.
        self.assertEqual(
            [(UPDATE_PATH + "?" + self.QUERY + "&Product=V4TAC", SINCE)],
            server.requests)
        self.assertEqual([TAC_DATA], self.data_file.refreshed)
        self.assertEqual([UpdateStatus.AUTO_UPDATE_SUCCESS], self.statuses)
        self.assertNotIn(
            "Requesting product",
            "".join(message for level, message in self.pipeline.logs))

    def testAConfiguredProductIsNamedInEveryRequest(self):
        server = self.serve()
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = self.update_url(server) + "&Product=V4TAC"

        self.service.update_data_file(self.data_file)
        self.service.update_data_file(self.data_file)

        self.assertEqual(
            [(UPDATE_PATH + "?" + self.QUERY + "&Product=V4TAC", SINCE)] * 2,
            server.requests)

    def testAConfiguredProductIsNamedWhateverTheDataFileInUse(self):
        # The product configured is the one asked for, and the product of
        # the data file in use is not read.
        server = self.serve()
        self.data_file = ProductDataFile("V4Enterprise")
        self.data_file.url = self.update_url(server) + "&Product=V4TAC"

        self.assertTrue(self.service.update_data_file(self.data_file))

        self.assertEqual(
            [(UPDATE_PATH + "?" + self.QUERY + "&Product=V4TAC", SINCE)],
            server.requests)

    def testAnAnswerOfStatus300ToAConfiguredProductIsNotFollowed(self):
        server = self.serve()
        server.several_again = True
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = self.update_url(server) + "&Product=V4TAC"

        # The request already names a product, so it is not made again and
        # the answer ends the check as an answer of any other status does.
        self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
            "HTTP status code '300' from data update service at '" +
            mask_licence_keys_in_text(self.data_file.url) +
            "' for engine 'FakeEngine'")

        self.assertEqual(
            [(UPDATE_PATH + "?" + self.QUERY + "&Product=V4TAC", SINCE)],
            server.requests)
        self.assertEqual([UpdateStatus.AUTO_UPDATE_HTTPS_ERR], self.statuses)
        self.assertEqual([], self.data_file.refreshed)

    def testAConfiguredProductTheKeyDoesNotHoldIsAccessDenied(self):
        server = self.serve()
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = (
            self.update_url(server) + "&Product=V4Enterprise")

        self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_ERR_403_FORBIDDEN,
            "Access denied to data update service at '" +
            mask_licence_keys_in_text(self.data_file.url) +
            "' for engine 'FakeEngine'")

        self.assertEqual(1, len(server.requests), server.requests)

    def testTheNameOfTheProductParameterIsReadWhateverItsCase(self):
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = KEYED_URL + "&product=V4TAC"
        self.get(response(300, offer(KEYED_URL)))

        self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
            "HTTP status code '300' from data update service at '" +
            MASKED_URL + "&product=V4TAC' for engine 'FakeEngine'")

        self.assertEqual(1, len(self.sent))


class RedirectHandler(http.server.BaseHTTPRequestHandler):
    """Redirects every request, with the status and to the address the
    server is set to. An address that is a function is called with the
    number of requests so far. The server keeps the path, the
    If-Modified-Since header, and the Authorization header of each
    request."""

    def do_GET(self):
        self.server.requests.append((
            self.path, self.headers.get("If-Modified-Since"),
            self.headers.get("Authorization")))
        target = self.server.target
        if callable(target):
            target = target(len(self.server.requests))
        if target is None:
            self.send_response(200)
            self.send_header("Content-Length", str(len(TAC_DATA)))
            self.end_headers()
            self.wfile.write(TAC_DATA)
            return
        self.send_response(self.server.status)
        self.send_header("Location", target)
        self.send_header("Set-Cookie", "moved=yes; Path=/")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format, *args):
        pass


# A redirect to the first or the second request is followed up to 20 times.
# When the first request is redirected before the answer of status 300, the
# address that answered takes its place, so the product is asked for there
# and the messages name it, as the License Keys with several products
# section of the data updates specification says.
class RedirectTests(FakeDistributorTestCase):

    def redirect(self, target, status=307):
        """Starts a server that redirects to the target and returns it."""
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), RedirectHandler)
        server.requests = []
        server.target = target
        server.status = status
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.data_file = ProductDataFile("V4TAC")
        self.data_file.url = (
            "http://127.0.0.1:" + str(server.server_address[1]) + "/moved")
        return server

    def testTheProductIsAskedForAtTheAddressThatAnswered300(self):
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status):
                self.pipeline.logs.clear()
                self.statuses.clear()
                second = self.serve()
                first = self.redirect(self.update_url(second), status)

                self.assertTrue(
                    self.service.update_data_file(self.data_file))

                self.assertEqual([("/moved", SINCE, None)], first.requests)
                self.assertEqual(
                    [(UPDATE_PATH + "?" + self.QUERY, SINCE),
                     (UPDATE_PATH + "?" + self.QUERY + "&Product=V4TAC",
                      SINCE)],
                    second.requests)
                self.assertEqual([TAC_DATA], self.data_file.refreshed)
                self.assertEqual(
                    [UpdateStatus.AUTO_UPDATE_SUCCESS], self.statuses)
                self.assertIn(
                    requesting("V4TAC", mask_licence_keys_in_text(
                        self.update_url(second))),
                    self.pipeline.logs)
                for level, message in self.pipeline.logs:
                    self.assertNoKey(message)

    def testAnErrorForThe300NamesTheAddressThatAnswered(self):
        second = self.serve()
        answered = mask_licence_keys_in_text(self.update_url(second))
        self.redirect(self.update_url(second))
        self.data_file.product = "V4Enterprise"
        self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
            not_offered("V4Enterprise", answered))

        # A configured product isn't asked for again wherever the 300 is
        # from.
        self.redirect(self.update_url(second))
        self.data_file.url += "?Product=V4TAC"
        self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
            "HTTP status code '300' from data update service at '" +
            answered + "' for engine 'FakeEngine'")
        self.assertEqual(2, len(second.requests), second.requests)

    def testARedirectedSecondRequestIsFollowed(self):
        last = self.redirect(None)
        target = self.data_file.url
        second = self.redirect(target)
        # The first request is answered 300 and the second is redirected.
        ask = requests.get
        asked = []

        def get(url, **kwargs):
            asked.append(url)
            if len(asked) == 1:
                return response(300, offer(url))
            return ask(url, **kwargs)

        with mock.patch.object(requests, "get", get):
            self.assertTrue(self.service.update_data_file(self.data_file))

        self.assertEqual(
            [("/moved?Product=V4TAC", SINCE, None)], second.requests)
        self.assertEqual(1, len(last.requests))
        self.assertEqual([TAC_DATA], self.data_file.refreshed)

    def testTwentyRedirectsAreFollowedAndNoMore(self):
        # A relative address is on the server that gave it.
        server = self.redirect(
            lambda count: None if count == 21 else "/" + str(count))
        self.assertTrue(self.service.update_data_file(self.data_file))
        self.assertEqual(
            ["/moved"] + ["/" + str(count) for count in range(1, 21)],
            [path for path, since, authorization in server.requests])
        self.assertEqual([TAC_DATA], self.data_file.refreshed)

        server = self.redirect(lambda count: "/" + str(count))
        self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
            "HTTP status code '307' from data update service at '" +
            self.data_file.url + "' for engine 'FakeEngine'")
        self.assertEqual(21, len(server.requests))

    def testARedirectWithNoAddressEndsTheCheck(self):
        server = self.redirect("")
        self.assertCheckFails(
            UpdateStatus.AUTO_UPDATE_HTTPS_ERR,
            "HTTP status code '307' from data update service at '" +
            self.data_file.url + "' for engine 'FakeEngine'")
        self.assertEqual(1, len(server.requests))

    def testAUserNameInTheUrlIsSentToTheSameServerAlone(self):
        other = self.redirect(None)
        elsewhere = self.data_file.url
        server = self.redirect(None)
        here = self.data_file.url
        server.target = lambda count: {
            1: here + "/again", 2: elsewhere}.get(count)
        self.data_file.url = here.replace("http://", "http://user:word@")

        self.assertTrue(self.service.update_data_file(self.data_file))

        sent = requests.auth._basic_auth_str("user", "word")
        self.assertEqual(
            [("/moved", SINCE, sent), ("/moved/again", SINCE, sent)],
            server.requests)
        self.assertEqual([("/moved", SINCE, None)], other.requests)

    def testTheCookiesOfARedirectAreSent(self):
        server = self.redirect(
            lambda count: None if count == 2 else "/again")
        ask = requests.get
        sent = []

        def get(url, **kwargs):
            reply = ask(url, **kwargs)
            sent.append(reply.request.headers.get("Cookie"))
            return reply

        with mock.patch.object(requests, "get", get):
            self.service.update_data_file(self.data_file)
        self.assertEqual([None, "moved=yes"], sent)
        self.assertEqual(2, len(server.requests))


if __name__ == "__main__":
    unittest.main()
