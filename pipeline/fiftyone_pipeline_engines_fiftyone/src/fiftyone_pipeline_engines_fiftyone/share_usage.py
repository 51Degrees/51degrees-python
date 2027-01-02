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

import random
import re
import json
import gzip
import ipaddress
import os
import platform
import socket
import datetime
import threading
import time
import uuid
import weakref
from concurrent.futures import ThreadPoolExecutor
from importlib import metadata
from importlib.metadata import version
from urllib.parse import urljoin, urlsplit

import requests
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_engines.engine import Engine

from ._passed_on import passed_on_value
from .share_usage_backoff import ShareUsageBackOff, \
    FAILURES_TO_ENTER_RECOVERY_DEFAULT, FAILURES_WINDOW_SECONDS_DEFAULT, \
    INITIAL_RECOVERY_DELAY_SECONDS_DEFAULT, \
    MAX_RECOVERY_DELAY_SECONDS_DEFAULT, RECOVERY_MULTIPLIER_DEFAULT
from .share_usage_evidencekeyfilter import ShareUsageEvidenceKeyFilter, \
    ShareUsageTrackerEvidenceKeyFilter, _split_names
from .share_usage_tracker import ShareUsageTracker

# The key the web integration gives the web request itself. Written out
# rather than imported, so the element still loads beside an older
# fiftyone_pipeline_core.
HTTP_REQUEST_KEY = "server.http-request"

# A sequence counts when it is an integer, or a string of the digits 0 to 9
# with no sign or spaces, from 0 to _MAX_SEQUENCE. That is the largest 32
# bit signed integer, which is the largest sequence the Sequence Element
# writes, because it adds one to at most 2147483646. Written out for the
# same reason as HTTP_REQUEST_KEY.
_SEQUENCE_DIGITS_PATTERN = re.compile(r"[0-9]+")
_MAX_SEQUENCE = 2147483647


def _read_sequence(value):
    """!
    The sequence a page sent, or None when it is not present.

    @type value: object
    @param value: The query.sequence Evidence, which may be anything
    @rtype: int
    @return: The sequence, or None. Nothing raises.
    """

    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= _MAX_SEQUENCE else None
    if not isinstance(value, str) or \
            not _SEQUENCE_DIGITS_PATTERN.fullmatch(value):
        return None
    # The length is checked first, because int() refuses a very long run
    # of digits.
    digits = value.lstrip("0") or "0"
    if len(digits) > len(str(_MAX_SEQUENCE)):
        return None
    sequence = int(digits)
    return sequence if sequence <= _MAX_SEQUENCE else None


# The maximum length of a piece of evidence's value which can be
# added to the usage data being sent.
SHARE_USAGE_MAX_EVIDENCE_LENGTH = 10000

# Kept because it is a public name. A message no longer carries it.
SHARE_USAGE_VERSION = '1.1'

# The default number of seconds to wait for the server connection before failing the request when sending usage data
REQUEST_TIMEOUT = 60

# The default number of entries that must be queued before a message is
# started. A message holds from this to twice this number.
REQUESTED_PACKAGE_SIZE_DEFAULT = 50

# The default maximum number of entries waiting to be sent, unless ten
# times the requested package size is larger.
MAX_QUEUE_SIZE_DEFAULT = 1000

# The time in seconds that closing may spend sending the entries still
# queued. Closing stops after this, so it does not hold up the process that
# closes it. It is not a user setting.
CLEANUP_TIMEOUT_SECONDS = 5

# How long closing waits between looks at a send that is already running.
CLEANUP_POLL_SECONDS = 0.01

# While the queue is full, a message is logged for the first entry discarded
# and then once for every this many more, never one for each entry.
QUEUE_FULL_LOG_EVERY_ENTRIES = 1000

# An error is logged for the first and then once for every this many.
FAILURE_LOG_EVERY_REQUESTS = 1000

# The most characters of an answer's content that are logged.
LOGGED_CONTENT_CHARACTERS = 500

# The longest single wait during a pause. Longer pauses are waited out in
# parts, as a timer cannot wait for any length of time on every platform.
LONGEST_WAIT_SECONDS = 86400

# The values that do not change while the element lives are written to its
# first record, and again to the first record written once this many
# seconds have passed since they were last written.
INVARIANT_VALUES_INTERVAL_SECONDS = 3600


def _read_ignored_evidence(entries):
    """!
    The entries of an ignore flow data evidence filter, each as the evidence
    key in lower case and the value.

    @type entries: list or str
    @param entries: Entries of the form key:value, as a list or in a string
    separated by commas, or None
    @rtype: list
    @return: The keys and values
    """

    if isinstance(entries, str):
        entries = [entry for entry in entries.split(",") if entry.strip()]
    ignored = []
    for entry in entries or ():
        # The value is all that follows the first colon, so it can hold
        # colons of its own.
        key, separator, value = str(entry).strip().partition(":")
        key = key.strip().lower()
        if not separator or not key:
            raise ValueError(
                "ignore_flow_data_evidence_filter takes entries of the form "
                f"evidence key:value, and '{entry}' is not one.")
        ignored.append((key, value))
    return ignored


def qualified_name(flow_element):
    """!
    The name of a flow element's class, with the module it is in.
    """
    element_type = type(flow_element)
    return f"{element_type.__module__}.{element_type.__qualname__}"


def devices_message(entries):
    """!
    The text of one message, being the queued Device entries inside the
    Devices element.
    """
    return f'<Devices>{"".join(entries)}</Devices>'


def _new_event(is_set):
    event = threading.Event()
    if is_set:
        event.set()
    return event


def _after_fork(held):
    usage = held()
    if usage is not None:
        usage._after_fork()


