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


import json
import re
from pathlib import Path
try:
    #python2
    from urllib import quote_plus
except ImportError:
    #python3
    from urllib.parse import quote_plus

import chevron
from jsmin import jsmin

from .flowelement import FlowElement
from .evidence_keyfilter import EvidenceKeyFilter
from .elementdata_dictionary import ElementDataDictionary
from .elementdata_pool import ElementDataPool
from .constants import Constants
from .callback_url import callback_url, is_scheme


# Evidence keys the rendered script is not configured with. Both are
# appended to the script's own request by the script itself, so naming them
# here as well would send each twice and, worse, put the session id into the
# record the script keeps of a request's inputs. That record decides whether
# a later page view in the same tab can be served from the cached response,
# and a session id changes on every page view, so a record holding one could
# never match. The same two are excluded by the .NET builder, which is the
# reference for this behaviour.
#
# The sealed Human Confidence result and the page id sent beside it are left
# out too. The specification says a package must never put the sealed result
# into the JavaScript Builder's output, and the page id only names the page
# the sealed result came from, so it has no use in the script. See
# https://github.com/51Degrees/specifications/blob/271ef886c4226a7de9f4cb85fb65b75007e559fa/pipeline-specification/features/human-confidence.md#what-a-package-never-exposes
EXCLUDED_PARAMETERS = [
    "query.session-id", "query.sequence", "query.humanconfidence",
    "query.humanconfidencepage"]

# The data key of the SequenceElement, which is the element that produces the
# session id and the sequence, and the two names its Element Data holds them
# under. A pipeline without that element renders the defaults below.
# The template's sections. Only these and the values in PLACEHOLDERS change
# the script from one request to the next.
SECTION_NAMES = (
    "_enableCookies", "_hasDelayedProperties", "_supportsFetch",
    "_supportsPromises", "_updateEnabled", "_userPrompt")

# Stand-ins rendered into the template in place of each request's values, so
# the template can be minified once. Each is written so that it minifies to
# itself in the place its value goes, as the value does.
PLACEHOLDERS = {
    "_jsonObject": '{"fodJsonPlaceholder":0}',
    "_parameters": '{"fodParametersPlaceholder":0}',
    "_sequence": "fodSequencePlaceholder",
    "_sessionId": "fodSessionIdPlaceholder",
    "_objName": "fodObjNamePlaceholder",
    "_url": "fodUrlPlaceholder",
}

PLACEHOLDER_PATTERN = re.compile(
    "|".join(re.escape(value) for value in PLACEHOLDERS.values()))

PLACEHOLDER_NAMES = dict((value, key) for key, value in PLACEHOLDERS.items())

# Characters that would change how the minifier reads the text around a
# value written inside quotes.
UNSAFE_IN_QUOTES = re.compile(r"['\"\\\r\n]")

SEQUENCE_ELEMENT_DATA_KEY = "sequence"
SESSION_ID_NAME = "session-id"
SEQUENCE_NAME = "sequence"

# The object name is written into the script as the name of a global
# variable, a session storage key and a property name, all without any
# escaping. A name that is not a plain JavaScript identifier would therefore
# break the script or change what it does, so only names matching this
# pattern that are not reserved words are used.
OBJECT_NAME_PATTERN = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")

# Names the object cannot have. These are the reserved words of the language,
# including those reserved only in strict mode and the literals null, true
# and false. Then eval and arguments, which strict mode code cannot declare,
# and eval would also replace the page's own eval function. Then the three
# global values and the properties of the browser's Window object that a
# top level var cannot replace, so the object would never be created, and
# location, which would navigate the page away. Last, the name of the
# constructor the script itself defines.
RESERVED_WORDS = frozenset([
    "await", "break", "case", "catch", "class", "const", "continue",
    "debugger", "default", "delete", "do", "else", "enum", "export",
    "extends", "false", "finally", "for", "function", "if", "implements",
    "import", "in", "instanceof", "interface", "let", "new", "null",
    "package", "private", "protected", "public", "return", "static",
    "super", "switch", "this", "throw", "true", "try", "typeof", "var",
    "void", "while", "with", "yield",
    "Infinity", "NaN", "undefined",
    "eval", "arguments",
    "window", "document", "top", "name", "status", "history", "navigator",
    "closed", "location", "frameElement", "isSecureContext",
    "crossOriginIsolated", "trustedTypes", "crypto", "indexedDB",
    "localStorage", "sessionStorage", "caches", "cookieStore",
    "speechSynthesis", "styleMedia", "crashReport", "credentialless",
    "customElements", "documentPictureInPicture", "fence", "launchQueue",
    "originAgentCluster",
    "fiftyoneDegreesManager"])


