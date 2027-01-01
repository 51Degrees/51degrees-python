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

"""!
Human Confidence that reaches the publisher's server sealed.

Where a page runs the 51Degrees browser tests, HumanConfidence reaches the
server as a sealed result the browser can't read. The page sends it back as
the parameter humanconfidence, which becomes the evidence
query.humanconfidence. The Cloud Request Engine then redeems it through its
one JSON call, with a transaction this package issued for the page and kept
on the server, and DerivedCloud gives the two properties a consumer reads,
HumanConfidence and HumanConfidenceSource. A consumer never redeems a sealed
result itself.

See the Human Confidence page of the pipeline specification:
https://github.com/51Degrees/specifications/blob/271ef886c4226a7de9f4cb85fb65b75007e559fa/pipeline-specification/features/human-confidence.md
"""

import json
import secrets
import threading
import time
import unicodedata
import urllib.parse
from collections import OrderedDict

from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue

from ._hidden_text import HiddenValues, license_keys
from .clouddata import CloudData
from .cloudengine import CloudEngine
from .cloudrequestexception import CloudRequestException

# The evidence that carries the sealed result, exactly as it arrived.
SEALED_RESULT_EVIDENCE = "query.humanconfidence"

# The name the sealed result is sent under, once its prefix is removed.
SEALED_RESULT_NAME = "humanconfidence"

# The evidence that names the page the sealed result came from, being the
# id of the HumanConfidencePage the server gave that page. It is only a
# handle: the transaction itself is never taken from the request.
PAGE_EVIDENCE = "query.humanconfidencepage"

# The evidence the Cloud Request Engine reads to redeem a sealed result, which
# it accepts whatever the cloud service lists.
REDEEM_EVIDENCE = (SEALED_RESULT_EVIDENCE, PAGE_EVIDENCE)

# The name the JSON call sends the kept transaction under.
TRANSACTION_PARAMETER = "transaction"

# Evidence whose key strips to one of these is left out of a call that
# redeems, so the kept transaction is the only one. challenge is the older
# name of the same value.
TRANSACTION_SUFFIXES = frozenset(("transaction", "challenge"))

# Evidence whose key strips to one of these is a License Key.
LICENSE_KEY_NAMES = frozenset(
    ("license-key", "licence-key", "license", "licence"))

# The prefixes of the evidence that comes with a request.
REQUEST_PREFIXES = frozenset(("query", "header", "cookie"))

# How many License Keys that came with a request are hidden.
MAX_REQUEST_LICENSE_KEYS = 20

# The properties the JSON call that carries a sealed result asks for, added
# where the configured list lacks them.
REDEEM_PROPERTIES = ("derived.humanconfidence",
                     "derived.humanconfidencesource")

# The values HumanConfidence has once a sealed result is redeemed.
REDEEMED_VALUES = ("High", "Medium", "Low")

# The values HumanConfidence has, in lower case. Any other text that is not
# blank, Unknown included, is a sealed result. See is_sealed_value.
UNSEALED_VALUES = ("high", "medium", "low")

# The values HumanConfidenceSource has once a sealed result is redeemed, as
# the response gives them. The package reads them and never sets one.
REDEEMED_SOURCES = ("Passive", "Active")

# HumanConfidence for a sealed result that was not redeemed, because Human
# Confidence can't be worked out from it.
NOT_REDEEMED_VALUE = "Medium"

# Why HumanConfidenceSource has no value where the sealed result was not
# redeemed, for each case, worded as the specification gives them. Where
# more than one case is true, the first in this order applies. See
# https://github.com/51Degrees/specifications/blob/271ef886c4226a7de9f4cb85fb65b75007e559fa/pipeline-specification/features/human-confidence.md#where-the-sealed-result-is-not-redeemed
# This Cloud Request Engine has no recovery period, so where it made no
# request, nothing in the pipeline redeemed the sealed result.
NOT_REDEEMED_NOTHING_REDEEMS = (
    "No value: nothing in the Pipeline redeems the sealed result. Add a "
    "Cloud Request Engine with a License Key valid for Human Confidence, as "
    "the package documentation shows.")
NOT_REDEEMED_NO_LICENSE_KEY = (
    "No value: the Cloud Request Engine has no License Key. Give it a "
    "License Key valid for Human Confidence.")