def _settle_answer(response, *args, **kwargs):
    # Called with each answer to a message, to settle which is the final one.
    location = response.headers.get("Location")
    if location is not None and \
            urlsplit(response.url).scheme == "https" and \
            urlsplit(urljoin(response.url, location)).scheme != "https":
        del response.headers["Location"]
    return response


class ShareUsage(Engine):

    # Marks the usage sharing element, which a Pipeline refuses anywhere but
    # last. Pipeline core reads this, as it cannot import this class.
    is_usage_sharing_element = True

    def __init__(
        self,
        interval = 1200,
        requested_package_size = REQUESTED_PACKAGE_SIZE_DEFAULT,
        cookie = None,
        query_whitelist = [],
        header_blacklist = [],
        share_percentage = 1,
        endpoint = "https://devices-v4.51degrees.com/new.ashx",
        request_timeout=REQUEST_TIMEOUT,
        share_all = False,
        track_session = False,
        max_queue_size = None,
        failures_to_enter_recovery = FAILURES_TO_ENTER_RECOVERY_DEFAULT,
        failures_window_seconds = FAILURES_WINDOW_SECONDS_DEFAULT,
        initial_recovery_delay_seconds = INITIAL_RECOVERY_DELAY_SECONDS_DEFAULT,
        max_recovery_delay_seconds = MAX_RECOVERY_DELAY_SECONDS_DEFAULT,
        recovery_multiplier = RECOVERY_MULTIPLIER_DEFAULT,
        share_all_query_string_parameters = True,
        ignore_flow_data_evidence_filter = None):
        """!
        Constructor for ShareUsage element
        
        @type interval: int
        @param interval: If exactly the same evidence values are seen 
        multiple times within this time limit (in seconds) then they 
        will only be shared once.
        @type requested_package_size: int
        @param requested_package_size: The usage element will group data into
        single requests before sending it. This setting controls the minimum
        number of entries before data is sent, and a message holds from this
        to twice this number. 50 by default. If you are sharing large
        amounts of data, increasing this value is recommended in order to
        reduce the overhead of sending HTTP messages.
        For example, the 51Degrees cloud service uses a value of 2500.
        @type cookie: string
        @param cookie: The name of the cookie that holds the session id.
        It has no effect unless track_session is True. The cookie itself
        is never shared unless its name starts with '51D_', as no other
        cookie is.
        @type track_session: bool
        @param track_session: If True, the cookie named by cookie is used
        to tell user sessions apart, so evidence already shared is shared
        again when it comes from a new session. False by default. It
        needs cookie to be set, and works the same whether or not
        share_all is True.
        @type query_whitelist: list or str
        @param query_whitelist: Deprecated, and has no effect. A query
        string or HTTP form parameter is shared only when its name starts
        with '51D_' or the Pipeline uses it as evidence, whatever the
        settings, apart from the evidence that is never shared.
        @type header_blacklist: list or str
        @param header_blacklist: By default, all HTTP headers
        except Authorization, Cookie, and Proxy-Authorization are shared,
        and Referer is shared without its query string.
        Individual headers can be excluded from sharing by adding them
        to this list, or to a string of names separated by commas.
        @type share_percentage : float
        @param share_percentage: approximate proportion of requests to
        be shared. 1 = 100%, 0.5 = 50%, etc..
        @type share_all: bool
        @param share_all: If True, all evidence is shared apart from the
        email address, the salt used for hashed email identifiers, the
        request's query string and path, the Authorization and
        Proxy-Authorization headers, the query string of the Referer header,
        the query keys in the core package's
        Constants.EVIDENCE_NEVER_PASSED_ON, a sealed Human Confidence result
        and its page id, every cookie whose name does not start with
        '51D_', and every query string or HTTP form parameter whose name
        does not start with '51D_' and that the Pipeline does not use as
        evidence. False by default.
        @type share_all_query_string_parameters: bool
        @param share_all_query_string_parameters: Deprecated, and has no
        effect, as query_whitelist.
        @type max_queue_size: int
        @param max_queue_size: The most entries held while waiting to be
        sent. When the queue is full, new entries are dropped. The default
        is 1000, or ten times requested_package_size if that is larger.
        @type failures_to_enter_recovery: int
        @param failures_to_enter_recovery: The number of failed sends within
        failures_window_seconds that pauses sending, from 1 to 100. Usage
        data is still queued while sending is paused. 10 by default.
        @type failures_window_seconds: int
        @param failures_window_seconds: The time in seconds over which
        failed sends are counted. 100 by default.
        @type initial_recovery_delay_seconds: float
        @param initial_recovery_delay_seconds: The length in seconds of the
        first pause after failed sends. 2.0 by default.
        @type max_recovery_delay_seconds: float
        @param max_recovery_delay_seconds: The longest a pause can be, in
        seconds. 300.0 by default.
        @type recovery_multiplier: float
        @param recovery_multiplier: What the pause is multiplied by each time
        the send tried when a pause ends fails. 2.0 by default.
        @type ignore_flow_data_evidence_filter: list or str
        @param ignore_flow_data_evidence_filter: Requests not to share, as
        entries of the form key:value in a list, or in a string separated by
        commas, such as 'header.user-agent:my-monitor'. A request with
        evidence of that key and exactly that value is not shared. The key
        is compared without regard to letter case, and the value is all that
        follows the first colon. None by default, which shares every request.
        """

        super(ShareUsage, self).__init__()

        # A configuration file gives each list as one comma-separated
        # string, which is split into its names. A list is kept as it is.
        query_whitelist = _split_names(query_whitelist)
        header_blacklist = _split_names(header_blacklist)

        self.query_whitelist = query_whitelist

        self._ignored_evidence = _read_ignored_evidence(
            ignore_flow_data_evidence_filter)

        self.header_blacklist = header_blacklist

        self.datakey = "shareusage"

        self.interval = interval
        self.requested_package_size = requested_package_size
        self.cookie = cookie
        self.share_percentage = share_percentage
        self.endpoint = endpoint
        self.request_timeout = request_timeout
        self.share_all = share_all
        self.share_all_query_string_parameters = \
            share_all_query_string_parameters
        self.track_session = track_session

        # The session id and sequence number are kept in evidence, as the
        # usage data carries them separately.
        included = None if query_whitelist is None else \
            list(query_whitelist) + ["session-id", "sequence"]

        # The element accepts no evidence, so that caching, the ETag and the
        # Vary header never depend on it. It shares what it finds instead,
        # and these filters decide which of that is shared and which tells
        # a repeat apart. When sessions are tracked the tracker reads the
        # session cookie, which the data sent leaves out.
        self.evidence_key_filter = BasicListEvidenceKeyFilter([])
        self.data_evidence_key_filter = ShareUsageEvidenceKeyFilter(
            cookie, included, header_blacklist, False, share_all,
            share_all_query_string_parameters)
        self.tracker_evidence_key_filter = \
            ShareUsageTrackerEvidenceKeyFilter(
                cookie, included, header_blacklist, track_session,
                share_all, share_all_query_string_parameters)

        # Add the share usage tracker which detects when
        # to send up sharing data

        self.tracker = ShareUsageTracker(interval = interval)

        # The entries waiting to be sent, oldest first.
        self.share_data = []

        # The entries discarded since the queue last had room.
        self._discarded = 0

        # The errors in a row.
        self._failures = 0

        # A message holds at most twice the requested package size.
        self._message_size = 2 * requested_package_size

        self.max_queue_size = max_queue_size if max_queue_size is not None \
            else max(MAX_QUEUE_SIZE_DEFAULT, 10 * requested_package_size)
        if self.max_queue_size < requested_package_size:
            raise ValueError(
                "max_queue_size cannot be smaller than "
                "requested_package_size.")

        # Pauses sending after repeated failed sends.
        self.backoff = ShareUsageBackOff(
            failures_to_enter_recovery,
            failures_window_seconds,
            initial_recovery_delay_seconds,
            max_recovery_delay_seconds,
            recovery_multiplier)

        # Guards the queue, the sending flag and the resume timer.
        self._lock = threading.Lock()
        # True while a thread is sending.
        self._sending = False
        # Starts sending again when a pause ends.
        self._resume_timer = None
        # Set when the element closes.
        self._closing = threading.Event()
        # The time closing may spend sending what is still queued. Not a
        # user setting, and here so that a test can shorten it.
        self.cleanup_timeout_seconds = CLEANUP_TIMEOUT_SECONDS

        self.constant_xml = None

        # The constant part of each record for each Pipeline the element
        # is in, as each names its own flow elements.
        self._constant_xml_by_pipeline = {}

        # Written to every record as its ProcessId. Created here and never
        # stored, so an element built again, in this process or another,
        # has a new one. Processes forked once it is built share it.
        self.process_id = str(uuid.uuid4())

        # The clock, in seconds, that the hour between writes of the values
        # that do not change is measured by. Not a user setting, and here so
        # that a test can control it.
        self._clock = time.monotonic

        # When the element last wrote the values that do not change to a
        # record, by the clock, or None before it has. One time for the
        # element, whichever Pipeline each record is from.
        self._invariants_written = None
        # Whether the last record to carry them was written before the
        # lookup of the server's address ended, so with an empty ServerIP.
        self._invariants_without_server_ip = False
        self._invariants_lock = threading.Lock()

        # The address of this machine for the record's ServerIP, looked up
        # on its own thread so that processing never waits for a slow name
        # lookup. It is None until the lookup ends, and records made before
        # then carry an empty ServerIP.
        self._server_ip = None
        self._server_ip_found = threading.Event()
        # True where the lookup has to be started in this process.
        self._server_ip_needed = False
        self._start_server_ip_lookup()

        # Holds the thread pool once one has been made, under its name.
        self._made = {}

        if hasattr(os, "register_at_fork"):
            # A weak reference, so that the element can still be collected.
            held = weakref.ref(self)
            os.register_at_fork(after_in_child=lambda: _after_fork(held))

    @property
    def thread_pool(self):
        """!
        The thread pool of this process that sends the usage data. It is made
        at its first use in the process and not with the element, because a
        server can fork its processes, and choose the kind of threads they
        use, once the element is built. One that is set is used in the process
        that set it, and a process forked after that makes its own. Setting one
        does not stop the one before it.
        """
        # One thread sends at a time, so a failing service gets one request
        # at a time. According to the doc on ThreadPoolExecutor - all threads
        # will be joined before the interpreter can exit, so a message being
        # sent is finished before the actual exit happens.
        pool = self._made.get("thread_pool")
        if pool is None:
            # setdefault is one step, so threads that come first at once are
            # all given the same pool. One that is not used has no threads.
            pool = self._made.setdefault("thread_pool", ThreadPoolExecutor(
                max_workers=1, thread_name_prefix='ShareUsage'))
        return pool

    @thread_pool.setter
    def thread_pool(self, pool):
        self._made = {"thread_pool": pool}

    def _after_fork(self):
        # A child process has none of its parent's threads, and a lock one of
        # them held is never let go, the lock inside an event included. The
        # entries the parent has queued stay with the parent, so the child
        # starts with none, and its first record carries the values that do
        # not change. No thread is started here, as the server may not have
        # chosen the kind of threads yet.
        self._closing = _new_event(self._closing.is_set())
        self._lock = threading.Lock()
        self._invariants_lock = threading.Lock()
        self.backoff.after_fork()
        self.tracker.after_fork()
        self._sending = False
        self._resume_timer = None
        self.share_data = []
        self._discarded = 0
        self._made = {}
        self._invariants_written = None
        self._invariants_without_server_ip = False
        found = self._server_ip_found.is_set()
        self._server_ip_found = _new_event(found)
        self._server_ip_needed = not found

    def _start_server_ip_lookup(self):
        threading.Thread(
            target=self._look_up_server_ip, name="ShareUsageServerIP",
            daemon=True).start()

    def __del__(self):
        # The garbage collector calls this on whichever thread it runs, and
        # that thread may hold a lock the sending thread needs to end, so
        # this never waits for it. A message already going out finishes on
        # the sending thread, which the interpreter waits for at exit.
        thread_pool = getattr(self, "_made", {}).get("thread_pool")
        if thread_pool is not None:
            thread_pool.shutdown(wait=False)

    def close(self):

        """!
        Wait for any usage data already being sent, then send what is still
        queued and stop the threads that send it. The pipeline calls this
        when it is closed. Closing does not wait for a pause after failed
        sends, and sends nothing while paused. A send that fails while
        closing counts towards a pause as it does at any other time.

        Closing gives up after cleanup_timeout_seconds, discards the entries
        still queued and logs a warning, so that it does not hold up the
        process that closes it. A message already going out when that time
        passes is left to the request timeout on its own thread.

        """

        super(ShareUsage, self).close()
        self._closing.set()
        with self._lock:
            if self._resume_timer is not None:
                self._resume_timer.cancel()
                self._resume_timer = None
        # Sending runs on its own thread, so that a service which does not
        # answer cannot hold closing up for longer than the bound.
        deadline = time.monotonic() + self.cleanup_timeout_seconds
        # Set when sending stops for a reason of its own rather than for
        # want of time, so that a thread which stops exactly at the
        # deadline is still counted as having run out of time.
        done = threading.Event()
        flush = threading.Thread(
            target=self._send_remaining, args=(deadline, done),
            name="ShareUsageClose")
        # The thread does not keep the process running.
        flush.daemon = True
        flush.start()
        flush.join(self.cleanup_timeout_seconds)
        if not done.is_set():
            with self._lock:
                queued = len(self.share_data)
            self._log(
                "warning",
                "Usage sharing stopped sending when closing down, because "
                "it did not finish within "
                f"{self.cleanup_timeout_seconds} seconds. {queued} entries "
                "were left in the queue and discarded.")
        self.thread_pool.shutdown(wait=False)

    def _send_remaining(self, deadline, done):
        """!
        Send the entries still queued when closing, even if there are fewer
        than the requested package size. A send already running finishes
        first, so only one message goes out at a time. Each send is recorded
        with the back-off, so failed sends can start a pause. Nothing is sent
        while paused or once deadline has passed, and the entries left are
        discarded. Closing logs the ones left when the time ran out, and this
        logs the ones left when paused.

        @type deadline: float
        @param deadline: The monotonic time sending has to stop at.
        @type done: threading.Event
        @param done: Set when sending stops for a reason other than the
        deadline.
        """

        while time.monotonic() < deadline:
            with self._lock:
                if not self._sending:
                    break
            time.sleep(CLEANUP_POLL_SECONDS)
        while True:
            # None while sending is paused, so nothing is sent.
            share_data = None
            with self._lock:
                queued = len(self.share_data)
                if time.monotonic() >= deadline:
                    return
                if queued == 0:
                    done.set()
                    return
                if self.backoff.remaining(time.monotonic()) == 0:
                    share_data = self.share_data[:self._message_size]
                    del self.share_data[:self._message_size]
            if share_data is None:
                self._log(
                    "info",
                    f"{queued} usage sharing entries were not sent, as "
                    "sending was paused after failed sends when usage "
                    "sharing closed.")
                done.set()
                return
            accepted = self.send_thread(
                self.endpoint, devices_message(share_data))
            # The next pass stops if this failure started a pause.
            with self._lock:
                if accepted:
                    self.backoff.succeeded()
                else:
                    self.backoff.failed(time.monotonic())

    def get_constant_xml(self, pipeline=None):
        """!
        The part of a record that is the same for every request of a
        Pipeline, being the values that do not change while the element
        lives. Given the Pipeline a request came from, it names that
        Pipeline's flow elements, so an element in several Pipelines writes
        each one's own. With no Pipeline it names those of the one Pipeline
        the element is in. A record carries it only when
        _write_invariants says so.
        """
        return self._constant_xml(pipeline, self._server_ip)

    def _constant_xml(self, pipeline, server_ip):
        """!
        get_constant_xml with the server's address read once, as server_ip,
        which is None while the lookup is running. A part made then carries
        an empty ServerIP and is not kept, so that ServerIP carries the
        address once the lookup has ended.
        """
        if pipeline is not None:
            xml = self._constant_xml_by_pipeline.get(pipeline)
            if xml is None:
                xml = self._make_constant_xml(
                    self.get_flow_elements(pipeline),
                    list(pipeline.flow_elements), server_ip)
                if server_ip is not None:
                    self._constant_xml_by_pipeline[pipeline] = xml
            return xml
        if self.constant_xml is None:
            xml = self._make_constant_xml(
                self.get_flow_elements(), self._pipeline_flow_elements(),
                server_ip)
            if server_ip is None:
                return xml
            self.constant_xml = xml
        return self.constant_xml

    def _invariant_xml(self, pipeline):
        """!
        The values that do not change, for the record being written for a
        request from the Pipeline, or None when that record leaves them
        out. The decision and the values are made under one lock from one
        reading of the server's address, so that the address a record
        carries is the one the decision was made on.
        """
        with self._invariants_lock:
            needed = self._server_ip_needed
            self._server_ip_needed = False
        if needed:
            try:
                self._start_server_ip_lookup()
            except RuntimeError:
                # No thread could be started, so the next record tries again.
                with self._invariants_lock:
                    self._server_ip_needed = True
        with self._invariants_lock:
            server_ip = self._server_ip
            if not self._write_invariants(server_ip):
                return None
            return self._constant_xml(pipeline, server_ip)

    def _write_invariants(self, server_ip):
        """!
        Whether the record being written carries the values that do not
        change, given the server's address, None while the lookup is
        running. They go in the first record the element writes, and again
        in the first one written once INVARIANT_VALUES_INTERVAL_SECONDS
        have passed since they were last written, whether or not that
        record is ever sent. When the last record to carry them was written
        before the lookup ended, so with an empty ServerIP, they go again
        in the first record written once the lookup has found the address.
        No other record carries them. The element keeps one time for all
        the Pipelines it is in, so the record that carries them can be from
        any of them, and names that Pipeline's flow elements. Called with
        _invariants_lock held.
        """
        now = self._clock()
        written = self._invariants_written
        found_since = bool(server_ip) and self._invariants_without_server_ip
        if written is not None and not found_since and \
                now - written < INVARIANT_VALUES_INTERVAL_SECONDS:
            return False
        self._invariants_written = now
        self._invariants_without_server_ip = server_ip is None
        return True

    def _make_constant_xml(self, flow_element_names, flow_elements=(),
                           server_ip=None):
        """!
        The constant part of a record for the flow elements of one
        Pipeline, given their names, the elements themselves, whose
        packages the record names, and the server's address, written empty
        when it is None.
        """
        coreVersion = version("fiftyone_pipeline_core")
        osVersion = f"{ReplacedString(platform.system()).result} {ReplacedString(platform.release()).result}"
        pyVersion = ReplacedString(platform.python_version()).result

        xml = ""

        # The version number of the Pipeline API
        xml += f"<Version>{coreVersion}</Version>"
        # Write Pipeline information
        # The product name
        xml += "<Product>Pipeline</Product>"
        # The flow elements in the Pipeline
        for flow_element in flow_element_names:
            xml += plain_element("FlowElement", flow_element)
        # The release of each 51Degrees package in use
        for name, package_version in fiftyone_packages(flow_elements):
            xml += record_element("Package", package_version, name)
        xml += "<Language>Python</Language>"
        # The software language version
        xml += f"<LanguageVersion>{pyVersion}</LanguageVersion>"
        # The address of this machine
        xml += plain_element("ServerIP", server_ip or "")
        # The OS name and version
        xml += f"<Platform>{osVersion}</Platform>"
        return xml

    def _look_up_server_ip(self):
        try:
            self._server_ip = host_address()
        except Exception:
            self._server_ip = ""
        self._server_ip_found.set()

    def _pipeline_flow_elements(self):
        """!
        The flow elements of the one Pipeline this element is in, or none
        when it is in more than one, as get_flow_elements gives no names
        then either.
        """
        if len(self.pipelines) == 1:
            return list(self.pipelines[0].flow_elements)
        return []

    def get_flow_elements(self, pipeline=None):
        """!
        The class names of the flow elements of the given Pipeline, or of
        the one Pipeline the element is in when none is given. Each has the
        module it is in before it, as the usage sharing specification asks
        for the fully qualified name.
        """
        if pipeline is not None:
            return [qualified_name(e) for e in pipeline.flow_elements]
        if len(self.pipelines) == 1:
            return [qualified_name(e)
                    for e in self.pipelines[0].flow_elements]
        else:
            # This element has somehow been registered to too
            # many (or zero) pipelines.
            # This means we cannot know the flow elements that
            # make up the pipeline so a warning is logged
            # but otherwise, the system can continue as normal.
            self._log(
                "warning",
                "Share usage element registered "
                f"to {'too many' if len(self.pipelines) > 0 else 'no'}"
                " pipelines. Unable to send share usage information.")
            return []


    def get_evidence_key_filter(self):

        """!

        The usage sharing element accepts no evidence. See found_evidence
        for what it shares.
        """

        return self.evidence_key_filter

    def found_evidence(self, flow_data):

        """!
        The evidence the element finds to share. These are the values of the
        web request, when the web integration added it as
        server.http-request, and every evidence value in the flow data,
        whether an element accepted it or not. Keys are compared without
        regard to case, so a key found in more than one place is found
        once, with the evidence value and the evidence's spelling. The web
        request itself is never one of them.

        @type flow_data: FlowData
        @param flow_data: The flow data being processed
        @rtype: dict
        @return: The evidence found, before the sharing rules apply
        """

        evidence = flow_data.evidence
        # An older fiftyone_pipeline_core sets nothing aside.
        unaccepted = getattr(evidence, "get_unaccepted", dict)()
        web_request = unaccepted.get(HTTP_REQUEST_KEY) or \
            evidence.get(HTTP_REQUEST_KEY) or {}
        # The key of each value found, by its lower case form. A later
        # source replaces both the value and the spelling of an earlier one.
        found = {}
        for source in (web_request, unaccepted, evidence.get_all()):
            for key, value in source.items():
                folded = str(key).lower()
                if folded != HTTP_REQUEST_KEY:
                    found[folded] = (key, value)
        return dict(found.values())

    def share_send_usage(self):
        """!
        Internal method to start sending the queued usage data to the
        51Degrees servers. Nothing starts if a thread is already sending,
        if fewer than requested_package_size entries are queued, or while
        sending is paused after failed sends, in which case a timer starts
        sending when the pause ends.
        """

        timer = None
        with self._lock:
            if self._sending or self._closing.is_set():
                return
            pause = self.backoff.remaining(time.monotonic())
            if pause > 0:
                timer = self._schedule_resume(pause)
            elif len(self.share_data) < self.requested_package_size:
                return
            else:
                self._sending = True
        if pause > 0:
            self._start_resume_timer(timer)
            return
        try:
            self.thread_pool.submit(self._send_while_queued)
        except RuntimeError:
            # The thread pool has been shut down, so nothing more is sent.
            with self._lock:
                self._sending = False

    def _schedule_resume(self, pause):
        """!
        Make the timer that starts sending when the pause ends. Called with
        the lock held.

        @return: the timer, for the caller to start once it has let go of the
        lock, or None where there is one already or the element has closed
        """

        if self._resume_timer is not None or self._closing.is_set():
            return None
        self._resume_timer = threading.Timer(
            min(pause, LONGEST_WAIT_SECONDS), self._resume)
        # The timer does not keep the process running.
        self._resume_timer.daemon = True
        return self._resume_timer

    def _start_resume_timer(self, timer):
        # Another thread can run while one is started, so the lock is not
        # held. A timer that closing has cancelled by now ends at once.
        if timer is None:
            return
        try:
            timer.start()
        except RuntimeError:
            # No thread could be started, so the next entry tries again.
            with self._lock:
                if self._resume_timer is timer:
                    self._resume_timer = None

    def _resume(self):
        with self._lock:
            self._resume_timer = None
        self.share_send_usage()

    def _send_while_queued(self):
        """!
        Send messages of up to twice requested_package_size entries until
        fewer than requested_package_size are queued, or a failed send pauses
        sending.
        """

        try:
            self._send_messages()
        except Exception as e:
            with self._lock:
                self._sending = False
            self._log("error", f"ShareUsage failed sending data: {e}")

    def _send_messages(self):
        while True:
            with self._lock:
                share_data = self.share_data[:self._message_size]
                del self.share_data[:self._message_size]
                if not share_data:
                    self._sending = False
                    return

            data = devices_message(share_data)
            accepted = self.send_thread(self.endpoint, data)

            with self._lock:
                resumed = False
                pause = 0
                timer = None
                if accepted:
                    resumed = self.backoff.succeeded()
                else:
                    pause = self.backoff.failed(time.monotonic())
                    if pause > 0:
                        timer = self._schedule_resume(pause)
                done = pause > 0 or self._closing.is_set() or \
                    len(self.share_data) < self.requested_package_size
                if done:
                    self._sending = False

            self._start_resume_timer(timer)
            if resumed:
                self._log("info", "Usage sharing resumed after a send succeeded.")
            if pause > 0:
                self._log(
                    "warning",
                    f"Usage sharing paused for {pause} seconds after failed "
                    "sends. Usage data is still queued, up to the maximum "
                    "queue size, and sending starts again when the pause "
                    "ends.")
            if done:
                return

    def send_thread(self, endpoint, data):
        """!
        Send one message of usage data.

        @return: True if the service accepted it
        """

        data = gzip.compress(bytearray(data, encoding='utf8'))

        # setting a reasonable time out and catching any exceptions
        try:
            response = requests.post(endpoint, headers={"Content-Encoding": "gzip", "Content-Type": "text/xml"}, data=data,
                          timeout=self.request_timeout, hooks={"response": _settle_answer})
        except Exception as e:
            self._log(
                "error",
                f"ShareUsage failed sending {len(data)} bytes of data: {e}"
            )
            return False
        if response.status_code != 200:
            self._log(
                "warning",
                f"ShareUsage sent {len(data)} bytes of data and the service "
                f"answered {response.status_code} with content "
                f"'{response.text[:LOGGED_CONTENT_CHARACTERS]}'.")
            return False
        return True

    def add_to_share_usage(self, data):
        """!
        Internal method which adds to the share usage bundle (generating XML)
        @type key: dict
        @param key: data value store of current evidence in FlowData
        """

        xml = ""
        
        xml += "<Device>"

        # The process identifier, in every record, which ties a record that
        # leaves out the values that do not change to those values.
        xml += plain_element("ProcessId", self.process_id)

        # --- write invariant data, to the first record, once an hour, and
        # to the first record once the server's address is found when the
        # last record to carry them went without it
        invariants = self._invariant_xml(data.pipeline)
        if invariants is not None:
            xml += invariants

        # --- write variable data
        # The SessionID used to track a series of requests
        xml += plain_element("SessionId", data.session_id)
        # The sequence number of the request in a series of requests.
        xml += f"<Sequence>{data.sequence}</Sequence>"
        # The client IP of the request
        xml += plain_element("ClientIP", data.client_ip)

        # The UTC date and time this entry was written, to the second.
        date = datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S")
        xml += f"<DateSent>{date}</DateSent>"

        # Write all other evidence data that has been included. The prefix,
        # or a key with no prefix, is the element name. An entry whose
        # element name is not an XML name is left out, because it would make
        # the whole batch unreadable.
        for category_key, category_value in data.evidence_data.items():
            for entry_key, entry_value in category_value.items():
                if len(category_key) > 0:
                    if XML_NAME.match(category_key):
                        xml += record_element(
                            category_key, entry_value, entry_key)
                elif XML_NAME.match(entry_key):
                    xml += record_element(entry_key, entry_value)

        xml += "</Device>"

        with self._lock:
            # When the queue is full, the newest entries are dropped.
            if len(self.share_data) >= self.max_queue_size:
                self._discarded += 1
                discarded = self._discarded
                log_full = (discarded == 1 or
                            discarded % QUEUE_FULL_LOG_EVERY_ENTRIES == 0)
            else:
                discarded = 0
                log_full = False
                self._discarded = 0
                self.share_data.append(xml)

        if discarded > 0:
            if log_full:
                self._log(
                    "warning",
                    f"The usage sharing queue is full at "
                    f"{self.max_queue_size} entries, so usage data is being "
                    f"discarded. Discarded since the queue last had room: "
                    f"{discarded}.")
            return

        # Send share usage data if data size greater than requested
        # package size
        self.share_send_usage()

    def process_internal(self, flow_data):

        """!

        Internal process method which uses the ShareUsageTracker
        to determine whether to add usage data to a batch and adds it if necessary.
        See https://github.com/51Degrees/specifications/blob/main/pipeline-specification/pipeline-elements/usage-sharing-element.md
        @type flow_data: FlowData
        @param flow_data: FlowData to process

        """
        
        if random.uniform(0, 1) <= self.share_percentage:
            try:
                self._share(flow_data)
            except Exception as error:
                self._log_failure(flow_data, error)
            else:
                # Nearly every request finds 0, and takes no lock for it.
                if self._failures:
                    with self._lock:
                        self._failures = 0

    def _share(self, flow_data):
        """!
        Add the usage data of a request to the queue, unless it repeats one
        already shared.
        """

        found = self.found_evidence(flow_data)
        if self._is_ignored(found):
            return
        # A hash of the values that would be shared, as the element
        # accepts no evidence of its own.
        cachekey = self.tracker_evidence_key_filter.filter_evidence(
            found, flow_data.pipeline)
        # Evidence keys ignore case, so a repeat is found whatever the
        # letters of its keys.
        cachekey = json.dumps(
            {key.lower(): value for key, value in cachekey.items()},
            sort_keys=True, default=str)
        share = self.tracker.track(cachekey)
        if share:
            self.tracker.set_cache_value(cachekey)
            self.add_to_share_usage(self.get_data_from_evidence(flow_data))

    def _is_ignored(self, found):
        """!
        Whether any evidence found has a key and a value that
        ignore_flow_data_evidence_filter names.
        """

        if not self._ignored_evidence:
            return False
        values = {str(key).lower(): value for key, value in found.items()}
        return any(key in values and str(values[key]) == value
                   for key, value in self._ignored_evidence)

    def _log_failure(self, flow_data, error):
        """!
        Log the error that kept a request from being shared, for the first
        such request in a row and then once for every
        FAILURE_LOG_EVERY_REQUESTS of them.
        """

        with self._lock:
            self._failures += 1
            failures = self._failures
        if failures != 1 and failures % FAILURE_LOG_EVERY_REQUESTS != 0:
            return
        text = f"{type(error).__name__}: {error}"
        # The text is the one the Pipeline gives an error in its log.
        leave_out = getattr(type(flow_data), "_error_log_text", None)
        if leave_out is not None:
            text = leave_out(flow_data, text, error)
        self._log(
            "warning",
            "Usage sharing did not share a request because of an error. "
            f"Requests in a row not shared for this reason: {failures}. "
            f"{text}")

    def get_data_from_evidence(self, flow_data):
        """!    
         Creates a ShareUsageData instance populated from the evidence
         within the flow data provided.
         @param {FlowData} flowData the flow data containing the evidence to use
         @returns a new ShareUsageData instance, populated from the evidence
         provided 
        """
        data = ShareUsageData()
        data.pipeline = flow_data.pipeline

        for key, value in self.found_evidence(flow_data).items():
            # Evidence keys are compared without regard to case.
            folded = str(key).lower()
            if folded == 'server.client-ip':
                # The client IP is dealt with separately for backwards
                # compatibility purposes.
                data.client_ip = value
            elif folded == 'query.session-id':
                # The SessionID is dealt with separately.
                data.session_id = value
            elif folded == 'query.sequence':
                # The Sequence is dealt with separately. A value that is
                # not present leaves it out, with no error.
                sequence = _read_sequence(value)
                if sequence is not None:
                    data.sequence = sequence
            else:
                # Check if we can send this piece of evidence
                if self.data_evidence_key_filter.filter_evidence_key(
                        key, flow_data.pipeline):
                    data.try_add(key, passed_on_value(key, value))

        return data