def is_valid_object_name(name):

    """!
    Whether a name can be used as the client side object's name.

    @type name: object
    @param name: The name to check
    @rtype: bool
    @return: True if the name is a JavaScript identifier made of ASCII
    letters, digits, '_' and '$' that does not start with a digit and is not
    one of RESERVED_WORDS
    """

    return (
        isinstance(name, str)
        and OBJECT_NAME_PATTERN.fullmatch(name) is not None
        and name not in RESERVED_WORDS)


# The sequence the script is rendered with when the evidence holds no usable
# value.
DEFAULT_SEQUENCE = 1

# The largest sequence, which is the largest 32 bit signed integer.
MAX_SEQUENCE = 2 ** 31 - 1

# The most digits the largest sequence can have.
MAX_SEQUENCE_DIGITS = len(str(MAX_SEQUENCE))

# A whole number as text, with the digits on their own so nothing else
# has to be read as a number. The six ASCII space characters are named
# one by one rather than written as "\s", because "\s" also matches
# characters such as U+001C that int() then refuses, and a page can put
# any of them in the query string. A leading minus is refused here, so
# what is handed on is always digits this code can read.
SEQUENCE_PATTERN = re.compile(r"[ \t\n\r\f\v]*\+?([0-9]+)[ \t\n\r\f\v]*")

# A session id the script can be given. The session id is written into the
# script inside quotes without any escaping, so anything else could end the
# string early and break the script or change what it does.
SESSION_ID_PATTERN = re.compile(r"[A-Za-z0-9-]{1,64}")


def parse_sequence(value):

    """!
    A sequence as a positive 32 bit integer.

    @type value: object
    @param value: A sequence value, from Evidence or Element Data, or None
    @rtype: int
    @return: The sequence, or None when the value is not a whole number from
    1 to 2147483647. Any value at all can be passed, including one a page
    supplied, and none of them raises.
    """

    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 1 <= value <= MAX_SEQUENCE else None
    if not isinstance(value, str):
        return None
    match = SEQUENCE_PATTERN.fullmatch(value)
    if match is None:
        return None

    # The range is checked on the digits, because a very long run of
    # digits cannot be read as a number at all and raises instead of
    # answering. Every leading zero is dropped first, so no digits left
    # means zero, which is not a sequence.
    digits = match.group(1).lstrip("0")
    if (not digits
            or len(digits) > MAX_SEQUENCE_DIGITS
            or (len(digits) == MAX_SEQUENCE_DIGITS
                and digits > str(MAX_SEQUENCE))):
        return None
    return int(digits)


def get_sequence(value):

    """!
    The sequence to render into the script.

    The template writes the sequence as bare code (var sequence = ...;), so
    anything other than a whole number would stop the script parsing, or
    change what it does. As the pipeline specification says, a value that is
    not a positive 32 bit integer becomes 1.

    @type value: object
    @param value: The SequenceElement's sequence, or None
    @rtype: int
    @return: The sequence to render
    """

    sequence = parse_sequence(value)
    return DEFAULT_SEQUENCE if sequence is None else sequence


def get_session_id(value):

    """!
    The session id to render into the script.

    The template writes the session id inside quotes without any escaping.
    As the pipeline specification says, a session id that is not 1 to 64
    ASCII letters, digits and hyphens is rendered as an empty string.

    @type value: object
    @param value: The SequenceElement's session id, or None
    @rtype: str
    @return: The session id to render, or an empty string
    """

    if isinstance(value, str) and SESSION_ID_PATTERN.fullmatch(value):
        return value
    return ""


