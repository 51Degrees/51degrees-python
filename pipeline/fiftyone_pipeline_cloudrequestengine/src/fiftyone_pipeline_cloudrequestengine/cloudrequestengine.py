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

from __future__ import absolute_import

import inspect
import json
import logging
import math
import os
import re
# Kept so that ``from ... import *`` of this module still gives it.
import threading
import urllib.parse
import warnings
import weakref
from functools import cached_property
from json import JSONDecodeError

import requests
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.evidence import HTTP_REQUEST_KEY
from fiftyone_pipeline_core.javascriptbuilder import JavascriptBuilderElement
from fiftyone_pipeline_core.keymask import mask_licence_keys_in_text
from fiftyone_pipeline_engines.engine import Engine
from fiftyone_pipeline_engines.aspectdata_dictionary import AspectDataDictionary

from ._passed_on import is_passed_on, passed_on_value
from .requestclient import RequestClient
from .cloudrequestexception import CloudRequestException
from .constants import Constants
from . import humanconfidence
from ._hidden_text import HiddenValues, license_keys

_LOGGER = logging.getLogger(__name__)


try:
    #python2
    from urllib import urlencode
except ImportError:
    #python3
    from urllib.parse import urlencode


def _endpoint_from_environment():

    """!
    The cloud end point that Constants.CLOUD_ENDPOINT names, or None when
    it is unset or empty.

    @rtype: string
    @return: the end point, or None
    """

    return os.environ.get(Constants.CLOUD_ENDPOINT) or None


def _properties(answer, data_key, name):

    """!
    Every value a response gives for a property, being a member named name
    within a top-level member named data_key, each name compared in any
    case. A response may hold no such member, or more than one that
    differs only in case.

    @type answer: dict
    @param answer: the response's JSON, read as an object
    """

    for key, section in answer.items():
        if str(key).lower() == data_key and isinstance(section, dict):
            for member, value in section.items():
                if str(member).lower() == name:
                    yield value


def _browser_tests(answer, accessible):

    """!
    The value of every browserderived Property in a response that may be a
    JavaScript Property, told the way the .NET package tells one. A
    Property counts in any of three cases:

    - the response's javascriptProperties lists it as browserderived and
      its name joined by a dot, compared in any case
    - the accessible Properties give it the JavaScript type, also compared
      in any case
    - the accessible Properties give it no type at all

    A Property is left out only where they type it as something else and
    the list does not have it, so the rule can only refuse to cache. The
    members that give null reasons are not Properties.

    @type answer: dict
    @param answer: the response's JSON, read as an object
    @type accessible: dict
    @param accessible: the accessible Properties by product data key, or
    None while they are not known
    """

    listed = None
    for key, value in answer.items():
        if str(key).lower() == Constants.JAVASCRIPT_PROPERTIES_MEMBER:
            if isinstance(value, list):
                listed = {str(entry).lower() for entry in value
                          if isinstance(entry, str)}
    types = {}
    for key, product in (accessible or {}).items():
        if str(key).lower() == Constants.BROWSER_TESTS_DATA_KEY \
                and isinstance(product, dict):
            for name, meta in product.items():
                value_type = meta.get("type") if isinstance(meta, dict) \
                    else None
                if value_type:
                    types[str(name).lower()] = str(value_type).lower()
    for key, section in answer.items():
        if str(key).lower() != Constants.BROWSER_TESTS_DATA_KEY \
                or not isinstance(section, dict):
            continue
        for member, value in section.items():
            name = str(member).lower()
            if name.endswith("nullreason"):
                continue
            value_type = types.get(name)
            if (listed is not None and
                    Constants.BROWSER_TESTS_DATA_KEY + "." + name in listed) \
                    or value_type in (None, "javascript"):
                yield value


def _takes_timeout(client):

    """!
    Whether a client's request method has a timeout_seconds parameter. A
    client written for an older RequestClient has none, so it is called
    without one.
    """

    try:
        parameter = inspect.signature(client.request).parameters.get(
            "timeout_seconds")
    except (TypeError, ValueError):
        return False
    return parameter is not None and parameter.kind in (
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.KEYWORD_ONLY)


def _mark_request_made(error):

    """!
    Marks an error as raised by a request the engine made, so DerivedCloud
    says the request failed rather than that none was made.
    """

    try:
        setattr(error, humanconfidence.REQUEST_MADE_ATTRIBUTE, True)
    except Exception:
        pass


def is_answer_key(key):

    """!
    Whether an evidence key is a page script's answer, being a query or
    cookie value whose name starts with 51D_ in any letter case, the bare
    name 51D_ included.
    """

    prefix, separator, name = str(key).partition(
        Constants.EVIDENCE_SEPERATOR)
    start = name[:len(Constants.ANSWER_NAME_START)]
    return (separator != ""
            and prefix.lower() in Constants.ANSWER_PREFIXES
            and start.isascii()
            and start.lower() == Constants.ANSWER_NAME_START)


def _is_named(key, names):

    """!
    Whether an evidence key in lower case is one of the names given, as the
    whole key or after a dot.
    """

    return any(key == name or key.endswith(Constants.EVIDENCE_SEPERATOR + name)
               for name in names)


def is_accepted(key, pipeline):

    """!
    Whether a FlowElement of the pipeline accepts the key as evidence, the
    Cloud Request Engine included. The JavaScript Builder is asked only
    about the parameters its specification says it accepts, as usage sharing
    asks it.

    @type key: string
    @param key: an evidence key
    @type pipeline: Pipeline
    @param pipeline: the pipeline processing the request
    @rtype: bool
    @return: True if an element accepts the key
    """

    for element in pipeline.flow_elements:
        if isinstance(element, JavascriptBuilderElement):
            if key.lower() in Constants.JAVASCRIPT_BUILDER_PARAMETERS:
                return True
        elif element.get_evidence_key_filter().filter_evidence_key(key):
            return True
    return False


def _is_never_sent(key):

    """!
    Whether an evidence key is left out of every request, whichever element
    accepts it, by the rules is_sent applies.
    """

    lower = str(key).lower()
    return lower in (HTTP_REQUEST_KEY, Constants.REQUEST_METHOD_HEADER) or \
        not is_passed_on(lower) or \
        _is_named(lower, Constants.NEVER_SENT_EVIDENCE) or (
            lower.startswith(Constants.EVIDENCE_COOKIE_PREFIX
                             + Constants.EVIDENCE_SEPERATOR)
            and not is_answer_key(lower))


def _is_never_accepted(key):

    """!
    Whether the engine refuses an evidence key. See
    https://github.com/51Degrees/specifications/blob/main/pipeline-specification/pipeline-elements/cloud-request-engine.md#accepted-evidence
    """

    lower = str(key).lower()
    if lower in humanconfidence.REDEEM_EVIDENCE:
        return False
    name = humanconfidence.evidence_name(lower)
    return _is_never_sent(lower) or \
        name in Constants.RESERVED_EVIDENCE_SUFFIXES or \
        name in map(humanconfidence.evidence_name,
                    humanconfidence.REDEEM_EVIDENCE)


def is_sent(key, pipeline, accepted=False):

    """!
    Whether an evidence key can be sent to the cloud service, by the rules
    the specification gives for the request, compared without regard to
    letter case. They leave out the web request view, the keys in
    Constants.NEVER_SENT_EVIDENCE, those in the core package's
    EVIDENCE_NEVER_PASSED_ON, the Authorization, Proxy-Authorization, and
    Request-Method headers, the keys in
    Constants.SENT_IF_ACCEPTED_EVIDENCE that no element accepts, the cookies
    whose names do not start 51D_, and the parameters whose names do not
    start 51D_ and that no element accepts. Every other key is sent, whether
    or not the service lists it. They are the rules usage sharing applies
    whatever its configuration, apart from the keys sent where accepted. The
    engine also leaves out the keys in Constants.CONNECTION_EVIDENCE that it
    does not accept itself, and the query string of the Referer header. See
    https://github.com/51Degrees/specifications/blob/3e83bc71b118402bc37299dd5de10366f23b1d05/pipeline-specification/pipeline-elements/cloud-request-engine.md#processing

    @type key: string
    @param key: an evidence key
    @type pipeline: Pipeline
    @param pipeline: the pipeline processing the request
    @type accepted: bool
    @param accepted: True where the caller knows that an element of the
    pipeline accepts the key, so none is asked
    @rtype: bool
    @return: True if the key can be sent
    """

    key = str(key)
    lower = key.lower()
    if _is_never_sent(lower):
        return False
    if _is_named(lower, Constants.SENT_IF_ACCEPTED_EVIDENCE) and \
            not (accepted or is_accepted(key, pipeline)):
        return False
    prefix, separator, _ = lower.partition(Constants.EVIDENCE_SEPERATOR)
    if separator and prefix == Constants.EVIDENCE_QUERY_PREFIX:
        return is_answer_key(key) or accepted or is_accepted(key, pipeline)
    return True