# The characters that XML 1.0 section 2.2 allows, as ranges of code points.
VALID_XML_RANGES = (
    (0x9, 0xA), (0xD, 0xD), (0x20, 0xD7FF), (0xE000, 0xFFFD),
    (0x10000, 0x10FFFF))

# The characters that are written as entities in element text.
XML_ENTITIES = {
    '&': '&amp;',
    '"': '&quot;',
    "'": '&apos;',
    '<': '&lt;',
    '>': '&gt;',
}


def is_valid_xml_char(code):
    return any(low <= code <= high for low, high in VALID_XML_RANGES)


# Text of characters XML 1.0 allows, and any character written as an entity.
# Text that is all allowed and has no entity character is written as it is.
VALID_XML_TEXT = re.compile("[" + "".join(
    re.escape(chr(low)) + "-" + re.escape(chr(high))
    for low, high in VALID_XML_RANGES) + "]*")
XML_ENTITY_CHARACTER = re.compile("[" + re.escape("".join(XML_ENTITIES)) + "]")


# The characters XML 1.0 allows in a name, without the colon, which names a
# namespace.
XML_NAME_START = (
    "A-Z_a-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02ff\u0370-\u037d"
    "\u037f-\u1fff\u200c-\u200d\u2070-\u218f\u2c00-\u2fef\u3001-\ud7ff"
    "\uf900-\ufdcf\ufdf0-\ufffd\U00010000-\U000effff")