def url_encode(value):
    """!
    Encode a parameter key or value the way the .NET builder does, with
    WebUtility.UrlEncode. A space becomes '+', letters, digits and
    "-_.!*()" are left alone, and everything else is percent encoded. The
    script joins the parameters into its request body without encoding them
    again, so an unencoded '&' or '=' would split a value into extra fields.

    @type value: object
    @param value: The key or value to encode
    @rtype: string
    @return: The encoded text
    """

    return quote_plus(str(value), safe="!*()").replace("~", "%7E")


# The evidence keys the element accepts, in lower case, being those listed in
# https://github.com/51Degrees/specifications/blob/3e83bc71b118402bc37299dd5de10366f23b1d05/pipeline-specification/pipeline-elements/javascript-builder.md#accepted-evidence
ACCEPTED_EVIDENCE = (
    "header.host", "header.protocol", Constants.EVIDENCE_OBJECT_NAME,
    Constants.EVIDENCE_ENABLE_COOKIES)


class JavaScriptBuilderEvidenceKeyFilter(EvidenceKeyFilter):

    # Evidence keys ignore letter case, so each is matched in lower case. The
    # keys are matched here rather than in a list filter, so the Vary header
    # of a client-side response names Host or Protocol only when the request
    # carries that header.
    def filter_evidence_key(self, key):
        return str(key).lower() in ACCEPTED_EVIDENCE


