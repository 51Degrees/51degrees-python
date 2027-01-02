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
Works out the agent signature of one request from its evidence. The agent
signature flow element wraps this, writing the result into its own element
data.
"""

import logging
import os
import threading
import time
import weakref
from datetime import datetime, timedelta, timezone
from functools import cached_property

from . import constants as c
from .directory import (
    DirectoryCache, DirectoryFetcher, UrllibHttpClient, WaitAllowance,
    WaitBudget, WARNINGS_RESET_MINUTES, _after_fork, _log_text, _loggable,
    _shown_address, is_safe_url)
from .keys import MAX_UNIX_SECONDS, MIN_UNIX_SECONDS
from .log import LOG_GUARD
from .messages import Messages
from .registries import RegistryCards
from .scheme import SCHEMES, request_scheme
from .signature_agent import parse_signature_agent
from .signature_base import (
    build_authority,
    build_signature_base,
    has_repeated_identifier,
    trim,
)
from .signature_input import build_candidates, carries_web_bot_auth
from .structured_field import parse_dictionary, serialize
from .timer import SYSTEM_TIMER
from .verifier import resolve_algorithm, verify

LOGGER = logging.getLogger(__name__)

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

# The headers a covered component may name. Any other header is not
# evidence the element asks for, so a signature covering one cannot be
# rebuilt.
ACCEPTED_HEADER_NAMES = (
    c.EVIDENCE_SIGNATURE_NAME,
    c.EVIDENCE_SIGNATURE_INPUT_NAME,
    c.EVIDENCE_SIGNATURE_AGENT_NAME,
    c.EVIDENCE_HOST_NAME,
    c.EVIDENCE_PROTOCOL_NAME,
)
# Those of them that are dictionaries and carry the signature.
SIGNATURE_HEADER_NAMES = (
    c.EVIDENCE_SIGNATURE_NAME,
    c.EVIDENCE_SIGNATURE_INPUT_NAME,
    c.EVIDENCE_SIGNATURE_AGENT_NAME,
)
REQUEST_LINE_KEYS = (
    c.EVIDENCE_REQUEST_METHOD_KEY,
    c.EVIDENCE_REQUEST_PATH_KEY,
    c.EVIDENCE_REQUEST_QUERY_KEY,
)
# The most key ids a shared secret is warned of before they are forgotten.
# Past this, and for a key id already warned of, the same line is logged at
# debug level.
MAX_WARNED_KEY_IDS = 1000
# The components that tie a signature to the request it arrived on.
TARGET_URI_COMPONENT = "@target-uri"
BINDING_COMPONENTS = ("@authority", TARGET_URI_COMPONENT)


class AgentSignatureConfiguration:

    """!
    The settings of the agent signature element. Periods are in seconds.

    @param http_client: What fetches key directories, an object with a
    get(url, headers, timeout_seconds) method returning an HttpResponse. The
    default follows no redirects, uses no proxy, and connects only to an
    address that is globally reachable, checking every address a name
    resolves to. A client given here gets only the check of an address
    written in the URL, so it must check the addresses it resolves itself.
    @param cache_size: The most key directories held
    @param cache_lifetime_seconds: How long a fetched directory is used
    @param negative_cache_lifetime_seconds: How long a failed fetch is
    remembered
    @param wait_budget_seconds: How long a request waits in all for its
    fetches, the key directory, the agent card and those of every signature
    it carries, counted from its first wait, before it reads Timeout. The
    requests of one evaluator share the time to wait, which is about three
    times this, given back at a tenth of the time that passes
    @param fetch_timeout_seconds: The time limit on one fetch, from when it
    starts on a thread to the last byte read. Time spent waiting for a free
    thread does not count.
    @param concurrency: The most fetches run at once. A fetch that finds
    them all running waits for one to finish, and at most four for each
    fetch run at once wait, and no more than cache_size. While one
    waits, one that has run for half a second can be ended to make room.
    @param registry: The address of a registry of agent cards, or a list of
    them. One that is not an HTTPS address the element may fetch is left out
    with a warning.
    @param clock_skew_seconds: The tolerance on 'created' and 'expires'
    @param max_lifetime_seconds: The longest a signature may be valid for,
    or zero for no limit
    @param allow_legacy_signature_agent: Whether the bare quoted string form
    of Signature-Agent is read
    @param allow_inline_directory: Whether a key set carried in a 'data:'
    URI is used
    @param trust_forwarded_evidence: Whether the 'query.' forms of the
    headers are read, and whether the scheme a gateway gives in Forwarded,
    X-Origin-Proto, or X-Forwarded-Proto counts. Turn it on only in a service
    of your own that only your own servers can call.
    @param fixed_scheme: The scheme of every request to the site, 'http' or
    'https', or None to settle it from the evidence of each request. Set it
    to 'https' for a site whose gateway takes HTTPS and calls it over HTTP.
    @param max_response_bytes: The most bytes read from a directory or card
    @param clock: Gives the time in seconds since the epoch
    @param timer: What waits, stops fetches by the time, and measures how
    long a directory or a failed fetch is kept, a SystemTimer unless another
    is given
    @raise ValueError: when a period is not a number, is negative, or is
    longer than a year, a size or the concurrency is below one, or the fixed
    scheme is anything but 'http', 'https', or None
    """

    def __init__(self,
                 http_client=None,
                 cache_size=c.DEFAULT_CACHE_SIZE,
                 cache_lifetime_seconds=c.DEFAULT_CACHE_LIFETIME_SECONDS,
                 negative_cache_lifetime_seconds=(
                     c.DEFAULT_NEGATIVE_CACHE_LIFETIME_SECONDS),
                 wait_budget_seconds=c.DEFAULT_WAIT_BUDGET_SECONDS,
                 fetch_timeout_seconds=c.DEFAULT_FETCH_TIMEOUT_SECONDS,
                 clock_skew_seconds=c.DEFAULT_CLOCK_SKEW_SECONDS,
                 max_lifetime_seconds=c.DEFAULT_MAX_LIFETIME_SECONDS,
                 allow_legacy_signature_agent=(
                     c.DEFAULT_ALLOW_LEGACY_SIGNATURE_AGENT),
                 allow_inline_directory=c.DEFAULT_ALLOW_INLINE_DIRECTORY,
                 trust_forwarded_evidence=c.DEFAULT_TRUST_FORWARDED_EVIDENCE,
                 max_response_bytes=c.DEFAULT_MAX_RESPONSE_BYTES,
                 concurrency=c.DEFAULT_CONCURRENCY,
                 clock=time.time,
                 timer=None,
                 fixed_scheme=None,
                 registry=()):
        if cache_size < 1:
            raise ValueError(
                "The cache must be allowed to hold at least one key "
                "directory.")
        if max_response_bytes < 1:
            raise ValueError(
                "The response limit must allow at least one byte to be read.")
        if concurrency < 1:
            raise ValueError(
                "The concurrency must allow at least one fetch to run.")
        if fixed_scheme is not None and fixed_scheme not in SCHEMES:
            raise ValueError(
                "The fixed scheme must be 'http' or 'https', in lower case, "
                "or left out.")
        self.http_client = http_client
        self.cache_size = cache_size
        self.cache_lifetime_seconds = _period(
            cache_lifetime_seconds, "cache_lifetime_seconds")
        self.negative_cache_lifetime_seconds = _period(
            negative_cache_lifetime_seconds,
            "negative_cache_lifetime_seconds")
        self.wait_budget_seconds = _period(
            wait_budget_seconds, "wait_budget_seconds")
        self.fetch_timeout_seconds = _period(
            fetch_timeout_seconds, "fetch_timeout_seconds")
        self.clock_skew_seconds = _period(
            clock_skew_seconds, "clock_skew_seconds")
        self.max_lifetime_seconds = _period(
            max_lifetime_seconds, "max_lifetime_seconds")
        self.allow_legacy_signature_agent = allow_legacy_signature_agent
        self.allow_inline_directory = allow_inline_directory
        self.trust_forwarded_evidence = trust_forwarded_evidence
        self.fixed_scheme = fixed_scheme
        self.max_response_bytes = max_response_bytes
        self.concurrency = concurrency
        self.registry = _addresses(registry)
        self.clock = clock
        self.timer = timer or SYSTEM_TIMER


def _addresses(value):
    # An empty address, as a setting left blank gives, is none.
    if isinstance(value, str):
        value = [value]
    if value is not None and not isinstance(value, (list, tuple)):
        raise ValueError(Messages.REGISTRY_TYPE)
    return tuple(address for address in value or () if address)


def _period(value, name):
    # No comparison holds for NaN.
    try:
        in_range = 0 <= value <= c.MAXIMUM_PERIOD_SECONDS
    except TypeError:
        # None and text cannot be compared with a number.
        in_range = False
    if not in_range:
        raise ValueError(
            "The period " + name + " must be a number of seconds that is not "
            "negative and not more than " + str(c.MAXIMUM_PERIOD_SECONDS) +
            ".")
    return value


class AgentSignatureResult:

    """!
    What the element works out about one request. A value that is None has
    no value, and properties() says why.

    web_bot_auth is True when the request carries a Web Bot Auth signature,
    whatever its status.
    """

    def __init__(self, status=None, reason=None, missing_message=None):
        self.status = status
        self.reason = reason
        self.agent = None
        self.key_id = None
        self.algorithm = None
        self.created = None
        self.expires = None
        self.nonce = None
        self.purpose = None
        self.name = None
        self.product_token = None
        self.card_url = None
        self.directory_was_read = False
        # The address of the keys, where they came with no agent card, which
        # a card in the registries may name.
        self.registry_key_url = None
        self.missing_message = missing_message
        self.web_bot_auth = False

    def properties(self):
        """!
        Each property of the element, by name, as a pair of whether it has a
        value and either the value or the reason it has none.

        @rtype: dict
        """
        def detail(value):
            return (True, value) if value not in (None, "") \
                else (False, self.missing_message)

        def card(value):
            return (True, value) if value else \
                (False, Messages.NO_VALUE_NO_CARD)

        if self.purpose:
            purpose = (True, self.purpose)
        elif self.directory_was_read:
            purpose = (False, Messages.NO_VALUE_PURPOSE_NOT_STATED)
        else:
            purpose = (False, Messages.NO_VALUE_PURPOSE_NOT_READ)
        return {
            c.PROPERTY_STATUS: (True, self.status),
            c.PROPERTY_REASON: (True, self.reason),
            c.PROPERTY_AGENT: detail(self.agent),
            c.PROPERTY_KEY_ID: detail(self.key_id),
            c.PROPERTY_ALGORITHM: detail(self.algorithm),
            c.PROPERTY_CREATED: detail(self.created),
            c.PROPERTY_EXPIRES: detail(self.expires),
            c.PROPERTY_NONCE: detail(self.nonce),
            c.PROPERTY_PURPOSE: purpose,
            c.PROPERTY_NAME: card(self.name),
            c.PROPERTY_PRODUCT_TOKEN: card(self.product_token),
            c.PROPERTY_CARD_URL: card(self.card_url),
        }

    def _describe(self, card):
        self.name = card.client_name
        self.product_token = card.product_token
        self.card_url = card.client_id
        if not self.purpose:
            self.purpose = card.purpose

    def _fail(self, status, reason, missing_message):
        self.status = status
        self.reason = reason
        self.missing_message = missing_message
        return self


# Nearly every request carries no signature, so they all share this answer
# and cost no parsing at all.
ABSENT = AgentSignatureResult(
    c.STATUS_ABSENT, c.REASON_NO_SIGNATURE, Messages.NO_VALUE_DETAIL_ABSENT)
# The answer for a signature that another server passed on, where forwarded
# evidence is not trusted. It is not read any further, so this one is shared
# too.
FORWARDED_NOT_TRUSTED = AgentSignatureResult(
    c.STATUS_UNVERIFIED, c.REASON_FORWARDED_NOT_TRUSTED,
    Messages.NO_VALUE_DETAIL_FORWARDED)


class AgentSignatureEvaluator:

    """!
    Works out the agent signature of a request. One evaluator serves every
    request, holding the key directories it fetches between them.
    """

    def __init__(self, configuration=None, logger=LOGGER):
        self._configuration = configuration or AgentSignatureConfiguration()
        configuration = self._configuration
        self._logger = logger
        timer = configuration.timer
        http_client = configuration.http_client or UrllibHttpClient(
            timer, configuration.concurrency)
        self._cache = DirectoryCache(
            DirectoryFetcher(
                http_client, timer.monotonic,
                configuration.max_response_bytes, logger, timer),
            timer.monotonic,
            configuration.cache_size,
            configuration.cache_lifetime_seconds,
            configuration.negative_cache_lifetime_seconds,
            configuration.wait_budget_seconds,
            configuration.fetch_timeout_seconds,
            configuration.concurrency,
            timer)
        self._allowance = WaitAllowance(
            timer, configuration.wait_budget_seconds)
        self._cards = RegistryCards(
            self._registries_to_read(),
            DirectoryFetcher(
                http_client, configuration.clock,
                configuration.max_response_bytes, logger, timer),
            timer, configuration.fetch_timeout_seconds, logger)
        # Each key id a shared secret was warned of for, escaped and cut as
        # for a warning, and when the first of them was, in the timer's
        # monotonic seconds, which setting the system clock does not move.
        self._warned_key_ids = set()
        self._warned_since = 0
        self._warned_lock = threading.Lock()
        if hasattr(os, "register_at_fork"):
            # Held weakly, so the handler keeps no evaluator alive.
            held = weakref.ref(self)
            os.register_at_fork(after_in_child=lambda: _after_fork(held))

    def close(self):
        """!
        End what is read in the background. The registries are not read
        again, and a request that is evaluated later is answered as before,
        with the cards that were read.
        """
        self._cards.close()

    def _after_fork(self):
        # A thread of the parent may have held the lock.
        self._warned_lock = threading.Lock()
        self._allowance = WaitAllowance(
            self._configuration.timer, self._configuration.wait_budget_seconds)
        self._cards.after_fork()

    def _registries_to_read(self):
        addresses = []
        for address in self._configuration.registry:
            if address in addresses:
                continue
            if is_safe_url(address):
                addresses.append(address)
            else:
                shown = _loggable(_shown_address(address))
                with LOG_GUARD:
                    self._logger.warning(
                        Messages.LOG_REGISTRY_IGNORED, shown)
        return addresses

    def evaluate(self, evidence, stop_event=None):
        """!
        Work out the agent signature of a request.

        @type evidence: dict or callable
        @param evidence: The request's evidence, as a dict whose keys are
        matched without regard to case, or a function that gives the value
        of a key or None
        @type stop_event: threading.Event
        @param stop_event: Set when the request has been abandoned, so that
        it waits for no key directory
        @rtype: AgentSignatureResult
        """
        return self._evaluate_request(evidence, stop_event)

    def _evaluate_request(self, evidence, stop_event=None, log_text=None):
        # log_text gives a text of the request as a log entry writes it, or
        # is None where there is no FlowData to work it out with.
        get = _getter(evidence)
        source = self._find_source(get)
        signature = _value(get, source, c.EVIDENCE_SIGNATURE_NAME)
        signature_input = _value(
            get, source, c.EVIDENCE_SIGNATURE_INPUT_NAME)
        if signature is None and signature_input is None:
            return FORWARDED_NOT_TRUSTED if self._was_passed_on(get) \
                else ABSENT
        return self._evaluate(
            get, source, signature, signature_input, stop_event, log_text)

    def _find_source(self, get):
        # A visitor could otherwise put a signature, a host and a path in
        # the address bar of an ordinary page and have those checked in
        # place of the request that arrived, so the 'query.' forms are read
        # only when forwarded evidence is trusted.
        if self._configuration.trust_forwarded_evidence and any(
                _value(get, c.EVIDENCE_QUERY_PREFIX, name) is not None
                for name in (c.EVIDENCE_SIGNATURE_NAME,
                             c.EVIDENCE_SIGNATURE_INPUT_NAME)):
            return c.EVIDENCE_QUERY_PREFIX
        return c.EVIDENCE_HEADER_PREFIX

    def _was_passed_on(self, get):
        # Whether another server passed on a Web Bot Auth signature, which
        # this one does not check, asked only once no signature was found to
        # check. The text is looked for and nothing is parsed.
        # Signature-Input is looked at first, as almost no request has it.
        signature_input = _value(
            get, c.EVIDENCE_QUERY_PREFIX, c.EVIDENCE_SIGNATURE_INPUT_NAME)
        return signature_input is not None and \
            _value(get, c.EVIDENCE_QUERY_PREFIX,
                   c.EVIDENCE_SIGNATURE_NAME) is not None and \
            c.TAG_WEB_BOT_AUTH in signature_input

    def _evaluate(self, get, source, signature_header, input_header,
                  stop_event, log_text):
        outcome = AgentSignatureResult(
            missing_message=Messages.NO_VALUE_DETAIL_NOT_SENT)
        read = _read_once()
        signature_input = read(input_header)
        signature = read(signature_header)
        if signature_input is None or signature is None:
            return outcome._fail(
                c.STATUS_INVALID, c.REASON_MALFORMED,
                Messages.NO_VALUE_DETAIL_MALFORMED)
        web_bot_auth = carries_web_bot_auth(signature_input, signature)
        result = self._evaluate_signatures(
            get, source, signature_input, signature, outcome, stop_event,
            read, log_text)
        result.web_bot_auth = web_bot_auth
        return result

    def _report_shared_secret(self, algorithm, key_id, log_text=None):
        # The protocol forbids shared secrets, so a signature made with one
        # points at a misconfigured agent. The key id counts as it came, so
        # what the entry leaves out changes no entry's level.
        log = self._logger.warning if self._is_warned_of(_loggable(key_id)) \
            else self._logger.debug
        with LOG_GUARD:
            log(
                "A request was signed with the shared secret algorithm '%s' "
                "using key id '%s'. The Web Bot Auth protocol forbids shared "
                "secrets, so the signature was not verified. This points at a "
                "misconfigured agent and is worth an operator's attention.",
                algorithm, _loggable(_log_text(log_text, key_id)))

    def _is_warned_of(self, key_id):
        # Whether this request is the one its key id is warned of for.
        now = self._configuration.timer.monotonic()
        with self._warned_lock:
            if now - self._warned_since >= WARNINGS_RESET_MINUTES * 60:
                self._warned_key_ids.clear()
            if key_id in self._warned_key_ids or \
                    len(self._warned_key_ids) >= MAX_WARNED_KEY_IDS:
                return False
            if not self._warned_key_ids:
                self._warned_since = now
            self._warned_key_ids.add(key_id)
            return True

    def _evaluate_signatures(self, get, source, signature_input, signature,
                             outcome, stop_event, read, log_text):
        candidates = build_candidates(signature_input, signature)
        if candidates is None:
            return outcome._fail(
                c.STATUS_INVALID, c.REASON_MALFORMED,
                Messages.NO_VALUE_DETAIL_MALFORMED)
        agents = None
        agent_header = _value(get, source, c.EVIDENCE_SIGNATURE_AGENT_NAME)
        if agent_header is not None:
            agents = parse_signature_agent(
                agent_header,
                self._configuration.allow_legacy_signature_agent, read)
            if agents is None:
                return outcome._fail(
                    c.STATUS_INVALID, c.REASON_MALFORMED,
                    Messages.NO_VALUE_DETAIL_MALFORMED)
            if agents:
                outcome.agent = agents[0].value
        # Every tagged signature is checked, because the protocol draft has
        # each validated on its own and a reverse proxy adds its own. The
        # first that verifies answers, and otherwise the first tagged one's
        # outcome is reported. The number checked is limited, because each
        # can cost a directory wait and the sender writes the header.
        first_tagged = None
        checked = 0
        # One wait budget for the request, however many signatures it
        # carries, counted from its first wait.
        budget = WaitBudget(self._configuration.timer,
                            self._configuration.wait_budget_seconds,
                            self._allowance)
        resolver = _ComponentResolver(
            get, source, self._configuration.fixed_scheme,
            self._configuration.trust_forwarded_evidence, read)
        try:
            for candidate in candidates:
                if candidate.tag != c.TAG_WEB_BOT_AUTH:
                    continue
                if checked >= c.MAXIMUM_SIGNATURES_CHECKED:
                    break
                checked += 1
                attempt = AgentSignatureResult(
                    missing_message=Messages.NO_VALUE_DETAIL_NOT_SENT)
                attempt.agent = outcome.agent
                result = self._evaluate_candidate(
                    resolver, candidate, agents, attempt, stop_event, budget,
                    log_text)
                if result.status == c.STATUS_VERIFIED:
                    return self._described(result, budget, stop_event)
                if first_tagged is None:
                    first_tagged = result
            if first_tagged is not None:
                return self._described(first_tagged, budget, stop_event)
        finally:
            budget.end()
        return outcome._fail(
            c.STATUS_INVALID, c.REASON_TAG_MISMATCH,
            Messages.NO_VALUE_DETAIL_WRONG_TAG)

    def _described(self, outcome, budget, stop_event):
        # Waits for a card only once the outcome is decided, with what the
        # directories of every signature left of the budget, so a registry
        # never changes the status.
        if outcome.registry_key_url is not None:
            card = self._cards.find(
                outcome.registry_key_url, budget, stop_event)
            if card is not None:
                outcome._describe(card)
        return outcome

    def _evaluate_candidate(self, resolver, candidate, agents, outcome,
                            stop_event, budget=None, log_text=None):
        outcome.key_id = candidate.key_id
        outcome.nonce = candidate.nonce
        outcome.algorithm = candidate.algorithm
        # RFC 9421 section 2.1 has each identifier occur only once.
        if has_repeated_identifier(candidate.covered_components):
            return outcome._fail(
                c.STATUS_INVALID, c.REASON_MALFORMED,
                Messages.NO_VALUE_DETAIL_MALFORMED)
        # A time outside the range a point in time can hold is not a time,
        # so the signature parameters cannot be read.
        for name, seconds in (("created", candidate.created),
                              ("expires", candidate.expires)):
            if seconds is None:
                continue
            if seconds < MIN_UNIX_SECONDS or seconds > MAX_UNIX_SECONDS:
                return outcome._fail(
                    c.STATUS_INVALID, c.REASON_MALFORMED,
                    Messages.NO_VALUE_DETAIL_MALFORMED)
            setattr(outcome, name, EPOCH + timedelta(seconds=seconds))
        if candidate.created is None or candidate.expires is None or \
                not candidate.key_id:
            return outcome._fail(
                c.STATUS_INVALID, c.REASON_MISSING_PARAMETER,
                Messages.NO_VALUE_DETAIL_NOT_SENT)
        time_failure = self._check_times(candidate.created, candidate.expires)
        if time_failure is not None:
            return outcome._fail(
                c.STATUS_INVALID, time_failure,
                Messages.NO_VALUE_DETAIL_NOT_SENT)
        agent = _find_agent(candidate, agents)
        if agent is None:
            return outcome._fail(
                c.STATUS_UNVERIFIED, c.REASON_NO_AGENT,
                Messages.NO_VALUE_DETAIL_NO_AGENT)
        outcome.agent = agent.value
        # Only a card that a registry lists can match the address, and the
        # card of a cimd member is kept with its keys.
        if agent.inline_directory is None and \
                agent.type != c.AGENT_TYPE_CIMD:
            self._cards.start_due()
        # A key set carried in the header is chosen by the sender, so a
        # signature that checks out against it shows only that the sender
        # holds the private key.
        if agent.inline_directory is not None and \
                not self._configuration.allow_inline_directory:
            return outcome._fail(
                c.STATUS_UNVERIFIED, c.REASON_INLINE_DIRECTORY,
                Messages.NO_VALUE_DETAIL_INLINE_DIRECTORY)
        # A signature covering neither '@authority' nor '@target-uri' would
        # check out as well against a request to any other site.
        if not any(component.value in BINDING_COMPONENTS
                   for component in candidate.covered_components):
            return outcome._fail(
                c.STATUS_INVALID, c.REASON_UNBOUND_SIGNATURE,
                Messages.NO_VALUE_DETAIL_UNBOUND)
        base, too_large = build_signature_base(
            candidate.covered_components, candidate.signature_params,
            resolver.resolve)
        if base is None:
            if too_large:
                return outcome._fail(
                    c.STATUS_UNVERIFIED, c.REASON_BASE_TOO_LARGE,
                    Messages.NO_VALUE_DETAIL_NOT_SENT)
            return outcome._fail(
                c.STATUS_UNVERIFIED, c.REASON_COMPONENT_UNAVAILABLE,
                Messages.NO_VALUE_DETAIL_NOT_SENT)
        timer = self._configuration.timer
        started = timer.monotonic()
        pending, entry = self._cache.lookup(
            agent, stop_event, budget, log_text)
        if pending:
            waited = (timer.monotonic() - started) * 1000
            with LOG_GUARD:
                self._logger.debug(
                    "The key directory at '%s' had not been fetched after "
                    "this request waited %.0fms for it, so this request "
                    "reports the Timeout status.",
                    _loggable(_log_text(log_text, agent.key_url)),
                    waited)
            return outcome._fail(
                c.STATUS_TIMEOUT, c.REASON_DIRECTORY_PENDING,
                Messages.NO_VALUE_DETAIL_NOT_SENT)
        if not entry.success:
            return outcome._fail(
                c.STATUS_UNVERIFIED, c.REASON_DIRECTORY_UNAVAILABLE,
                Messages.NO_VALUE_DETAIL_NOT_SENT)
        outcome.directory_was_read = True
        outcome.purpose = entry.directory.purpose
        if entry.card is not None:
            outcome._describe(entry.card)
        elif agent.inline_directory is None:
            outcome.registry_key_url = agent.key_url
        key = entry.directory.find_key(candidate.key_id)
        if key is None:
            return outcome._fail(
                c.STATUS_INVALID, c.REASON_UNKNOWN_KEY,
                Messages.NO_VALUE_DETAIL_NOT_SENT)
        if not key.is_valid_at(candidate.created):
            return outcome._fail(
                c.STATUS_INVALID, c.REASON_KEY_EXPIRED,
                Messages.NO_VALUE_DETAIL_NOT_SENT)
        algorithm, supported = resolve_algorithm(key, candidate.algorithm)
        outcome.algorithm = algorithm
        if not supported:
            # Logged for each signature checked, whichever is reported.
            if algorithm == c.ALGORITHM_HMAC_SHA256:
                self._report_shared_secret(
                    algorithm, candidate.key_id, log_text)
            return outcome._fail(
                c.STATUS_UNVERIFIED, c.REASON_UNSUPPORTED_ALGORITHM,
                Messages.NO_VALUE_DETAIL_NOT_SENT)
        if not verify(algorithm, key, base.encode("ascii"),
                      candidate.signature):
            # The evidence does not say whether a target with an empty query
            # ended in a '?', and RFC 3986 section 6.2.3 has the two be
            # different addresses. So a signature that matches only with the
            # '?' covers a part of the request that cannot be rebuilt. A base
            # that would pass the limit with it is not built, so whether the
            # signature matches then is not known, and the answer is the same.
            if resolver.query_is_empty and any(
                    component.value == TARGET_URI_COMPONENT
                    for component in candidate.covered_components):
                base, _ = build_signature_base(
                    candidate.covered_components, candidate.signature_params,
                    resolver.resolve_with_question_mark)
                if base is None or verify(
                        algorithm, key, base.encode("ascii"),
                        candidate.signature):
                    return outcome._fail(
                        c.STATUS_UNVERIFIED, c.REASON_COMPONENT_UNAVAILABLE,
                        Messages.NO_VALUE_DETAIL_NOT_SENT)
            return outcome._fail(
                c.STATUS_INVALID, c.REASON_SIGNATURE_MISMATCH,
                Messages.NO_VALUE_DETAIL_NOT_SENT)
        outcome.status = c.STATUS_VERIFIED
        outcome.reason = c.REASON_VERIFIED
        return outcome

    def _check_times(self, created, expires):
        now = self._configuration.clock()
        skew = self._configuration.clock_skew_seconds
        if created - skew > now:
            return c.REASON_NOT_YET_VALID
        if expires + skew < now:
            return c.REASON_EXPIRED
        max_lifetime = self._configuration.max_lifetime_seconds
        if max_lifetime > 0 and expires - created > max_lifetime:
            return c.REASON_EXPIRED
        return None


def _getter(evidence):
    if callable(evidence):
        return evidence
    folded = {str(key).lower(): value for key, value in evidence.items()}
    return lambda key: folded.get(key.lower())


def _read_once():
    # Reads each text given as a dictionary, once for each text. What was read
    # goes with the request it was made for.
    dictionaries = {}

    def read(text):
        if text not in dictionaries:
            dictionaries[text] = parse_dictionary(text)
        return dictionaries[text]

    return read


def _value(get, source, name):
    value = get(source + c.EVIDENCE_SEPARATOR + name)
    if value is None:
        return None
    value = str(value)
    # RFC 9651 section 3.2 gives an empty dictionary no field at all, so an
    # empty signature header is read as one that was not sent.
    if name.lower() in SIGNATURE_HEADER_NAMES and not trim(value):
        return None
    return value


def _find_agent(candidate, agents):
    if not agents:
        return None
    for component in candidate.covered_components:
        if component.value != c.EVIDENCE_SIGNATURE_AGENT_NAME:
            continue
        # RFC 9421 section 2.1.2 gives the key as a String, so a key
        # written as a token names no member.
        label = component.get_strict_string_parameter("key")
        if label is None and component.has_parameter("key"):
            return None
        if label is None:
            # The whole header is covered, so it must name one agent for
            # there to be no doubt which one signed.
            return agents[0] if len(agents) == 1 else None
        return next((a for a in agents if a.label == label), None)
    return None


class _ComponentResolver:

    """!
    Rebuilds covered components from the evidence, reading only the prefix
    the signature came from, so a forwarded request is never checked partly
    against the call that forwarded it.
    """

    def __init__(self, get, source, fixed_scheme, trust_forwarded_evidence,
                 read=parse_dictionary):
        self._get = get
        self._source = source
        self._fixed_scheme = fixed_scheme
        self._trust_forwarded_evidence = trust_forwarded_evidence
        # Reads a header as a dictionary, once for the request.
        self._read = read
        # Each header as it was read, and without the space around it.
        self._headers = {}
        self._trimmed = {}

    def resolve(self, name, component):
        if not name:
            return None
        # The strict, byte sequence and trailer forms are not rebuilt, for a
        # header, a member of one, or a derived component.
        if any(component.has_parameter(p) for p in ("sf", "bs", "tr")):
            return None
        if name.startswith("@"):
            return self._derived(name, component)
        # A component of a related request, which only a response signature
        # has.
        if component.has_parameter("req"):
            return None
        if name.lower() not in ACCEPTED_HEADER_NAMES:
            return None
        header = self._header(name)
        if header is None:
            return None
        if component.has_parameter("key"):
            # RFC 9421 section 2.1.2 gives the key as a String, so a key
            # written as a token names no member and cannot be rebuilt.
            label = component.get_strict_string_parameter("key")
            if label is None:
                return None
            # RFC 9421 section 2.1.2 puts the strict serialization of the
            # member on the line.
            dictionary = self._read(header)
            member = dictionary.get(label) if dictionary is not None \
                else None
            return serialize(member) if member is not None else None
        if name not in self._trimmed:
            self._trimmed[name] = trim(header)
        return self._trimmed[name]

    @cached_property
    def _scheme(self):
        # One scheme for '@scheme', the default port of '@authority' and the
        # start of '@target-uri', settled when the first of them is rebuilt.
        return request_scheme(
            self._get, self._source, self._fixed_scheme,
            self._trust_forwarded_evidence)

    @cached_property
    def _authority(self):
        host = self._header(c.EVIDENCE_HOST_NAME)
        return build_authority(host, self._scheme) \
            if host is not None else None

    def _derived(self, name, component):
        if component.has_parameter("req"):
            return None
        if name == "@authority":
            return self._authority
        if name == "@scheme":
            return self._scheme
        if name == "@method":
            # RFC 9421 section 2.2.1 takes the method as the request carried
            # it, with no change to its case.
            method = self._request_line(c.EVIDENCE_REQUEST_METHOD_KEY)
            return method if method else None
        if name == "@path":
            # RFC 9421 section 2.2.6. An empty path is the single slash.
            path = self._request_line(c.EVIDENCE_REQUEST_PATH_KEY)
            if path is None:
                return None
            return path or "/"
        if name == "@query":
            # RFC 9421 section 2.2.7. The value carries its leading '?', on
            # its own when there is no query.
            query = self._request_line(c.EVIDENCE_REQUEST_QUERY_KEY)
            return "?" + query if query is not None else None
        if name == TARGET_URI_COMPONENT:
            return self._target_uri()
        return None

    def resolve_with_question_mark(self, name, component):
        """!
        As resolve, but with a '?' at the end of '@target-uri', for a request
        whose query is empty.
        """
        value = self.resolve(name, component)
        return value + "?" if name == TARGET_URI_COMPONENT and \
            value is not None else value

    @property
    def query_is_empty(self):
        return self._request_line(c.EVIDENCE_REQUEST_QUERY_KEY) == ""

    def _target_uri(self):
        scheme = self._scheme
        authority = self._authority
        path = self._request_line(c.EVIDENCE_REQUEST_PATH_KEY)
        query = self._request_line(c.EVIDENCE_REQUEST_QUERY_KEY)
        if scheme is None or authority is None or path is None or \
                query is None:
            return None
        # The evidence holds the query without its '?', so a request with no
        # query and one with an empty query look the same. The common case
        # is no query, whose target has no '?', and the other is tried where
        # the signature does not match.
        return scheme + "://" + authority + (path or "/") + \
            ("?" + query if query else "")

    def _header(self, name):
        if name not in self._headers:
            self._headers[name] = _value(self._get, self._source, name)
        return self._headers[name]

    def _request_line(self, key):
        if self._source == c.EVIDENCE_HEADER_PREFIX:
            value = self._get(key)
            return None if value is None else str(value)
        return _value(self._get, self._source,
                      key.split(c.EVIDENCE_SEPARATOR, 1)[1])