XML_NAME = re.compile(
    "[" + XML_NAME_START + "][" + XML_NAME_START +
    "\\-.0-9\u00b7\u0300-\u036f\u203f-\u2040]*\\Z")


def host_address():
    """!
    The address of this machine, found by its name, preferring an IPv4
    address and leaving out loopback addresses, or an empty string when it
    has none or the lookup fails.
    """
    try:
        found = socket.getaddrinfo(socket.gethostname(), None)
    except OSError:
        return ""
    addresses = []
    for entry in found:
        try:
            # An IPv6 address can carry a zone after a percent sign.
            address = ipaddress.ip_address(str(entry[4][0]).split("%")[0])
        except ValueError:
            continue
        if not address.is_loopback and address not in addresses:
            addresses.append(address)
    for address in addresses:
        if address.version == 4:
            return str(address)
    return str(addresses[0]) if addresses else ""


# The text the author or author email of every package 51Degrees
# publishes holds.
FIFTYONE_AUTHOR = "51degrees"

# The package that holds the Pipeline.
PIPELINE_PACKAGE = "fiftyone_pipeline_core"


def canonical_package_name(name):
    """!
    A package name as the package index compares names, so that each
    package is named once however its name is spelled.
    """
    return re.sub(r"[-_.]+", "_", name).lower()