class JavascriptBuilderElement(FlowElement):

    """!
    The JavaScriptBuilder aggregates JavaScript properties
    from FlowElements in the Pipeline. This JavaScript also (when needed)
    generates a fetch request to retrieve additional properties
    populated with data from the client side
    It depends on the JSON Bundler element (both are automatically
    added to a Pipeline unless specifically removed) for its list of properties.
    The results of the JSON Bundler should also be used in a user-specified
    endpoint which retrieves the JSON from the client side.
    The JavaScriptBuilder is constructed with a url for this endpoint.

    """

    def __init__(self, settings = {} ):

        """!
        JavaScriptBuilder constructor.

        * @param {dict} options options object
        * @param {string} options.obj_name the name of the client
        * side object with the JavaScript properties in it ('fod' when
        * absent or None).
        * This can be overridden per request with the
        * "query.fod-js-object-name" evidence key. The name must be a
        * JavaScript identifier (ASCII letters, digits, '_' and '$', not
        * starting with a digit) and not a reserved word. An invalid
        * configured name raises a ValueError, and an invalid requested name
        * is ignored with a warning logged.
        * @param {string} options.protocol The protocol of the client side
        * callback url, http or https in any case of its ASCII letters. Any
        * other configured protocol raises a ValueError. Left out, the
        * header.protocol evidence is used, or https when there is none.
        * @param {string} options.host The host of the client side
        * callback url. This can be overriden with header.host evidence.
        * @param {string} options.endpoint The endpoint of the client side
        * callback url
        * @param {boolean} options.enable_cookies Whether the client JavaScript
        * stored results of client side processing in cookies. This can also 
        * be set per request, using the "query.fod-js-enable-cookies" evidence key.
        * For more details on personal data policy,
        * see https://51degrees.com/terms/client-services-privacy-policy/?utm_source=code&utm_medium=comment&utm_campaign=51degrees-python&utm_content=fiftyone_pipeline_core-src-fiftyone_pipeline_core-javascriptbuilder.py&utm_term=init
        * @param {boolean} options.minify Whether to minify the JavaScript

        """

        super(JavascriptBuilderElement, self).__init__()
        
        self.settings = {}

        # A name that is not configured at all, absent or None, means the
        # default. Any configured name, the empty string included, must be
        # valid.
        obj_name = settings.get("obj_name")
        self.settings['_objName'] = 'fod' if obj_name is None else obj_name
        if not is_valid_object_name(self.settings['_objName']):
            raise ValueError(
                "The JavaScript builder's obj_name setting must be a "
                "JavaScript identifier (ASCII letters, digits, '_' and '$', "
                "not starting with a digit) and not a reserved word.")
        self.settings['_protocol'] = settings["protocol"] if "protocol" in settings else None

        # A protocol given here is used for every request, so one the script
        # cannot send its request with is refused now rather than logged on
        # the first request.
        protocol = self.settings['_protocol']
        if protocol and not (isinstance(protocol, str) and is_scheme(protocol)):
            raise ValueError(
                "The JavaScript builder's protocol setting must be http or "
                "https.")
        self.settings['_host'] = settings["host"] if "host" in settings else None
        self.settings['_endpoint'] = settings["endpoint"] if "endpoint" in settings else ''
        self.settings['_enableCookies'] = settings["enable_cookies"] if "enable_cookies" in settings else True

        self.minify = settings["minify"] if "minify" in settings else True

        self.datakey = "javascriptbuilder"

        self.exclude_from_messages = True

        self._element_data_pool = ElementDataPool()

        # Set once a callback URL that is not valid has been logged, because
        # a misconfigured element would otherwise log on every request.
        self._invalid_url_logged = False

        # For each combination of sections, the template the entry was made
        # from, then the minified template split at the placeholders and the
        # placeholder names, or None for both where the placeholders did not
        # give the same script. Filled on first use. Threads that fill the
        # same entry at once each compute the same value.
        self._minified_parts = {}

        # Load template file contents into memory

        template = Path(__file__).absolute().parent / "js_templates" / "JavaScriptResource.mustache"
        if not template.is_file():
            raise FileNotFoundError(
                "JavaScriptResource.mustache not found in js_templates directory"
                " (have you initialised the submodule?)"
            )

        f = open(template, "r")
        self.template = f.read()
        f.close()

    
    def _render_minified(self, variables, json_object):

        """!
        The rendered template, minified. Minifying the whole script takes
        most of the time of a request, and only the sections and the values
        in PLACEHOLDERS change between requests. So the template is rendered
        with placeholders and minified once for each template and combination
        of sections, and each request's values are put in its place. The
        minified form of the JSON is the JSON written without spaces. The
        first request with each combination checks the result against
        minifying the whole script, and that combination always takes the
        whole script if they differ, as do values that the placeholders
        cannot stand in for.

        @type variables: dict
        @param variables: The values the template is rendered with
        @type json_object: dict
        @param json_object: The JSON bundler's output
        @rtype: str
        @return: The minified script
        """

        sections = tuple(
            bool(variables.get(name)) for name in SECTION_NAMES)
        url = variables.get("_url")
        if (any(not isinstance(variables.get(name), (bool, type(None)))
                for name in SECTION_NAMES)
                or (url is not None and UNSAFE_IN_QUOTES.search(str(url)))):
            return jsmin(chevron.render(self.template, variables))

        values = {
            "_jsonObject": json.dumps(json_object, separators=(",", ":"))
                .replace("<", "\\u003c")
                .replace(">", "\\u003e")
                .replace("&", "\\u0026"),
            "_parameters": variables["_parameters"],
            "_sequence": str(variables["_sequence"]),
            "_sessionId": str(variables["_sessionId"]),
            "_objName": chevron.renderer._html_escape(
                str(variables["_objName"])),
            "_url": "" if url is None else str(url),
        }

        # Code can assign a new template at any time. Each entry keeps the
        # template it was made from, and is made again from the current
        # template when that differs. The template is read once, so one
        # request uses one template throughout. An entry is a tuple that is
        # never changed, so threads that make the same entry at once each
        # store a correct one.
        template = self.template
        cached = self._minified_parts.get(sections)
        if cached is None or cached[0] != template:
            whole = jsmin(chevron.render(template, variables))
            placeholders = dict(variables)
            placeholders.update(PLACEHOLDERS)
            minified = jsmin(chevron.render(template, placeholders))
            parts = PLACEHOLDER_PATTERN.split(minified)
            names = [PLACEHOLDER_NAMES[match] for match
                     in PLACEHOLDER_PATTERN.findall(minified)]
            if self._join(parts, names, values) != whole:
                self._minified_parts[sections] = (template, None, None)
                return whole
            self._minified_parts[sections] = (template, parts, names)
            return whole

        if cached[1] is None:
            return jsmin(chevron.render(template, variables))
        return self._join(cached[1], cached[2], values)

    @staticmethod
    def _join(parts, names, values):
        output = [parts[0]]
        for name, part in zip(names, parts[1:]):
            output.append(values[name])
            output.append(part)
        return "".join(output)

    def _accepted_query_evidence(self, flowdata):
        """!
        The query evidence that a FlowElement in the pipeline accepts,
        without the names in EXCLUDED_PARAMETERS and those in
        Constants.EVIDENCE_NEVER_PASSED_ON. The elements are asked one
        by one. An element whose filter raises, as a Cloud Request Engine's
        does while its list of keys can't be fetched, accepts nothing and is
        not asked again for this script, and the others still count. One
        warning names each such element, and holds no evidence.

        @type flowdata: FlowData
        @param flowdata: The FlowData the script is made for
        @rtype: dict
        @return: The accepted query evidence
        """

        elements = list(flowdata.pipeline.flow_elements)
        not_read = []

        def accepted(key):
            for element in list(elements):
                try:
                    if element.filter_evidence_key(key):
                        return True
                except Exception:
                    elements.remove(element)
                    not_read.append(str(element.datakey))
            return False

        query_params = {
            key: value for key, value in flowdata.evidence.get_all().items()
            if str(key).lower().startswith("query.")
            and str(key).lower() not in EXCLUDED_PARAMETERS
            and str(key).lower() not in Constants.EVIDENCE_NEVER_PASSED_ON
            and accepted(key)}
        if not_read:
            self._log(
                "warning",
                "The evidence accepted by " + ", ".join(not_read) + " could "
                "not be read, so the JavaScript has no parameters that only "
                "it accepts.")
        return query_params

    def get_evidence_key_filter(self):

        """!
        
        The JavaScriptBuilder accepts the host and protocol of the callback
        URL, and the query parameters that choose the script's object name
        and whether it writes cookies
    
        """
   
        return JavaScriptBuilderEvidenceKeyFilter()

    def keeps_evidence_key(self, key):

        """!
        Query evidence is kept, so a FlowElement that reads a query
        parameter without accepting it still can. Being kept doesn't make it
        accepted, so it is not written to the script or sent on because of
        this element.

        @type key: string
        @param key: The evidence key
        @rtype: bool
        @return: True for a query evidence key, in any letter case

        """

        return str(key).lower().startswith("query.")


    def process_internal(self, flowdata):

        """!
        The JavaScriptBundler collects client side javascript to serve.

        @type flowdata: FlowData
        @param flowdata: The FlowData

        """
    
        variables = {}

        for key, value in self.settings.items():
            variables[key] = value

        # The JSON is written into a script element, so the characters that
        # could end the element or the script are written as escapes.
        variables["_jsonObject"] = (
            json.dumps(flowdata.jsonbundler.json)
            .replace("<", "\\u003c")
            .replace(">", "\\u003e")
            .replace("&", "\\u0026"))

        # Generate URL and autoUpdate params

        host = self.settings["_host"]
        protocol = self.settings["_protocol"]

        if not protocol:
            # Check if protocol is provided in evidence
            if flowdata.evidence.get("header.protocol"):
                protocol = flowdata.evidence.get("header.protocol")
            
        if not protocol:
            protocol = "https"

        if not host:
            # Check if host is provided in evidence

            if flowdata.evidence.get("header.host"):
                host = flowdata.evidence.get("header.host")

        variables["_host"] = host
        variables["_protocol"] = protocol

        enableCookiesVal = flowdata.evidence.get(Constants.EVIDENCE_ENABLE_COOKIES)
        if enableCookiesVal:
            variables["_enableCookies"] = enableCookiesVal.lower() == "true"

        variables["_enableCookies"]

        # The page request can ask for a different object name. A name that
        # is not a valid identifier is ignored, and the configured name is
        # used, because it would be written into the script as given. The
        # requested text is left out of the warning so that it cannot reach
        # the log either.
        requested_name = flowdata.evidence.get(Constants.EVIDENCE_OBJECT_NAME)
        if requested_name is not None:
            if is_valid_object_name(requested_name):
                variables["_objName"] = requested_name
            else:
                self._log(
                    "warning",
                    "The requested JavaScript object name ("
                    + Constants.EVIDENCE_OBJECT_NAME + ") is not a valid "
                    "JavaScript identifier, so the configured name '"
                    + self.settings["_objName"] + "' is used.")

        query_params = self._accepted_query_evidence(flowdata)

        # Both come from the Sequence Element's Element Data, and with no
        # Sequence Element in the pipeline the sequence is 1 and the session
        # id empty, whatever the request asked for. Both are written into the
        # script, so each always has a safe value. The session id is written
        # inside quotes and is empty when absent or not safe, and the sequence
        # is written as bare code, so it is always a positive number.
        sequence_data = flowdata.data.get(SEQUENCE_ELEMENT_DATA_KEY)
        if sequence_data is None:
            variables["_sessionId"] = ""
            variables["_sequence"] = DEFAULT_SEQUENCE
        else:
            variables["_sessionId"] = get_session_id(
                sequence_data.get(SESSION_ID_NAME))
            variables["_sequence"] = get_sequence(
                sequence_data.get(SEQUENCE_NAME))

        # The session id and the sequence are left out, because the script
        # appends both to its own request after it has taken the record of
        # that request's inputs. Putting them here as well would place the
        # session id, which is different on every page view, into that
        # record, so the record could never match the next page view's, the
        # cached response would be thrown away and the snippets would run
        # again on every page. A visitor moving through a site would pay a
        # request per page for the life of the tab. The other names in
        # EXCLUDED_PARAMETERS are left out for the reasons given there.
        # Each key and value is encoded here because the script joins them
        # into its request body as they are. The key is everything after the
        # first dot, so a name that itself holds a dot is kept whole.
        variables["_parameters"] = dict([
            (url_encode(param.split(".", 1)[1]),
             url_encode(query_params[param]))
            for param in query_params.keys()
        ])
        # Written without spaces, as the .NET builder writes it.
        variables["_parameters"] = json.dumps(
            variables["_parameters"], separators=(",", ":"))

        # The callback URL is the protocol, the host and the endpoint, as in
        # the .NET builder, and callback_url checks it. No query values are
        # added to it, because they reach the callback in the request body
        # through the parameters above, and the script appends the session
        # id and the sequence itself.
        url = callback_url(
            variables["_protocol"], variables["_host"], variables["_endpoint"])
        if url is not None and not url.valid and not self._invalid_url_logged:
            self._invalid_url_logged = True
            self._log(
                "error",
                "The generated URL " + repr(url.url) + " is not valid, so "
                "the JavaScript has no callback URL. Check the JavaScript "
                "builder's protocol, host and endpoint, and the protocol and "
                "host evidence. This is reported once.")

        if url is not None and url.valid:
            variables["_url"] = url.url
            variables["_updateEnabled"] = True
        else:
            variables["_updateEnabled"] = False
        

        # Use results from device detection if available to determine
        # if the browser supports promises.
        try:
            variables["_supportsPromises"] = (
                flowdata.device.promise
                and flowdata.device.promise.has_value()
                and bool(flowdata.device.promise.value())
            )
        except Exception:
            variables["_supportsPromises"] = False

        try:
            variables["_supportsFetch"] = (
                flowdata.device.fetch
                and flowdata.device.fetch.has_value()
                and bool(flowdata.device.fetch.value())
            )
        except Exception:
            variables["_supportsFetch"] = False
       
        # Check if any delayedproperties exist in the json
        variables["_hasDelayedProperties"] = True if "delayexecution" in variables["_jsonObject"] else False
         
        if self.minify:
            output = self._render_minified(
                variables, flowdata.jsonbundler.json)
        else:
            output = chevron.render(self.template, variables)
        
        data = self._element_data_pool.take()
        if data is None:
            data = ElementDataDictionary(self, {})
        data.contents["javascript"] = output

        flowdata.set_element_data(data)

        return