NOT_REDEEMED_NO_TRANSACTION = (
    "No value: no transaction is kept for this page. Send the sealed result "
    "once, with its page id, to the server that served the page.")
NOT_REDEEMED_REQUEST_FAILED = (
    "No value: the request to the remote server failed or timed out. Check "
    "the connection to the remote server and try again.")
NOT_REDEEMED_NOT_COVERED = (
    "No value: the License Key does not cover HumanConfidence. Use a "
    "License Key valid for Human Confidence.")
NOT_REDEEMED_NO_VALUE = (
    "No value: the remote server returned no HumanConfidence. Check that the "
    "cloud endpoint supports Human Confidence.")
NOT_REDEEMED_VALUE_NOT_KNOWN = (
    "No value: the remote server returned a HumanConfidence this package "
    "does not know. Update the package.")
NOT_REDEEMED_NO_SOURCE = (
    "No value: the remote server returned a HumanConfidenceSource this "
    "package does not know. Update the package.")

# Set on an error the Cloud Request Engine's JSON call or a discovery request
# before it raised, so a sealed result that was not redeemed says the request
# failed, where any other error means no request was made and nothing
# redeemed it.
REQUEST_MADE_ATTRIBUTE = "_human_confidence_request_made"

# The data key of the Cloud Request Engine.
REQUEST_ENGINE_KEY = "cloud"

# The properties DerivedCloud gives in a pipeline with no Cloud Request
# Engine, keyed and described as the cloud service gives them.
PROPERTIES_WITHOUT_REQUEST_ENGINE = {
    "HumanConfidence": {"name": "HumanConfidence", "type": "String"},
    "HumanConfidenceSource": {
        "name": "HumanConfidenceSource", "type": "String"}}

# Why neither has a value on a request with no sealed result in a pipeline
# with no Cloud Request Engine.
NO_REQUEST_ENGINE_MESSAGE = (
    "The pipeline has no Cloud Request Engine, so HumanConfidence and "
    "HumanConfidenceSource have a value only on a request that carries a "
    "sealed result. Add a Cloud Request Engine before DerivedCloud for "
    "other requests.")


def evidence_name(key):
    """!
    The name of an evidence key without its prefix, in lower case.
    """

    key = str(key)
    return key.partition(".")[2].lower() if "." in key else key.lower()


def evidence_value(evidence, key):
    """!
    The value of the evidence key given, compared without regard to case,
    whether an element accepted it or not, or None where there is none.

    @param evidence: a FlowData's Evidence
    @param key: the evidence key, with its prefix
    """

    key = key.lower()
    # An older fiftyone_pipeline_core sets nothing aside.
    unaccepted = getattr(evidence, "get_unaccepted", dict)()
    for source in (evidence.get_all(), unaccepted):
        for name, value in source.items():
            if str(name).lower() == key:
                return value
    return None


def is_blank(value):
    """!
    Whether a value is None, empty or only white space, as .NET's
    String.IsNullOrWhiteSpace has it, which is the test the cloud service
    uses. White space is what Char.IsWhiteSpace counts: U+0009 to U+000D,
    U+0085 and the Zs, Zl and Zp categories. It is not str.isspace, which
    also counts U+001C to U+001F.
    """

    if value is None:
        return True
    return all(character in _CONTROL_WHITE_SPACE
               or unicodedata.category(character) in ("Zs", "Zl", "Zp")
               for character in str(value))


# The characters outside the Zs, Zl and Zp categories that .NET's
# Char.IsWhiteSpace counts as white space.
_CONTROL_WHITE_SPACE = frozenset("\t\n\x0b\x0c\r\x85")


def sealed_result_of(evidence):
    """!
    The sealed result a request carries, or None where its evidence holds
    no query.humanconfidence, or one that is empty or only white space.
    """

    value = evidence_value(evidence, SEALED_RESULT_EVIDENCE)
    if is_blank(value):
        return None
    return str(value)


def values_to_hide(evidence):
    """!
    The values to hide of a request's evidence, as a list of strings, being
    each sealed result, transaction and challenge, under any prefix and in
    any letter case.
    """

    # An older fiftyone_pipeline_core sets nothing aside.
    unaccepted = getattr(evidence, "get_unaccepted", dict)()
    return _values_to_hide_in(evidence.get_all()) + \
        _values_to_hide_in(unaccepted)


