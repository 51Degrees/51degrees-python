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
Helpers that use a Pipeline in a Flask web application. webevidence takes
the evidence from a request, set_response_header sets the response headers
the results ask for, and javascript_response and json_response answer the
requests of the client-side JavaScript.

A Flow Data cannot be used by two threads at once. Create one for each
request, use it only in the code that handles that request, and close it
when the request ends, as javascript_response and json_response do. To hand
work to another thread or task, read the values it needs from the Flow Data
first and pass those values, not the Flow Data.
"""

import hashlib
import json
import re
from types import MappingProxyType

from flask import has_request_context, make_response, request, session

from .evidence import HTTP_REQUEST_KEY, REQUEST_LINE_KEYS
from .flowelement import FlowElement
from .messages import Messages
from .setheaderelement import header_entries

# How long the browser alone may keep a client-side response to a request
# whose processing recorded no errors, unless the caller gives another time.
CLIENT_SIDE_MAX_AGE_SECONDS = 1800

# The Cache-Control of a client-side response to a request whose processing
# recorded errors. It goes with no ETag, so a browser that kept the response
# has nothing to revalidate with and asks again in full once processing
# works, rather than having the faulty response confirmed by a 304.
_CACHE_CONTROL_AFTER_ERRORS = "private, no-cache"

# The headers a browser adds when it revalidates or reloads. They differ
# between a request and its revalidation and no element uses them, so they
# are left out of the ETag and the Vary header.
_REVALIDATION_HEADERS = frozenset((
    "cache-control", "if-match", "if-modified-since", "if-none-match",
    "if-range", "if-unmodified-since", "pragma"))

# An entity tag of RFC 9110 section 8.8.3, being an optional W/ and an
# opaque tag in double quotes of visible characters other than the double
# quote. The second group is the opaque tag without its quotes.
_ENTITY_TAG = re.compile(r'(W/)?"([\x21\x23-\x7e\x80-\xff]*)"')

# A field name of RFC 9110 section 5.1, in lower case. An evidence key that
# is not one would make the Vary header unreadable, so it is left out.
_FIELD_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9a-z-]+\Z")

# The optional whitespace around the commas of a list, RFC 9110 section
# 5.6.3.
_OWS = " \t"

# The scheme and authority of a request target in absolute form, RFC 9112
# section 3.2.2, each in a group. An http or https target is in absolute form
# without the two slashes as well, and then has no authority.
_ABSOLUTE_FORM = re.compile(
    r"(https?(?=:)|[a-z][a-z0-9+.-]*(?=://)):(?://([^/?#]*))?", re.IGNORECASE)

def _request_target(request):

    # The scheme and the authority, which is empty where the target has none,
    # or None where the target is not in absolute form, and the rest of the request target as the server received
    # it, or None for all three when the server does not say what that was.
    raw = request.environ.get("RAW_URI") or request.environ.get("REQUEST_URI")
    if not raw:
        return None, None, None
    absolute = _ABSOLUTE_FORM.match(raw)
    if absolute is None:
        return None, None, raw
    return (absolute.group(1).lower(), absolute.group(2) or "",
            raw[absolute.end():])

def request_line_host(request):

    """!
    The host of the request line, with any port and without any user name,
    or None when its target is not in absolute form. It is used rather than
    the Host header, as RFC 9112 section 3.2.2 says. An http or https target
    must have a host (RFC 9110 section 4.2.1), so one without gives an empty
    host. A target of another scheme without one gives None.
    """

    scheme, authority, _ = _request_target(request)
    if authority is None:
        return None
    host = authority.rpartition("@")[2]
    return host if host or scheme in ("http", "https") else None

def request_line_path(request):

    """!
    The path of the request line as the server received it, or None when the
    server does not say what that was, because the path Flask gives has been
    decoded. The path of a target in absolute form is what comes after its
    authority, or / when nothing does.
    """

    _, authority, target = _request_target(request)
    if target is None:
        return None
    path = target.split("?", 1)[0].split("#", 1)[0]
    return path if path or authority is None else "/"

def request_line_query(request):

    """!
    The query string of the request line, whole and undecoded, or empty
    when it has none. Taken from the request line when the server says what
    that was, and otherwise from the query string WSGI gives, which it
    leaves undecoded.
    """

    _, _, target = _request_target(request)
    if target is None:
        return request.environ.get("QUERY_STRING", "")
    target = target.split("#", 1)[0]
    return target.split("?", 1)[1] if "?" in target else ""

def connection_scheme(request):
    """!
    The scheme of the connection as the server gives it to WSGI. Werkzeug's
    ProxyFix keeps the value it finds, so that one is read where it is there.
    Of several, the one nearest the application is the last to keep its own,
    so what it found is read. A server or another middleware that takes the
    scheme from a header itself leaves nothing to tell it by.

    @type request: Request
    @param request: A Request object
    @rtype: str
    @return: "http" or "https"
    """
    environ = request.environ
    replaced = environ.get("werkzeug.proxy_fix.orig") or environ
    return "https" if replaced.get("wsgi.url_scheme") in ("https", "wss") \
        else "http"


def webevidence(request):

    """!
    Get evidence from a web request (gets headers, cookies, session values,
    query parameters and the fields of a posted form, and the request itself
    as server.http-request)
    
    @type request: Request 
    @param request: A Request object
    @rtype dict
    @return A dictionary of web evidence that can be using in flowdata.evidence.add_from_dict()

    """

    webevidence = {}

    for header in request.headers:
        webevidence["header." + header[0].lower()] = header[1]

    # The host of a request target in absolute form replaces the Host header,
    # whether or not the two are the same.
    host = request_line_host(request)
    if host is not None:
        webevidence["header.host"] = host

    for cookieKey, cookieValue in request.cookies.items():
        webevidence["cookie." + cookieKey] = cookieValue

    for query,value in request.args.items():

        webevidence["query." + query] = value

    # Form fields are query evidence too, as in the other languages' web
    # integrations. The client script posts the results of its snippets, the
    # session id and the sequence as a form body, so without this none of
    # them reached the pipeline. They are added after the query string, so
    # a value the script sent in its body replaces one in the URL. Flask
    # only fills request.form for a form content type, so any other body is
    # left alone.
    if request.method == "POST":
        for field, value in request.form.items():

            webevidence["query." + field] = value

    # Values stored in the session. They are read without marking the session
    # as accessed, which would add a Vary: Cookie header to the response, and
    # only plain values are taken. Numbers and booleans are added as text,
    # because the on-premise engines take evidence values as text only.
    if has_request_context():
        for name, value in dict.items(session._get_current_object()):
            if isinstance(value, (str, int, float, bool)):
                webevidence["session." + name] = str(value)

    webevidence["server.client-ip"] =  request.remote_addr

    webevidence["server.host-ip"] =  request.host

    # The scheme as the application has it, which a middleware in front of it,
    # such as ProxyFix, can take from a header.
    webevidence["header.protocol"] = "https" if request.is_secure else "http"
    webevidence["server.request-scheme"] = connection_scheme(request)

    # The request itself, for the usage sharing element, which accepts no
    # evidence and shares what it finds. A read-only view of the parts above
    # and the method, path and query string of the request line, keyed as
    # evidence is. It leaves out the Cookie header, which cookies already
    # cover. Evidence sets it aside, and takes from it the parts of the
    # request line that an element accepts.
    view = {key: value for key, value in webevidence.items()
            if key not in ("header.cookie", "server.host-ip")}
    view["server.request-method"] = request.method
    path = request_line_path(request)
    if path is not None:
        view["server.request-path"] = path
    view["server.request-query"] = request_line_query(request)
    webevidence[HTTP_REQUEST_KEY] = MappingProxyType(view)

    return webevidence

def _header_value(headers, name):

    # The value a response has for a header, or an empty text. Flask's
    # headers can hold several lines of one header, which are one list.
    get_list = getattr(headers, "getlist", None)
    if get_list is None:
        return headers.get(name) or ""
    return ", ".join(line for line in get_list(name) if line)

def set_response_header(flowData, response):
    
    """!
    Set UACH response header in web response (sets Accept-CH header in response).
    A header the response already has keeps its value, and the entries it does
    not have yet are added to the end.
    
    @type response: Response 
    @param response: A Response object
    @param response_header_dict: Dictionary containing response header key and values to be set
    @rtype response
    @return A response object containing headers with non null values in response

    """
    
    # Get response headers dictionary containing key values to be set in response  
    response_header_dict = flowData["set-headers"]["responseheaderdictionary"]
    for response_key, response_value in response_header_dict.items():
        entries = header_entries(response_value)
        response_value = response_value.replace(",", ", ")
        if response_value != "":
            present = _header_value(response.headers, response_key)
            if present:
                has = {entry.strip() for entry in header_entries(present)}
                added = [entry.strip() for entry in entries
                         if entry.strip() and entry.strip() not in has]
                if not added:
                    continue
                response_value = ", ".join([present, *added])
            response.headers[response_key] = response_value

    return response

def javascript_response(
        pipeline, request, max_age_seconds=CLIENT_SIDE_MAX_AGE_SECONDS):

    """!
    Process a request for the client-side JavaScript and answer with the
    JavaScript the pipeline's JavaScriptBuilder writes, with the cache headers
    the web integration specification sets.

    The ETag is a weak entity tag, W/"...", hashed from the evidence the
    request supplied that the pipeline's elements accept, the method, path
    and query of its request line included. So a GET and a HEAD for the same
    address have ETags of their own where an element accepts the method, and
    share one where none does. The path is not in it when the server gives the
    request target in neither RAW_URI nor REQUEST_URI. A GET or HEAD
    request whose If-None-Match header matches it, by the weak comparison of
    RFC 9110 section 13.1.2, gets a 304 without being processed, so a
    browser keeps a good copy while processing fails. A request by any other
    method whose If-None-Match matches, such as a POST to the JSON endpoint,
    gets 412 Precondition Failed. An If-None-Match that is neither "*" nor a
    list of entity tags matches nothing. Otherwise the response carries
    'Cache-Control: max-age=1800, private', or the max age given, and the
    ETag, or 'Cache-Control: private, no-cache' and no ETag when processing
    recorded errors. Both carry a Vary header naming the headers the
    pipeline's elements accept, whether or not the request carried them.

    A request is processed whatever its If-None-Match when the evidence an
    element accepts can't be read. The response then carries
    'Cache-Control: private, no-cache' and no ETag, its Vary header names
    the headers the other elements accept, and a warning is logged. An
    element that can't be read only once the response is made is still in the
    Vary header.

    @type pipeline: Pipeline
    @param pipeline: A pipeline holding the JavaScriptBuilder
    @type request: Request
    @param request: The request for the JavaScript
    @type max_age_seconds: int
    @param max_age_seconds: How long the browser may keep the response
    @rtype Response
    @return The response to send
    """

    return _client_side_response(
        pipeline, request,
        lambda flowdata: flowdata.javascriptbuilder.javascript,
        "application/x-javascript", max_age_seconds)

def json_response(
        pipeline, request, max_age_seconds=CLIENT_SIDE_MAX_AGE_SECONDS):

    """!
    Process a request from the client-side JavaScript and answer with the
    JSON the pipeline's JSONBundler writes, with the same cache headers as
    javascript_response.

    @type pipeline: Pipeline
    @param pipeline: A pipeline holding the JSONBundler
    @type request: Request
    @param request: The request from the client-side JavaScript
    @type max_age_seconds: int
    @param max_age_seconds: How long the browser may keep the response
    @rtype Response
    @return The response to send
    """

    return _client_side_response(
        pipeline, request,
        lambda flowdata: json.dumps(flowdata.jsonbundler.json),
        "application/json", max_age_seconds)

def _client_side_response(
        pipeline, request, content, content_type, max_age_seconds):

    cache_control = "max-age=" + str(int(max_age_seconds)) + ", private"
    flowdata = pipeline.create_flowdata()
    try:
        evidence = webevidence(request)
        flowdata.evidence.add_from_dict(evidence)

        supplied = _supplied(evidence)
        accepted, vary, not_read = _accepted(pipeline, supplied, request)
        _warn_not_read(pipeline, not_read)
        if not_read:
            # The ETag stands for the evidence the elements accept, so there
            # is none to match or to send.
            etag = None
        else:
            # From the request's own evidence, because processing adds to it.
            # The sequence element gives a request with no session id a new
            # one.
            opaque_tag = _opaque_tag(accepted, supplied)
            # Weak, because the response can change while the evidence does
            # not, for example when the data file is updated (RFC 9110
            # section 8.8.3).
            etag = 'W/"' + opaque_tag + '"'

        if etag is not None and _if_none_match_matches(
                request.headers.get("If-None-Match"), opaque_tag):
            if request.method not in ("GET", "HEAD"):
                # RFC 9110 section 13.1.2 allows a 304 for GET and HEAD only.
                response = make_response("", 412)
                response.headers.pop("Content-Type", None)
                return response
            # With the headers of a good response that RFC 9110 section
            # 15.4.5 asks a 304 to repeat.
            response = make_response("", 304)
            response.headers.pop("Content-Type", None)
            response.headers["Cache-Control"] = cache_control
            response.headers["ETag"] = etag
        else:
            flowdata.process()
            response = make_response(content(flowdata))
            response.headers["Content-Type"] = content_type
            if etag is not None and not flowdata.errors:
                # The elements are asked again, as one can stop answering
                # while the response is made.
                not_read = _accepted(pipeline, supplied, request)[2]
                _warn_not_read(pipeline, not_read)
            if flowdata.errors or not_read:
                response.headers["Cache-Control"] = _CACHE_CONTROL_AFTER_ERRORS
            else:
                response.headers["Cache-Control"] = cache_control
                response.headers["ETag"] = etag

        if vary:
            response.headers["Vary"] = vary
        return response
    finally:
        flowdata.close()

def _accepted(pipeline, supplied, request):

    # The keys of the evidence that the pipeline's elements accept, the Vary
    # header, and the data key of each element that can't be read, with the
    # type of the exception it raised. A Cloud Request Engine's filter raises
    # while its list of keys can't be fetched. What an element accepts is
    # left out when any of its answers raises. The ETag and the Vary header
    # are made from these answers, so no element is asked while they are.
    #
    # The Vary header names the headers in the elements' evidence key
    # filters, whether or not this request carried them, so a cache
    # re-fetches when one that was absent appears. An element whose filter is
    # a list names every header in it, and those in the filter's
    # unlisted_vary, which it accepts without listing. A cookie is named by its
    # header. A filter that cannot list its keys is asked about the request's
    # own headers one by one instead.
    carried = ["header." + name.lower() for name, _ in request.headers]
    accepted = set()
    names = set()
    not_read = []
    for element in pipeline.flow_elements:
        try:
            asked = element.get_evidence_key_filter()
            listed = getattr(asked, "list", None)
            keys = [str(key).lower() for key in (
                *(carried if listed is None else listed),
                *getattr(asked, "unlisted_vary", ()))]
            used = {key for key in supplied if _uses(element, key)}
            named = {
                key[len("header."):] for key in keys
                if key.startswith("header.") and _uses(element, key)
                and _FIELD_NAME.match(key[len("header."):])}
            if any(key.startswith("cookie.") and _uses(element, key)
                   for key in keys):
                named.add("cookie")
        except Exception as error:
            not_read.append(
                str(element.datakey) + " (" + type(error).__name__ + ")")
        else:
            accepted |= used
            names |= named
    vary = ", ".join(
        "-".join(part.capitalize() for part in name.split("-"))
        for name in sorted(names))
    return accepted, vary, not_read

def _warn_not_read(pipeline, not_read):

    if not_read:
        pipeline.log("warning", Messages.CLIENT_SIDE_FILTER_NOT_READ.format(
            ", ".join(not_read)))

def _uses(asked, key):

    # Whether the key is evidence a FlowElement accepts, or for a pipeline
    # evidence one of its elements accepts. An element is asked through its
    # own method, as the pipeline's evidence key filter asks it. The web
    # request itself, which the usage sharing element reads, is evidence no
    # element uses, whatever the filters accept, so it is never hashed as one
    # value. _supplied takes the request line from it.
    if key.lower() == HTTP_REQUEST_KEY:
        return False
    if key.startswith("header.") and \
            key[len("header."):] in _REVALIDATION_HEADERS:
        return False
    if isinstance(asked, FlowElement):
        return asked.filter_evidence_key(key)
    return asked.get_evidence_key_filter().filter_evidence_key(key)

def _supplied(evidence):

    # The request's evidence, with the parts of the request line, which are on
    # the web request alone, under their own keys.
    web_request = evidence.get(HTTP_REQUEST_KEY) or {}
    supplied = dict(evidence)
    supplied.update((key, web_request[key]) for key in REQUEST_LINE_KEYS
                    if key in web_request)
    return supplied

def _opaque_tag(accepted, supplied):

    # SHA-256 rather than hash(), which Python seeds afresh in each process,
    # so a browser revalidating against another process, after a restart or
    # behind a load balancer, still matches.
    digest = hashlib.sha256()
    for key in sorted(accepted):
        digest.update(key.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(supplied[key]).encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()[:32]

def _if_none_match_matches(if_none_match, opaque_tag):

    # RFC 9110 section 13.1.2. This is asked only when the response has an
    # ETag, so "*" matches. A list of entity tags matches when one of them has
    # the same opaque tag, whether or not either is weak. Anything else
    # matches nothing.
    if if_none_match is None:
        return False
    value = if_none_match.strip(_OWS)
    if value == "*":
        return True
    tags = _entity_tags(value)
    return tags is not None and opaque_tag in tags

def _entity_tags(value):

    # The opaque tags of a list of entity tags, which may have whitespace
    # around its commas and empty elements (RFC 9110 section 5.6.1.2), or
    # None when the value is not such a list.
    tags = []
    position = 0
    while True:
        while position < len(value) and value[position] in _OWS:
            position += 1
        if position == len(value):
            return tags
        if value[position] != ",":
            tag = _ENTITY_TAG.match(value, position)
            if tag is None:
                return None
            tags.append(tag.group(2))
            position = tag.end()
            while position < len(value) and value[position] in _OWS:
                position += 1
            if position == len(value):
                return tags
            if value[position] != ",":
                return None
        position += 1
