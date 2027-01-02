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

import contextlib
import io
import platform
import re
import socket
import sys
import threading
import time
from time import sleep
import unittest
from wsgiref.simple_server import make_server
import gzip

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines_fiftyone import share_usage
from fiftyone_pipeline_engines_fiftyone.share_usage import ShareUsage
from flask import Flask, request, render_template
import requests
from unittest import mock

from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.flowelement import FlowElement


class UsingElement(FlowElement):
    """Accepts the evidence keys given, and adds no data."""

    def __init__(self, keys):
        super(UsingElement, self).__init__()
        self.datakey = "using"
        self.keys = keys

    def get_evidence_key_filter(self):
        return BasicListEvidenceKeyFilter(self.keys)

testHost = "127.0.0.1"
testPort = 5000
testEndpoint = f"http://{testHost}:{testPort}"


# The numbers the specification gives, written out here rather than read
# from the element, so that a test fails when the element does not keep to
# them.
CLEANUP_BOUND_SECONDS = 5
MINIMUM_ENTRIES_PER_MESSAGE = 50

# The part of a pause left when a test checks that the pause is still on. It
# is exact in binary, so the parts of a pause add up to the whole of it.
LAST_PART_OF_PAUSE_SECONDS = 0.125


class ManualClock:
    """!
    Stands in for time.monotonic and threading.Timer as the share usage
    module uses them. Its time moves only when the test calls advance, which
    runs the timers that are then due.
    """

    def __init__(self):
        self.now = 0
        # The timers started that are still to run.
        self.timers = []

    def monotonic(self):
        return self.now

    def make_timer(self, interval, function):
        return ManualTimer(self, interval, function)

    def advance(self, seconds):
        self.now += seconds
        for timer in [t for t in self.timers if t.due <= self.now]:
            self.timers.remove(timer)
            timer.function()


class ManualTimer:
    """!
    A timer of a ManualClock.
    """

    def __init__(self, clock, interval, function):
        self.clock = clock
        self.interval = interval
        self.function = function
        self.due = None

    def start(self):
        self.due = self.clock.now + self.interval
        self.clock.timers.append(self)

    def cancel(self):
        if self in self.clock.timers:
            self.clock.timers.remove(self)


class ReceiverThread(threading.Thread):

    def __init__(self, app):
        threading.Thread.__init__(self)
        self.server = make_server(testHost, testPort, app)
        self.ctx = app.app_context()
        self.ctx.push()

    def run(self):
        self.server.serve_forever()

    def shutdown(self):
        self.server.shutdown()

    def get_received(self):
        return self.server.get_app().received

app = Flask(__name__)
app.received = []
# When each request arrived, whatever the answer.
app.attempts = []
# The status the receiver answers with. Only data it accepts is received.
app.status = 200
# The content the receiver answers with.
app.body = ""
# How long in seconds the receiver holds a request before answering.
app.delay = 0
# Set to let a held request go at once.
app.delay_release = threading.Event()

@app.route('/', methods=['POST'])
def server():
    # Read before the request is counted, because a test that has seen the
    # request can change the status before the answer is made.
    status = app.status
    app.attempts.append(time.monotonic())
    if app.delay:
        app.delay_release.wait(app.delay)
    data = gzip.decompress(request.data).decode("utf8")
    if status == 200:
        app.received.append(data)
    return app.body, status


def client_ips(received):
    """!
    The client IPs in the usage data received.
    """
    ips = []
    for data in received:
        ips.extend(re.findall("<ClientIP>([^<]*)</ClientIP>", data))
    return ips


def entry_count(received):
    """!
    How many entries the usage data received holds. An entry that is queued
    before the sending thread takes the one ahead of it goes in the same
    message, so the number of messages can differ from one run to the next.
    """
    return sum(data.count("<Device>") for data in received)


######################################
# The Tests

class UsageTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.startReceiver()

    def setUp(self):
        app.received = []
        app.attempts = []
        app.status = 200
        app.body = ""
        app.delay = 0
        app.delay_release.clear()
        self.requests = 0
        self.logs = []

    @classmethod
    def tearDownClass(cls):
        cls.stopReceiver()

    @classmethod
    def startReceiver(cls):
        cls.receiver = ReceiverThread(app)
        cls.receiver.start()

    @classmethod
    def stopReceiver(cls):
        cls.receiver.shutdown()

    def wait_until_sent(self, usage):
        """!
        Wait until the element has sent what it decided to send. It decides
        while it processes a request, so when it has decided to send nothing
        there is nothing to wait for.
        """
        self.wait_for(
            lambda: not usage._sending,
            lambda: "The element did not finish sending.")

    def wait_for(self, condition, message):
        """!
        Wait for a condition, failing the test with the message if it is not
        met within 30 seconds.
        """
        end = time.monotonic() + 30
        while not condition():
            if time.monotonic() > end:
                self.fail(message())
            sleep(0.02)

    def manual_clock(self):
        """!
        A clock the test moves, which times the pauses of the elements made
        after this until the test ends.
        """
        clock = ManualClock()
        for module, name, stand_in in (
                (share_usage, "time",
                 mock.Mock(wraps=time, monotonic=clock.monotonic)),
                (threading, "Timer", clock.make_timer)):
            patch = mock.patch.object(module, name, stand_in)
            patch.start()
            self.addCleanup(patch.stop)
        return clock

    def back_off_pipeline(self, **settings):
        """!
        A pipeline whose usage sharing element sends each entry on its own.
        The element is closed when the test ends.
        """
        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint,
            **settings)
        pipeline = PipelineBuilder().add(usage).build()
        self.addCleanup(usage.close)
        return usage, pipeline

    def process_unique(self, pipeline):
        """!
        Process a request whose evidence no other request has, and return
        its client IP.
        """
        ip = f"10.0.{self.requests // 250}.{self.requests % 250 + 1}"
        self.requests += 1
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("server.client-ip", ip)
        flowdata.process()
        return ip

    def fail_sends(self, pipeline, count):
        """!
        Process requests one at a time, waiting for each to be sent, so each
        is a separate failed send.
        """
        app.status = 500
        for sent in range(1, count + 1):
            self.process_unique(pipeline)
            self.wait_for(
                lambda: len(app.attempts) == sent,
                lambda: f"Send {sent} was not made.")

    def test_back_off_pauses_then_drains_queue(self):
        """!
        Ten failed sends pause sending for two seconds, the defaults.
        Nothing is sent during the pause, the evidence processed during it
        is queued, and all of it is sent once the pause ends and the
        service answers, with no more requests processed.
        """

        clock = self.manual_clock()
        usage, pipeline = self.back_off_pipeline()
        self.fail_sends(pipeline, 10)
        self.wait_for(
            lambda: clock.timers,
            lambda: "Ten failed sends did not start a pause.")

        clock.advance(2 - LAST_PART_OF_PAUSE_SECONDS)
        queued = [self.process_unique(pipeline) for i in range(5)]
        self.assertFalse(
            usage._sending, "The pause ended before two seconds.")
        self.assertEqual(
            len(app.attempts), 10,
            "Sends were made during the pause that ten failed sends "
            "should have started.")

        app.status = 200
        clock.advance(LAST_PART_OF_PAUSE_SECONDS)
        self.wait_for(
            lambda: all(ip in client_ips(app.received) for ip in queued),
            lambda: "The evidence processed during the pause was not all "
                f"sent once the service answered. Sent: "
                f"{client_ips(app.received)}")

    def test_back_off_close_while_paused(self):
        """!
        Closing while paused returns at once rather than waiting for the
        pause to end, and sends nothing.
        """

        clock = self.manual_clock()
        usage, pipeline = self.back_off_pipeline()
        self.fail_sends(pipeline, 10)
        self.wait_for(
            lambda: clock.timers,
            lambda: "Ten failed sends did not start a pause.")
        # Closing sleeps only while a send is still ending, so wait for that.
        self.wait_until_sent(usage)
        self.process_unique(pipeline)
        self.process_unique(pipeline)

        # The clock has stopped, so the pause can't end, and closing isn't
        # ended by its own bound before the wait below fails the test.
        usage.cleanup_timeout_seconds = 60
        closed = []
        slept = []

        def close():
            usage.close()
            closed.append(True)

        with mock.patch.object(
                share_usage.time, "sleep", side_effect=slept.append):
            threading.Thread(target=close, daemon=True).start()
            self.wait_for(
                lambda: closed,
                lambda: "Closing waited for the pause, or failed.")
        self.assertEqual([], slept, "Closing slept during the pause.")
        self.assertEqual(
            len(app.attempts), 10,
            "A send was made during the pause or when closing.")

    def test_back_off_delay_grows_to_maximum(self):
        """!
        Each failed send after a pause multiplies the delay, and the delay
        stops growing at the maximum.
        """

        clock = self.manual_clock()
        usage, pipeline = self.back_off_pipeline(
            failures_to_enter_recovery=1,
            initial_recovery_delay_seconds=0.5,
            max_recovery_delay_seconds=1.0)
        app.status = 500
        self.process_unique(pipeline)

        # The initial delay, the delay doubled, and the delay held at the
        # maximum.
        for sent, pause in enumerate([0.5, 1.0, 1.0], start=1):
            self.wait_for(
                lambda: clock.timers,
                lambda: f"Failed send {sent} did not start a pause.")

            clock.advance(pause - LAST_PART_OF_PAUSE_SECONDS)
            self.process_unique(pipeline)
            self.assertFalse(
                usage._sending,
                f"Pause {sent} ended before {pause} seconds.")
            self.assertEqual(
                sent, len(app.attempts),
                f"A send was made during pause {sent}.")

            clock.advance(LAST_PART_OF_PAUSE_SECONDS)
            self.wait_for(
                lambda: len(app.attempts) == sent + 1,
                lambda: f"No send was made when pause {sent} should have "
                f"ended, after {pause} seconds.")

    def test_back_off_full_queue_drops_new_evidence(self):
        """!
        When the queue fills during a pause, new evidence is dropped and
        what was queued first is sent once sending resumes.
        """

        clock = self.manual_clock()
        usage, pipeline = self.back_off_pipeline(
            max_queue_size=4,
            failures_to_enter_recovery=1,
            initial_recovery_delay_seconds=2,
            max_recovery_delay_seconds=2)
        self.fail_sends(pipeline, 1)
        self.wait_for(
            lambda: clock.timers,
            lambda: "The failed send did not start a pause.")

        kept = [self.process_unique(pipeline) for i in range(4)]
        dropped = [self.process_unique(pipeline) for i in range(6)]
        app.status = 200
        clock.advance(2)

        self.wait_for(
            lambda: all(ip in client_ips(app.received) for ip in kept),
            lambda: "The evidence queued during the pause was not all sent. "
                f"Sent: {client_ips(app.received)}")
        self.wait_until_sent(usage)
        for ip in dropped:
            self.assertNotIn(
                ip, client_ips(app.received),
                "Evidence processed when the queue was full was sent.")

    def test_full_queue_logs_without_a_message_per_entry(self):
        """!
        Entries discarded because the queue is full are logged, but not with
        a message for each entry discarded.
        """

        clock = self.manual_clock()
        usage, pipeline = self.back_off_pipeline(
            max_queue_size=4,
            failures_to_enter_recovery=1,
            initial_recovery_delay_seconds=2,
            max_recovery_delay_seconds=2)
        usage._log = lambda level, message: self.logs.append((level, message))
        self.fail_sends(pipeline, 1)
        self.wait_for(
            lambda: clock.timers,
            lambda: "The failed send did not start a pause.")
        self.logs.clear()

        for i in range(10):
            self.process_unique(pipeline)

        full = [log for log in self.logs if "full" in log[1]]
        self.assertGreaterEqual(
            len(full), 1, "Discarding entries was not logged.")
        self.assertLess(
            len(full), 6, "A message was logged for each entry discarded.")
        self.assertEqual("warning", full[0][0])

    def test_failed_answer_logs_status_and_content(self):
        """!
        A send answered with anything other than 200 logs the status code and
        the content of the answer.
        """

        usage, pipeline = self.back_off_pipeline()
        usage._log = lambda level, message: self.logs.append((level, message))
        app.body = "the service says no"

        self.fail_sends(pipeline, 1)

        self.wait_for(
            lambda: any("500" in log[1] for log in self.logs),
            lambda: f"The status code was not logged. Logged: {self.logs}")
        failed = [log for log in self.logs if "500" in log[1]][0]
        self.assertIn("the service says no", failed[1])

    def test_failed_send_prints_nothing(self):
        """!
        A send that cannot be made is logged and does not print.
        """

        usage, pipeline = self.back_off_pipeline(request_timeout=1)
        usage._log = lambda level, message: self.logs.append((level, message))
        usage.endpoint = "http://127.0.0.1:1"
        printed = io.StringIO()

        with contextlib.redirect_stdout(printed):
            self.process_unique(pipeline)
            self.wait_for(
                lambda: any("failed sending" in log[1] for log in self.logs),
                lambda: f"The failed send was not logged. Logged: {self.logs}")

        self.assertEqual("", printed.getvalue())

    def test_message_holds_up_to_twice_the_package_size(self):
        """!
        A message holds the requested package size or more entries, up to
        twice the package size, so a queue that filled during a pause drains
        in fewer messages.
        """

        clock = self.manual_clock()
        usage = ShareUsage(
            requested_package_size=2,
            endpoint=testEndpoint,
            failures_to_enter_recovery=1,
            initial_recovery_delay_seconds=1,
            max_recovery_delay_seconds=1)
        pipeline = PipelineBuilder().add(usage).build()
        self.addCleanup(usage.close)
        app.status = 500
        self.process_unique(pipeline)
        self.process_unique(pipeline)
        self.wait_for(
            lambda: clock.timers,
            lambda: "The first failed send did not start a pause.")
        for i in range(6):
            self.process_unique(pipeline)

        app.status = 200
        clock.advance(1)
        self.wait_for(
            lambda: len(client_ips(app.received)) == 6,
            lambda: f"Not all entries were sent: {client_ips(app.received)}")

        sizes = [len(client_ips([data])) for data in app.received]
        self.assertEqual(
            [4, 2], sizes,
            "The messages did not hold up to twice the package size.")

    def test_close_sends_fewer_entries_than_the_package_size(self):
        """!
        Closing sends the entries still queued, even when there are fewer
        than the requested package size.
        """

        usage = ShareUsage(
            requested_package_size=5,
            endpoint=testEndpoint)
        pipeline = PipelineBuilder().add(usage).build()
        ips = [self.process_unique(pipeline) for i in range(2)]
        self.assertEqual([], app.received)

        usage.close()

        self.assertEqual(ips, client_ips(app.received))

    def closing_pipeline(self, **settings):
        """!
        A pipeline whose usage sharing element sends nothing until it is
        closed, as the tests queue fewer than ten entries, then sends two
        entries in each message, so that closing sends the entries queued in
        more than one message.
        """
        usage = ShareUsage(
            requested_package_size=10,
            endpoint=testEndpoint,
            **settings)
        usage._log = lambda level, message: self.logs.append(
            (level, message))
        usage._message_size = 2
        pipeline = PipelineBuilder().add(usage).build()
        return usage, pipeline

    def test_close_keeps_sending_after_a_failed_send(self):
        """!
        A failed send while closing does not stop closing from sending the
        rest of the queue, as only a pause after failed sends does.
        """

        usage, pipeline = self.closing_pipeline()
        ips = [self.process_unique(pipeline) for i in range(4)]
        self.assertEqual([], app.attempts)
        sends = []
        send = usage.send_thread

        def first_send_fails(endpoint, data):
            sends.append(data)
            return False if len(sends) == 1 else send(endpoint, data)

        usage.send_thread = first_send_fails
        usage.close()

        self.assertEqual(
            2, len(sends),
            "Closing did not send the second message after the first "
            "failed.")
        self.assertEqual(ips[2:], client_ips(app.received))

    def test_close_stops_sending_when_failed_sends_start_a_pause(self):
        """!
        Failed sends while closing count towards the back-off, and once they
        start a pause closing sends nothing more and logs how many entries
        were left.
        """

        usage, pipeline = self.closing_pipeline(
            failures_to_enter_recovery=2)
        for i in range(8):
            self.process_unique(pipeline)
        app.status = 500

        usage.close()

        self.assertEqual(
            2, len(app.attempts),
            "Closing did not stop at the pause the second failed send "
            "started.")
        left = [log for log in self.logs
                if "4 usage sharing entries were not sent" in log[1]]
        self.assertEqual(
            1, len(left),
            f"The entries left were not logged once. Logged: {self.logs}")

    def test_close_stops_sending_after_the_cleanup_bound(self):
        """!
        Closing stops after the five seconds the specification allows,
        rather than waiting for a service that does not answer, and logs a
        warning counting the entries it discarded.
        """

        app.delay = CLEANUP_BOUND_SECONDS + 5
        # Let the held request go as soon as the test is done with it.
        self.addCleanup(app.delay_release.set)
        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)
        usage._log = lambda level, message: self.logs.append(
            (level, message))
        pipeline = PipelineBuilder().add(usage).build()
        self.process_unique(pipeline)
        self.wait_for(
            lambda: len(app.attempts) == 1,
            lambda: "The first send was not made, so nothing was holding "
            "sending up when closing.")
        for i in range(5):
            self.process_unique(pipeline)

        start = time.monotonic()
        usage.close()
        took = time.monotonic() - start

        self.assertLess(
            took, CLEANUP_BOUND_SECONDS + 2,
            f"Closing took {took:.2f} seconds, so it waited for the service "
            "rather than stopping at the bound.")
        self.assertGreaterEqual(
            took, CLEANUP_BOUND_SECONDS - 0.5,
            f"Closing took {took:.2f} seconds, so it gave up before the "
            "bound.")
        warnings = [log for log in self.logs if "did not finish" in log[1]]
        self.assertEqual(
            1, len(warnings),
            f"The entries discarded were not logged once. Logged: "
            f"{self.logs}")
        self.assertEqual(
            ("warning",
             "Usage sharing stopped sending when closing down, because it "
             f"did not finish within {CLEANUP_BOUND_SECONDS} seconds. 5 "
             "entries were left in the queue and discarded."),
            warnings[0])

        # Let the held message go and wait for it to arrive, so that
        # nothing from this element lands in another test.
        app.delay_release.set()
        self.wait_for(
            lambda: len(app.received) == 1,
            lambda: "The held message did not arrive once it was let go.")

    def test_minimum_entries_per_message_default(self):
        """!
        The default minimum entries per message is the 50 the specification
        gives, so no message is started before 50 entries are queued.
        """

        usage = ShareUsage(endpoint=testEndpoint)
        pipeline = PipelineBuilder().add(usage).build()
        self.addCleanup(usage.close)
        self.assertEqual(
            MINIMUM_ENTRIES_PER_MESSAGE, usage.requested_package_size,
            "The default is not the 50 the specification gives.")

        for i in range(MINIMUM_ENTRIES_PER_MESSAGE - 1):
            self.process_unique(pipeline)
        sleep(0.5)
        self.assertEqual(
            0, len(app.attempts),
            "A message was started before 50 entries were queued.")

        self.process_unique(pipeline)
        self.wait_for(
            lambda: len(client_ips(app.received))
            == MINIMUM_ENTRIES_PER_MESSAGE,
            lambda: "The fiftieth entry did not start a message. Sent: "
            f"{len(client_ips(app.received))}")

    def test_back_off_invalid_settings(self):
        """!
        Settings the pause cannot work with are rejected.
        """

        for settings in [
                {"failures_to_enter_recovery": 0},
                {"failures_to_enter_recovery": 101},
                {"failures_to_enter_recovery": 2.5},
                {"failures_window_seconds": 0},
                {"initial_recovery_delay_seconds": 0},
                {"max_recovery_delay_seconds": -1},
                {"recovery_multiplier": 0.5},
                {"max_queue_size": 0}]:
            with self.assertRaises(ValueError, msg=str(settings)):
                ShareUsage(
                    requested_package_size=1,
                    endpoint=testEndpoint,
                    **settings)

    def test_data_received(self):
        """!
        Check that data is received from the share usage element. 
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint = testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        
    def test_data_correct(self):
        """!
        Check that the data received from the share usage element is correct.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertIsNotNone(app.received[0])
        self.assertGreater(len(app.received[0]), 0)
        self.assertRegex(app.received[0], "^<Devices><Device>.*")
        self.assertRegex(app.received[0], ".*</Device></Devices>$")
        self.assertIn("<Language>Python</Language>", app.received[0])
        self.assertIn(f"<LanguageVersion>{platform.python_version()}</LanguageVersion>", app.received[0])
        self.assertIn(f"<Platform>{platform.system()} {platform.release()}</Platform>", app.received[0])
        self.assertIn(
            "<FlowElement>fiftyone_pipeline_engines_fiftyone.share_usage.ShareUsage"
            "</FlowElement>", app.received[0])

    def test_includes_header(self):
        """!
        Check that the data received from the share usage element contains the
        headers which were in the evidence.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        uaValue = "some user agent.."
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("header.user-agent", uaValue)
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertIsNotNone(app.received[0])
        self.assertGreater(len(app.received[0]), 0)
        self.assertIn(f"<header Name=\"user-agent\">{uaValue}</header>", app.received[0]);

    def test_client_ip(self):
        """!
        Check that the data received from the share usage element includes
        the client IP from the evidence.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        ip = "1.2.3.4"
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("server.client-ip", ip)
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertIsNotNone(app.received[0])
        self.assertGreater(len(app.received[0]), 0)
        self.assertIn(f"<ClientIP>{ip}</ClientIP>", app.received[0]);

    def test_two_events_first(self):
        """!
        Check that a single event is not sent when the requested package
        size is 2.
        """

        usage = ShareUsage(
            requested_package_size=2,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 0)
        self.assertEqual(len(usage.share_data), 1)

    def test_two_events_second(self):
        """!
        Check that a single event is not sent when the requested package
        size is 2.
        """

        usage = ShareUsage(
            requested_package_size=2,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata1 = pipeline.create_flowdata()
        flowdata1.evidence.add("header.user-agent", "ua 1")
        flowdata1.process()
        flowdata2 = pipeline.create_flowdata()
        flowdata2.evidence.add("header.user-agent", "ua 2")
        flowdata2.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertIn("ua 1", app.received[0])
        self.assertIn("ua 2", app.received[0])

    def test_ignore_headers(self):
        """!
        Check that the share usage element respects the headerBlacklist.
        When header names are added to the list, values for them should
        not be included in the data shared.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint,
            header_blacklist=[ "x-forwarded-for", "forwarded-for" ])

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("header.user-agent", "some user agent")
        flowdata.evidence.add("header.x-forwarded-for", "5.6.7.8")
        flowdata.evidence.add("header.forwarded-for", "2001::")
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertNotIn("x-forwarded-for", app.received[0])
        self.assertNotIn("forwarded-for", app.received[0])

    def test_queue_cleared(self):

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("header.user-agent", "some user agent")
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertEqual(len(usage.share_data), 0)

    def test_session_and_sequence(self):
        """!
        Check that session and sequence values are included.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("query.session-id", "1")
        flowdata.evidence.add("query.sequence", "1")
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertIn("<SessionId>1</SessionId>", app.received[0])
        # The Sequence Element is the first element, so it has added one to the
        # sequence by the time usage sharing reads it.
        self.assertIn("<Sequence>2</Sequence>", app.received[0])

    def test_invalid_char(self):
        """!
        Check that invalid characters are escaped correctly.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("header.user-agent", "1" + chr(0x1f) + "2")
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertNotIn(chr(0x1f), app.received[0])
        self.assertIn('<header Name="user-agent" escaped="true">1\\x001f2</header>', app.received[0])

    def test_truncated_value(self):
        """!
        Check that long values are truncated correctly.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        ua = "X" * 10001

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("header.user-agent", ua)
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertIn("truncated=\"true\"", app.received[0])
        self.assertNotIn(ua, app.received[0])
        self.assertIn(f'<header Name="user-agent" truncated="true">{"X" * 10000}</header>', app.received[0])

    def test_send_more_than_once(self):
        """!
        Check that the queue of data is correctly reset, and used for the
        next set of requests.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata1 = pipeline.create_flowdata()
        flowdata1.evidence.add("header.user-agent", "ua 1")
        flowdata1.process()
        # The first is sent before the second is queued, so they can't go in
        # one message.
        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        flowdata2 = pipeline.create_flowdata()
        flowdata2.evidence.add("header.user-agent", "ua 2")
        flowdata2.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 2)
        self.assertEqual(len(usage.share_data), 0)
        received = "\n".join(app.received)
        self.assertIn("ua 1", received)
        self.assertIn("ua 2", received)

    def test_low_percentage(self):
        """!
        Check that small portion sharing is done correctly.
        """

        usage = ShareUsage(
            requested_package_size=10,
            share_percentage=0.01,
            endpoint=testEndpoint)
        self.addCleanup(usage.close)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()

        # Counts the requests the element chooses to share, rather than
        # waiting for a message to reach the receiver, so the count does not
        # depend on when a sending thread runs.
        with mock.patch.object(
                usage, "add_to_share_usage",
                wraps=usage.add_to_share_usage) as shared:
            requiredEvents = 0
            while shared.call_count < usage.requested_package_size and \
                    requiredEvents <= 10000:
                flowdata = pipeline.create_flowdata()
                flowdata.evidence.add("server.client-ip", "1.2.3.4")
                flowdata.evidence.add(
                    "header.user-agent", f"ua {requiredEvents}")
                flowdata.process()
                requiredEvents = requiredEvents + 1

        # On average, the number of required events should be around
        # 1000. However, as it's chance based it can vary
        # significantly. We only want to catch any gross errors so just
        # make sure the value is of the expected order of magnitude.
        self.assertGreater(requiredEvents, 100,
            "Expected the number of required events to be at least " +
            f"100, but was actually '{requiredEvents}'")
        self.assertLess(requiredEvents, 10000,
            "Expected the number of required events to be less than " +
            f"10,000, but was actually '{requiredEvents}'")

    def test_escapes_xml_characters(self):
        """!
        Check that XML characters are escaped correctly.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("header.user-agent", '"\'&><')
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertIsNotNone(app.received[0])
        self.assertGreater(len(app.received[0]), 0)
        self.assertIn('&quot;', app.received[0])
        self.assertIn('&apos;', app.received[0])
        self.assertIn('&lt;', app.received[0])
        self.assertIn('&gt;', app.received[0])
        self.assertIn('&amp;', app.received[0])


    def test_default_shares_only_accepted_evidence(self):
        """!
        Check that with no options the element shares headers and the
        51Degrees cookies and parameters, and leaves out other cookies, the
        Cookie header, and other query string and form parameters.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("header.user-agent", "some user agent")
        flowdata.evidence.add("cookie.51d_screenpixelswidth", "1080")
        flowdata.evidence.add("query.51d_gethighentropyvalues", "hev")
        flowdata.evidence.add("cookie.sessionid", "cookie value")
        flowdata.evidence.add("header.cookie", "sessionid=header value")
        flowdata.evidence.add("query.password", "password value")
        flowdata.evidence.add("query.id.email", "email value")
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertIn('<header Name="user-agent">some user agent</header>', app.received[0])
        self.assertIn('<cookie Name="51d_screenpixelswidth">1080</cookie>', app.received[0])
        self.assertIn('<query Name="51d_gethighentropyvalues">hev</query>', app.received[0])
        self.assertNotIn("cookie value", app.received[0])
        self.assertNotIn("header value", app.received[0])
        self.assertNotIn("password value", app.received[0])
        self.assertNotIn("email value", app.received[0])

    def test_never_shared_evidence(self):
        """!
        Check that the email address, the salt for hashed email
        identifiers, the query string and the path are not shared, though
        the rules for their prefixes would share them.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("header.user-agent", "some user agent")
        flowdata.evidence.add("id.email", "email value")
        flowdata.evidence.add("header.id.salt", "salt value")
        flowdata.evidence.add("server.request-query", "query string value")
        flowdata.evidence.add("server.request-path", "path value")
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertIn("some user agent", app.received[0])
        self.assertNotIn("email value", app.received[0])
        self.assertNotIn("salt value", app.received[0])
        self.assertNotIn("query string value", app.received[0])
        self.assertNotIn("path value", app.received[0])

    def test_a_sealed_result_and_its_page_are_not_sent(self):
        """!
        Check that neither is sent, though an element before usage sharing
        accepts both, from the evidence and from the web request, and that
        another parameter it accepts is.
        """

        parameters = {
            "query.humanconfidence": "sealed value",
            "query.humanconfidencepage": "page value",
            "query.campaign": "campaign value"}
        for share_all in (False, True):
            for in_request in (False, True):
                with self.subTest(share_all=share_all, in_request=in_request):
                    app.received = []
                    pipeline = (PipelineBuilder())\
                        .add(UsingElement(list(parameters)))\
                        .add(ShareUsage(
                            requested_package_size=1,
                            endpoint=testEndpoint,
                            share_all=share_all))\
                        .build()
                    flowdata = pipeline.create_flowdata()
                    if in_request:
                        flowdata.evidence.add(
                            "server.http-request", dict(parameters))
                    else:
                        for key, value in parameters.items():
                            flowdata.evidence.add(key, value)
                    flowdata.process()

                    self.wait_for(
                        lambda: app.received, lambda: "nothing was sent")
                    self.assertEqual(len(app.received), 1)
                    self.assertIn(
                        '<query Name="campaign">campaign value</query>',
                        app.received[0])
                    self.assertNotIn("sealed value", app.received[0])
                    self.assertNotIn("page value", app.received[0])
                    # The elements that read them still have them.
                    # The web request is with the evidence no element accepts.
                    source = flowdata.evidence.get_unaccepted()[
                        "server.http-request"] \
                        if in_request else flowdata.evidence.get_all()
                    for key, value in parameters.items():
                        self.assertEqual(value, source[key])

    def test_a_request_that_differs_only_in_a_sealed_result_is_a_repeat(self):
        """!
        Check that two requests that differ only in the sealed result and its
        page are one to usage sharing, and that one that differs in another
        parameter the Pipeline accepts is not.
        """

        keys = ["query.humanconfidence", "query.humanconfidencepage",
                "query.campaign"]
        for share_all in (False, True):
            with self.subTest(share_all=share_all):
                app.received = []
                pipeline = (PipelineBuilder())\
                    .add(UsingElement(keys))\
                    .add(ShareUsage(
                        requested_package_size=1,
                        endpoint=testEndpoint,
                        share_all=share_all))\
                    .build()
                for values in (
                        ("result 1", "page 1", "campaign one"),
                        ("result 2", "page 2", "campaign one"),
                        ("result 2", "page 2", "campaign two")):
                    flowdata = pipeline.create_flowdata()
                    for key, value in zip(keys, values):
                        flowdata.evidence.add(key, value)
                    flowdata.process()

                # Entries are sent in order, so nothing more of the first two
                # comes after the third.
                self.wait_for(
                    lambda: "campaign two" in "".join(app.received),
                    lambda: "the third was not sent")
                everything = "".join(app.received)
                self.assertEqual(1, everything.count("campaign one"))
                self.assertEqual(1, everything.count("campaign two"))

    def test_share_all(self):
        """!
        Check that sharing all evidence shares what the other rules leave
        out, but not the evidence that is never shared, a cookie that
        does not start 51D_, or a parameter that neither starts 51D_ nor is
        used by the Pipeline.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint,
            share_all=True)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("cookie.sessionid", "cookie value")
        flowdata.evidence.add("cookie.51d_screenpixelswidth", "1080")
        flowdata.evidence.add("query.campaign", "campaign value")
        flowdata.evidence.add("query.id.email", "email value")
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertNotIn("cookie value", app.received[0])
        self.assertIn('<cookie Name="51d_screenpixelswidth">1080</cookie>', app.received[0])
        self.assertNotIn("campaign value", app.received[0])
        self.assertNotIn("email value", app.received[0])

    def test_parameter_names_with_dots(self):
        """!
        Check that a query string parameter whose name contains a dot is
        matched by its whole name against the evidence the Pipeline uses.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(UsingElement(["query.valid.email"]))\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("query.valid.email", "valid value")
        flowdata.evidence.add("query.valid", "first part value")
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertIn('<query Name="valid.email">valid value</query>', app.received[0])
        self.assertNotIn("first part value", app.received[0])

    def test_empty_query_whitelist(self):
        """!
        Check that, with sharing every parameter turned off, an empty
        list of parameters to share and None both share only those
        starting 51D_.
        """

        for query_whitelist in ([], None):
            app.received = []
            usage = ShareUsage(
                requested_package_size=1,
                endpoint=testEndpoint,
                share_all_query_string_parameters=False,
                query_whitelist=query_whitelist,
                header_blacklist=["x-secret"])

            pipeline = (PipelineBuilder())\
                .add(usage)\
                .build()
            flowdata = pipeline.create_flowdata()
            flowdata.evidence.add("query.51d_param", "fiftyone value")
            flowdata.evidence.add("query.campaign", "campaign value")
            flowdata.process()

            self.wait_until_sent(usage)
            self.assertEqual(len(app.received), 1)
            self.assertIn("fiftyone value", app.received[0])
            self.assertNotIn("campaign value", app.received[0])

    def test_session_cookie(self):
        """!
        Check that with session tracking on the tracker reads the session
        cookie, which the element does not accept as evidence, and that
        neither it nor any other ordinary cookie is shared.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint,
            cookie="sessionid",
            track_session=True)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("header.user-agent", "some user agent")
        flowdata.evidence.add("cookie.sessionid", "session value")
        flowdata.evidence.add("cookie._ga", "analytics value")
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertFalse(usage.get_evidence_key_filter()
                         .filter_evidence_key("cookie.sessionid"))
        self.assertTrue(usage.tracker_evidence_key_filter
                        .filter_evidence_key("cookie.sessionid"))
        self.assertEqual(len(app.received), 1)
        self.assertIn("some user agent", app.received[0])
        self.assertNotIn("session value", app.received[0])
        self.assertNotIn("analytics value", app.received[0])

    def test_session_cookie_without_session_tracking(self):
        """!
        Check that session tracking is off by default, and that naming the
        session cookie then has no effect. The cookie is not kept, and
        evidence already shared is not shared again for a new session.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint,
            cookie="sessionid")

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        for session in ("session value 1", "session value 2"):
            flowdata = pipeline.create_flowdata()
            flowdata.evidence.add("header.user-agent", "repeated user agent")
            flowdata.evidence.add("cookie.sessionid", session)
            flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(entry_count(app.received), 1)
        self.assertNotIn("session value", app.received[0])
        self.assertFalse(usage.get_evidence_key_filter().filter_evidence_key("cookie.sessionid"))
        self.assertFalse(usage.track_session)

    def test_session_tracking(self):
        """!
        Check that with session tracking on, evidence already shared is
        shared again for a new session but not for a repeat in the same
        session, and that the session cookie is not shared.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint,
            cookie="sessionid",
            track_session=True)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        for session in ("session value 1", "session value 1", "session value 2"):
            flowdata = pipeline.create_flowdata()
            flowdata.evidence.add("header.user-agent", "repeated user agent")
            flowdata.evidence.add("cookie.sessionid", session)
            flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(entry_count(app.received), 2)
        received = "\n".join(app.received)
        self.assertEqual(received.count("repeated user agent"), 2)
        self.assertNotIn("session value", received)

    def test_ordinary_cookie_with_header_blacklist(self):
        """!
        Check that an ordinary cookie is left out without an error when
        some headers are not to be shared.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint,
            header_blacklist=["x-secret"])

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("header.user-agent", "some user agent")
        flowdata.evidence.add("header.x-secret", "secret value")
        flowdata.evidence.add("cookie.csrftoken", "token value")
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertIn("some user agent", app.received[0])
        self.assertNotIn("secret value", app.received[0])
        self.assertNotIn("token value", app.received[0])

    def test_repeat_with_new_sequence_not_shared(self):
        """!
        Check that a request differing from one already shared only in
        its session id and sequence number is not shared again.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        for session, sequence in (("session 1", "1"), ("session 2", "2")):
            flowdata = pipeline.create_flowdata()
            flowdata.evidence.add("header.user-agent", "repeated user agent")
            flowdata.evidence.add("query.session-id", session)
            flowdata.evidence.add("query.sequence", sequence)
            flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(entry_count(app.received), 1)
        self.assertIn("<SessionId>session 1</SessionId>", app.received[0])

    def test_evidence_without_a_prefix(self):
        """!
        Check that evidence whose key has no prefix is shared without an
        error.
        """

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=testEndpoint)

        pipeline = (PipelineBuilder())\
            .add(usage)\
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("nodot", "no prefix value")
        flowdata.process()

        self.wait_until_sent(usage)
        self.assertEqual(len(app.received), 1)
        self.assertIn("<nodot>no prefix value</nodot>", app.received[0])

    def test_timeout(self):
        # this tests just verifies that there is a timeout and that the tests actually complete
        # even if the server takes the connection and never answers
        silent = socket.create_server((testHost, 0))
        self.addCleanup(silent.close)

        usage = ShareUsage(
            requested_package_size=1,
            endpoint=f"http://{testHost}:{silent.getsockname()[1]}",
            request_timeout=1 #really short request time out
        )
        logs = []
        usage._log = lambda level, message: logs.append((level, message))

        pipeline = (PipelineBuilder()) \
            .add(usage) \
            .build()
        flowdata = pipeline.create_flowdata()
        flowdata.evidence.add("header.user-agent", '"\'&><')
        flowdata.process()

        # Closing waits for the send, which times out, so no sending thread
        # outlives the test and posts while a later test stands in for
        # requests.post.
        usage.close()
        self.assertFalse(usage._sending)
        self.assertEqual(1, len(logs), logs)
        self.assertEqual("error", logs[0][0])
        self.assertIn("Read timed out", logs[0][1])