def license_keys_to_hide(evidence):
    """!
    The License Keys in a request's evidence, as license_keys gives them.

    @return: two tuples of strings, being those your code gave, and those
    that came with the request, which are for errors, warnings and the log
    """

    given = []
    sent = []
    # An older fiftyone_pipeline_core sets nothing aside.
    unaccepted = getattr(evidence, "get_unaccepted", dict)()
    for source in (evidence.get_all(), unaccepted):
        for key, value in source.items():
            try:
                if evidence_name(key) in LICENSE_KEY_NAMES \
                        and not is_blank(value):
                    prefix = str(key).partition(".")[0].lower()
                    keys = sent if prefix in REQUEST_PREFIXES else given
                    keys.extend(license_keys(str(value)))
            except Exception:
                # A value with no text is passed over.
                continue
    return tuple(given), tuple(sent[:MAX_REQUEST_LICENSE_KEYS])


def _values_to_hide_in(items):
    """!
    As values_to_hide, for evidence given as a dictionary.
    """

    values = []
    for key, value in items.items():
        try:
            if not is_blank(value) and (
                    evidence_name(key) == SEALED_RESULT_NAME
                    or evidence_name(key) in TRANSACTION_SUFFIXES):
                values.append(str(value))
        except Exception:
            # A value with no text is passed over.
            continue
    return values


def is_sealed_value(value):
    """!
    Whether a HumanConfidence value the cloud service returned is a sealed
    result, being text that is not blank and is none of UNSEALED_VALUES,
    letter case ignored. The value alone decides, never
    HumanConfidenceSource, because the route a request takes decides
    sealing and a sealed result can be Passive or Active.
    """

    return (isinstance(value, str) and not is_blank(value)
            and value.lower() not in UNSEALED_VALUES)


class HumanConfidencePage(object):

    """!
    What a page that asks for Human Confidence needs, from
    HumanConfidenceTransactions.issue. The page loads the 51Degrees client
    script from script_url, which carries the page's transaction, and sends
    id back as the parameter humanconfidencepage beside the sealed result.
    """

    def __init__(self, page_id, transaction):
        self.id = page_id
        self._transaction = transaction

    def script_url(self, cloud_endpoint, resource_key):
        """!
        The address of the 51Degrees client script for this page, which
        binds the sealed result the page gets to the page's transaction.

        @param cloud_endpoint: the cloud API base, ending in /api/v4/
        @param resource_key: the Resource Key of the page
        """

        base = cloud_endpoint if cloud_endpoint.endswith("/") \
            else cloud_endpoint + "/"
        return (base + urllib.parse.quote(resource_key, safe="") + ".js?"
                + urllib.parse.urlencode(
                    {TRANSACTION_PARAMETER: self._transaction}))

    def __repr__(self):
        # The transaction is left out, so a log of the page never holds it.
        return "HumanConfidencePage(id={!r})".format(self.id)


class HumanConfidenceTransactions(object):

    """!
    Issues a new transaction for each page and keeps it on the server, so a
    sealed result redeems only for the page it was made for. Each
    transaction is used once. One that is not used within lifetime_seconds,
    or that is pushed out by more than capacity newer pages, is dropped, and
    a sealed result from that page is then not redeemed.

    The transactions are kept in this process. A server run as several
    processes needs each request for a page to reach the process that
    served the page.

    The only public method is issue. A consumer has no way to get a
    transaction back, as the specification asks. The Cloud Request Engine
    calls _take only to redeem, once for each request, and _read to leave the
    transaction out of a text, which uses nothing up. A store that keeps
    transactions elsewhere is a subclass that overrides issue and _take, and
    _read so that its transactions are left out before they are taken.
    """

    def __init__(self, lifetime_seconds=600, capacity=10000):
        self.lifetime_seconds = lifetime_seconds
        self.capacity = capacity
        self._kept = OrderedDict()
        self._lock = threading.Lock()

    def issue(self):
        """!
        A new transaction for one page, kept here.

        @rtype: HumanConfidencePage
        """

        page = HumanConfidencePage(
            secrets.token_urlsafe(18), secrets.token_urlsafe(18))
        now = time.monotonic()
        with self._lock:
            self._drop_old(now)
            self._kept[page.id] = (page._transaction,
                                   now + self.lifetime_seconds)
            while len(self._kept) > self.capacity:
                self._kept.popitem(last=False)
        return page

    def _take(self, page_id):
        """!
        The transaction kept for the page named, which is then forgotten so
        it is used once, or None where none is kept for it. For the Cloud
        Request Engine only, so it isn't part of the public surface.
        """

        if not isinstance(page_id, str) or page_id == "":
            return None
        now = time.monotonic()
        with self._lock:
            self._drop_old(now)
            kept = self._kept.pop(page_id, None)
        return kept[0] if kept is not None else None

    def _read(self, page_id):
        """!
        The transaction kept for the page named, which stays kept, or None.
        For the Cloud Request Engine only, to leave the transaction out of a
        log entry, a warning, or a null reason.
        """

        if not isinstance(page_id, str):
            return None
        with self._lock:
            kept = self._kept.get(page_id)
        return kept[0] if kept is not None else None

    def _drop_old(self, now):
        while self._kept:
            page_id, (_, expires) = next(iter(self._kept.items()))
            if expires > now:
                break
            del self._kept[page_id]


