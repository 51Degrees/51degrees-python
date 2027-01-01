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
Reads the Signature-Agent header, which names where each agent publishes its
keys.
"""

import ipaddress
import re
from urllib.parse import unquote, urlsplit

from .constants import (
    AGENT_TYPE_CIMD,
    AGENT_TYPE_DIRECTORY,
    AGENT_TYPE_JWKS_URI,
    DIRECTORY_MEDIA_TYPE,
    DIRECTORY_PATH,
)
from .structured_field import (
    Token,
    decode_base64,
    parse_dictionary,
    parse_item,
)

AGENT_TYPES = (AGENT_TYPE_DIRECTORY, AGENT_TYPE_JWKS_URI, AGENT_TYPE_CIMD)
DATA_SCHEME = "data"
HTTPS_SCHEME = "https"
DEFAULT_HTTPS_PORT = 443
BASE64_SUFFIX = ";base64"
MAX_PORT = 65535

# What RFC 3986 section 3.3 allows in a path besides its '/', and what its
# section 3.2.1 allows in user information, being a character it names or a
# '%' followed by two hexadecimal digits.
_ESCAPE = "%[0-9A-Fa-f]{2}"
_USER_CHARACTER = r"(?:[A-Za-z0-9\-._~!$&'()*+,;=:]|" + _ESCAPE + ")"
_PATH_CHARACTER = r"(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/]|" + _ESCAPE + ")"
_QUERY_CHARACTER = r"(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/?]|" + _ESCAPE + ")"
# A label of a host name starts with a letter or a digit, goes on with
# letters, digits, hyphens, and underscores, and holds no more than the 63
# characters RFC 1035 section 2.3.4 allows.
_LABEL = r"[A-Za-z0-9][A-Za-z0-9_\-]{0,62}"
# A host is an IPv6 address in square brackets, or labels with a single dot
# between them and perhaps one at the end, which an IPv4 address is as well.
_URL = re.compile(
    r"[A-Za-z][A-Za-z0-9+\-.]*://"
    r"(?:" + _USER_CHARACTER + r"*@)?"
    r"(?:\[(?P<ipv6>[0-9A-Fa-f:.]+)\]"
    r"|" + _LABEL + r"(?:\." + _LABEL + r")*\.?)"
    r"(?::[0-9]*)?"
    r"(?:/" + _PATH_CHARACTER + r"*)?"
    r"(?:\?" + _QUERY_CHARACTER + r"*)?"
    r"(?:#" + _QUERY_CHARACTER + r"*)?")


class SignatureAgentEntry:

    """!
    One member of the Signature-Agent header. value is the address exactly as
    the agent sent it. key_url is where the keys are fetched from, or None
    when the member carries its directory inline, in which case
    inline_directory holds the directory's bytes.
    """

    def __init__(self, label, value, agent_type, key_url, inline_directory):
        self.label = label
        self.value = value
        self.type = agent_type
        self.key_url = key_url
        self.inline_directory = inline_directory


def parse_signature_agent(header, allow_legacy_form, read=None):
    """!
    Read the Signature-Agent header.

    @type header: str
    @param header: The header value
    @type allow_legacy_form: bool
    @param allow_legacy_form: Whether the bare quoted string form the earlier
    drafts used is read
    @type read: callable
    @param read: Reads the header as a dictionary, parse_dictionary unless
    another is given
    @rtype: list
    @return: A SignatureAgentEntry for each member, or None when the header
    cannot be read
    """
    if header is None:
        return None
    trimmed = header.strip()
    if trimmed.startswith('"'):
        if not allow_legacy_form:
            return None
        item = parse_item(trimmed)
        if item is None:
            return None
        entry = _create("", item)
        return None if entry is None else [entry]
    dictionary = (read or parse_dictionary)(header)
    if dictionary is None:
        return None
    entries = []
    for label, member in dictionary.items():
        if member.is_inner_list:
            return None
        entry = _create(label, member.item)
        if entry is None:
            return None
        entries.append(entry)
    return entries


def _create(label, item):
    value = item.value
    # The Web Bot Auth examples write a member's value as a token, such as
    # agent1=https://agent.test, so a token is read as a string is, and
    # checked the same way.
    if isinstance(value, Token):
        value = value.value
    if not isinstance(value, str):
        return None
    # The default is for a member that states no type. One that is empty, or
    # is not a string or a token, names none of the three.
    agent_type = AGENT_TYPE_DIRECTORY
    if item.has_parameter("type"):
        agent_type = item.get_string_parameter("type")
    if agent_type not in AGENT_TYPES:
        return None
    parts = parse_absolute_url(value)
    if parts is None:
        return None
    if parts.scheme.lower() == DATA_SCHEME:
        # A directory may be carried inline, which needs no fetch.
        if agent_type != AGENT_TYPE_DIRECTORY:
            return None
        inline = _decode_data_url(value)
        if inline is None:
            return None
        return SignatureAgentEntry(label, value, agent_type, None, inline)
    # A key fetched over plain HTTP proves nothing about the agent, so HTTPS
    # is required even though the draft allows HTTP.
    if parts.scheme.lower() != HTTPS_SCHEME:
        return None
    if agent_type == AGENT_TYPE_DIRECTORY:
        # The member carries an origin and nothing else, because the well
        # known path is what ties a key set to a domain, and the path is
        # added by joining text, so a '?' or '#' would let the sender choose
        # the whole address fetched.
        if parts.path not in ("", "/") or "?" in value or "#" in value or \
                "@" in parts.netloc:
            return None
        key_url = origin(parts) + DIRECTORY_PATH
    else:
        key_url = value
    return SignatureAgentEntry(label, value, agent_type, key_url, None)


def parse_absolute_url(value):
    """!
    Split an absolute URL, or give None when the text is not one. It must
    name a host, which is an IPv6 address without a zone or a name whose
    labels each start with a letter or a digit, and it may hold only what
    RFC 3986 allows. A 'data:' URL names no host, and may hold no white
    space, control characters, or backslashes.
    """
    if any(character <= " " or character in "\\\x7f" for character in value):
        return None
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        return None
    if not parts.scheme or not parts.scheme[0].isalpha():
        return None
    if parts.scheme.lower() == DATA_SCHEME:
        return parts
    match = _URL.fullmatch(value)
    if match is None or port is not None and port > MAX_PORT:
        return None
    if match.group("ipv6") is not None:
        try:
            ipaddress.IPv6Address(match.group("ipv6"))
        except ValueError:
            return None
    return parts


def origin(parts):
    """!
    The scheme and authority of a split URL in lower case, without a port
    that is the default for HTTPS.
    """
    host = parts.hostname.lower()
    if ":" in host:
        host = "[" + host + "]"
    port = parts.port
    authority = host if port in (None, DEFAULT_HTTPS_PORT) \
        else host + ":" + str(port)
    return parts.scheme.lower() + "://" + authority


def _decode_data_url(value):
    comma = value.find(",")
    if comma < 0:
        return None
    metadata = value[len(DATA_SCHEME) + 1:comma]
    payload = value[comma + 1:]
    is_base64 = metadata.lower().endswith(BASE64_SUFFIX)
    if is_base64:
        metadata = metadata[:-len(BASE64_SUFFIX)]
    # An empty media type means text/plain, which is not a key directory, so
    # the directory media type has to be stated, on its own or with
    # parameters after it.
    if metadata.split(";", 1)[0].lower() != DIRECTORY_MEDIA_TYPE:
        return None
    if not is_base64:
        return unquote(payload).encode("utf-8")
    return decode_base64(payload.replace(" ", ""))