def _fiftyone_distribution(name):
    """!
    The installed package of that name if 51Degrees publishes it, or None.
    """
    try:
        distribution = metadata.distribution(name)
    except (metadata.PackageNotFoundError, ValueError):
        return None
    author = " ".join(
        distribution.metadata.get(field) or ""
        for field in ("Author", "Author-email")).lower()
    return distribution if FIFTYONE_AUTHOR in author else None


def _required_names(distribution):
    """!
    The names of the packages a package requires, leaving out those it
    requires only for an extra.
    """
    names = []
    for requirement in distribution.requires or []:
        if re.search(r"\bextra\s*==", requirement):
            continue
        match = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requirement)
        if match:
            names.append(match.group(1))
    return names


def fiftyone_packages(flow_elements):
    """!
    The name and version of every 51Degrees package in use, sorted by name
    and each given once. These are the package that holds the Pipeline,
    the package that holds each flow element and every 51Degrees package
    those require. A flow element from no installed package, such as one
    an application defines, adds none.

    @type flow_elements: list
    @param flow_elements: the flow elements of the Pipeline
    @rtype: list
    @return: (name, version) pairs, with the name the package is published
    under
    """
    names = [PIPELINE_PACKAGE] + [
        type(element).__module__.partition(".")[0]
        for element in flow_elements]
    found = {}
    while names:
        distribution = _fiftyone_distribution(names.pop())
        if distribution is None:
            continue
        name = distribution.metadata["Name"]
        key = canonical_package_name(name)
        if key in found:
            continue
        found[key] = (name, distribution.version)
        names.extend(_required_names(distribution))
    return [found[key] for key in sorted(found)]