def _has_no_read(store):
    """!
    Whether a store of transactions has a _take of its own and either no
    _read or the package's, which reads only what the package's store keeps.
    """

    def own(name):
        try:
            method = getattr(store, name, None)
        except Exception:
            # The store's own lookup failed, which is no reason to stop the
            # engine being built.
            method = None
        return method is not None and getattr(method, "__func__", None) \
            is not getattr(HumanConfidenceTransactions, name)

    return own("_take") and not own("_read")


class DerivedCloud(CloudEngine):

    """!
    The derived properties, read from the "derived" section of the cloud
    response and available as flowdata.derived, being HumanConfidence and
    HumanConfidenceSource among them.

    On a request that carries a sealed result that was redeemed,
    HumanConfidence and HumanConfidenceSource are the ones the response
    gives. Wherever the sealed result was not redeemed, HumanConfidence is
    Medium and HumanConfidenceSource has no value, with a message that says
    why. A read of either never raises for that, and this engine adds no
    error of its own. On any other request this engine reads the section as
    every cloud engine does.

    In a pipeline with no Cloud Request Engine, nothing is redeemed and
    this engine gives only those two properties: Medium and no source on a
    request that carries a sealed result, and no value, with the reason, on
    any other request.

    Like every cloud engine, it ignores a cache it is given, with a
    warning, and never uses one, so a redeemed result is never stored or
    served again. The Cloud Request Engine's cache neither stores nor
    serves a response to a request that carries a sealed result.
    """

    DATA_KEY = "derived"

    def __init__(self):

        super(DerivedCloud, self).__init__()

        self.datakey = self.DATA_KEY

    def on_registration(self, pipeline):

        if REQUEST_ENGINE_KEY in pipeline.flow_elements_list:
            super(DerivedCloud, self).on_registration(pipeline)
            return
        if self._request_engine is None:
            self.properties = dict(PROPERTIES_WITHOUT_REQUEST_ENGINE)
        pipeline.log(
            "info", "DerivedCloud is in a pipeline with no Cloud Request "
            "Engine, so it gives HumanConfidence Medium and no "
            "HumanConfidenceSource on a request that carries a sealed "
            "result, and no other values.")

    def error_log_text(self, text, flowdata, error):

        """!
        The text of an error of any element, with the sealed result, any
        transaction the request came with, and any License Key in its
        evidence left out. A Cloud Request Engine in the pipeline does this
        itself, and finds its License Key first.
        """

        # That module imports this one, so it is imported here.
        from .cloudrequestengine import CloudRequestEngine
        if any(isinstance(element, CloudRequestEngine)
               for element in flowdata.pipeline.flow_elements):
            return text
        given, sent = license_keys_to_hide(flowdata.evidence)
        return HiddenValues(
            given, (*values_to_hide(flowdata.evidence), *sent)).hide(text)

    def process_internal(self, flowdata):

        if REQUEST_ENGINE_KEY not in flowdata.pipeline.flow_elements_list:
            self._process_without_request_engine(flowdata)
            return

        if sealed_result_of(flowdata.evidence) is None:
            super(DerivedCloud, self).process_internal(flowdata)
            return

        try:
            super(DerivedCloud, self).process_internal(flowdata)
            data = flowdata.get(self.datakey)
        except Exception:
            # The Cloud Request Engine made no request, or its request
            # failed and is already recorded as its error.
            data = CloudData(self, {})
            flowdata.set_element_data(data)

        data.contents.update(_properties_of(*self._redemption(flowdata)))

    def _process_without_request_engine(self, flowdata):
        """!
        With no Cloud Request Engine, a sealed result can't be redeemed, so
        a request that carries one gives Medium and no source, and any
        other request gives no value.
        """

        if sealed_result_of(flowdata.evidence) is not None:
            contents = _properties_of(
                None, None, NOT_REDEEMED_NOTHING_REDEEMS)
        else:
            contents = {
                name.lower(): AspectPropertyValue(
                    no_value_message=NO_REQUEST_ENGINE_MESSAGE)
                for name in PROPERTIES_WITHOUT_REQUEST_ENGINE}
        flowdata.set_element_data(CloudData(self, contents))

    def _redemption(self, flowdata):
        """!
        What the Cloud Request Engine's call gave for the sealed result, as
        the HumanConfidence and HumanConfidenceSource the response holds,
        or, where the sealed result was not redeemed, None for both and the
        message that says why.
        """

        try:
            request_data = flowdata.get(self._request_engine.datakey)
        except Exception:
            request_data = None
        if request_data is None:
            return None, None, _failure_message(flowdata)
        not_sent = vars(request_data).get("_human_confidence_not_sent")
        if not_sent:
            return None, None, not_sent
        try:
            answer = json.loads(self._cloud_response(flowdata))
        except Exception:
            return None, None, NOT_REDEEMED_REQUEST_FAILED
        derived = answer.get(self.datakey) if isinstance(answer, dict) \
            else None
        if not isinstance(derived, dict) or "humanconfidence" not in derived:
            return None, None, NOT_REDEEMED_NO_VALUE
        value = derived.get("humanconfidence")
        if not isinstance(value, str) or value not in REDEEMED_VALUES:
            return None, None, NOT_REDEEMED_VALUE_NOT_KNOWN
        source = derived.get("humanconfidencesource")
        # A null source carries the cloud service's reason, read as every
        # cloud engine reads a null reason.
        null_reason = derived.get("humanconfidencesourcenullreason")
        if (source is None and isinstance(null_reason, str)
                and null_reason != ""):
            return None, None, null_reason
        if not isinstance(source, str) or source not in REDEEMED_SOURCES:
            return None, None, NOT_REDEEMED_NO_SOURCE
        return value, source, None


