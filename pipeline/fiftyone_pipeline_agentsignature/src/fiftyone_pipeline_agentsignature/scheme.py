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
Settles the scheme a signed request was made with, being http or https, from
the evidence and the configuration.
"""

import re

from . import constants as c
from .signature_base import lower_ascii, trim

SCHEMES = ("http", "https")

# The headers a gateway can give the scheme it was called with in.
GATEWAY_KEYS = (
    c.EVIDENCE_FORWARDED_KEY,
    c.EVIDENCE_ORIGIN_PROTO_KEY,
    c.EVIDENCE_FORWARDED_PROTO_KEY,
)
SCHEME_KEYS = (c.EVIDENCE_REQUEST_SCHEME_KEY,) + GATEWAY_KEYS

# What gives no scheme and leaves the next source to be read. None is a
# source that is there and does not settle the scheme.
NOT_GIVEN = object()

# One forwarded-pair of RFC 7239 section 4, whose value is a token or a quoted
# string of RFC 9110 section 5.6.4, with nothing around the equals sign.
_TOKEN = r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
_QUOTED_TEXT = r"[\t \x21\x23-\x5b\x5d-\x7e\x80-\xff]*"
_FORWARDED_PAIR = re.compile(
    "(" + _TOKEN + ")=(?:(" + _TOKEN + ')|"(' + _QUOTED_TEXT +
    r"(?:\\[\t \x21-\x7e\x80-\xff]" + _QUOTED_TEXT + ')*)")')
_QUOTED_PAIR = re.compile(r"\\(.)")
_WHITESPACE = re.compile(r"[ \t]*")


def request_scheme(get, source, fixed_scheme, trust_forwarded_evidence):
    """!
    The scheme a request's signature is checked with. RFC 9112 section 3.3
    has a server use the scheme its configuration fixes or the one a trusted
    gateway gives, and otherwise the scheme of the connection.

    @type get: callable
    @param get: Gives the value of an evidence key, or None
    @type source: str
    @param source: The prefix the signature came from. A signature that was
    forwarded describes a request to another server, so only the protocol
    forwarded with it counts.
    @type fixed_scheme: str
    @param fixed_scheme: The scheme of every request to the site, or None
    @type trust_forwarded_evidence: bool
    @param trust_forwarded_evidence: Whether a gateway's headers count
    @rtype: str
    @return: http or https, or None when the scheme is not known
    """
    if source == c.EVIDENCE_QUERY_PREFIX:
        return _scheme_of(get(
            c.EVIDENCE_QUERY_PREFIX + c.EVIDENCE_SEPARATOR +
            c.EVIDENCE_PROTOCOL_NAME))
    if fixed_scheme is not None:
        return fixed_scheme
    if trust_forwarded_evidence:
        scheme = _gateway_scheme(get)
        if scheme is not NOT_GIVEN:
            return scheme
    connection = get(c.EVIDENCE_REQUEST_SCHEME_KEY)
    if connection is not None:
        return _scheme_of(connection)
    # The protocol counts only where none of these headers is there.
    if any(get(key) is not None for key in GATEWAY_KEYS):
        return None
    return _scheme_of(get(c.EVIDENCE_PROTOCOL_KEY))


def _scheme_of(value):
    # http or https, without regard to letter case or the white space around
    # it, or None for anything else.
    return None if value is None else _exact_scheme_of(trim(str(value)))


def _exact_scheme_of(text):
    scheme = lower_ascii(text)
    return scheme if scheme in SCHEMES else None


def _gateway_scheme(get):
    # What the headers that are there give. Two different schemes settle
    # nothing, and neither does a header that gives none it should have.
    given = set()
    forwarded = get(c.EVIDENCE_FORWARDED_KEY)
    if forwarded is not None:
        given.add(forwarded_scheme(str(forwarded)))
    # A list is neither scheme, so X-Origin-Proto with one gives None.
    origin = get(c.EVIDENCE_ORIGIN_PROTO_KEY)
    if origin is not None:
        given.add(_scheme_of(origin))
    # Each gateway adds its value after those there already, so the last is
    # the one the nearest gateway wrote, an empty one included.
    proto = get(c.EVIDENCE_FORWARDED_PROTO_KEY)
    if proto is not None:
        given.add(_scheme_of(str(proto).rpartition(",")[2]))
    given.discard(NOT_GIVEN)
    if not given:
        return NOT_GIVEN
    return given.pop() if len(given) == 1 else None


def forwarded_scheme(header):
    """!
    The scheme the last element of a Forwarded header gives. RFC 7239 section
    4 has each proxy add its element after those already there, so the last
    is the one the nearest gateway wrote. Empty elements are ignored, as RFC
    9110 section 5.6.1.2 has it. The header is read once from its start to
    its end.

    @type header: str
    @param header: The header's value
    @rtype: str
    @return: http or https, NOT_GIVEN when the last element has no proto, or
    None when the header is empty, cannot be read, or names another scheme
    """
    last = None
    position = 0
    while True:
        position = _WHITESPACE.match(header, position).end()
        start = position
        pairs = {}
        while True:
            pair = _FORWARDED_PAIR.match(header, position)
            if pair is not None:
                name, token, quoted = pair.groups()
                name = name.lower()
                if name in pairs:
                    return None
                pairs[name] = token if token is not None \
                    else _QUOTED_PAIR.sub(r"\1", quoted)
                position = pair.end()
            if header[position:position + 1] != ";":
                break
            position += 1
        if position > start:
            last = pairs
        position = _WHITESPACE.match(header, position).end()
        if position == len(header):
            break
        if header[position] != ",":
            return None
        position += 1
    if last is None:
        return None
    # White space inside quotes is part of the value.
    return _exact_scheme_of(last["proto"]) if "proto" in last else NOT_GIVEN
