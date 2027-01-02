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

"""
What usage sharing makes at its first use rather than with the element, what
it does with no lock held, and how it starts again in a child process.
Sending is stood in for, so no message leaves the process.
"""

import os
import select
import signal
import threading
import time
import unittest
import warnings
from unittest import mock

from fiftyone_pipeline_core.pipelinebuilder import PipelineBuilder
from fiftyone_pipeline_engines_fiftyone import share_usage
from fiftyone_pipeline_engines_fiftyone.share_usage import ShareUsage

NO_DEFAULT_ELEMENTS = {
    "add_javascript_builder": False,
    "use_setheader_properties": False,
}

# The longest the tests wait for anything. It only stops a test that would
# otherwise never end, and is never a measure of speed.
GUARD_SECONDS = 10

# How often a test looks again at something it is waiting for.
POLL_SECONDS = 0.01

# A pause far longer than any test, so that it lasts while the test runs.
LONG_PAUSE_SECONDS = 3600

SERVER_IP = "192.0.2.10"


def wait_until(condition):
    end = time.monotonic() + GUARD_SECONDS
    while not condition():
        if time.monotonic() > end:
            return False
        time.sleep(POLL_SECONDS)
    return True


class ShareUsageProcessTests(unittest.TestCase):

    def build(self, accepted=True, package_size=1):
        """!
        An element in a Pipeline, and the list of the messages it sends.
        """
        sent = []
        usage = ShareUsage(
            requested_package_size=package_size,
            endpoint="http://127.0.0.1:9",
            failures_to_enter_recovery=1,
            initial_recovery_delay_seconds=LONG_PAUSE_SECONDS,
            max_recovery_delay_seconds=LONG_PAUSE_SECONDS)

        def send(endpoint, data):
            sent.append(data)
            return accepted

        usage.send_thread = send
        self.addCleanup(usage.close)
        pipeline = PipelineBuilder(NO_DEFAULT_ELEMENTS).add(usage).build()
        return usage, pipeline, sent

    def process(self, pipeline, user_agent):
        flow_data = pipeline.create_flowdata()
        flow_data.evidence.add("header.user-agent", user_agent)
        flow_data.process()

    def in_a_child(self, check):
        """!
        Whether the check holds in a child process forked now.
        """
        reader, writer = os.pipe()
        with warnings.catch_warnings():
            # Forking while threads run is the case these tests are about.
            warnings.simplefilter("ignore", DeprecationWarning)
            child = os.fork()
        if child == 0:
            try:
                os.write(writer, b"1" if check() else b"0")
            finally:
                # Whatever is raised, the child runs none of the other tests.
                os._exit(0)
        os.close(writer)
        try:
            # The child's own waits end before this one does.
            ready, _, _ = select.select([reader], [], [], 3 * GUARD_SECONDS)
            return bool(ready) and os.read(reader, 1) == b"1"
        finally:
            os.kill(child, signal.SIGKILL)
            os.waitpid(child, 0)
            os.close(reader)

    def test_the_thread_pool_is_made_at_its_first_use(self):
        usage, pipeline, sent = self.build()
        made = []
        make = share_usage.ThreadPoolExecutor

        def record(*args, **kwargs):
            made.append(make(*args, **kwargs))
            return made[-1]

        with mock.patch.object(share_usage, "ThreadPoolExecutor", record):
            for number in range(3):
                self.process(pipeline, "agent %d" % number)
                self.assertTrue(wait_until(
                    lambda: len(sent) == number + 1 and not usage._sending))

        self.assertEqual(1, len(made))
        self.assertIs(made[0], usage.thread_pool)

    def test_threads_that_come_first_at_once_are_given_one_thread_pool(self):
        usage, _, _ = self.build()
        make = share_usage.ThreadPoolExecutor
        # Each has made a pool before either is given one.
        both = threading.Barrier(2)
        given = []

        def make_together(*args, **kwargs):
            pool = make(*args, **kwargs)
            both.wait(GUARD_SECONDS)
            return pool

        with mock.patch.object(
                share_usage, "ThreadPoolExecutor", make_together):
            threads = [threading.Thread(
                target=lambda: given.append(usage.thread_pool))
                for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(GUARD_SECONDS)

        self.assertEqual(2, len(given))
        self.assertIs(given[0], given[1])
        self.assertFalse(both.broken)

    def test_a_thread_pool_that_is_set_is_the_one_used(self):
        usage, pipeline, sent = self.build()
        pool = share_usage.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="Set")
        self.addCleanup(pool.shutdown)
        send = usage.send_thread
        senders = []

        def record(endpoint, data):
            senders.append(threading.current_thread().name)
            return send(endpoint, data)

        usage.send_thread = record
        usage.thread_pool = pool
        self.assertIs(pool, usage.thread_pool)
        self.process(pipeline, "agent")
        self.assertTrue(wait_until(lambda: len(sent) == 1))
        self.assertTrue(senders[0].startswith("Set"), senders)

    @unittest.skipUnless(hasattr(os, "fork"), "needs os.fork")
    def test_a_child_makes_its_own_thread_pool_where_one_was_set(self):
        usage, pipeline, sent = self.build()
        pool = share_usage.ThreadPoolExecutor(max_workers=1)
        self.addCleanup(pool.shutdown)
        # Its thread is running, and the child does not have it.
        pool.submit(lambda: None).result(GUARD_SECONDS)
        usage.thread_pool = pool

        def sends():
            self.process(pipeline, "agent")
            return wait_until(lambda: len(sent) == 1) and \
                usage.thread_pool is not pool

        self.assertTrue(self.in_a_child(sends))
        self.assertIs(pool, usage.thread_pool)

    def test_a_lookup_that_cannot_be_started_is_started_by_the_next_record(
            self):
        entered = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def never_answers():
            entered.set()
            release.wait(3 * GUARD_SECONDS)

        with mock.patch.object(share_usage, "host_address", never_answers):
            usage, pipeline, sent = self.build()
            # The lookup is in the stand-in before the real one is put back.
            self.assertTrue(entered.wait(GUARD_SECONDS))
        # What a child process does first, here with no fork.
        usage._after_fork()
        start = threading.Thread.start
        refused = []

        def refuse_once(thread):
            if thread.name == "ShareUsageServerIP" and not refused:
                refused.append(usage._invariants_lock.locked())
                raise RuntimeError("can't start new thread")
            start(thread)

        with mock.patch.object(threading.Thread, "start", refuse_once), \
                mock.patch.object(
                    share_usage, "host_address", return_value=SERVER_IP):
            self.process(pipeline, "one")
            self.assertTrue(wait_until(lambda: len(sent) == 1))
            self.assertEqual([False], refused)
            self.assertIn("<ServerIP></ServerIP>", sent[0])
            self.assertFalse(usage._server_ip_found.is_set())
            self.process(pipeline, "two")
            self.assertTrue(usage._server_ip_found.wait(GUARD_SECONDS))
            self.assertEqual(SERVER_IP, usage._server_ip)

    def test_no_lock_is_held_while_a_thread_is_started(self):
        usage, pipeline, sent = self.build(accepted=False)
        start = threading.Thread.start
        held = []

        def record(thread):
            # Only the threads of usage sharing are looked at.
            timer = isinstance(thread, threading.Timer) and \
                thread.function == usage._resume
            if timer or thread.name.startswith("ShareUsage"):
                held.append((usage._lock.locked(), timer))
            start(thread)

        with mock.patch.object(threading.Thread, "start", record):
            # The send fails, which starts the thread that sends and then the
            # timer of the pause.
            self.process(pipeline, "agent")
            self.assertTrue(wait_until(lambda: len(held) == 2))

        self.assertEqual([(False, False), (False, True)], held)
        self.assertEqual(1, len(sent))

    def test_a_repeated_request_does_not_wait_for_the_queue(self):
        usage, pipeline, _ = self.build()
        self.process(pipeline, "agent")
        request = threading.Thread(
            target=self.process, args=(pipeline, "agent"), daemon=True)

        with usage._lock:
            request.start()
            request.join(GUARD_SECONDS)
            finished = not request.is_alive()

        self.assertTrue(finished)

    def test_a_pause_whose_timer_cannot_be_started_has_none(self):
        usage, pipeline, _ = self.build(accepted=False)
        start = threading.Thread.start
        refused = []

        def refuse_timers(thread):
            if isinstance(thread, threading.Timer) and \
                    thread.function == usage._resume:
                refused.append(thread)
                raise RuntimeError("can't start new thread")
            start(thread)

        with mock.patch.object(threading.Thread, "start", refuse_timers):
            self.process(pipeline, "one")
            self.assertTrue(wait_until(
                lambda: refused and usage._resume_timer is None))
            # The next entry tries again, and its request is not failed.
            self.process(pipeline, "two")
            self.assertEqual(2, len(refused))
            self.assertIsNone(usage._resume_timer)

        self.process(pipeline, "three")
        self.assertTrue(usage._resume_timer.is_alive())

    @unittest.skipUnless(hasattr(os, "fork"), "needs os.fork")
    def test_a_child_process_sends_its_own_entries_and_no_others(self):
        usage, pipeline, sent = self.build(package_size=2)
        for number in range(2):
            self.process(pipeline, "sent by the parent %d" % number)
        self.assertTrue(wait_until(lambda: sent and not usage._sending))
        self.process(pipeline, "queued in the parent")

        def check():
            del sent[:]
            for number in range(2):
                self.process(pipeline, "from the child %d" % number)
            return wait_until(lambda: len(sent) == 1) and \
                sent[0].count("from the child") == 2 and \
                "the parent" not in sent[0]

        self.assertTrue(self.in_a_child(check))
        self.assertEqual(1, len(usage.share_data))

    @unittest.skipUnless(hasattr(os, "fork"), "needs os.fork")
    def test_a_child_process_forked_during_a_send_sends_its_own(self):
        usage, pipeline, sent = self.build()
        sending = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        accept = usage.send_thread

        def held_send(endpoint, data):
            sending.set()
            release.wait(3 * GUARD_SECONDS)
            return accept(endpoint, data)

        usage.send_thread = held_send
        self.process(pipeline, "agent")
        self.assertTrue(sending.wait(GUARD_SECONDS))
        # A thread of the parent holds each lock at the fork.
        locked = threading.Event()

        def hold():
            with usage._lock, usage._invariants_lock, \
                    usage.backoff._lock, usage.tracker._lock, \
                    usage._closing._cond:
                locked.set()
                release.wait(3 * GUARD_SECONDS)

        threading.Thread(target=hold, daemon=True).start()
        self.assertTrue(locked.wait(GUARD_SECONDS))

        def check():
            usage.send_thread = accept
            # On this thread, as a new one can be given the ident of the
            # thread that held the locks, and the tracker's lock lets the
            # thread with that ident in.
            self.process(pipeline, "from the child")
            if not wait_until(lambda: len(sent) == 1):
                return False
            # Closing sets an event whose lock was held too.
            closed = threading.Thread(target=usage.close, daemon=True)
            closed.start()
            closed.join(GUARD_SECONDS)
            return not closed.is_alive()

        self.assertTrue(self.in_a_child(check))

    @unittest.skipUnless(hasattr(os, "fork"), "needs os.fork")
    def test_a_child_process_forked_in_a_pause_has_its_own_timer(self):
        usage, pipeline, sent = self.build(accepted=False)
        self.process(pipeline, "agent")
        self.assertTrue(wait_until(
            lambda: usage._resume_timer is not None and
            usage._resume_timer.is_alive()))

        def check():
            self.process(pipeline, "from the child")
            return usage._resume_timer is not None and \
                usage._resume_timer.is_alive() and len(sent) == 1

        self.assertTrue(self.in_a_child(check))

    @unittest.skipUnless(hasattr(os, "fork"), "needs os.fork")
    def test_a_child_process_looks_up_the_address_the_parent_had_not(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def held_lookup():
            release.wait(3 * GUARD_SECONDS)
            return SERVER_IP

        with mock.patch.object(share_usage, "host_address", held_lookup):
            usage, pipeline, sent = self.build()

            def check():
                first = threading.Event()

                def lookup():
                    first.wait(GUARD_SECONDS)
                    return SERVER_IP

                share_usage.host_address = lookup
                self.process(pipeline, "one")
                # The first record does not wait for the lookup, and the
                # address goes in the next one once it has ended.
                empty = wait_until(lambda: len(sent) == 1) and \
                    "<ServerIP></ServerIP>" in sent[0]
                first.set()
                found = wait_until(lambda: usage._server_ip == SERVER_IP)
                self.process(pipeline, "two")
                return empty and found and \
                    wait_until(lambda: len(sent) == 2) and \
                    "<ServerIP>" + SERVER_IP + "</ServerIP>" in sent[1]

            self.assertTrue(self.in_a_child(check))

    @unittest.skipUnless(hasattr(os, "fork"), "needs os.fork")
    def test_a_child_process_keeps_the_address_the_parent_had(self):
        with mock.patch.object(
                share_usage, "host_address", return_value=SERVER_IP):
            usage, pipeline, sent = self.build()
            self.assertTrue(usage._server_ip_found.wait(GUARD_SECONDS))

            def check():
                share_usage.host_address = lambda: "192.0.2.11"
                self.process(pipeline, "one")
                return wait_until(lambda: len(sent) == 1) and \
                    SERVER_IP in sent[0]

            self.assertTrue(self.in_a_child(check))

    @unittest.skipUnless(hasattr(os, "fork"), "needs os.fork")
    def test_the_first_record_of_a_child_carries_the_values_that_do_not_change(
            self):
        values = ("<Version>", "<Product>", "<FlowElement>", "<Package ",
                  "<Language>", "<LanguageVersion>",
                  "<ServerIP>" + SERVER_IP + "</ServerIP>", "<Platform>")

        def carried(record):
            return [value for value in values if value in record]

        with mock.patch.object(
                share_usage, "host_address", return_value=SERVER_IP):
            usage, pipeline, sent = self.build()
            self.assertTrue(usage._server_ip_found.wait(GUARD_SECONDS))
            # The parent has written them, and leaves them out from then on.
            for number in range(2):
                self.process(pipeline, "of the parent %d" % number)
                self.assertTrue(wait_until(
                    lambda: len(sent) == number + 1 and not usage._sending))
            self.assertEqual(list(values), carried(sent[0]))
            self.assertEqual([], carried(sent[1]))

            def check():
                del sent[:]
                for number in range(2):
                    self.process(pipeline, "of the child %d" % number)
                    if not wait_until(lambda: len(sent) == number + 1
                                      and not usage._sending):
                        return False
                return carried(sent[0]) == list(values) and \
                    carried(sent[1]) == []

            self.assertTrue(self.in_a_child(check))

    @unittest.skipUnless(hasattr(os, "fork"), "needs os.fork")
    def test_a_child_process_shares_what_only_its_parent_has_shared(self):
        usage, pipeline, sent = self.build(package_size=2)
        # This stays in the parent's queue.
        self.process(pipeline, "agent")

        def check():
            self.process(pipeline, "agent")
            self.process(pipeline, "agent")
            self.process(pipeline, "another agent")
            return wait_until(lambda: len(sent) == 1) and \
                sent[0].count("another agent") == 1 and \
                sent[0].count("agent</header>") == 2

        self.assertTrue(self.in_a_child(check))
        self.assertEqual(1, len(usage.share_data))


if __name__ == "__main__":
    unittest.main()