def _properties_of(value, source, message):
    """!
    HumanConfidence and HumanConfidenceSource for a request that carries a
    sealed result: the redeemed value and source, or, where message says
    why the sealed result was not redeemed, Medium and no source.
    """

    if message is not None:
        return {
            "humanconfidence": AspectPropertyValue(value=NOT_REDEEMED_VALUE),
            "humanconfidencesource": AspectPropertyValue(
                no_value_message=message)}
    return {
        "humanconfidence": AspectPropertyValue(value=value),
        "humanconfidencesource": AspectPropertyValue(value=source)}


def _failure_message(flowdata):
    """!
    Why the sealed result was not redeemed where the Cloud Request Engine
    gave no response. Where its error did not come from a request it made,
    being its JSON call or a discovery request before it, no request was
    made, and so nothing in the pipeline redeemed it. Where it is the remote
    server's errors list naming HumanConfidence, the credential does not
    cover it. Otherwise the request failed.
    """

    errors = getattr(flowdata, "errors", None) or {}
    error = errors.get(REQUEST_ENGINE_KEY)
    exception = getattr(error, "exception_instance", None)
    if not getattr(exception, REQUEST_MADE_ATTRIBUTE, False):
        return NOT_REDEEMED_NOTHING_REDEEMS
    if (isinstance(exception, CloudRequestException)
            and exception.httpStatusCode
            and "humanconfidence" in str(exception).lower()):
        return NOT_REDEEMED_NOT_COVERED
    return NOT_REDEEMED_REQUEST_FAILED
