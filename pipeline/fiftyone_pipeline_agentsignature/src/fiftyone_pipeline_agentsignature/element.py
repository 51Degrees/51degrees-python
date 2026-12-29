# *********************************************************************
# This Original Work is copyright of 51 Degrees Mobile Experts Limited.
# Copyright 2026 51 Degrees Mobile Experts Limited, Davidson House,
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
The agent signature flow element, which adds the agent signature of each
request to the flow data and sets IsCrawler in Device Detection's data where
the request carries a Web Bot Auth signature.
"""

import inspect
from collections.abc import Mapping

from fiftyone_pipeline_core.aspectproperty_value import AspectPropertyValue
from fiftyone_pipeline_core.basiclist_evidence_keyfilter import \
    BasicListEvidenceKeyFilter
from fiftyone_pipeline_core.elementdata_dictionary import \
    ElementDataDictionary
from fiftyone_pipeline_core.evidence import HTTP_REQUEST_KEY
from fiftyone_pipeline_core.flowelement import FlowElement

from . import constants as c
from .evaluator import (
    ABSENT,
    FORWARDED_NOT_TRUSTED,
    REQUEST_LINE_KEYS,
    AgentSignatureConfiguration,
    AgentSignatureEvaluator,
)
from .log import LOG_GUARD
from .messages import Messages
from .scheme import GATEWAY_KEYS, SCHEME_KEYS

# Each property, by its name in lower case, with its display name, type and
# description.
PROPERTIES = (
    (c.PROPERTY_STATUS, "AgentSignature", "string",
     "The outcome, one of Absent, Invalid, Unverified, Timeout and "
     "Verified. Always has a value."),
    (c.PROPERTY_REASON, "AgentSignatureReason", "string",
     "Why the outcome is what it is, as a reason code. Always has a "
     "value."),
    (c.PROPERTY_AGENT, "AgentSignatureAgent", "string",
     "The Signature-Agent member value exactly as the agent sent it."),
    (c.PROPERTY_KEY_ID, "AgentSignatureKeyId", "string",
     "The keyid signature parameter, being the thumbprint of the key the "
     "agent signed with."),
    (c.PROPERTY_ALGORITHM, "AgentSignatureAlgorithm", "string",
     "The RFC 9421 registry name of the algorithm settled on, or the name "
     "the agent asked for when the element does not verify it."),
    (c.PROPERTY_CREATED, "AgentSignatureCreated", "datetime",
     "The point in time the created parameter names."),
    (c.PROPERTY_EXPIRES, "AgentSignatureExpires", "datetime",
     "The point in time the expires parameter names."),
    (c.PROPERTY_NONCE, "AgentSignatureNonce", "string",
     "The nonce parameter, when the agent sent one."),
    (c.PROPERTY_PURPOSE, "AgentSignaturePurpose", "string",
     "What the agent says it uses fetched pages for, from its key "
     "directory or agent card."),
    (c.PROPERTY_NAME, "AgentSignatureName", "string",
     "The client_name field of the agent card."),
    (c.PROPERTY_PRODUCT_TOKEN, "AgentSignatureProductToken", "string",
     "The rfc9309-product-token field of the agent card, being the name "
     "the agent answers to in a robots.txt file."),
    (c.PROPERTY_CARD_URL, "AgentSignatureCardUrl", "string",
     "The client_id field of the agent card, which is the address the "
     "card was fetched from."),
)

# The settings the element takes, by name in lower case without
# underscores, being the parameters of AgentSignatureConfiguration.
SETTINGS = {
    name.replace("_", "").lower(): name
    for name in inspect.signature(
        AgentSignatureConfiguration.__init__).parameters
    if name != "self"}


def _values(result):
    return {
        name: AspectPropertyValue(value=value) if has_value
        else AspectPropertyValue(no_value_message=value)
        for name, (has_value, value) in result.properties().items()}


class AgentSignatureEvidenceKeyFilter(BasicListEvidenceKeyFilter):

    """!
    Accepts the three signature headers, the host, the protocol and the
    request line, which list names. It also accepts keys that list does not
    name, because a caller learns from list what to send.

    - The 'query.' forms of all eight where forwarded evidence is trusted,
      and otherwise only those of Signature and Signature-Input, which say
      that a signature was passed on.
    - Without a fixed scheme, the scheme of the connection and the three
      headers a gateway gives a scheme in.

    unlisted_vary holds those headers where they count, for the Vary header.
    """

    def __init__(self, trust_forwarded_evidence, fixed_scheme=None):
        keys = [c.EVIDENCE_SIGNATURE_KEY, c.EVIDENCE_SIGNATURE_INPUT_KEY,
                c.EVIDENCE_SIGNATURE_AGENT_KEY, c.EVIDENCE_HOST_KEY,
                c.EVIDENCE_PROTOCOL_KEY] + list(REQUEST_LINE_KEYS)
        super(AgentSignatureEvidenceKeyFilter, self).__init__(keys)
        unlisted = [
            c.EVIDENCE_QUERY_PREFIX + c.EVIDENCE_SEPARATOR +
            key.split(c.EVIDENCE_SEPARATOR, 1)[1]
            for key in self.list] if trust_forwarded_evidence else [
                c.EVIDENCE_QUERY_SIGNATURE_KEY,
                c.EVIDENCE_QUERY_SIGNATURE_INPUT_KEY]
        self.unlisted_vary = ()
        if fixed_scheme is None:
            unlisted.extend(SCHEME_KEYS)
            if trust_forwarded_evidence:
                self.unlisted_vary = GATEWAY_KEYS
        self._unlisted = frozenset(unlisted)

    def filter_evidence_key(self, key):
        return super(AgentSignatureEvidenceKeyFilter, self) \
            .filter_evidence_key(key) or key.lower() in self._unlisted


class AgentSignatureElement(FlowElement):

    """!
    Reads the HTTP Message Signature an automated agent sends under the IETF
    Web Bot Auth protocol, checks it against the key the agent publishes,
    and adds the outcome under the data key 'agent-signature'.

    A request that carries a Web Bot Auth signature, verified or not, also
    has IsCrawler set to true in Device Detection's data, so add the element
    after Device Detection. In a pipeline with no Device Detection nothing
    is set there, and that is not an error.

    The settings are those of AgentSignatureConfiguration, given either as
    a configuration or by name, as a pipeline configuration file gives
    them. Names are matched without regard to case or underscores.
    """

    shared_data_keys = (c.DEVICE_ELEMENT_DATA_KEY,)

    def __init__(self, configuration=None, **settings):
        """!
        @type configuration: AgentSignatureConfiguration
        @param configuration: The settings, or None to take them from the
        named settings
        @param settings: The settings by name, used only when no
        configuration is given
        @raise ValueError: when a setting is unknown or out of range, or a
        configuration and named settings are both given
        """
        super(AgentSignatureElement, self).__init__()
        if configuration is None:
            configuration = AgentSignatureConfiguration(
                **_configuration_arguments(settings))
        elif settings:
            raise ValueError(Messages.SETTINGS_WITH_CONFIGURATION)
        self.configuration = configuration
        self.datakey = c.DEFAULT_ELEMENT_DATA_KEY
        self.properties = {
            name: {"name": display, "type": value_type,
                   "description": description}
            for name, display, value_type, description in PROPERTIES}
        self._evaluator = AgentSignatureEvaluator(configuration)
        self._evidence_key_filter = AgentSignatureEvidenceKeyFilter(
            configuration.trust_forwarded_evidence,
            configuration.fixed_scheme)
        # The values of the two answers that are the same for every request.
        self._shared_values = {
            result: _values(result)
            for result in (ABSENT, FORWARDED_NOT_TRUSTED)}

    def get_evidence_key_filter(self):
        return self._evidence_key_filter

    def on_registration(self, pipeline):
        # Device Detection writes IsCrawler when it processes, so where it
        # comes after this element it replaces the value set here.
        elements = list(pipeline.flow_elements)
        if self in elements and any(
                str(e.datakey).lower() == c.DEVICE_ELEMENT_DATA_KEY
                for e in elements[elements.index(self) + 1:]):
            with LOG_GUARD:
                pipeline.log("warning", Messages.IS_CRAWLER_POSITION)

    def close(self):
        """!
        End the reading of the agent card registries. The pipeline calls
        this when it is closed.
        """
        self._evaluator.close()
        super(AgentSignatureElement, self).close()

    def process_internal(self, flowdata):
        # A log entry about the request leaves out what the elements of the
        # Pipeline leave out of the text of an error.
        result = self._evaluator._evaluate_request(
            _reader(flowdata.evidence),
            log_text=lambda text: flowdata._error_log_text(text, None))
        values = self._shared_values.get(result) or _values(result)
        flowdata.set_element_data(ElementDataDictionary(self, values))
        if result.web_bot_auth:
            # Where the pipeline has no Device Detection this sets nothing.
            flowdata.set_value(
                c.DEVICE_ELEMENT_DATA_KEY, c.PROPERTY_IS_CRAWLER,
                AspectPropertyValue(value=True))


def _reader(evidence):

    # Reads the evidence, with the request line taken from the web request
    # where the evidence does not have all three of its parts. The three come
    # from one place, so a signature is never checked against parts of two.
    # No header is read from the web request, because the specification has
    # each one read from the evidence alone.
    if all(evidence.get(key) is not None for key in REQUEST_LINE_KEYS):
        return evidence.get
    web_request = getattr(
        evidence, "get_unaccepted", dict)().get(HTTP_REQUEST_KEY)
    if not isinstance(web_request, Mapping) or any(
            web_request.get(key) is None for key in REQUEST_LINE_KEYS):
        return evidence.get
    request_line = {key: web_request[key] for key in REQUEST_LINE_KEYS}
    return lambda key: request_line[key] if key in request_line \
        else evidence.get(key)


def _configuration_arguments(settings):
    arguments = {}
    for given, value in settings.items():
        name = SETTINGS.get(given.replace("_", "").lower())
        if name is None:
            raise ValueError(Messages.UNKNOWN_SETTING.format(
                given, ", ".join(sorted(SETTINGS.values()))))
        arguments[name] = value
    return arguments
