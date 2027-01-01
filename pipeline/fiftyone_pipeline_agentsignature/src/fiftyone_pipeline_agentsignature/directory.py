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
Fetches the keys an agent publishes, and holds them between requests.

A fetch runs on a thread of its own, and a request waits for it no longer
than the wait budget. A fetch still running when the budget runs out carries
on, so a later request from the same agent finds its result, until the
fetch's own time limit stops it. Only so many fetches run at once.
"""

import errno
import hashlib
import hmac
import http.client
import io
import ipaddress
import logging
import os
import re
import selectors
import socket
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
import weakref
from collections import Counter, OrderedDict, deque
from concurrent.futures import Future

from .constants import (
    AGENT_TYPE_CIMD,
    AGENT_TYPE_JWKS_URI,
    DEFAULT_CONCURRENCY,
    DIRECTORY_MEDIA_TYPE,
    JSON_MEDIA_TYPE,
    TAG_DIRECTORY,
    TEXT_MEDIA_TYPE,
    WAIT_ALLOWANCE_BUDGETS,
    WAIT_ALLOWANCE_SHARE,
)
from .keys import AgentCard, KeyDirectory
from .log import LOG_GUARD, trace_of, type_of
from .signature_agent import parse_absolute_url
from .signature_base import build_authority, build_signature_base, trim
from .signature_input import SignatureCandidate
from .structured_field import parse_dictionary
from .timer import SYSTEM_TIMER
from .verifier import resolve_algorithm, verify

LOGGER = logging.getLogger(__name__)

USER_AGENT = "51Degrees-Pipeline-AgentSignature"
READ_CHUNK_BYTES = 8192
HTTP_OK = 200
HTTPS_SCHEME = "https"
# Text that may be an IPv4 address in one of the shorter forms, such as
# '127.1' or '2130706433', which connect to the same place as the dotted
# form.
LEGACY_IPV4 = re.compile(r"^[0-9a-fA-FxX.]+$")
MAX_AGE = re.compile(r"(?:^|[,\s])max-age\s*=\s*\"?(\d+)\"?", re.IGNORECASE)
MAX_AGE_DIGITS = 10
TIMED_OUT = "the fetch took longer than its limit"
ADDRESS_REFUSED = "the address may not be fetched"
# The most addresses of one host a fetch tries to connect to.
MAX_ADDRESSES_TRIED = 8

OTHER_MEDIA_TYPE = "the media type was not that of a key directory"
# What comes before the reason where the address that failed is the one an
# agent card names, and the entry gives the card's own.
NAMED_BY_CARD = "at the address its agent card names, "
# The most characters of an address or a reason a warning carries.
MAX_LOGGED_CHARACTERS = 200
# How long what was warned of is remembered, from the first of it.
WARNINGS_RESET_MINUTES = 60
# The most addresses a failed fetch is warned of before they are forgotten, an
# address counting once for each kind of document fetched from it. The sender
# of a request chooses the address, so past this, and for one already warned
# of, the failure is logged at debug level. So is one whose fetch was not
# tried, which is not counted.
MAX_WARNED_ADDRESSES = 1000
# How many fetches may wait for a free thread for each thread. When every
# fetch ahead of it stalls, a fetch that far back waits several time
# limits, which is long past the default wait budget, so the request that
# asked for it reads Timeout, and a further fetch in the queue holds memory
# and an address the sender chose. When the fetches ahead finish at once,
# a fetch past the bound is refused that would have been sent soon, and
# the next request for its agent asks again. The queue is also no longer
# than the cache's size.
WAITING_FETCHES_PER_THREAD = 4
# How long a fetch runs before another may take its thread, where every
# thread is busy and one waits.
MIN_FETCH_SECONDS = 0.5
# The part of the threads, of the lookups, and of the directories held that
# one site has before its own go first, once there is no room for more.
SITE_SHARE = 8
# The part of the cache that addresses which have never given keys may take
# once it is full.
KEYLESS_SHARE = 10
# How many host names may be looked up at once for each thread.
LOOKUPS_PER_THREAD = 4
# The labels that come before a country's own as part of a public ending, as
# in 'example.co.uk'.
SECOND_LABELS = frozenset((
    "ac", "co", "com", "edu", "go", "gob", "gouv", "gov", "ltd", "mil", "ne",
    "net", "nom", "or", "org", "plc", "sch"))
IP_ADDRESSES = "an IP address"
# The time a fetch that is not sent is given as when it was made, which is
# old at once, so no failure of it is remembered and the next request for
# the agent starts a fetch of its own.
NOT_REMEMBERED = float("-inf")
QUEUE_FULL = "too many fetches were waiting for a thread"
DROPPED = "the fetch was no longer wanted when a thread was free"
ENDED = "another fetch took its thread"
LOOKUPS_FULL = "too many host names were being looked up"
SHORT_BODY = "the body was shorter than its declared length"
# The thread that writes the line for a fetch stopped at its time limit.
REPORT_THREAD_NAME = "agent-signature-report"
# What a socket connecting without blocking answers while it connects.
_CONNECTING = {errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY,
               getattr(errno, "WSAEWOULDBLOCK", errno.EWOULDBLOCK)}
# The most bytes read from the wake socket at once.
WAKE_BYTES = 1024


class HttpResponse:

    """!
    What an HTTP client gives back. headers maps each lower case name to its
    value, with several values joined by ', '. url is the address that
    answered, which differs from the one asked for when a redirect was
    followed, or None when the client cannot say. chunks yields the body,
    and content_length is the number of bytes it yields, or None when the
    client cannot say. A client that decodes a content encoding keeps the
    content-encoding header, and the length is then not checked unless the
    encoding is identity.

    close releases the response, from the thread reading it. abort stops a
    read that another thread is waiting in, and must return at once, as the
    timer calls it. A response given no abort is closed on a thread of its
    own instead, so a close that waits for the read holds up nothing else.
    """

    def __init__(self, status, url, headers, content_length, chunks,
                 close=None, abort=None):
        self.status = status
        self.url = url
        self.headers = headers
        self.content_length = content_length
        self.chunks = chunks
        self._close = close
        self._abort = abort

    def close(self):
        if self._close is not None:
            self._close()

    def abort(self):
        if self._abort is not None:
            self._abort()
        elif self._close is not None:
            threading.Thread(target=self._close, daemon=True).start()


class _NoRedirect(urllib.request.HTTPRedirectHandler):

    # The address fetched is chosen by whoever sent the request, and a
    # redirect would move the fetch somewhere the checks made before it never
    # saw, so a redirect is answered as the response it is.
    def redirect_request(self, *args, **kwargs):
        return None


class LookupsFull(Exception):

    """!
    Raised where too many host names are being looked up already, so nothing
    was sent.
    """


class _Lookups:

    """!
    Counts the host names being looked up, by site. While fewer than half of
    the most are, any site may have more. From there on a site has no more
    than its share.
    """

    def __init__(self, limit=LOOKUPS_PER_THREAD * DEFAULT_CONCURRENCY):
        self._limit = limit
        self._share = max(1, limit // SITE_SHARE)
        self._lock = threading.Lock()
        self._running = Counter()
        self._total = 0

    def start(self, site):
        with self._lock:
            if self._total >= self._limit or (
                    self._total * 2 >= self._limit and
                    self._running[site] >= self._share):
                raise LookupsFull(LOOKUPS_FULL)
            self._running[site] += 1
            self._total += 1

    def end(self, site):
        with self._lock:
            self._total -= 1
            self._running[site] -= 1
            if not self._running[site]:
                del self._running[site]


class _Exchange:

    """!
    The connections of one request, so that the request can be stopped at
    its time limit wherever it is, finding the host's addresses, connecting,
    reading the headers or reading the body.

    The addresses are found on a thread of their own, and each socket is
    made here and connected without blocking. The TLS handshake and every
    read of the response also wait on the socket and the wake pair
    together. So stop ends any of these waits on every system, and none
    runs past the deadline. Sending the request is limited by the time
    left. Each connection is also shut down through a copy of its socket,
    which works whether or not TLS has wrapped the socket since.
    """

    def __init__(self, timer, deadline, lookups=None):
        self._timer = timer
        self._deadline = deadline
        self._lookups = lookups or _Lookups()
        self._lock = threading.Lock()
        self._sockets = []
        self._stopped = False
        # Written to by stop and when the addresses are found, to wake the
        # thread waiting for either.
        self._wake_reader, self._wake_writer = socket.socketpair()

    def connect(self, address, timeout=None, source_address=None):
        """!
        Connect to a host and port, as socket.create_connection does, within
        the deadline. Each address still to try gets an equal share of the
        time left to take the connection, and the last one gets all of it.
        http.client calls this in its place.
        """
        # The name is resolved once, here, and only an address that passes
        # the check is connected to, in the order the resolver gave. The first
        # of those are tried, up to the most a fetch tries.
        found = self._resolve(address[0], address[1])
        untried = [entry for entry in found
                   if _connectable(entry[4][0])][:MAX_ADDRESSES_TRIED]
        error = None
        while untried:
            remaining = self._remaining()
            if self._stopped or remaining <= 0:
                raise TimeoutError(TIMED_OUT)
            share_end = None if len(untried) == 1 else \
                self._deadline - remaining + remaining / len(untried)
            family, kind, protocol, _, target = untried.pop(0)
            sock = None
            copy = None
            try:
                # A family the host cannot open fails here, and the next
                # address is tried, as create_connection does.
                sock = socket.socket(family, kind, protocol)
                copy = self.track(sock)
                if source_address is not None:
                    sock.bind(source_address)
                self._connect_one(sock, target, share_end)
                remaining = self._remaining()
                if remaining <= 0:
                    raise TimeoutError(TIMED_OUT)
                # Each later wait is limited by the time left, and the stop
                # at the deadline ends it in any case.
                sock.settimeout(remaining)
                return sock
            except TimeoutError:
                if sock is not None:
                    sock.close()
                raise
            except OSError as failure:
                # The next address is tried, and the failure of the last one
                # is the one raised, as create_connection does.
                error = failure
                if sock is not None:
                    self._give_up(sock, copy)
        if error is not None:
            raise error
        if found and not self._stopped and self._remaining() > 0:
            raise AddressRefused(ADDRESS_REFUSED)
        raise TimeoutError(TIMED_OUT)

    def _resolve(self, host, port):
        found = []
        lookups = self._lookups
        site = _site_of_host(host)

        def resolve():
            try:
                found.append(socket.getaddrinfo(
                    host, port, 0, socket.SOCK_STREAM))
            except OSError as failure:
                found.append(failure)
            finally:
                lookups.end(site)
            self._wake()

        lookups.start(site)
        # A daemon thread, so a lookup that hangs never holds up the
        # process from exiting, and the request is not held up by it.
        try:
            threading.Thread(target=resolve, daemon=True).start()
        except BaseException:
            lookups.end(site)
            raise
        while not found:
            self._wait(None)
        if isinstance(found[0], OSError):
            raise found[0]
        return found[0]

    def _connect_one(self, sock, target, share_end=None):
        # Connects until share_end, or until the deadline where there is
        # none. An address that has taken no connection by share_end is one
        # that could not be connected to.
        sock.setblocking(False)
        result = sock.connect_ex(target)
        if result == 0:
            return
        if result not in _CONNECTING:
            raise _ConnectFailed(result, "the connection was refused")
        while not self._wait(sock, share_end=share_end):
            if share_end is not None and \
                    self._timer.monotonic() >= share_end:
                raise _ConnectFailed(
                    errno.ETIMEDOUT,
                    "the address took no connection in its share of the time")
        result = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
        if result != 0:
            raise _ConnectFailed(result, "the connection failed")

    def _wait(self, sock, events=selectors.EVENT_WRITE, share_end=None):
        # Wait until the socket is ready for the events, by default ready to
        # write to, which is when it has connected or failed to, or
        # something wakes this thread, or share_end comes. Raises once the
        # request is stopped or its time has run out. The selector the
        # platform offers has no limit on descriptor numbers, and on Windows
        # it reports a failed connection as ready to write, so the caller
        # reads the outcome from the socket either way.
        remaining = self._remaining()
        if self._stopped or remaining <= 0:
            raise TimeoutError(TIMED_OUT)
        if share_end is not None:
            remaining = max(0, min(
                remaining, share_end - self._timer.monotonic()))
        selector = selectors.DefaultSelector()
        try:
            selector.register(self._wake_reader, selectors.EVENT_READ)
            if sock is not None:
                selector.register(sock, events)
            ready = selector.select(remaining)
        finally:
            selector.close()
        found = False
        for key, happened in ready:
            if key.fileobj is self._wake_reader:
                try:
                    self._wake_reader.recv(WAKE_BYTES)
                except OSError:
                    pass
            elif happened & events:
                found = True
        if self._stopped:
            raise TimeoutError(TIMED_OUT)
        return found

    def handshake(self, sock):
        """!
        Run the TLS handshake of a socket TLS has wrapped without one.
        """
        sock.setblocking(False)
        while True:
            try:
                sock.do_handshake()
                break
            except ssl.SSLWantReadError:
                self._wait(sock, selectors.EVENT_READ)
            except ssl.SSLWantWriteError:
                self._wait(sock, selectors.EVENT_WRITE)
        remaining = self._remaining()
        if remaining <= 0:
            raise TimeoutError(TIMED_OUT)
        # Sending the request is limited by the time left.
        sock.settimeout(remaining)

    def response(self, sock, *args, **kwargs):
        """!
        The response on a connection, read through this exchange.
        http.client makes it through the connection's response_class.
        """
        return http.client.HTTPResponse(
            _ResponseSocket(sock, self), *args, **kwargs)

    def read(self, sock, raw, buffer):
        """!
        Read from a socket into buffer, once it has data. A stop, or the
        time running out, raises TimeoutError, so a stopped response never
        reads as one that ended. A read the stop has cut short, whether it
        gives no bytes or fails, raises TimeoutError too.
        """
        while True:
            pending = getattr(sock, "pending", None)
            # Data TLS has already decrypted is read without waiting, as
            # the socket shows nothing more to read.
            if (pending is None or not pending()) and \
                    not self._wait(sock, selectors.EVENT_READ):
                continue
            try:
                count = raw.readinto(buffer)
            except ssl.SSLWantReadError:
                continue
            except ssl.SSLWantWriteError:
                self._wait(sock, selectors.EVENT_WRITE)
                continue
            except OSError:
                # Some systems fail a read of a connection that has been
                # shut down, rather than give no bytes.
                if self._stopped:
                    raise TimeoutError(TIMED_OUT)
                raise
            # A stop that lands after the wait can end the read as the end
            # of the connection would, and it reads as the stop it is.
            if count == 0 and self._stopped:
                raise TimeoutError(TIMED_OUT)
            if count is not None:
                return count

    def _wake(self):
        try:
            self._wake_writer.send(b"x")
        except OSError:
            # The request has finished and closed the pair already.
            pass

    def _remaining(self):
        return self._deadline - self._timer.monotonic()

    def track(self, sock):
        # Returns the copy that stop shuts the connection down through.
        copy = sock.dup()
        with self._lock:
            if not self._stopped:
                self._sockets.append(copy)
                return copy
        _shut_down(copy)
        return copy

    def _give_up(self, sock, copy):
        # The socket's copy is closed too, so that the attempt to connect
        # ends. There is none where the socket could not be copied, and stop
        # closes any it has taken off the list itself.
        sock.close()
        if copy is None:
            return
        with self._lock:
            if copy not in self._sockets:
                return
            self._sockets.remove(copy)
        copy.close()

    def stop(self):
        self._close(True)

    def finish(self):
        self._close(False)

    def _close(self, shut_down):
        with self._lock:
            self._stopped = True
            sockets, self._sockets = self._sockets, []
        for copy in sockets:
            if shut_down:
                _shut_down(copy)
            else:
                copy.close()
        if shut_down:
            self._wake()
        else:
            self._wake_reader.close()
            self._wake_writer.close()


def _shut_down(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        # The connection has closed already.
        pass
    sock.close()


class _ResponseSocket:

    """!
    A connection's socket as http.client's response sees it, whose reads go
    through the exchange.
    """

    def __init__(self, sock, exchange):
        self._sock = sock
        self._exchange = exchange

    def makefile(self, mode):
        return io.BufferedReader(
            _Reader(self._sock, self._exchange), READ_CHUNK_BYTES)


class _Reader(io.RawIOBase):

    """!
    Reads a response through the exchange. The request has been sent, so
    the socket no longer blocks, and the exchange waits for each read.
    """

    def __init__(self, sock, exchange):
        super(_Reader, self).__init__()
        # The socket's own reader, which also keeps the socket open once
        # http.client lets go of it, as the response it reads needs.
        self._raw = sock.makefile("rb", buffering=0)
        self._sock = sock
        self._exchange = exchange
        sock.setblocking(False)

    def readable(self):
        return True

    def readinto(self, buffer):
        return self._exchange.read(self._sock, self._raw, buffer)

    def close(self):
        if not self.closed:
            self._raw.close()
        super(_Reader, self).close()


class _HandshakingContext:

    """!
    A TLS context whose sockets run their handshake through the exchange.
    """

    def __init__(self, context, exchange):
        self._context = context
        self._exchange = exchange

    def wrap_socket(self, sock, server_hostname=None, **options):
        options["do_handshake_on_connect"] = False
        wrapped = self._context.wrap_socket(
            sock, server_hostname=server_hostname, **options)
        try:
            self._exchange.handshake(wrapped)
        except BaseException:
            wrapped.close()
            raise
        return wrapped

    def __getattr__(self, name):
        return getattr(self._context, name)


def _tracked(connection_class, exchange):

    def connect(host, **options):
        connection = connection_class(host, **options)
        connection._create_connection = exchange.connect
        connection.response_class = exchange.response
        context = getattr(connection, "_context", None)
        if context is not None:
            connection._context = _HandshakingContext(context, exchange)
        return connection

    return connect


class _HttpHandler(urllib.request.HTTPHandler):

    def __init__(self, exchange):
        super(_HttpHandler, self).__init__()
        self._connect = _tracked(http.client.HTTPConnection, exchange)

    def http_open(self, req):
        return self.do_open(self._connect, req)


class _HttpsHandler(urllib.request.HTTPSHandler):

    def __init__(self, exchange, context):
        super(_HttpsHandler, self).__init__(context=context)
        self._connect = _tracked(http.client.HTTPSConnection, exchange)

    def https_open(self, req):
        return self.do_open(self._connect, req, context=self._context)


class AddressRefused(Exception):

    """!
    A host none of whose addresses may be connected to. Not an OSError, so
    that urllib passes it on as it is.
    """


class _ConnectFailed(OSError):
    # An address that could not be connected to. A subclass, so that an
    # errno such as ETIMEDOUT is not turned into TimeoutError, which ends
    # the request, and the next address is tried instead.
    pass


class UrllibHttpClient:

    """!
    The HTTP client used unless another is given. It does not follow
    redirects, uses no proxy, connects only to an address that is globally
    reachable, and stops a request at its time limit, from finding the
    host's addresses to the last byte of the body.
    """

    def __init__(self, timer=None, concurrency=DEFAULT_CONCURRENCY):
        self._timer = timer or SYSTEM_TIMER
        self._max_lookups = LOOKUPS_PER_THREAD * max(1, concurrency)
        self._lookups = _Lookups(self._max_lookups)
        self._context_lock = threading.Lock()
        self._context = None

    def _after_fork(self):
        # A child process has none of its parent's lookups, and a thread of
        # the parent may have held a lock, one inside the TLS settings
        # included.
        self._context = None
        self._lookups = _Lookups(self._max_lookups)
        self._context_lock = threading.Lock()

    def _shared_context(self):
        # The TLS settings http.client gives a connection by default, made at
        # the first request and used for every one.
        with self._context_lock:
            if self._context is None:
                self._context = http.client.HTTPSConnection(
                    "localhost")._context
            return self._context

    def get(self, url, headers, timeout_seconds):
        """!
        Send a GET request.

        @type url: str
        @param url: The address
        @type headers: dict
        @param headers: The request headers
        @type timeout_seconds: float
        @param timeout_seconds: The time limit on the whole request, which
        is shut down when it runs out
        @rtype: HttpResponse
        """
        return self._get(url, headers, timeout_seconds)

    def _get(self, url, headers, timeout_seconds, on_start=None):
        # on_start is given what stops the request before it has a response.
        exchange = _Exchange(
            self._timer, self._timer.monotonic() + timeout_seconds,
            self._lookups)
        stop = self._timer.call_later(timeout_seconds, exchange.stop)

        def close():
            stop.cancel()
            response.close()
            exchange.finish()

        # No proxy, so that the connection goes to an address the exchange
        # checked and not to one a proxy resolves.
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect(),
            _HttpHandler(exchange),
            _HttpsHandler(exchange, self._shared_context()))
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            if on_start is not None:
                on_start(exchange.stop)
            response = opener.open(request, timeout=timeout_seconds)
        except urllib.error.HTTPError as error:
            response = error
        except BaseException:
            stop.cancel()
            exchange.finish()
            raise
        length = response.headers.get("Content-Length")
        try:
            length = int(length) if length is not None else None
        except ValueError:
            length = None
        joined = {}
        for name, value in response.headers.items():
            name = name.lower()
            joined[name] = joined[name] + ", " + value \
                if name in joined else value
        return HttpResponse(
            response.status if hasattr(response, "status")
            else response.code,
            response.geturl(),
            joined,
            length,
            iter(lambda: response.read(READ_CHUNK_BYTES), b""),
            close,
            # Stopping the exchange wakes the thread reading the response,
            # whose read then raises, and which closes the response itself.
            exchange.stop)


class DirectoryEntry:

    """!
    The result of one fetch. fetched_at is in seconds of the clock the
    fetcher was given, and max_age is the response's Cache-Control max-age
    in seconds, or None.
    failure_url is the address whose fetch failed, which may be the JWKS
    an agent card names rather than the address asked for, or None when it
    is not known. tried is False where the fetch was refused, or found no
    place, no thread, or no time limit to run with, so that nothing failed
    that was really tried. own_reason is the reason in the package's own words,
    and is failure_reason where that already is.
    """

    def __init__(self, success, directory, card, fetched_at,
                 failure_reason, max_age, failure_url=None, tried=True,
                 own_reason=None):
        self.success = success
        self.directory = directory
        self.card = card
        self.fetched_at = fetched_at
        self.failure_reason = failure_reason
        self.max_age = max_age
        self.failure_url = failure_url
        self.tried = tried
        self.own_reason = own_reason or failure_reason

    @staticmethod
    def succeeded(directory, card, fetched_at, max_age):
        return DirectoryEntry(True, directory, card, fetched_at, None,
                              max_age)

    @staticmethod
    def failed(fetched_at, failure_reason, failure_url=None, tried=True,
               own_reason=None):
        return DirectoryEntry(False, None, None, fetched_at, failure_reason,
                              None, failure_url, tried, own_reason)


def site_of(url):
    """!
    The part of an address that is counted as one site: the end of its host
    name, such as 'example.com' or 'example.co.uk'. Every IP address counts
    as the same site.

    @type url: str
    @param url: The address
    @rtype: str
    """
    try:
        return _site_of_host(urllib.parse.urlsplit(url).hostname or "")
    except ValueError:
        return ""


def _site_of_host(host):
    host = host.rstrip(".").lower()
    if _ip_address(host.strip("[]")) is not None:
        return IP_ADDRESSES
    labels = host.split(".")
    ending = 3 if len(labels[-1]) == 2 and len(labels) > 2 and \
        labels[-2] in SECOND_LABELS else 2
    return ".".join(labels[-ending:])


def is_safe_url(url):
    """!
    Whether an address may be fetched, being an HTTPS address with no user
    information whose host, where it is written as an IP address, may be
    connected to. The default client checks every address a name resolves
    to in the same way.
    """
    if not isinstance(url, str):
        return False
    parts = parse_absolute_url(url)
    if parts is None or parts.scheme.lower() != HTTPS_SCHEME:
        return False
    # Anything before an '@' names a user rather than a host, a well worn
    # way of writing an address that reads as one host and connects to
    # another.
    if "@" in parts.netloc:
        return False
    address = _ip_address(parts.hostname)
    return address is None or not is_refused_address(address)


def _ip_address(host):
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    if LEGACY_IPV4.match(host):
        try:
            return ipaddress.ip_address(socket.inet_aton(host))
        except OSError:
            return None
    return None


# The blocks of the IANA IPv4 and IPv6 Special-Purpose Address Registries,
# whose entries RFC 6890 sections 2.2.2 and 2.2.3 define, with each one's
# Globally Reachable value as RFC 8190 section 2.1 defines it: whether a
# datagram to the block is forwardable beyond a specified administrative
# domain. A block the registry gives no value for is left out, so the
# block that holds it decides. Read from the registries on 24 December
# 2026.
_SPECIAL_PURPOSE = tuple((ipaddress.ip_network(block), reachable) for
                         block, reachable in (
    ("0.0.0.0/8", False),
    ("0.0.0.0/32", False),
    ("10.0.0.0/8", False),
    ("100.64.0.0/10", False),
    ("127.0.0.0/8", False),
    ("169.254.0.0/16", False),
    ("172.16.0.0/12", False),
    ("192.0.0.0/24", False),
    ("192.0.0.0/29", False),
    ("192.0.0.8/32", False),
    ("192.0.0.9/32", True),
    ("192.0.0.10/32", True),
    ("192.0.0.170/32", False),
    ("192.0.0.171/32", False),
    ("192.0.2.0/24", False),
    ("192.31.196.0/24", True),
    ("192.52.193.0/24", True),
    ("192.88.99.2/32", False),
    ("192.168.0.0/16", False),
    ("192.175.48.0/24", True),
    ("198.18.0.0/15", False),
    ("198.51.100.0/24", False),
    ("203.0.113.0/24", False),
    ("240.0.0.0/4", False),
    ("255.255.255.255/32", False),
    ("::1/128", False),
    ("::/128", False),
    ("::ffff:0:0/96", False),
    ("64:ff9b::/96", True),
    ("64:ff9b:1::/48", False),
    ("100::/64", False),
    ("100:0:0:1::/64", False),
    ("2001::/23", False),
    ("2001:1::1/128", True),
    ("2001:1::2/128", True),
    ("2001:1::3/128", True),
    ("2001:2::/48", False),
    ("2001:3::/32", True),
    ("2001:4:112::/48", True),
    ("2001:20::/28", True),
    ("2001:30::/28", True),
    ("2001:db8::/32", False),
    ("2620:4f:8000::/48", True),
    ("3fff::/20", False),
    ("5f00::/16", False),
    ("fc00::/7", False),
    ("fe80::/10", False),
))
# Site-local addresses, which RFC 3879 deprecated and the registry does not
# list, are used only inside a site.
_ALSO_REFUSED = (ipaddress.ip_network("fec0::/10"),)
_MULTICAST = (ipaddress.ip_network("224.0.0.0/4"),
              ipaddress.ip_network("ff00::/8"))
# The IPv6 blocks whose addresses carry an IPv4 address, with where it is.
_IPV4_COMPATIBLE = ipaddress.ip_network("::/96")
_NAT64 = (ipaddress.ip_network("64:ff9b::/96"),
          ipaddress.ip_network("64:ff9b:1::/48"))
_6TO4 = ipaddress.ip_network("2002::/16")


def is_refused_address(address):
    """!
    Whether an IP address may not be connected to. It may not where the
    most specific block of the Special-Purpose Address Registries that
    holds it is not globally reachable, or where it is multicast. An IPv6
    address that carries an IPv4 address, being an IPv4-mapped,
    IPv4-compatible, NAT64 or 6to4 address, is also refused where the IPv4
    address it carries is.

    @type address: ipaddress.IPv4Address or ipaddress.IPv6Address
    @rtype: bool
    """
    if any(address in network for network in _MULTICAST
           if network.version == address.version):
        return True
    refused = False
    longest_prefix = -1
    for network, reachable in _SPECIAL_PURPOSE:
        if network.version == address.version and address in network and \
                network.prefixlen > longest_prefix:
            longest_prefix = network.prefixlen
            refused = not reachable
    if refused:
        return True
    if any(address in network for network in _ALSO_REFUSED
           if network.version == address.version):
        return True
    carried = _carried_ipv4(address)
    return carried is not None and is_refused_address(carried)


def _carried_ipv4(address):
    if address.version != 6:
        return None
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address.sixtofour is not None:
        return address.sixtofour
    value = int(address)
    if address in _IPV4_COMPATIBLE or any(
            address in network for network in _NAT64):
        return ipaddress.IPv4Address(value & 0xFFFFFFFF)
    return None


def _connectable(host):
    # The address a resolver gives, which for IPv6 may carry a zone.
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return False
    return not is_refused_address(address)


class FetchAttempt:

    """!
    One fetch, which the cache stops at its time limit. Stopping aborts the
    response being read, which wakes the fetch's thread to close it. A
    stopped fetch logs nothing more. A fetch the cache runs is made with
    logs False, so the fetcher logs no failure of its own, and the cache
    writes the one line, for the stop or for the fetch's failure, whichever
    it settled on.
    """

    def __init__(self, logs=True):
        self._lock = threading.Lock()
        self._aborts = []
        self.stopped = False
        self.logs = logs
        # The address of the request the fetch sent last, and the kind of
        # document asked for, as an agent type.
        self.address = None
        self.agent_type = None

    def track(self, response):
        self.track_stop(response.abort)

    def track_stop(self, abort):
        """!
        Take what stops a request, whether it has a response yet or not.
        """
        with self._lock:
            if not self.stopped:
                self._aborts.append(abort)
                return
        abort()

    def stop(self):
        with self._lock:
            self.stopped = True
            aborts, self._aborts = self._aborts, []
        raised = None
        for abort in aborts:
            try:
                abort()
            except BaseException as exception:  # noqa: B902
                # The client's own abort can raise anything. The responses
                # after it are still aborted, and the first is then raised.
                if raised is None:
                    raised = exception
        if raised is not None:
            raise raised


class DirectoryFetcher:

    """!
    Fetches and reads key directories and agent cards. The clock gives the
    seconds each result is dated by, and setting the system clock does not
    move it.
    """

    def __init__(self, http_client, clock, max_response_bytes,
                 logger=LOGGER, timer=None):
        self._http = http_client
        self._clock = clock
        self._max_response_bytes = max_response_bytes
        self._logger = logger
        self._timer = timer or SYSTEM_TIMER
        # Each kind of document and address warned of, the address escaped and
        # cut as for a warning, and when the first of them was, in the timer's
        # monotonic seconds, which setting the system clock does not move.
        self._warned = set()
        self._warned_since = 0
        self._warned_lock = threading.Lock()

    def after_fork(self):
        """!
        Take a new lock in a child process, as a thread of the parent may
        have held the old one.
        """
        self._warned_lock = threading.Lock()
        if isinstance(self._http, UrllibHttpClient):
            self._http._after_fork()

    def fetch(self, url, agent_type, timeout_seconds, attempt=None):
        """!
        Fetch the keys at an address, as a key directory or a JWKS, or
        through an agent card for the 'cimd' type.

        @type attempt: FetchAttempt
        @param attempt: What the cache stops the fetch through, or None
        @rtype: DirectoryEntry
        @return: The entry, which says why when the keys could not be had
        """
        attempt = attempt or FetchAttempt()
        deadline = self._timer.monotonic() + timeout_seconds
        try:
            if not is_safe_url(url):
                return self._failed(url, ADDRESS_REFUSED, attempt,
                                    tried=False)
            if agent_type == AGENT_TYPE_CIMD:
                return self._fetch_card_and_keys(url, deadline, attempt)
            return self._fetch_directory(
                url, agent_type, None, deadline, attempt)
        except AddressRefused:
            return self._failed(attempt.address or url, ADDRESS_REFUSED,
                                attempt, tried=False)
        except LookupsFull:
            # Nothing was sent, so the next request for the agent asks again.
            return DirectoryEntry.failed(
                NOT_REMEMBERED, LOOKUPS_FULL, tried=False)
        except Exception as exception:  # noqa: B902
            # The address and everything it sends are chosen by the sender
            # of the request, so any failure at all is a directory that
            # could not be had, which reads as Unverified. The default
            # client gives each socket the time the fetch has left, so a
            # timeout is read as the fetch's own limit, from any client, as
            # is any failure once that time is up, whether or not the timer
            # has stopped the fetch yet.
            # The address is the one whose request failed, the JWKS an
            # agent card names included.
            failed = attempt.address or url
            if _is_timeout(exception) or \
                    self._timer.monotonic() >= deadline:
                return self._failed(failed, TIMED_OUT, attempt)
            return self._failed(failed, _reason_of(exception), attempt,
                                own_reason=_raised(exception))

    def timed_out(self, url):
        """!
        The entry for a fetch the cache stopped at its time limit. The timer
        asks for it, so it logs nothing, and report_timed_out logs from a
        thread of its own.
        """
        return DirectoryEntry.failed(self._clock(), TIMED_OUT)

    def report_timed_out(self, url, agent_type, logged_url=None,
                         named_by_card=False):
        """!
        Log that a fetch was stopped at its time limit. logged_url and
        named_by_card are as for _failed.
        """
        self._failed(url, TIMED_OUT, agent_type=agent_type,
                     logged_url=logged_url, named_by_card=named_by_card)

    def report_failure(self, url, agent_type, entry, logged_url=None):
        """!
        Log why a fetch the cache ran for url could not be had, giving the
        address that failed, which may be one the agent card at url names.
        agent_type is the kind of document asked for at that address.
        logged_url is url as the entry gives it, or None to give the address
        that failed as it is.
        """
        failed = entry.failure_url or url
        self._failed(failed, entry.failure_reason,
                     tried=entry.tried, agent_type=agent_type,
                     own_reason=entry.own_reason, logged_url=logged_url,
                     named_by_card=failed != url)

    def read_inline(self, url, content, log_text=None):
        """!
        Read a directory carried inline in the Signature-Agent header.
        log_text gives the address as a log entry writes it.
        """
        text = content.decode("utf-8", errors="replace")
        directory = KeyDirectory.parse(text)
        if directory is None:
            # Nothing was fetched, so this is no failed fetch to warn of.
            return self._failed(url, "the directory could not be read",
                                tried=False,
                                logged_url=_log_text(log_text, url))
        self.report_milliseconds(_log_text(log_text, url), directory)
        return DirectoryEntry.succeeded(directory, None, self._clock(), None)

    def fetch_card(self, url, deadline, attempt):
        """!
        Fetch and read an agent card.

        @rtype: tuple
        @return: The card and None, or None and why the card could not be
        read
        """
        response = self._send(
            url, AGENT_TYPE_CIMD, JSON_MEDIA_TYPE, deadline, attempt)
        try:
            if response.status != HTTP_OK:
                return self._card_failed(
                    url, "the response status was %d" % response.status)
            # A card is returned directly, so one reached through a redirect
            # is not the card asked for.
            if _was_redirected(response, url):
                return self._card_failed(url, "the request was redirected")
            body = self._read_body(response, deadline)
            if body is None:
                return self._card_failed(
                    url, "the card was too long to read")
            card = AgentCard.parse(
                body.decode("utf-8", errors="replace"), url)
            if card is None:
                return self._card_failed(url, "the card could not be read")
            return card, None
        finally:
            response.close()

    def fetch_registry(self, url, deadline, attempt):
        """!
        Fetch a registry of agent cards and read the addresses it lists.

        @rtype: tuple
        @return: The addresses and None, or None and why the registry could
        not be read
        """
        response = self._send(
            url, None, TEXT_MEDIA_TYPE, deadline, attempt)
        try:
            if response.status != HTTP_OK:
                return None, "the response status was %d" % response.status
            if _was_redirected(response, url):
                return None, "the request was redirected"
            body = self._read_body(response, deadline)
            if body is None:
                return None, "the document was too long to read"
            return parse_registry(
                body.decode("utf-8-sig", errors="replace")), None
        finally:
            response.close()

    def _fetch_card_and_keys(self, url, deadline, attempt):
        card, reason = self.fetch_card(url, deadline, attempt)
        if card is None:
            # One warning says both that the card could not be read and why.
            return self._failed(
                url, "the agent card could not be read because " + reason,
                attempt)
        if card.jwks is not None:
            return DirectoryEntry.succeeded(
                card.jwks, card, self._clock(), None)
        if not card.jwks_uri:
            return self._failed(url, "the agent card names no keys", attempt)
        # The card was fetched because of a header the sender wrote, so the
        # address it names is checked as the header's own is.
        if not is_safe_url(card.jwks_uri):
            return self._failed(
                url, "the agent card names an address that may not be "
                "fetched", attempt, tried=False)
        return self._fetch_directory(
            card.jwks_uri, AGENT_TYPE_JWKS_URI, card, deadline, attempt)

    def _fetch_directory(self, url, agent_type, card, deadline, attempt):
        response = self._send(
            url, agent_type, DIRECTORY_MEDIA_TYPE, deadline, attempt)
        try:
            if response.status != HTTP_OK:
                return self._failed(
                    url, "the response status was %d" % response.status,
                    attempt)
            # The well known path ties a key set to a domain, so a response
            # from somewhere else is not the document asked for.
            if _was_redirected(response, url):
                return self._failed(url, "the request was redirected", attempt)
            media_type = _media_type(response.headers.get("content-type"))
            if not _is_acceptable_media_type(media_type, agent_type):
                return self._failed(
                    url, "the media type was " + (media_type or "absent"),
                    attempt, own_reason=None if media_type is None
                    else OTHER_MEDIA_TYPE)
            body = self._read_body(response, deadline)
            if body is None:
                return self._failed(
                    url, "the document was too long to read", attempt)
            directory = KeyDirectory.parse(
                body.decode("utf-8", errors="replace"))
            if directory is None:
                return self._failed(
                    url, "the directory could not be read", attempt)
            failure = verify_response_signature(
                url, response.headers, body, directory)
            if failure is not None:
                return self._failed(url, failure, attempt)
            if attempt.logs and not attempt.stopped:
                self.report_milliseconds(url, directory)
            return DirectoryEntry.succeeded(
                directory, card, self._clock(),
                _max_age(response.headers.get("cache-control")))
        finally:
            response.close()

    def _send(self, url, agent_type, accept, deadline, attempt):
        attempt.address = url
        attempt.agent_type = agent_type
        headers = {"Accept": accept, "User-Agent": USER_AGENT}
        if getattr(type(self._http), "get", None) is UrllibHttpClient.get:
            # Its request can be stopped before it has a response too.
            response = self._http._get(
                url, headers, self._remaining(deadline), attempt.track_stop)
        else:
            response = self._http.get(url, headers, self._remaining(deadline))
        attempt.track(response)
        return response

    def _remaining(self, deadline):
        remaining = deadline - self._timer.monotonic()
        if remaining <= 0:
            raise TimeoutError(TIMED_OUT)
        return remaining

    def _read_body(self, response, deadline):
        # A declared length over the limit is refused before anything is
        # read, and the read still counts, because a response may declare
        # no length or one it then exceeds.
        if response.content_length is not None and \
                response.content_length > self._max_response_bytes:
            return None
        held = bytearray()
        for chunk in response.chunks:
            held.extend(chunk)
            if len(held) > self._max_response_bytes:
                return None
            self._remaining(deadline)
        # A body that ends before its declared length is a response cut
        # short, which http.client reads without complaint. A decoded body
        # need not be as long as the encoded one the length may count.
        encoding = response.headers.get("content-encoding")
        if response.content_length is not None and \
                (encoding is None or
                 encoding.strip().lower() == "identity") and \
                len(held) < response.content_length:
            raise ValueError(SHORT_BODY)
        return bytes(held)

    def _failed(self, url, reason, attempt=None, tried=True,
                agent_type=None, own_reason=None, logged_url=None,
                named_by_card=False):
        # logged_url is the address of the request's agent as the entry gives
        # it, worked out with the request's FlowData. The rest of the entry is
        # then in the package's own words.
        if attempt is None or (attempt.logs and not attempt.stopped):
            address = url if logged_url is None else logged_url
            written = reason if logged_url is None else (
                NAMED_BY_CARD if named_by_card else "") + (
                    own_reason or reason)
            kind = agent_type if attempt is None else attempt.agent_type
            # A fetch that was not tried is no failure to warn of, and uses
            # up no address. The address counts as it came, so what the entry
            # leaves out changes no entry's level.
            log = self._logger.warning \
                if tried and self.is_warned_of(kind, _loggable(url)) \
                else self._logger.debug
            with LOG_GUARD:
                log("The key directory at '%s' could not be read because %s. "
                    "The request reports the Unverified status, which is not "
                    "evidence against the agent.", _loggable(address),
                    _loggable(written))
        return DirectoryEntry.failed(self._clock(), reason, url, tried,
                                     own_reason)

    def report_milliseconds(self, url, directory):
        """!
        Log that a directory has key times in milliseconds, where it does.
        url is its address as a log entry gives it.
        """
        if directory.times_were_in_milliseconds:
            with LOG_GUARD:
                self._logger.debug(
                    "The key directory at '%s' has key times in milliseconds "
                    "where the standard uses seconds, so they were divided "
                    "by 1,000.", _loggable(url))

    def is_warned_of(self, agent_type, address):
        """!
        Whether this failure is the one its address and kind of document are
        warned of for.
        """
        key = (agent_type, address)
        now = self._timer.monotonic()
        with self._warned_lock:
            if now - self._warned_since >= WARNINGS_RESET_MINUTES * 60:
                self._warned.clear()
            if key in self._warned or \
                    len(self._warned) >= MAX_WARNED_ADDRESSES:
                return False
            if not self._warned:
                self._warned_since = now
            self._warned.add(key)
            return True

    @staticmethod
    def _card_failed(url, reason):
        return None, reason


def _reason_of(exception):
    # An exception with no text gives the name of its type.
    return str(exception) or type(exception).__name__


def _log_text(log_text, text):
    # The text as a log entry writes it, before it is escaped and cut, or as
    # it is where there is no FlowData to work it out with.
    return text if log_text is None else log_text(text)


def _raised(exception):
    # Why a fetch that raised failed, by the type of what it raised.
    return SHORT_BODY if str(exception) == SHORT_BODY \
        else "it raised " + type_of(exception)


def parse_registry(text):
    """!
    The addresses of the agent cards a registry lists, one to a line. What
    follows a '#' is a comment. The registry chooses the addresses, so a line
    that is not one that may be fetched is left out.
    """
    lines = (line.split("#", 1)[0].strip() for line in text.split("\n"))
    return [line for line in lines if is_safe_url(line)]


def _shown_address(address):
    # A configured address as a log shows it, without any user information,
    # query, or fragment. One that is no address, and has an "@", gives no more
    # than its scheme.
    address = str(address)
    try:
        parts = urllib.parse.urlsplit(address)
        parses = parts.scheme in ("http", "https") and parts.hostname
        # Raises where the port is not a number.
        parts.port
    except ValueError:
        parses = False
    if parses:
        return "%s://%s%s" % (
            parts.scheme, parts.netloc.rpartition("@")[2], parts.path)
    if "@" in address:
        scheme = re.match("[A-Za-z][A-Za-z0-9+.-]*://", address)
        return (scheme.group() if scheme else "") + "..."
    return re.split("[?#]", address, maxsplit=1)[0]


def _loggable(text):
    # Text the sender of a request or a remote server chose, as a log entry
    # carries it. Each character that does not print is written as an
    # escape, so the entry stays on one line, and so is the quote mark the
    # entry puts around an address. A backslash is written as two, so an
    # escape and the same characters sent as text read apart. No more than
    # MAX_LOGGED_CHARACTERS are kept, ending before the first character whose
    # written form would pass that, so an escape is never cut in two.
    logged = []
    length = 0
    for character in str(text):
        written = _escaped(character)
        length += len(written)
        if length > MAX_LOGGED_CHARACTERS:
            logged.append("...")
            break
        logged.append(written)
    return "".join(logged)


def _escaped(character):
    if character == "\\":
        return "\\\\"
    if character.isprintable() and character != "'":
        return character
    code = ord(character)
    if code < 0x100:
        return "\\x%02x" % code
    return "\\u%04x" % code if code < 0x10000 else "\\U%08x" % code


def _is_timeout(exception):
    # urllib gives a timeout while connecting, in the TLS handshake or while
    # sending as the reason of a URLError.
    return isinstance(exception, TimeoutError) or (
        isinstance(exception, urllib.error.URLError) and
        isinstance(exception.reason, TimeoutError))


def _was_redirected(response, url):
    return response.url is not None and response.url != url


def _media_type(content_type):
    if not content_type:
        return None
    return content_type.split(";", 1)[0].strip() or None


def _is_acceptable_media_type(media_type, agent_type):
    if media_type is None:
        return False
    if media_type.lower() == DIRECTORY_MEDIA_TYPE:
        return True
    # A JWKS the agent names directly is an ordinary JSON document.
    return agent_type == AGENT_TYPE_JWKS_URI and \
        media_type.lower() == JSON_MEDIA_TYPE


def _max_age(cache_control):
    if not cache_control:
        return None
    match = MAX_AGE.search(cache_control)
    if not match:
        return None
    digits = match.group(1).lstrip("0")
    # An age with more digits than this is longer than any lifetime.
    return int(digits[:MAX_AGE_DIGITS] or "0")


def verify_response_signature(url, headers, body, directory):
    """!
    Check the digest and the signature a key directory response may carry,
    the signature being the one the directory draft tags
    http-message-signatures-directory.

    A sha-256 Content-Digest is checked over the body whenever the header is
    there, signed or not, and one that cannot be read is not evidence
    against the response. A Signature-Input that is absent or cannot be read
    carries no signature, and one under any other tag says nothing about the
    directory, so either is accepted. Under the directory tag, a Signature
    header or member for its label that cannot be read is a check that does
    not pass.

    @rtype: str
    @return: None when the response is accepted, else why it was refused
    """
    digest = headers.get("content-digest")
    if digest is not None and not _digest_matches(digest, body):
        return "the content digest did not match the body"
    input_header = headers.get("signature-input")
    inputs = parse_dictionary(input_header) \
        if input_header is not None else None
    if inputs is None:
        return None
    label, member = next(
        ((label, member) for label, member in inputs.items()
         if member.is_inner_list and
         member.get_strict_string_parameter("tag") == TAG_DIRECTORY),
        (None, None))
    if member is None:
        return None
    signature_header = headers.get("signature")
    signatures = parse_dictionary(signature_header) \
        if signature_header is not None else None
    value = signatures.get(label) if signatures is not None else None
    if value is None or value.is_inner_list or \
            not isinstance(value.item.value, bytes):
        return "the response signature could not be read"
    candidate = SignatureCandidate(label, member, value.item.value)
    parts = parse_absolute_url(url)
    authority = build_authority(parts.netloc, parts.scheme) \
        if parts is not None else None

    def resolve(name, component):
        # The strict, byte sequence and trailer forms, and a named member of
        # a dictionary header, are not rebuilt here, for a header or a
        # derived component.
        if any(component.has_parameter(p)
               for p in ("sf", "bs", "tr", "key")):
            return None
        if name == "@authority":
            # The directory draft has the response signature cover the
            # authority of the request, written ';req'.
            return authority if component.has_parameter("req") else None
        if name.startswith("@") or component.has_parameter("req"):
            return None
        value = headers.get(name.lower())
        return trim(value) if value is not None else None

    base, _ = build_signature_base(
        candidate.covered_components, candidate.signature_params, resolve)
    if base is None:
        return "a covered component of the response signature could not " \
            "be rebuilt"
    key = directory.find_key(candidate.key_id)
    if key is None:
        return "the response signature named a key the directory does " \
            "not hold"
    algorithm, supported = resolve_algorithm(key, candidate.algorithm)
    if not supported or not verify(
            algorithm, key, base.encode("ascii"),
            candidate.signature):
        return "the response signature did not check out"
    return None


def _digest_matches(header, body):
    dictionary = parse_dictionary(header)
    if dictionary is None:
        return True
    member = dictionary.get("sha-256")
    # Only SHA-256 is checked, as the directory draft uses. A digest that
    # cannot be checked is not evidence against the response.
    if member is None or member.is_inner_list or \
            not isinstance(member.item.value, bytes):
        return True
    return hmac.compare_digest(hashlib.sha256(body).digest(),
                               member.item.value)


class _FetchJob:

    """!
    A fetch as the runner sees it: what runs it, the site it is sent to,
    and what gives it a result where another fetch takes its thread or it
    finds no place. Called once, on its thread.
    """

    def __init__(self, load, site="", end=None, refuse=None):
        self._load = load
        self.site = site
        self.end = end
        self.refuse = refuse
        self.started = None
        self.ended = False

    def __call__(self):
        self._load()


class _FetchRunner:

    """!
    Runs fetches on threads of their own, no more than the limit at once. A
    fetch that finds them all busy waits for one, and no more than
    max_waiting wait. The sites that wait take turns.

    While one waits, a running fetch may be ended to make room: the oldest of
    the site with the most where that is over its share, and else the oldest,
    once it has run for MIN_FETCH_SECONDS.
    """

    def __init__(self, limit, max_waiting, timer=None):
        self._limit = max(1, limit)
        self._max_waiting = max(1, max_waiting)
        self._share = max(1, self._limit // SITE_SHARE)
        self._timer = timer or SYSTEM_TIMER
        self._lock = threading.Lock()
        # The fetches with a place, and those ended whose thread has not come
        # back yet.
        self._running = 0
        self._ending = 0
        self._jobs = OrderedDict()
        self._waiting = OrderedDict()
        self._waiting_count = 0
        self._looks_again = False

    @property
    def waiting(self):
        """!
        The number of fetches waiting for a thread.
        """
        return self._waiting_count

    def submit(self, job):
        """!
        Run the job, or queue it.

        @rtype: bool
        @return: False when the queue was full and the job was not taken
        """
        if not isinstance(job, _FetchJob):
            job = _FetchJob(job)
        dropped = None
        taken = True
        with self._lock:
            if self._running < self._limit:
                self._running += 1
                self._take_place(job)
                starts, wait = [(job, None)], None
            else:
                starts, wait = self._make_room()
                if self._waiting_count >= self._max_waiting:
                    dropped = self._drop_for(job)
                    taken = dropped is not None
                if taken:
                    self._queue(job)
                    more, later = self._make_room()
                    starts += more
                    wait = later if wait is None else wait
        self._arm(wait)
        if dropped is not None and dropped.refuse is not None:
            dropped.refuse()
        self._start(starts, job)
        return taken

    def _take_place(self, job):
        # The place is counted already: a free one that was taken, or that of
        # the fetch before.
        job.started = self._timer.monotonic()
        self._jobs[job] = True

    def _queue(self, job):
        self._waiting.setdefault(job.site, deque()).append(job)
        self._waiting_count += 1

    def _next(self):
        # The next fetch to run, or None. The sites take turns.
        if not self._waiting:
            return None
        site, jobs = self._waiting.popitem(last=False)
        job = jobs.popleft()
        self._waiting_count -= 1
        if jobs:
            self._waiting[site] = jobs
        return job

    def _drop_for(self, job):
        # The fetch that leaves the full queue for this one, or None where
        # its own site has as many waiting as any.
        jobs = max(self._waiting.values(), key=len)
        if len(jobs) <= len(self._waiting.get(job.site, ())) + 1:
            return None
        self._waiting_count -= 1
        return jobs.popleft()

    def _make_room(self):
        # Ends fetches for those that wait, as long as there is one that may
        # be ended. Gives each pair of the one to start and the one to end,
        # and how long until to look again, or None. No more than the limit
        # are ending at once.
        starts = []
        while self._waiting_count and self._ending < self._limit:
            ended = self._to_end()
            if ended is None:
                break
            ended.ended = True
            del self._jobs[ended]
            self._ending += 1
            job = self._next()
            self._take_place(job)
            starts.append((job, ended))
        if not self._waiting_count or self._looks_again:
            return starts, None
        first = next((job for job in self._jobs if job.end is not None), None)
        if first is None:
            return starts, None
        self._looks_again = True
        return starts, max(
            first.started + MIN_FETCH_SECONDS - self._timer.monotonic(),
            MIN_FETCH_SECONDS / 10)

    def _to_end(self):
        now = self._timer.monotonic()
        old = [job for job in self._jobs
               if job.end is not None and
               now - job.started >= MIN_FETCH_SECONDS]
        if not old:
            return None
        counts = Counter(job.site for job in self._jobs)
        most = max(counts[job.site] for job in old)
        if most > self._share:
            return next(job for job in old if counts[job.site] == most)
        return old[0]

    def _arm(self, wait):
        # Looks again after the wait. Called with the lock free, as the timer
        # can be a customer's own.
        if wait is None:
            return
        try:
            self._timer.call_later(wait, self._look)
        except Exception:  # noqa: B902
            # Such as no thread for the timer. The next fetch to come looks
            # again.
            with self._lock:
                self._looks_again = False

    def _look(self):
        # The timer runs this, so it only starts threads and signals.
        with self._lock:
            self._looks_again = False
            starts, wait = self._make_room()
        self._arm(wait)
        self._start(starts)

    def _start(self, starts, own=None):
        # Starts each fetch and ends the one it replaces. Only the caller's
        # own is raised for, as nobody else waits here for the others.
        raised = None
        for job, ended in starts:
            try:
                # A daemon thread, so a fetch that hangs never holds up the
                # process from exiting.
                threading.Thread(target=self._run, args=(job,),
                                 daemon=True).start()
            except BaseException as exception:  # noqa: B902
                with self._lock:
                    if self._jobs.pop(job, None):
                        self._running -= 1
                if job is own:
                    raised = exception
                elif job.refuse is not None:
                    job.refuse()
            if ended is not None:
                try:
                    ended.end()
                except BaseException as exception:  # noqa: B902
                    # A client can raise when it is asked to abort.
                    with LOG_GUARD:
                        LOGGER.debug("A key directory fetch raised as it was "
                                     "ended.\n%s", trace_of(exception))
        if raised is not None:
            raise raised

    def _run(self, job):
        while job is not None:
            try:
                self._run_one(job)
            except BaseException:  # noqa: B902
                # Such as SystemExit, from the job or from a log handler. The
                # thread is the runner's own, so it carries on with the next
                # job, and its place is freed once none waits.
                pass
            with self._lock:
                if job.ended:
                    # Another fetch has its place already.
                    self._ending -= 1
                    return
                del self._jobs[job]
                job = self._next()
                if job is None:
                    self._running -= 1
                else:
                    self._take_place(job)

    @staticmethod
    def _run_one(job):
        try:
            job()
        except Exception as exception:  # noqa: B902
            # A job that raises is let go. It has set its result unless what
            # raised came before it, in which case the timer's stop settles it
            # where the timer had taken the time limit.
            with LOG_GUARD:
                LOGGER.error("A key directory fetch raised.\n%s",
                             trace_of(exception))


class WaitBudget:

    """!
    The wait budget of one request, which every wait for a fetch the request
    makes shares: the directory, the agent card and the fetch of each of its
    signatures. It is counted from the request's first wait, so a request
    waits no longer than one budget in all.
    """

    def __init__(self, timer, seconds, allowance=None):
        self._timer = timer
        self._seconds = seconds
        self._allowance = allowance
        self._started = None
        self._deadline = None

    def remaining(self):
        """!
        The seconds left of the budget, which starts with the first call.
        That call takes the whole budget from the allowance, and the budget is
        zero where there was none left to take.
        """
        now = self._timer.monotonic()
        if self._deadline is None:
            if self._allowance is None:
                self._deadline = now + self._seconds
            elif self._allowance.take(self._seconds):
                self._started = now
                self._deadline = now + self._seconds
            else:
                self._deadline = now
        return max(0.0, self._deadline - now)

    def end(self):
        """!
        Give the allowance back what is left of the budget. The request
        waits for nothing after this.
        """
        if self._started is not None:
            self._allowance.give_back(self.remaining())
            self._started = None


class WaitAllowance:

    """!
    The time that the requests of one evaluator may spend waiting, together.
    It is WAIT_ALLOWANCE_BUDGETS wait budgets when it is whole. A request
    takes its budget before it waits and gives back what it didn't use, and
    the rest comes back at WAIT_ALLOWANCE_SHARE of the time passing.
    """

    def __init__(self, timer, wait_budget_seconds):
        self._timer = timer
        self._whole = WAIT_ALLOWANCE_BUDGETS * wait_budget_seconds
        self._left = self._whole
        self._at = timer.monotonic()
        self._lock = threading.Lock()

    def take(self, seconds):
        """!
        Take the time a request may wait.

        @rtype: bool
        @return: False when none was left, and nothing was taken
        """
        with self._lock:
            self._bring_up_to_date()
            if self._left <= 0:
                return False
            self._left -= seconds
            return True

    def give_back(self, seconds):
        """!
        Give back time that was taken and not waited.
        """
        with self._lock:
            self._bring_up_to_date()
            self._left = min(self._whole, self._left + seconds)

    def _bring_up_to_date(self):
        # The caller holds the lock.
        now = self._timer.monotonic()
        self._left = min(
            self._whole,
            self._left + (now - self._at) * WAIT_ALLOWANCE_SHARE)
        self._at = now


class DirectoryCache:

    """!
    Holds the result of each fetch, keyed by the member type and the address,
    and ages the entries itself, so that a directory past its lifetime keeps
    answering while a fresh copy is fetched. The keys held answer for at most
    two lifetimes from when they were fetched, and a request after that waits
    for the fresh copy. Once the cache holds its size, _to_drop says which
    entry a new one takes the place of. The ages are measured by clock, the
    one the fetcher dates each result by.

    A fetch has fetch_timeout_seconds from when it starts on a thread to the
    last byte of the body. Waiting for a free thread does not count, as
    nothing has been sent, so a fetch that waits is never a failure for it.
    When the time runs out the fetch is a failure, and the response it is
    reading is aborted, which wakes its thread.
    """

    def __init__(self, fetcher, clock, size, lifetime_seconds,
                 negative_lifetime_seconds, wait_budget_seconds,
                 fetch_timeout_seconds, concurrency=DEFAULT_CONCURRENCY,
                 timer=None):
        self._fetcher = fetcher
        self._clock = clock
        self._size = max(1, size)
        self._lifetime = lifetime_seconds
        self._negative_lifetime = negative_lifetime_seconds
        self._wait_budget = wait_budget_seconds
        self._fetch_timeout = fetch_timeout_seconds
        self._timer = timer or SYSTEM_TIMER
        self._concurrency = concurrency
        self._runner = self._make_runner()
        self._forget_all()
        self._lock = threading.Lock()
        self._fetch_count = 0
        if hasattr(os, "register_at_fork"):
            # Held weakly, so the handler keeps no cache alive.
            held = weakref.ref(self)
            os.register_at_fork(after_in_child=lambda: _after_fork(held))

    def _make_runner(self):
        # WAITING_FETCHES_PER_THREAD gives the reason for the bound.
        return _FetchRunner(self._concurrency, min(
            self._size,
            WAITING_FETCHES_PER_THREAD * max(1, self._concurrency)),
            self._timer)

    def _forget_all(self):
        # Every slot in the order last used, then those that have never had
        # keys, and those that have, by site.
        self._slots = OrderedDict()
        self._keyless = OrderedDict()
        self._keyed = {}

    def _keep(self, slot):
        # The slot has had keys, so it counts for its site from now on.
        with self._lock:
            if slot.has_keys or self._slots.get(slot.key) is not slot:
                # Counted already, or the cache has dropped it since.
                return
            slot.has_keys = True
            del self._keyless[slot.key]
            self._keyed.setdefault(slot.site, OrderedDict())[slot.key] = slot

    def _to_drop(self, new):
        # The slot that leaves a full cache for the new one. Addresses that
        # have never had keys go first, once they are more than their part of
        # the cache, and one whose fetch has ended before one whose fetch
        # runs. Then the site with the most directories loses its own, where
        # it has more than its share, and else the one used least recently
        # goes.
        if len(self._keyless) > self._size // KEYLESS_SHARE:
            first = None
            for slot in self._keyless.values():
                if slot is new:
                    continue
                if not slot.is_fetching():
                    return slot
                first = first or slot
            if first is not None:
                return first
        if self._keyed:
            largest = max(self._keyed.values(), key=len)
            if len(largest) > max(1, self._size // SITE_SHARE):
                return next(iter(largest.values()))
        return next(iter(self._slots.values()))

    def _drop(self, slot):
        del self._slots[slot.key]
        if self._keyless.pop(slot.key, None) is None:
            held = self._keyed[slot.site]
            del held[slot.key]
            if not held:
                del self._keyed[slot.site]

    def _holds(self, slot):
        with self._lock:
            return self._slots.get(slot.key) is slot

    def _after_fork(self):
        # A child process has none of its parent's fetch threads, so the
        # fetches they were running would never finish there. It starts
        # with nothing held and every thread free.
        self._lock = threading.Lock()
        self._forget_all()
        self._runner = self._make_runner()
        self._fetcher.after_fork()

    @property
    def fetch_count(self):
        """!
        The number of fetches started, for the tests.
        """
        return self._fetch_count

    def lookup(self, agent, stop_event=None, budget=None, log_text=None):
        """!
        The keys of an agent.

        @type agent: SignatureAgentEntry
        @param agent: The agent
        @type stop_event: threading.Event
        @param stop_event: Set when the request has been abandoned
        @type budget: WaitBudget
        @param budget: The request's wait budget, shared by every wait it
        makes, or None for a whole wait budget for this lookup
        @type log_text: callable
        @param log_text: Gives a text of the request as a log entry writes
        it, or None to log it as it is
        @rtype: tuple
        @return: True and None while the fetch is still running after the
        wait budget, else False and the entry
        """
        if agent.inline_directory is not None:
            # The agent carried the directory in the header, so there is
            # nothing to fetch and nothing to hold.
            return False, self._fetcher.read_inline(
                agent.value, agent.inline_directory, log_text)
        entry = self._slot(agent.key_url, agent.type).resolve(
            stop_event, budget, log_text)
        return entry is None, entry

    def _slot(self, url, agent_type):
        # The type is part of the key because what a fetch does with the
        # address depends on it, and the sender writes both, so a failure
        # under the wrong type must not answer for the right one.
        key = agent_type + " " + url
        with self._lock:
            slot = self._slots.get(key)
            if slot is None:
                slot = _Slot(self, url, agent_type, key)
                self._slots[key] = slot
                self._keyless[key] = slot
                if len(self._slots) > self._size:
                    self._drop(self._to_drop(slot))
            else:
                self._slots.move_to_end(key)
                (self._keyed[slot.site] if slot.has_keys
                 else self._keyless).move_to_end(key)
            return slot

    def _start(self, url, agent_type, slot=None, logged_url=None):
        # Gives the future of the fetch, and the entry to log where the fetch
        # found no place or no thread, or None. The caller logs it, once it
        # holds no lock. logged_url is the address as an entry about the fetch
        # gives it, as the request may have ended by the time one is written.
        with self._lock:
            self._fetch_count += 1
        future = Future()
        future.set_running_or_notify_cancel()
        attempt = FetchAttempt(logs=False)
        lock = threading.Lock()

        def finish(result):
            # Whether this result is the fetch's, rather than the stop's.
            with lock:
                if future.done():
                    return False
                future.set_result(result)
                return True

        def stop():
            # The timer runs this, so it only signals and never waits. The
            # check and the result are made under one lock, so a fetch that
            # finishes at this moment is not reported as stopped.
            with lock:
                if future.done():
                    return
                future.set_result(self._fetcher.timed_out(url))
            # The address of the request that stalled, such as the JWKS an
            # agent card names.
            address = attempt.address or url
            stalled = (address, attempt.agent_type or agent_type,
                       logged_url, address != url)
            try:
                attempt.stop()
            finally:
                # A client can raise when it is asked to abort.
                self._report_stop(*stalled)

        def load():
            if future.done():
                # Another fetch took the thread before this one sent anything.
                return
            if slot is not None and not self._holds(slot):
                # The cache dropped the agent's slot while the fetch waited
                # for a thread, so nothing would read its result, and it is
                # not sent.
                finish(DirectoryEntry.failed(NOT_REMEMBERED, DROPPED))
                return
            # The time limit runs from here, once the fetch has a thread.
            try:
                limit = self._timer.call_later(self._fetch_timeout, stop)
            except BaseException as exception:  # noqa: B902
                # With no time limit nothing is sent, so it is logged as a
                # fetch that was not tried is.
                entry = DirectoryEntry.failed(
                    self._clock(), _reason_of(exception), tried=False)
                if finish(entry):
                    self._fetcher.report_failure(url, agent_type, entry)
                return
            try:
                result = self._fetcher.fetch(
                    url, agent_type, self._fetch_timeout, attempt)
            except BaseException as exception:  # noqa: B902
                # A request reads this result, so a fetch that raised must
                # become a failure rather than reach the request.
                result = DirectoryEntry.failed(
                    self._clock(), _reason_of(exception),
                    own_reason=_raised(exception))
            limit.cancel()
            # One line, for whichever result was settled on under the
            # lock. The stop writes its own, as a client that ignores the
            # time limit may never come back here.
            if not finish(result):
                return
            if result.success:
                self._fetcher.report_milliseconds(
                    url if logged_url is None else logged_url,
                    result.directory)
                if slot is not None:
                    self._keep(slot)
            else:
                self._fetcher.report_failure(
                    url, attempt.agent_type or agent_type, result,
                    logged_url)

        def end():
            # Another fetch has taken the thread. What was asked for is not
            # remembered as a failure, so the next request asks again.
            if finish(DirectoryEntry.failed(
                    NOT_REMEMBERED, ENDED, tried=False)):
                attempt.stop()

        def refuse():
            finish(DirectoryEntry.failed(
                NOT_REMEMBERED, QUEUE_FULL, tried=False))

        try:
            if not self._runner.submit(_FetchJob(
                    load, site_of(url), end, refuse)):
                # Too many fetches wait already. The request reads this as a
                # directory that could not be had, and as the failure is not
                # remembered, the next request for the agent asks again.
                entry = DirectoryEntry.failed(
                    NOT_REMEMBERED, QUEUE_FULL, tried=False)
                finish(entry)
                return future, entry
        except BaseException as exception:  # noqa: B902
            # No thread could be started, which is a directory that could
            # not be had rather than a reason to fail the request. Starting
            # one can raise once it runs, and its own result then stands.
            entry = DirectoryEntry.failed(
                self._clock(), _reason_of(exception), tried=False)
            return future, entry if finish(entry) else None
        return future, None

    def _report_stop(self, *stalled):
        # A thread of its own, as a logging handler can wait and the timer
        # serves every other fetch.
        try:
            threading.Thread(target=self._fetcher.report_timed_out,
                             args=stalled, name=REPORT_THREAD_NAME,
                             daemon=True).start()
        except RuntimeError:
            # No thread could be started, and the line is worth the wait.
            self._fetcher.report_timed_out(*stalled)


def _after_fork(held):
    cache = held()
    if cache is not None:
        cache._after_fork()


class _Slot:

    def __init__(self, cache, url, agent_type, key=None):
        self._cache = cache
        self._url = url
        self._type = agent_type
        self.key = key
        self.site = site_of(url)
        self.has_keys = False
        self._lock = threading.Lock()
        self._current = None
        self._last_success = None

    def is_fetching(self):
        # Read with no lock, as the cache asks with its own held.
        current = self._current
        return current is not None and not current.done()

    def _current_future(self):
        with self._lock:
            return self._current

    def _current_or_start(self, log_text):
        # The current fetch, and whether this call started it.
        refused = None
        started = False
        # Worked out with the lock free, as an element can wait.
        logged_url = self._logged_url(log_text) \
            if self._current is None else None
        with self._lock:
            if self._current is None:
                started = True
                self._current, refused = self._cache._start(
                    self._url, self._type, self, logged_url)
            current = self._current
        self._report_refused(refused, logged_url)
        return current, started

    def _logged_url(self, log_text):
        # The address as a log entry gives it, or None to give it as it is.
        return None if log_text is None else log_text(self._url)

    def _report_refused(self, entry, logged_url):
        # Called with the lock free, as a logging handler can wait and every
        # request for the agent takes the lock.
        if entry is not None:
            self._cache._fetcher.report_failure(
                self._url, self._type, entry, logged_url)

    def resolve(self, stop_event, budget=None, log_text=None):
        cache = self._cache
        if self._current_future() is None and \
                stop_event is not None and stop_event.is_set():
            # The request has been abandoned, so a fetch started for it
            # would be work nobody waits for.
            return None
        future, started = self._current_or_start(log_text)
        if started or not future.done():
            # The request that starts a fetch answers from it, whatever its age.
            return self._wait(future, stop_event, budget)
        entry = future.result()
        self._remember(entry)
        if not entry.success:
            limit = cache._negative_lifetime
        elif entry.max_age is not None:
            limit = min(cache._lifetime, entry.max_age)
        else:
            limit = cache._lifetime
        if cache._clock() - entry.fetched_at < limit:
            return self._answer(entry)
        self._refresh(future, log_text)
        # Answer from what is held while the fresh copy is fetched, for no more
        # than one further lifetime. The protocol draft says a directory that
        # fails to resolve must not throw away a key already held.
        known = self._last_success
        if self._still_usable(known):
            return known
        return self._wait(
            self._current_or_start(log_text)[0], stop_event, budget)

    def _wait(self, future, stop_event, budget=None):
        # A set of keys already held answers at once, so a request that
        # arrives during a refresh does not sit out the budget.
        known = self._last_success
        if self._still_usable(known):
            return known
        seconds = self._cache._wait_budget if budget is None \
            else budget.remaining()
        if not self._cache._timer.wait_for(future, seconds, stop_event):
            # The fetch carries on, so the next request finds its result.
            return None
        entry = future.result()
        self._remember(entry)
        return self._answer(entry)

    def _still_usable(self, known):
        return known is not None and \
            self._cache._clock() - known.fetched_at < \
            2 * self._cache._lifetime

    def _remember(self, entry):
        if entry.success:
            self._last_success = entry

    def _answer(self, entry):
        if entry.success:
            return entry
        known = self._last_success
        return known if self._still_usable(known) else entry

    def _refresh(self, observed, log_text):
        refused = None
        logged_url = self._logged_url(log_text) \
            if self._current is observed else None
        with self._lock:
            if self._current is observed:
                self._current, refused = self._cache._start(
                    self._url, self._type, self, logged_url)
        self._report_refused(refused, logged_url)