def plain_element(tag, value):
    """!
    An element of a usage sharing record that is not an Evidence entry, with
    its value made to fit the XML by ReplacedString and no attributes, as
    the record gives these elements none.
    """
    return "<" + tag + ">" + ReplacedString(value).result + "</" + tag + ">"


def record_element(tag, value, name=None):
    """!
    One element of a usage sharing record. The value, and the Name attribute
    when there is one, are made to fit the XML by ReplacedString, and the
    element is marked escaped or truncated when either changed.
    """
    replaced = ReplacedString(value)
    escaped = replaced.escaped
    xml = "<" + tag
    if name is not None:
        replaced_name = ReplacedString(name)
        escaped = escaped or replaced_name.escaped
        xml += ' Name="' + replaced_name.result + '"'
    if escaped:
        xml += ' escaped="true"'
    if replaced.truncated:
        xml += ' truncated="true"'
    return xml + ">" + replaced.result + "</" + tag + ">"


class ReplacedString:
    """!
    Makes an Evidence value fit in the usage sharing XML. The value is cut to
    SHARE_USAGE_MAX_EVIDENCE_LENGTH characters (code points, so a character is
    never split), a character XML 1.0 does not allow is written as a backslash,
    "x" and its code in four lower-case hexadecimal digits, and the markup
    characters are written as entities. `escaped` and `truncated` say what
    changed.
    """
    def __init__(self, text):
        self.result = ""
        self.escaped = False
        self.truncated = False
        if text:
            if not isinstance(text, str):
                text = str(text)
            self.truncated = len(text) > SHARE_USAGE_MAX_EVIDENCE_LENGTH
            text = text[0:SHARE_USAGE_MAX_EVIDENCE_LENGTH]
            # Most values need no change, which one match finds far faster
            # than mapping each character.
            if (VALID_XML_TEXT.fullmatch(text)
                    and not XML_ENTITY_CHARACTER.search(text)):
                self.result = text
            else:
                self.result = "".join(map(self.map_char, text))

    def map_char(self, char):
        code = ord(char)
        if not is_valid_xml_char(code):
            self.escaped = True
            return "\\x%04x" % code
        return XML_ENTITIES.get(char, char)

class ShareUsageData:
    """!
    Internal class that is used to store details of data in memory
    prior to it being sent to 51Degrees.
    """

    def __init__(self):
        self.evidence_data = {}
        self.session_id = ""
        self.client_ip = ""
        self.sequence = ""
        # The Pipeline the request came from, whose flow elements the
        # record names.
        self.pipeline = None

    def try_add(self, key, value):
        # Get the category and field names from the evidence key.
        category = ""
        field = key

        # Evidence keys ignore case, so the prefix, which names the record's
        # element, is in lower case whatever the letters of the key.
        first_separator = key.find(".")
        if first_separator > 0:
            category = key[0:first_separator].lower()
            field = key[first_separator + 1:len(key)]

        # Add the evidence to the dictionary.
        if category in self.evidence_data:
            category_dict = self.evidence_data[category]
        else:
            category_dict = {}
            self.evidence_data[category] = category_dict

        category_dict[field] = value