class CloudEvidenceKeyFilter(BasicListEvidenceKeyFilter):

    """!
    The evidence the Cloud Request Engine accepts, being the keys the cloud
    service lists, every page script's answer, as is_answer_key says, and
    the sealed Human Confidence result with its page id, which the engine
    reads itself. Accepting the answers puts them in the cache key, so two
    requests that differ only in an answer never share a cached response.
    The answers have no names to list, so list holds the listed keys alone,
    without the two Human Confidence keys.
    list has the keys _is_never_accepted allows, and service_keys has every
    key the service lists, in lower case.
    unlisted_vary has a key that stands for the answers, for the Vary header.
    """

    unlisted_vary = ("cookie." + Constants.ANSWER_NAME_START,)

    def __init__(self, keys_list):

        super().__init__(keys_list)
        self.service_keys = frozenset(self.list)
        self.list = [key for key in self.list if not _is_never_accepted(key)]

    def filter_evidence_key(self, key):

        return super().filter_evidence_key(key) or \
            str(key).lower() in humanconfidence.REDEEM_EVIDENCE or (
                is_answer_key(key) and not _is_never_accepted(key))


class _RequestValues:
    """!
    What the engine keeps for one FlowData: the transaction taken for each
    page id, and every value to leave out of its log entries.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.transactions = {}
        self.hidden = set()


# Engine that makes a call to the 51Degrees cloud service. It gives the raw
# JSON as its "cloud" property, read under the "cloud-response" key, or
# under the deprecated key "cloud".
class CloudRequestEngine(Engine):
    def __init__(self, settings = {}):
        """!
        Constructor for CloudRequestEngine
        
        @type settings: dict
        @param settings: Settings should contain a resource_key or a
        license_key, and optionally
        1) requested_properties, the fully qualified names of the
        properties to ask for, as a list or a comma separated string.
        Required with a license_key alone. Beside a resource_key the cloud
        service adds them to the properties the resource key carries
        2) a cloud_endpoint to overwrite the default baseurl
        3) an cloud_request_origin to use when making requests
        4) timeout_seconds, how long each request to the cloud service
        waits, in seconds, which is 2 when it is missing or None
        5) an http_client to send the requests in place of a
        RequestClient. Its request method is given timeout_seconds when it
        has a parameter of that name.
        6) discovery_state, a copy of what an earlier engine discovered for
        the same credentials, as its discovery_state() gives it, either
        the JSON text or the dictionary it holds. The engine then makes
        no discovery request when it is built.
        7) human_confidence_transactions, the HumanConfidenceTransactions
        that issues the transaction of each page asking for Human
        Confidence. The engine makes its own when this is missing. Either
        way it's available as human_confidence_transactions, which offers
        issue and no way to read a transaction back.
        8) data_endpoint, properties_endpoint and evidence_keys_endpoint,
        the whole address of one endpoint of the cloud service, used as it
        is given. One that is missing, None or empty is made from the base
        URL. The keys are never added to a data_endpoint, as the body of
        each request carries them.

        See the Credentials section of the cloud request engine
        specification for the combinations that are accepted:
        https://github.com/51Degrees/specifications/blob/6570727d2af6967390d3c4fbec77b9cf0540d3f3/pipeline-specification/pipeline-elements/cloud-request-engine.md#credentials

        The constructor asks the cloud service for the accessible
        properties and the evidence keys, as warm_up says, so a built
        engine is ready to process. It raises CloudRequestException when
        the service refuses either request, for example because the
        resource key is not valid. It only warns when a request fails in a
        way that may pass, such as the service being unreachable, so a
        cloud outage does not stop the application starting. A request
        that times out is such a failure.

        @raise CloudRequestException: where the cloud service refuses either
        discovery request, with an answer from 400 to 499
        @raise ValueError: where a setting is one the engine cannot use, for
        example neither a resource_key nor a license_key, or a license_key
        with no requested_properties

        """

        super(CloudRequestEngine, self).__init__()

        self.datakey = "cloud"

        self.properties = {
            "cloud" : {
                "type": "string",
                "description": "raw JSON from the cloud service"
            }
        }

        # A credential read from an environment variable often arrives with
        # a trailing newline, and a value that is only whitespace is a
        # mistake rather than a key, so each one is trimmed and an empty
        # one counts as absent.
        self.resource_key = self.setting_text(settings, "resource_key")
        self.license_key = self.setting_text(settings, "license_key")

        # The names of the properties to ask for, each as "section.property"
        # in the case the cloud service uses, so comparison with its answer
        # is exact. The list is read on every request, so a caller may add
        # to it after the engine is built with add_requested_properties,
        # for example once the accessible properties say which client-side
        # properties the key carries.
        self.requested_properties = self.setting_names(
            settings, "requested_properties")

        self.check_credentials()

        # The sets of requested properties already reported as not covered
        # by the key, so the report is made once rather than on every
        # request. See report_properties_not_covered.
        self.reported_not_covered = set()

        # The endpoint is the cloud_endpoint setting, then the
        # _51DEGREES_CLOUD_ENDPOINT environment variable, then
        # cloud.51degrees.com. A host other than cloud.51degrees.com
        # would be used to (a) use an on premise web server, or (b) use
        # a privately hosted version of the 51Degrees cloud for
        # performance reasons. That is the private hosting option of
        # the cloud service, and both run the same service, so callers
        # work unchanged against either.
        if "cloud_endpoint" in settings:
            self.baseURL = settings["cloud_endpoint"]
        else:
            self.baseURL = _endpoint_from_environment()
            if self.baseURL is None:
                self.baseURL = Constants.BASE_URL_DEFAULT

        # Make sure if baseURL does not end with '/', one will be appended
        if not self.baseURL.endswith("/"):
            self.baseURL = self.baseURL + "/"

        # The address of each endpoint that has a setting of its own, or
        # empty for one made from baseURL.
        self.data_endpoint = self.setting_text(settings, "data_endpoint")
        self.properties_endpoint = self.setting_text(
            settings, "properties_endpoint")
        self.evidence_keys_endpoint = self.setting_text(
            settings, "evidence_keys_endpoint")

        # How long each request waits, so a cloud service that takes the
        # connection and never answers cannot hold the constructor or a
        # request.
        self.timeout_seconds = self.setting_timeout(settings)

        if "http_client" in settings:
            self.http_client = settings["http_client"]
        else:
            self.http_client = RequestClient(self.timeout_seconds)

        if "cloud_request_origin" in settings:
            self.cloud_request_origin = settings["cloud_request_origin"]
        else:
            self.cloud_request_origin = None

        self.exclude_from_messages = True

        # Issues and keeps the transaction of each page that asks for Human
        # Confidence, so a sealed result is redeemed only with the
        # transaction kept for its page.
        self.human_confidence_transactions = settings.get(
            "human_confidence_transactions") \
            or humanconfidence.HumanConfidenceTransactions()
        if humanconfidence._has_no_read(
                self.human_confidence_transactions):
            _LOGGER.warning(Constants.MESSAGE_STORE_WITH_NO_READ)

        # The sealed result and the transactions of the request this thread
        # is processing, which masked() leaves out of every message.
        self._hidden = threading.local()
        # The _RequestValues of each FlowData, for as long as it is in use.
        self._request_values = weakref.WeakKeyDictionary()
        self._request_values_lock = threading.Lock()

        # The warnings given before the engine is in a pipeline. See _warn.
        self._not_logged = []

        # The evidence key filter, with the key list it was made from. See
        # get_evidence_key_filter.
        self._evidence_key_filter = None

        # The cloud service's answer to the accessible properties request,
        # kept for discovery_state().
        self._accessible_properties = None

        # Discovery runs now, so a built engine is ready to process and a
        # key the cloud service refuses fails here, not on a request. A
        # saved copy of an earlier engine's discovery takes its place.
        state = settings.get("discovery_state")
        if state is not None:
            self._use_discovery_state(state)
        else:
            self.warm_up()

    @staticmethod
    def setting_text(settings, name):

        """!
        A setting as trimmed text, or an empty string when it is missing,
        None or only whitespace.
        """

        value = settings.get(name)
        if value is None:
            return ""
        return str(value).strip()

    @staticmethod
    def setting_timeout(settings):

        """!
        The timeout_seconds setting, or the default when it is missing or
        None. A value that is not a number above zero is refused, because
        the requests library would refuse it on every request.
        """

        value = settings.get("timeout_seconds")
        if value is None:
            return Constants.TIMEOUT_SECONDS_DEFAULT
        # A bool is an int to Python, but True is not a number of seconds.
        # A socket refuses a timeout that is not finite.
        if (isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value) or value <= 0):
            raise ValueError(Constants.MESSAGE_TIMEOUT_NOT_POSITIVE.format(
                value, Constants.TIMEOUT_SECONDS_DEFAULT))
        return value

    @staticmethod
    def setting_names(settings, name):

        """!
        A setting holding property names, as a list of trimmed, non-empty,
        lower-cased names. The setting may be a list of names or one comma
        separated string, and a missing setting gives an empty list.

        The names are lower-cased because the cloud service lower-cases
        property names in its answer, so "Device.IsMobile" comes back as
        "ismobile" under "device".
        """

        value = settings.get(name)
        if value is None:
            return []
        if isinstance(value, str):
            value = value.split(",")
        names = []
        for entry in value:
            entry = str(entry).strip().lower()
            if entry != "":
                names.append(entry)
        return names

    def add_requested_properties(self, names):

        """!
        Add to the properties each request asks for, after the engine is
        built. The names are trimmed and lower-cased as the constructor
        does, so a name given in the case the documentation uses still
        matches the answer.

        @type names: list or string
        @param names: the names to add, as a list or one comma separated
        string, each as "section.property"
        """

        self.requested_properties.extend(
            self.setting_names({"names": names}, "names"))

    def check_credentials(self):

        """!
        Refuse a combination of resource key, licence key and requested
        properties that the cloud service would refuse on every request, so
        a deployment sees one configuration error when the engine is built
        rather than a failure on every request it serves.
        """

        has_resource_key = self.resource_key != ""
        has_license_key = self.license_key != ""
        has_requested_properties = len(self.requested_properties) > 0

        if has_resource_key == False and has_license_key == False:
            raise ValueError(Constants.MESSAGE_NO_CREDENTIAL)

        if has_resource_key == False and has_requested_properties == False:
            raise ValueError(Constants.MESSAGE_LICENSE_KEY_NEEDS_PROPERTIES)

    def get_credentials(self):

        """!
        The credentials to send with a request, as the keys the cloud
        service reads them from. A key that is not set is left out.

        @rtype: dict
        @return: Returns the credentials to send
        """

        credentials = {}
        if self.resource_key != "":
            credentials[Constants.RESOURCE_PARAMETER] = self.resource_key
        if self.license_key != "":
            credentials[Constants.LICENSE_PARAMETER] = self.license_key
        return credentials

    # The discovery results, each as the attribute that holds it and the
    # words a warning uses for it, in the order they are fetched.
    _DISCOVERY_RESULTS = (
        ("flow_element_properties", Constants.DISCOVERY_PROPERTIES),
        ("evidence_keys", Constants.DISCOVERY_EVIDENCE_KEYS))

    @cached_property
    def flow_element_properties(self):
        """!
        The properties the cloud service gives for the key in use, by the
        data key of each product, as get_engine_properties gives them. The
        constructor fetches them. If that failed, reading this asks again
        and raises if the cloud service fails again. The first answer is
        kept.
        """

        return self.get_engine_properties()

    @cached_property
    def evidence_keys(self):
        """!
        The evidence keys the cloud service accepts, fetched and kept as
        flow_element_properties is.
        """

        return self.get_evidence_keys()

    def known_flow_element_properties(self):
        """!
        flow_element_properties if the cloud service has given them, or
        None while discovery has not completed. This never makes a request,
        so a cloud engine can read it while the pipeline is built.

        @rtype: dict
        @return: the properties by product data key, or None
        """

        # cached_property keeps the value in the instance, under its own
        # name, once the value has been fetched.
        return vars(self).get("flow_element_properties")

    def discovery_state(self):
        """!
        What this engine discovered, being the evidence keys the cloud
        service accepts and its answer to the accessible properties
        request, as one JSON document. Give it as the discovery_state
        setting of another engine with the same credentials, and that
        engine is built without asking the cloud service. The document is
        the one the Java package's CloudDiscoveryState.toJson() writes.

        @rtype: str
        @return: the JSON document, or None while discovery has not
        completed
        """

        keys = vars(self).get("evidence_keys")
        if keys is None or self._accessible_properties is None:
            return None
        return json.dumps({
            Constants.DISCOVERY_STATE_EVIDENCE_KEYS: keys,
            Constants.DISCOVERY_STATE_ACCESSIBLE_PROPERTIES:
                self._accessible_properties})

    def _use_discovery_state(self, state):
        """!
        Take the discovery results from a copy discovery_state() gave,
        making no request.

        @raise ValueError: where the copy is not one discovery_state()
        gives
        """

        try:
            document = json.loads(state) if isinstance(state, (str, bytes)) \
                else state
            keys = document[Constants.DISCOVERY_STATE_EVIDENCE_KEYS]
            accessible = document[
                Constants.DISCOVERY_STATE_ACCESSIBLE_PROPERTIES]
            if not (isinstance(keys, list)
                    and all(isinstance(key, str) for key in keys)
                    and isinstance(accessible, dict)
                    and isinstance(accessible.get("Products"), dict)):
                raise ValueError()
            properties = self._read_accessible_properties(accessible)
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ValueError(Constants.MESSAGE_DISCOVERY_STATE_NOT_VALID) \
                from None
        self._accessible_properties = accessible
        # cached_property keeps each value in the instance under its own
        # name, so these are what reading them gives from now on.
        vars(self)["flow_element_properties"] = properties
        vars(self)["evidence_keys"] = list(keys)

    def warm_up(self):
        """!
        Ask the cloud service for the accessible properties and the
        evidence keys, which the constructor does so that a built engine is
        ready to process. Both requests are made whatever the first one
        answers, and a result already fetched is not asked for again.

        An answer from 400 to 499 means the cloud service refused the
        configuration, for example a resource key that is not valid, and
        asking again cannot change that, so the error is raised. Any other
        failure, such as the service being unreachable, a timeout or an
        answer of 500 or more, may pass, so it is given as a warning and
        the engine is still built. A result that could not be fetched is
        asked for again when the engine is next used, and a failure then is
        an error of that processing, which suppress_process_exceptions
        decides whether to raise.

        Raises CloudRequestException when the cloud service refused either
        request.
        """

        missing = []
        errors = []
        for name, description in self._DISCOVERY_RESULTS:
            try:
                getattr(self, name)
            except Exception as error:
                missing.append(description)
                errors.append(error)

        for error in errors:
            if self._is_refusal(error):
                raise error

        if errors:
            self._warn(Constants.MESSAGE_DISCOVERY_RETRY.format(
                " and ".join(missing),
                " ".join(self._describe(error) for error in errors)))

    def _warn(self, message):
        """!
        Log a warning to the pipelines the engine is in, and then give it as
        a Python warning. Python may show that once, or raise it, so it is
        logged first. One given before the engine is in a pipeline is logged
        to the first it is added to.

        @type message: string
        @param message: the warning
        """

        text = self._without_credentials(message)
        if self.pipelines:
            self._log("warning", text)
        else:
            self._not_logged.append(text)
        # The warning is the caller's, as Python counts repeats by its line.
        warnings.warn(text, stacklevel=2)

    def on_registration(self, pipeline):
        """!
        Log the warnings given before the engine was in a pipeline, such as
        the one for a discovery request that failed when it was built.

        @type pipeline: Pipeline
        @param pipeline: the pipeline the engine is added to
        """

        super(CloudRequestEngine, self).on_registration(pipeline)
        not_logged, self._not_logged = self._not_logged, []
        for text in not_logged:
            pipeline.log("warning", text)

    @staticmethod
    def _is_refusal(error):
        """!
        Whether an error is the cloud service refusing a request, with a
        status from 400 to 499, rather than a failure that may pass.
        """

        return (isinstance(error, CloudRequestException)
                and Constants.HTTP_CLIENT_ERROR_MIN
                <= error.httpStatusCode < Constants.HTTP_SERVER_ERROR_MIN)

    def _describe(self, error):
        """!
        An error as text for a warning, with the licence key hidden. The
        text of an error for several answered by the cloud service gives
        each of them.
        """

        return self.masked(
            "{}(\"{}\")".format(type(error).__name__, error))

    def _complete_discovery(self):
        """!
        Fetch any discovery result the constructor could not get, raising
        the error of a request that fails. Reading a result fetches it only
        when it is missing, so this makes no request once discovery has
        completed.
        """

        for name, _ in self._DISCOVERY_RESULTS:
            getattr(self, name)

    def get_evidence_keys(self):
        """!
        Internal function for getting evidence keys used by cloud engines
        @rtype: dict
        @return: Returns list of keys
        """
    
        evidenceKeyRequest = self.make_cloud_request(
            'GET',
            self.evidence_keys_endpoint or self.baseURL + "evidencekeys")

        evidenceKeys = json.loads(evidenceKeyRequest)

        return evidenceKeys

    def get_evidence_key_filter(self):
        """!
        Instance of EvidenceKeyFilter based on evidence_keys, which also
        accepts what CloudEvidenceKeyFilter says.
        If the constructor could not fetch the keys, this asks the cloud
        service again and raises if it fails again, so that processing
        reports the failure rather than using a filter that accepts nothing.

        The filter is kept, as it is asked for once for each evidence key
        of every request. It is made again only when evidence_keys holds
        another list.

        @type: CloudEvidenceKeyFilter
        @return: Returns CloudEvidenceKeyFilter

        """

        keys = self.evidence_keys
        kept = self._evidence_key_filter
        if kept is None or kept[0] is not keys:
            kept = (keys, CloudEvidenceKeyFilter(keys))
            self._evidence_key_filter = kept
        return kept[1]

    def filter_evidence(self, flowdata):

        """!
        The evidence that makes the cache key, being what the engine accepts
        and sends, as _sends and _names_left_out say, and each value it sends
        whose name the cloud service lists or starts 51D_. The reserved names
        are left out, and each value is the one that is sent. A request with a
        sealed result, a transaction, or a challenge, or with a transaction
        kept for its page, never reaches the cache.

        @type flowdata: FlowData
        @param flowdata: a FlowData that has some Evidence set

        @rtype: dict
        @return: Returns a dictionary of evidence that has passed the filter
        """

        left_out = self._names_left_out(flowdata.evidence).union(
            Constants.RESERVED_EVIDENCE_SUFFIXES)
        kept = {
            key: passed_on_value(key, value)
            for key, value in super().filter_evidence(flowdata).items()
            if humanconfidence.evidence_name(key) not in left_out
            and self._sends(key, flowdata.pipeline)}
        listed = {
            humanconfidence.evidence_name(key)
            for key in self._service_keys()}
        for key, value in self.sendable_evidence(flowdata.evidence).items():
            name = humanconfidence.evidence_name(key)
            if name not in left_out and (
                    name in listed
                    or name.startswith(Constants.ANSWER_NAME_START)):
                kept[key] = value
        return kept

    def _service_keys(self):

        """!
        Every evidence key the cloud service lists, in lower case, those the
        engine does not accept included.
        """

        accepts = self.get_evidence_key_filter()
        return getattr(
            accepts, "service_keys", None) or getattr(accepts, "list", ())

    def _names_left_out(self, evidence):

        """!
        The names, in lower case, whose evidence is left out of a request
        that redeems no sealed result, under any prefix. They are the page
        id and the sealed result's own name. Where any evidence of that name
        is not blank, the transaction and the challenge are left out too. The
        request and the cache key both ask this.

        @type evidence: Evidence
        @param evidence: The flow data's Evidence
        @rtype: set
        @return: The names left out
        """

        names = {
            humanconfidence.evidence_name(humanconfidence.PAGE_EVIDENCE),
            humanconfidence.SEALED_RESULT_NAME}
        if any(humanconfidence.evidence_name(key)
               == humanconfidence.SEALED_RESULT_NAME
               and not humanconfidence.is_blank(value)
               for source in self._evidence_sources(evidence)
               for key, value in source.items()):
            names |= humanconfidence.TRANSACTION_SUFFIXES
        return names

    def _sends(self, key, pipeline):

        """!
        Whether this engine's request carries an evidence key, which is what
        is_sent says of it, apart from the keys in
        Constants.CONNECTION_EVIDENCE that this engine does not accept. The
        request and the cache key both ask this.

        @type key: string
        @param key: an evidence key
        @type pipeline: Pipeline
        @param pipeline: the pipeline processing the request
        @rtype: bool
        @return: True if the request carries the key
        """

        accepted = self.filter_evidence_key(key)
        if str(key).lower() in Constants.CONNECTION_EVIDENCE and \
                not accepted:
            return False
        if not accepted and humanconfidence.evidence_name(key) in \
                Constants.RESERVED_EVIDENCE_SUFFIXES:
            accepted = str(key).lower() in self._service_keys()
        return is_sent(key, pipeline, accepted)

    def get_engine_properties(self):
        """!
        Internal method to get properties for cloud engines from the cloud service
    
        @rtype: dict
        @return: Returns properties for all engines
        """

        # Get properties for all engines. A resource key alone goes in the
        # query string. A licence key identifies an account, so it is
        # posted in the body instead, where it stays out of request logs.
        # The cloud service reads both keys from either place, and answers
        # a licence key alone with every property the licence entitles.

        propertiesURL = self.properties_endpoint or \
            self.baseURL + "accessibleProperties"

        if self.license_key == "":
            properties = self.make_cloud_request(
                'GET',
                propertiesURL + ("&" if "?" in propertiesURL else "?")
                + Constants.RESOURCE_PARAMETER + "=" + self.resource_key)
        else:
            properties = self.make_cloud_request(
                'POST', propertiesURL, self.get_credentials())

        properties = json.loads(properties)
        flowElementProperties = self._read_accessible_properties(properties)
        self._accessible_properties = properties
        return flowElementProperties

    @staticmethod
    def _read_accessible_properties(properties):
        """!
        The properties of each product, by data key and then by property
        name, from the cloud service's answer to the accessible properties
        request.
        """

        flowElementProperties = {}

        # Change indexes to be by name
        for datakey, elementProperties in properties["Products"].items():

            flowElementProperties[datakey] = {}

            engine_properties = elementProperties["Properties"]

            for engineProperty in engine_properties:

                # Lowercase keys

                engineProperty =  {k.lower(): v for k, v in engineProperty.items()}

                flowElementProperties[datakey][engineProperty["name"]] = engineProperty
               
        return flowElementProperties

    def validate_response(
        self,
        cloud_response: requests.Response,
        check_for_error_messages=True,
    ):
        """!
        Validate the JSON response from the cloud service. Each entry in
        the warnings list of the response is given as a warning, with the
        licence key hidden, and does not fail the request. An error names
        the address of the request.

        @type: Response
        @param: Response returned from the cloud service.
        @raise CloudRequestException: where the response is not JSON, holds
        errors, has no data, or has a status other than 200
        """

        has_data = cloud_response.text and cloud_response.text.strip()
        messages = []
        # The address make_cloud_request called, or the one the response
        # gives where it is validated on its own.
        address = self._endpoint_of(
            getattr(self._hidden, "address", None)
            or getattr(cloud_response, "url", None) or self.baseURL)

        if has_data and check_for_error_messages:
            # The status goes with the error, so a caller can tell a
            # refusal from a failure that may pass.
            unreadable = None
            try:
                json_response = cloud_response.json()
            except (JSONDecodeError, requests.exceptions.JSONDecodeError):
                unreadable = (
                    f'Cloud request engine properties list request returned code "{cloud_response.status_code}"'
                    f' with non-JSON content "{cloud_response.text}"')
            except Exception as e:
                unreadable = (
                    f'Cloud request engine properties list request returned code "{cloud_response.status_code}"'
                    f' with content "{cloud_response.text}".\nError: "{type(e).__name__}: {e}"')
            if unreadable is not None:
                # Raised outside the handler, so it has no context.
                if cloud_response.status_code != 200:
                    unreadable = Constants.EXCEPTION_CLOUD_ERROR.format(
                        Constants.MESSAGE_ERROR_CODE_RETURNED.format(
                            address, cloud_response.status_code,
                            cloud_response.text))
                headers = self._hide_in_headers(
                    getattr(cloud_response, "headers", None) or {})
                raise CloudRequestException(
                    self.masked(unreadable + self._retry_after(
                        cloud_response.status_code, headers)),
                    cloud_response.status_code, headers)

            has_errors = "errors" in json_response and len(json_response["errors"])
            has_data = len(json_response) > (1 if has_errors else 0)

            # Each entry of the errors list is the text of one error, and so
            # is a text where the list should be.
            if has_errors:
                entries = json_response["errors"]
                messages.extend(
                    entry if isinstance(entry, str) else json.dumps(entry)
                    for entry in (
                        [entries] if isinstance(entries, str) else entries))

            self._warn_response_warnings(json_response)

        # If there were no errors but there was also no other data
        # in the response then add an explanation to the list of
        # messages.
        if not messages and not has_data:
            message = Constants.MESSAGE_NO_DATA_IN_RESPONSE.format(address)
            messages.append(message)

        # If there were no errors returned but the response code was non
        # success then throw an exception.
        if not messages and cloud_response.status_code != 200:
            message = Constants.MESSAGE_ERROR_CODE_RETURNED.format(
                address,
                cloud_response.status_code,
                cloud_response.text,
            )
            messages.append(message)

        if not messages:
            return

        # One error is raised with its text as the message. Several are
        # raised together, one exception for each in the exceptions of the
        # one raised.
        headers = self._hide_in_headers(cloud_response.headers)
        hidden = self._values_to_hide()
        # Given once, in the message of the one raised.
        retry_after = self._retry_after(cloud_response.status_code, headers)
        errors = [
            CloudRequestException(
                self.masked(
                    Constants.EXCEPTION_CLOUD_ERROR.format(message)
                    + (retry_after if len(messages) == 1 else ""), hidden),
                cloud_response.status_code,
                headers,
            )
            for message in messages
        ]
        if len(errors) == 1:
            raise errors[0]
        raise CloudRequestException(
            self.masked(
                Constants.EXCEPTION_CLOUD_ERRORS_MULTIPLE + retry_after,
                hidden),
            cloud_response.status_code,
            headers,
            errors,
        )

    @staticmethod
    def _retry_after(status, headers):

        """!
        What the message of an error says of the Retry-After header, or
        empty text where the status is not 429 or there is no such header.
        """

        if status == Constants.HTTP_TOO_MANY_REQUESTS:
            for name, value in headers.items():
                if str(name).lower() == Constants.RETRY_AFTER_HEADER:
                    return Constants.MESSAGE_RETRY_AFTER.format(value)
        return ""

    def masked(self, text, hidden=None):

        """!
        Text from or about a cloud answer with the License Key of every
        Cloud Request Engine in this engine's pipelines left out whole. While
        this thread makes the call for a request's data, from the reading of
        its evidence to the end of the call, the sealed result and the
        transactions of that request are left out too. Where one of them
        overlaps a License Key, only the key is hidden. See
        https://github.com/51Degrees/specifications/blob/271ef886c4226a7de9f4cb85fb65b75007e559fa/pipeline-specification/features/human-confidence.md#what-a-package-never-exposes

        Any other key a license parameter in the text names keeps its last
        four characters.

        @type text: object
        @param text: the text
        @type hidden: HiddenValues
        @param hidden: what _values_to_hide gives, or None to call it here
        @rtype: string
        @return: the text with the values hidden
        """

        if hidden is None:
            hidden = self._values_to_hide()
        return mask_licence_keys_in_text(hidden.hide(str(text)))

    def error_log_text(self, text, flowdata, error):

        """!
        The traceback of an error of any element, with the License Key, and
        the sealed result and the transactions of the request, left out.
        Every Cloud Request Engine in the pipeline leaves out the same keys
        and values, and finds the keys first, whichever engine is first.
        """

        given, sent = humanconfidence.license_keys_to_hide(flowdata.evidence)
        hidden = HiddenValues(
            (*self._every_key(), *given),
            (*self._every_value(flowdata), *sent))
        # What replaced a value before is not searched.
        return Constants.HIDDEN_VALUE.join(
            self.masked(part, hidden)
            for part in text.split(Constants.HIDDEN_VALUE))

    def _every_value(self, flowdata):

        """!
        The values of a request that every Cloud Request Engine in its
        pipeline gives, as _values_of says, and those its evidence holds. An
        engine that can't give them doesn't stop the others being hidden.
        """

        values = set()
        try:
            values.update(humanconfidence.values_to_hide(flowdata.evidence))
        except Exception:
            pass
        for engine in self._engines_of((flowdata.pipeline,)):
            try:
                values.update(engine._values_of(flowdata))
            except Exception:
                continue
        return tuple(values)

    def _values_of(self, flowdata):

        """!
        The sealed result of a request, the transaction kept for its page,
        and any transaction or challenge the request itself came with, as
        strings. A value found once stays, whatever the evidence says later.

        The transaction is read from the store and stays in it, on any
        request that names a page.
        """

        found = humanconfidence.values_to_hide(flowdata.evidence)
        try:
            transaction = self._read_transaction(flowdata)
            if transaction:
                found.append(str(transaction))
        except Exception:
            # The store gave none, or the evidence has no text. The other
            # values are still hidden.
            pass
        kept = self._kept_for(flowdata)
        with kept.lock:
            kept.hidden.update(found)
            return tuple(kept.hidden)

    def _kept_for(self, flowdata):

        """!
        The _RequestValues of a FlowData, the same one on every thread.
        """

        with self._request_values_lock:
            kept = self._request_values.get(flowdata)
            if kept is None:
                kept = self._request_values[flowdata] = _RequestValues()
            return kept

    def _transaction_of(self, flowdata):

        """!
        The transaction kept for the page of a request, or None, to redeem
        with. It is taken from the store once and kept for the FlowData.
        """

        page = humanconfidence.evidence_value(
            flowdata.evidence, humanconfidence.PAGE_EVIDENCE)
        kept = self._kept_for(flowdata)
        with kept.lock:
            if repr(page) not in kept.transactions:
                kept.transactions[repr(page)] = \
                    self.human_confidence_transactions._take(page)
            return kept.transactions[repr(page)]

    def _read_transaction(self, flowdata):

        """!
        The transaction kept for the page of a request, or None, to leave out
        of a text. It stays in the store, so a request that failed before its
        call can be tried again. A store with no _read gives none until the
        transaction is taken to redeem.
        """

        page = humanconfidence.evidence_value(
            flowdata.evidence, humanconfidence.PAGE_EVIDENCE)
        kept = self._kept_for(flowdata)
        with kept.lock:
            if repr(page) in kept.transactions:
                return kept.transactions[repr(page)]
            read = getattr(self.human_confidence_transactions, "_read", None)
            return read(page) if read is not None else None

    def _every_key(self):

        """!
        The License Keys of this engine and of every other Cloud Request
        Engine in its pipelines, as license_keys gives them. One that can't
        be read doesn't stop the others being hidden.
        """

        keys = ()
        for engine in self._engines_of(tuple(self.pipelines or ())):
            try:
                keys += license_keys(engine.license_key)
            except Exception:
                continue
        return keys

    def _engines_of(self, pipelines):

        """!
        This engine, and every other Cloud Request Engine in the pipelines.
        """

        return [self] + [
            element for pipeline in pipelines
            for element in pipeline.flow_elements
            if isinstance(element, CloudRequestEngine)
            and element is not self]

    def _values_to_hide(self, others=()):

        """!
        What masked leaves out of a text, being the License Key of every
        engine, the License Keys and the values of the call in progress on
        this thread, and any others given.
        """

        return HiddenValues(
            (*self._every_key(), *getattr(self._hidden, "keys", ())),
            (*getattr(self._hidden, "values", ()),
             *getattr(self._hidden, "sent_keys", ()), *others))

    def _hide_key_in_answer(self, text):

        """!
        The cloud answer with the License Key left out of every string in
        it, at any depth and in any letter case. Each null reason, and
        nothing else, has the values of the request and the License Key of
        every other engine left out too. An answer with none of them is
        returned as it came.

        @type text: string
        @param text: the JSON text the cloud service answered with
        @rtype: string
        @return: the JSON text with the values hidden
        """

        if not isinstance(text, str):
            return text
        own = license_keys(self.license_key)
        text = HiddenValues(own).hide_in_json(text)
        values = getattr(self._hidden, "values", ())
        keys = (*self._every_key(), *getattr(self._hidden, "keys", ()))
        if not values and set(own).issuperset(keys):
            return text
        return HiddenValues(keys, values).hide_in_null_reasons(text)

    def _hide_in_headers(self, headers):

        """!
        The headers of an answer, for the error that keeps them, with the
        License Key left out of every name and value. Headers without it are
        returned as they came.
        """

        items = list(headers.items()) if hasattr(headers, "items") else []
        hidden = HiddenValues((
            *license_keys(self.license_key),
            *getattr(self._hidden, "keys", ())))
        safe = [(hidden.hide(str(name)), hidden.hide(str(value)))
                for name, value in items]
        if safe == [(str(name), str(value)) for name, value in items]:
            return headers
        return requests.structures.CaseInsensitiveDict(safe)

    def _warn_response_warnings(self, json_response):

        """!
        Give each entry in the warnings list of a cloud answer as a
        warning, with the licence key hidden. An answer with no such list
        gives none.
        """

        if not isinstance(json_response, dict):
            return
        entries = json_response.get("warnings")
        if not isinstance(entries, list):
            return
        hidden = self._values_to_hide()
        for entry in entries:
            self._warn(self.masked(entry, hidden))

    def make_cloud_request(self, type, url, content = None):

        """!    
        @type url: string
        @param url
        
        @rtype: dict
        @return Returns dict with data and error properties error contains any errors from the request, data contains the response
        """

        try:
            if _takes_timeout(self.http_client):
                cloudResponse = self.http_client.request(
                    type, url, content, self.cloud_request_origin,
                    timeout_seconds=self.timeout_seconds)
            else:
                cloudResponse = self.http_client.request(
                    type, url, content, self.cloud_request_origin)
        except Exception as error:
            # An interrupt or an exit is no failure of the request, so a
            # BaseException that isn't an Exception goes on as it came.
            self._settle_error_text(error)
            raise

        try:
            # A redirect is never followed, and is a failure naming the
            # endpoint and the status. See
            # https://github.com/51Degrees/specifications/blob/main/pipeline-specification/pipeline-elements/cloud-request-engine.md#http-requests
            status = getattr(cloudResponse, "status_code", None)
            if status in Constants.REDIRECT_STATUS_CODES:
                raise CloudRequestException(
                    Constants.MESSAGE_REDIRECT.format(
                        self._endpoint_of(url), status),
                    status, {})

            self._hidden.address = url
            self.validate_response(cloudResponse)
            return self._hide_key_in_answer(cloudResponse.text)
        except CloudRequestException:
            # This engine's own, with the values left out already.
            raise
        except Exception as error:
            # The response is the HTTP client's, and reading it can fail.
            self._settle_error_text(error)
            raise
        finally:
            self._hidden.address = None

    def _settle_error_text(self, error):
        self._values_to_hide((self.resource_key,)).hide_in_error(error)

    def _endpoint_of(self, url):

        """!
        The address of a request with no credential in it, for a message.
        The query string is left out, and the resource key, which a data
        request carries in its route, and the licence key read as hidden.
        """

        return self.masked(
            self._without_credentials(str(url).split("?", 1)[0]))

    def _without_credentials(self, text):

        """!
        A text with the resource key and the licence key of this engine,
        read as hidden.
        """

        for key in sorted({self.resource_key, self.license_key}, key=len,
                          reverse=True):
            if key:
                text = text.replace(
                    urllib.parse.quote(key, safe=""), Constants.HIDDEN_VALUE)
                text = text.replace(key, Constants.HIDDEN_VALUE)
        return text

    def process_internal(self, flowdata):

        """!
        Processing function for the CloudRequestEngine
        Makes a request to the cloud service with the supplied resource key
        and evidence and returns a JSON object that is then parsed by cloud engines
        placed later in the pipeline

        A discovery result the constructor could not fetch is fetched
        first. If the cloud service fails again, the error is raised and no
        request for data is made, so the pipeline's
        suppress_process_exceptions decides what the caller sees.

        @type FlowData: FlowData
        @param FlowData: Returns a JSON object that is then parsed by cloud engines

        """

        try:
            self._complete_discovery()
        except Exception as error:
            # A discovery request that failed is a request that failed, so
            # DerivedCloud says so.
            _mark_request_made(error)
            raise

        # A resource key names the route. A licence key
        # alone has no resource key to put there, so it uses the data
        # endpoint that takes none and travels in the body with the list
        # of properties wanted. So does a data_endpoint of its own.
        if self.data_endpoint:
            url = self.data_endpoint
        elif self.resource_key != "":
            url = self.baseURL + self.resource_key + ".json?"
        else:
            url = self.baseURL + Constants.LICENSE_DATA_PATH

        # A request that carries a sealed result redeems it through this
        # call, with the transaction kept for its page, and only with a
        # licence key. Otherwise the sealed result is not sent, and
        # DerivedCloud gives Medium with the reason kept here. See
        # https://github.com/51Degrees/specifications/blob/271ef886c4226a7de9f4cb85fb65b75007e559fa/pipeline-specification/features/human-confidence.md#redeeming-through-the-json-call
        sealed = humanconfidence.sealed_result_of(flowdata.evidence)
        transaction = None
        not_sent = None
        # Only a query.humanconfidence that is not blank is the sealed result.
        # A value under a header, a cookie, or any other key is not sent.
        left_out = self._names_left_out(flowdata.evidence)
        if sealed is not None:
            # Taken whether or not it is used, so it is used once.
            transaction = self._transaction_of(flowdata)
            if self.license_key == "":
                not_sent = humanconfidence.NOT_REDEEMED_NO_LICENSE_KEY
            elif transaction is None:
                not_sent = humanconfidence.NOT_REDEEMED_NO_TRANSACTION
            if not_sent is not None:
                transaction = None
            else:
                left_out.discard(humanconfidence.SEALED_RESULT_NAME)

        try:
            self._hidden.keys, self._hidden.sent_keys = \
                humanconfidence.license_keys_to_hide(flowdata.evidence)
            self._hidden.values = self._every_value(flowdata)
            content = self.get_content(flowdata, left_out)
            if transaction is not None and not any(
                    str(name).lower() == humanconfidence.SEALED_RESULT_NAME
                    for name in content):
                # A class of an application's own can leave the sealed
                # result out, and then this call redeems nothing.
                transaction = None
                not_sent = humanconfidence.NOT_REDEEMED_NOTHING_REDEEMS
            content.update(self.get_credentials())
            values = list(self.requested_properties)
            if transaction is not None:
                content[humanconfidence.TRANSACTION_PARAMETER] = transaction
                for name in humanconfidence.REDEEM_PROPERTIES:
                    if name not in values:
                        values.append(name)
            if len(values) > 0:
                content[Constants.VALUES_PARAMETER] = ",".join(values)

            try:
                result = self.make_cloud_request('POST', url, content)
            except Exception as error:
                # DerivedCloud tells a request that failed from one that
                # was never made by this mark.
                _mark_request_made(error)
                raise
        finally:
            self._hidden.values = ()
            self._hidden.keys = ()
            self._hidden.sent_keys = ()

        # The report is made for the configured list alone, so a name added
        # to redeem changes nothing in it.
        if len(self.requested_properties) > 0:
            self.report_properties_not_covered(result)

        data = AspectDataDictionary(self, {
            Constants.JSON_RESPONSE: result,
            Constants.OLD_JSON_RESPONSE: result})
        # Why the sealed result was not sent, or None. Read by DerivedCloud.
        # Never the sealed result itself.
        data._human_confidence_not_sent = not_sent

        flowdata.set_element_data(data)

        return

    def process(self, flowdata):

        """!
        Process as any engine does, the cache included, then give the data
        under cloud-response, the key the specification gives, as well as
        under the engine's datakey, cloud, which is deprecated. Both keys
        give the same object. The datakey stays cloud, so the pipeline
        still names the engine by it and the JSON for the browser still
        leaves its data out.

        @type flowdata: FlowData
        @param flowdata: the FlowData to process
        """

        # A response to a request carrying a sealed result to redeem, or to
        # one bypasses_cache picks out, is made for one visitor, so it is
        # neither served from the cache nor stored in it. Nor is one to a
        # request with a value a log entry leaves out, a transaction kept for
        # its page included. is_cacheable keeps out every other response made
        # for one visitor. A request that no cache key can be written for
        # isn't cached either.
        if getattr(self, "cache", None) is not None and (
                humanconfidence.sealed_result_of(
                    flowdata.evidence) is not None
                or self.bypasses_cache(flowdata.evidence)
                or self._every_value(flowdata)
                or not self._can_write_cache_key(flowdata)):
            self.process_internal(flowdata)
            result = None
        else:
            result = super(CloudRequestEngine, self).process(flowdata)

        # FlowData keeps each element's data under its datakey in lower case.
        data = flowdata.data.get(self.datakey.lower())
        if data is not None:
            flowdata.data[Constants.RESPONSE_DATA_KEY] = data

        return result

    def _can_write_cache_key(self, flowdata):

        """!
        Whether a cache key can be written for a request. Evidence your code
        adds can hold a value JSON has no form for, such as bytes.

        @type flowdata: FlowData
        @param flowdata: the FlowData to process

        @rtype: bool
        @return: False if no cache key can be written
        """

        try:
            json.dumps([
                value for value in self.filter_evidence(flowdata).values()
                if not isinstance(value, str)])
        except (TypeError, ValueError, RecursionError):
            return False
        return True

    @staticmethod
    def bypasses_cache(evidence):

        """!
        Whether a request goes to the cloud service whatever the cache
        holds, and its answer is not stored. A page iteration carries the
        session id and the sequence, and a server may supply the visitor's
        JA4 and HTTP/2 settings, so a request carrying any of them is made
        for one visitor. The cache key is made from the evidence
        filter_evidence gives, but the engine sends other evidence too, and the
        service lists neither the session id nor the sequence. Two iterations of one
        page that differ only in those would share a key, and the later one
        would be answered from the cache and never reach the service. So a
        request carrying any of Constants.UNCACHED_EVIDENCE_NAMES, under any
        prefix and in any letter case, bypasses the cache. Every other
        request is cached as before.

        @type evidence: Evidence
        @param evidence: The flow data's Evidence

        @rtype: bool
        @return: True if the request bypasses the cache
        """

        for source in CloudRequestEngine._evidence_sources(evidence):
            for key in source:
                if humanconfidence.evidence_name(key) in \
                        Constants.UNCACHED_EVIDENCE_NAMES:
                    return True
        return False

    def is_cacheable(self, data):

        """!
        A response made for one visitor is neither stored in the cache nor
        served from it. That is a response whose JSON holds any of these,
        with member names compared in any case.

        - A 51Did, being a top-level member named fodid. A fodid below the
          top level is not one.
        - A sealed Human Confidence result, being a HumanConfidence under
          derived that humanconfidence.is_sealed_value finds sealed.
          HumanConfidenceSource plays no part.
        - A browser test, being a JavaScript Property of browserderived
          that is not blank, told as _browser_tests tells one.

        A request made for one visitor never reaches the cache, as process
        and bypasses_cache say. A response that cannot be read as a JSON
        object is cached as before.

        @type data: ElementData
        @param data: A response the engine has just made, or one found in
        the cache

        @rtype: bool
        @return: False if the response was made for one visitor
        """

        try:
            answer = json.loads(data.get("cloud"))
        except (AttributeError, JSONDecodeError, KeyError, TypeError,
                ValueError):
            return True
        if not isinstance(answer, dict):
            return True
        if any(str(name).lower() == Constants.DID_MEMBER for name in answer):
            return False
        if any(humanconfidence.is_sealed_value(value)
               for value in _properties(
                   answer, Constants.HUMAN_CONFIDENCE_DATA_KEY,
                   Constants.HUMAN_CONFIDENCE_PROPERTY)):
            return False
        return all(humanconfidence.is_blank(value)
                   for value in _browser_tests(
                       answer, self.known_flow_element_properties()))

    def report_properties_not_covered(self, result):

        """!
        Compare the properties a request asked for with the ones its answer
        carries, and warn once about any it left out.

        With a licence key, the cloud service drops a property the licence
        key does not cover without naming it, whenever the request also
        asked for a property the key does cover, so the engine has to
        notice the difference itself. With a resource key and no licence
        key, a property no licence grants comes back as null with a reason,
        so a name left out is not a property, and the warning says that
        instead. A property that is present but null counts as answered,
        because it carries a nullreason beside it saying why it has no
        value on this request, which is a different matter from
        entitlement. The answer cannot change while the keys and the list
        stay the same, so each distinct list is reported once.

        @type result: string
        @param result: the JSON text the cloud service answered with
        """

        requested = frozenset(self.requested_properties)
        if requested in self.reported_not_covered:
            return

        try:
            answer = json.loads(result)
        except (AttributeError, JSONDecodeError, TypeError, ValueError):
            # validate_response has already dealt with an answer that is
            # not JSON, so there is nothing to compare here.
            return

        # An answer that parses but is not an object, such as an array,
        # has no sections to look in. Reporting must not fail the request,
        # which succeeded, so there is nothing to say.
        if isinstance(answer, dict) == False:
            return

        not_covered = []
        for name in sorted(requested):
            section, _, property_name = name.partition(
                Constants.EVIDENCE_SEPERATOR)
            section_values = answer.get(section)
            if (isinstance(section_values, dict) == False
                    or property_name not in section_values):
                not_covered.append(name)

        self.reported_not_covered.add(requested)

        if len(not_covered) > 0:
            message = (Constants.MESSAGE_PROPERTIES_NOT_COVERED
                       if self.license_key != ""
                       else Constants.MESSAGE_PROPERTIES_NOT_KNOWN)
            self._warn(message.format(", ".join(not_covered)))

    def get_content(self, flowData, left_out=()):

        """!
        Generate the Content to send in the POST request. One name under
        several prefixes is sent once, with the value of the prefix that
        evidence.md ranks highest, being query, header, cookie, server,
        fiftyone and location, then any other prefix alphabetically. The
        groups are added lowest precedence first, so a later value replaces
        an earlier one, and a replacement by a key other than a query key
        is logged as a warning.

        The engine sends the evidence in the flow data that _sends lets
        through, including values no element in the pipeline accepts, because
        what the cloud service uses changes over time and knowing about the
        other evidence is important to continued optimization. The reserved
        names are left out.

        @param: flowData: FlowData
        @param left_out: names, in lower case, whose evidence is left out
        under any prefix, without a warning
        @return: Evidence Dictionary
        """

        queryData = {}

        evidence = {
            key: value
            for key, value in self.sendable_evidence(
                flowData.evidence).items()
            if humanconfidence.evidence_name(key) not in left_out}
        # The values to hide in a warning come from all the evidence, and from
        # the transaction kept for the page.
        in_progress = getattr(self._hidden, "values", ())
        self._hidden.values = (
            *in_progress, *self._every_value(flowData))
        try:
            # Add the other evidence lowest precedence first.
            self.add_query_data(queryData, evidence, self.get_selected_evidence(evidence, Constants.EVIDENCE_OTHER))
            # Add cookie evidence.
            self.add_query_data(queryData, evidence, self.get_selected_evidence(evidence, Constants.EVIDENCE_COOKIE_PREFIX))
            # Add header evidence.
            self.add_query_data(queryData, evidence, self.get_selected_evidence(evidence, Constants.EVIDENCE_HTTPHEADER_PREFIX))
            # Add query evidence.
            self.add_query_data(queryData, evidence, self.get_selected_evidence(evidence, Constants.EVIDENCE_QUERY_PREFIX))
        finally:
            self._hidden.values = in_progress
        return queryData

    @staticmethod
    def _evidence_sources(evidence):

        """!
        The evidence Evidence.filter() set aside, then the evidence an
        element accepted, each as a dictionary.
        """

        # An older fiftyone_pipeline_core sets nothing aside.
        return (getattr(evidence, "get_unaccepted", dict)(),
                evidence.get_all())

    def sendable_evidence(self, evidence):

        """!
        The evidence the engine sends, being every value in the flow data
        that _sends lets through, whether an element accepted it or not. The
        Referer header is sent without its query string.
        The reserved names are left out by add_query_data, which warns as it
        does so. An accepted value wins over a set aside one of the same
        key.

        @param evidence: The flow data's Evidence
        @return: The evidence keys and values to send
        """

        sendable = {}
        pipeline = evidence.flowdata.pipeline
        for source in self._evidence_sources(evidence):
            for key, value in source.items():
                if self._sends(key, pipeline):
                    sendable[key] = passed_on_value(key, value)
        return sendable

    def add_query_data(self, query_data, all_evidence, evidence):

        """!
        Add query data to the evidence.

        @param: query_data: The destination dictionary to add query data to.
        @param all_evidence: All evidence in the flow data. This is used to report which evidence
        keys are conflicting.
        @param evidence: Evidence to add to the query Data.
        """        

        # Each name added, in lower case, to the name as it was added.
        added = {}
        for name in query_data:
            added.setdefault(name.lower(), name)
        # The evidence keys of each name and the values to hide, which are
        # worked out for the first warning.
        keys_of = hidden = None

        for evidenceKey, evidenceValue in evidence.items():

            # The prefix is the text before the first separator, and the
            # name sent is the rest of the key in the letter case given, as
            # .NET's AddQueryData takes it. A key with no separator is both.
            prefix, separator, suffix = evidenceKey.partition(
                Constants.EVIDENCE_SEPERATOR)
            if not separator:
                suffix = evidenceKey
            prefix = prefix.lower()

            # The service reads its credentials and the list of requested
            # properties from these names, so evidence carrying one of them
            # would sit beside the engine's own values with no way to know
            # which one the service applied. Leave such evidence out, and
            # say so as the conflict case below does, so a caller who set
            # it expecting an effect can see why there was none. The value
            # is not logged, as it may be a credential.
            if suffix.lower() in Constants.RESERVED_EVIDENCE_SUFFIXES:
                self._warn(
                    Constants.WARNING_RESERVED_EVIDENCE.format(evidenceKey))
                continue

            # Evidence keys ignore letter case, so a name already added in
            # other letters is the same name, and the later, higher
            # precedence value replaces it under its own spelling.
            existing = added.get(suffix.lower())

            # Check and add the evidence to the query parameters.
            if existing is None:
                query_data[suffix] = evidenceValue
            # If the queryParameter exists already.
            else:
                # Get the names of the conflicting pieces of evidence and then
                # log a warning that names them, if the evidence prefix is not
                # query. Otherwise a warning is not needed as query evidence
                # is expected to overwrite any existing evidence with the same
                # suffix.
                if (prefix.lower() != Constants.EVIDENCE_QUERY_PREFIX):
                    if keys_of is None:
                        keys_of = {}
                        for key in all_evidence:
                            keys_of.setdefault(
                                humanconfidence.evidence_name(key),
                                []).append(key)
                    conflicts = [
                        key for key in keys_of.get(suffix.lower(), ())
                        if key.lower() != evidenceKey.lower()]

                    warningMessage = Constants.WARNING_MESSAGE \
                                        .format(evidenceKey)

                    conflictStr = ', '.join(conflicts)
                    
                    if conflictStr:
                        # Writes (hidden) for the License Key, a sealed
                        # result, or a transaction in a name, whether or not
                        # a request is being processed. get_content adds
                        # those of the evidence it leaves out of
                        # all_evidence.
                        if hidden is None:
                            hidden = self._values_to_hide(
                                humanconfidence._values_to_hide_in(
                                    all_evidence))
                        self._warn(self.masked(
                            warningMessage + conflictStr, hidden))
                    
                # Overwrite the existing queryParameter value.
                del query_data[existing]
                query_data[suffix] = evidenceValue
            added[suffix.lower()] = suffix

    def get_selected_evidence(self, evidence, type):
        
        """!
        Get evidence with specified prefix.

        @param evidence: All evidence in the flow data.
        @param type: Required evidence key prefix
        """

        selected_evidence = {}

        if type == Constants.EVIDENCE_OTHER:
            for key, value in evidence.items():
                if (not self.key_has_prefix(key, Constants.EVIDENCE_QUERY_PREFIX) and \
                        not self.key_has_prefix(key, Constants.EVIDENCE_HTTPHEADER_PREFIX) and \
                            not self.key_has_prefix(key, Constants.EVIDENCE_COOKIE_PREFIX)):
                    selected_evidence[key] = value
            # Lowest precedence first, so the value added last wins.
            selected_evidence = dict(sorted(
                selected_evidence.items(),
                key=lambda item: self.other_prefix_rank(item[0]),
                reverse=True))

        else:
            for key, value in evidence.items():
                if self.key_has_prefix(key, type):
                    selected_evidence[key] = value
            
        return selected_evidence

    def other_prefix_rank(self, key):

        """!
        The sort key of an evidence key that is not query, header or cookie
        evidence, where a lower one wins. server, fiftyone and location
        come first, in the order evidence.md lists them, then any other
        prefix alphabetically, all ignoring letter case.

        @param key: The evidence key
        @return: A tuple that sorts higher precedence first
        """

        prefix = key.partition(Constants.EVIDENCE_SEPERATOR)[0].lower()
        if prefix in Constants.OTHER_PREFIX_PRECEDENCE:
            return (Constants.OTHER_PREFIX_PRECEDENCE.index(prefix), "",
                    key.lower())
        return (len(Constants.OTHER_PREFIX_PRECEDENCE), prefix, key.lower())

    def key_has_prefix(self, itemKey, prefix):

        """!
        Check that the key of a KeyValuePair has the given prefix.

        @param itemKey: Key to check
        @param prefix: The prefix to check for.
        @return: True if the key has the prefix.
        """

        key = itemKey.split(Constants.EVIDENCE_SEPERATOR)
        return key[0].lower() == prefix.lower()
